import hmac
import json
import socket
import sqlite3
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import psutil
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError
from starlette.exceptions import HTTPException as HTTPError

import config as c
import control as ctl
import events
import oauth
import provider
import store as db
import transfers
import workspace_accounts
import share_aliases
from transfers import Strict

base = Path(__file__).parent


@asynccontextmanager
async def lifespan(app):
    db.init()
    ctl.close()
    db.execute("update jobs set status='interrupted' where status='running'")
    stop = threading.Event()
    t = threading.Thread(target=ctl.monitor, args=(stop,), daemon=True)
    with events.listen() as sock:
        collector = threading.Thread(
            target=events.collect, args=(sock, stop), daemon=True
        )
        t.start()
        collector.start()
        try:
            yield
        finally:
            stop.set()
            ctl.close()
            collector.join(2)
            t.join(5)


app = FastAPI(
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    redirect_slashes=False,
)
api = APIRouter(prefix="/api/v1")
api.include_router(transfers.router)
api.include_router(workspace_accounts.admin_router)
api.include_router(share_aliases.admin_router)
secret = db.nonce().encode()


def csrf(sid):
    return hmac.digest(secret, sid.encode(), "sha256").hex()


def error(req, status, msg):
    return JSONResponse(
        {"code": status, "message": msg, "request_id": req.state.rid}, status
    )


@app.exception_handler(HTTPError)
async def bad(req, e):
    return error(req, e.status_code, e.detail)


@app.exception_handler(RequestValidationError)
async def invalid(req, e):
    return error(req, 422, "Check the submitted fields")


@app.exception_handler(httpx.HTTPError)
async def upstream(req, e):
    return error(req, 503, "Upstream unavailable")


@app.middleware("http")
async def security(req, handler):
    req.state.rid = db.nonce()
    path = req.scope["path"]
    sid = req.cookies.get("oc", "")
    write = req.method not in ("GET", "HEAD")
    if req.headers.get("host") != c.origin[7:] or len(req.headers.getlist("host")) != 1:
        return error(req, 403, "Unexpected host")
    if write:
        if req.headers.get("origin") != c.origin or not hmac.compare_digest(
            req.headers.get("x-csrf", "").encode(), csrf(sid).encode()
        ):
            return error(req, 403, "Refresh your session")
        size = req.headers.get("content-length", "")
        if (
            not size.isdigit()
            or len(size) > 9
            or int(size) > (100000000 if path == "/api/v1/upload" else 16384)
            or "transfer-encoding" in req.headers
        ):
            return error(req, 413, "Invalid request size")
    if (
        path not in ("/", "/api/v1/auth/login", "/api/v1/bootstrap", "/api/v1/setup", "/api/v1/setup/storage", "/oauth/cloudflare/callback")
        and not path.startswith(("/assets/", "/static/"))
        and not db.valid(sid)
    ):
        return error(req, 401, "Sign in required")
    try:
        r = await handler(req)
    except Exception:
        r = error(req, 500, "Operation failed")
    if write:
        route = req.scope.get("route")
        db.audit(getattr(route, "path", "unknown"), r.status_code, req.state.rid)
    r.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return r


@app.get("/")
def home():
    return FileResponse(base / "static/index.html")


for folder in ("static", "assets"):
    app.mount("/" + folder, StaticFiles(directory=base / folder))


class Login(Strict):
    password: str = Field(max_length=256)


class Settings(Strict):
    name: str = Field(min_length=1, max_length=64)
    interface: str = Field(min_length=1, max_length=64)
    mode: Literal["local", "quick", "named"] = "local"
    logo: Literal["original", "icon"] = "original"

    def checked(self):
        if self.interface not in psutil.net_if_addrs():
            raise HTTPException(422, "Interface unavailable")
        return self.model_dump()


class Bootstrap(Login):
    proof: str
    settings: Settings


class Change(Login):
    current: str


class Budget(Strict):
    period: Literal["day", "month"] = "month"
    limit: int = Field(default=0, ge=0, le=10**16)
    action: Literal["warn", "offline"] = "warn"


class Schedule(Strict):
    minutes: int = Field(default=60, ge=0, le=1440)


class Mode(Schedule):
    mode: Literal["online", "private", "eco", "emergency"]
    kind: Literal["quick", "named"] = "quick"
    confirm: bool = False


class Action(Strict):
    action: Literal["start", "stop", "restart", "enable", "disable"]
    confirm: bool = False


class Token(Strict):
    token: str = ""


class Plan(Token):
    zone: str
    hostname: str


class Apply(Token):
    confirmation: str


class Confirm(Strict):
    confirm: Literal[True]


def preflight(port):
    try:
        with socket.socket() as s:
            s.bind(
                ("127.0.0.2" if port in (c.public, c.metrics) else "127.0.0.1", port)
            )
        return "free"
    except OSError:
        return "in use"


@api.get("/setup")
def setup(request: Request):
    first = not db.rows("select id from admins")
    sid = request.cookies.get("oc", "")
    info = {
        "local": c.local,
        "first": first,
        "csrf": csrf(sid),
        "signed": db.valid(sid),
    }
    if first or info["signed"]:
        info.update(
            interfaces=list(psutil.net_if_addrs()),
            root=str(c.storage),
            ports={
                c.admin: "admin",
                **{p: preflight(p) for p in (c.files, c.public, c.metrics)},
            },
        )
    return info


def session_response(sid):
    r = JSONResponse({"csrf": csrf(sid)})
    r.set_cookie(
        "oc",
        sid,
        httponly=True,
        samesite="strict",
        secure=c.origin.startswith("https:"),
        max_age=43200,
    )
    return r


class SetupStorage(Strict):
    proof: str


@api.post("/setup/storage")
def choose_storage(b: SetupStorage):
    import storage_choice

    return storage_choice.change(b.proof)


@api.post("/bootstrap")
def bootstrap(b: Bootstrap):
    return session_response(db.login(b.password, b.proof, b.settings.checked()))


@api.post("/auth/login")
def login(b: Login):
    return session_response(db.login(b.password))


@api.post("/auth/logout")
def logout(request: Request):
    oauth.forget(request.cookies["oc"])
    db.execute("delete from sessions where id=?", db.digest(request.cookies["oc"]))
    r = JSONResponse({})
    r.delete_cookie("oc")
    return r


@api.post("/auth/password")
def password(b: Change):
    db.change(b.password, b.current)
    return {"signed": False}


@api.get("/auth/session")
def session():
    return {"user": "admin"}


@api.get("/openapi.json")
def schema():
    return app.openapi()


@api.get("/settings")
def settings():
    return db.get("settings")


@api.put("/settings")
def save(s: Settings):
    if db.get("intent"):
        raise HTTPException(409, "Go private before changing settings")
    db.put("settings", s.checked())
    return settings()


@api.get("/budget")
def budget():
    return db.get("budget", Budget().model_dump())


@api.put("/budget")
def save_budget(b: Budget):
    db.put("budget", b.model_dump())
    return budget()


@api.get("/schedule")
def schedule():
    return db.get("schedule", Schedule().model_dump())


@api.put("/schedule")
def save_schedule(s: Schedule):
    db.put("schedule", s.model_dump())
    return schedule()


@api.get("/overview")
def overview():
    return ctl.snapshot()


@api.get("/network")
def network(period: Literal["day", "month"] = "day"):
    return ctl.network()


@api.get("/services")
def services():
    return ctl.services()


@api.get("/audit")
def logs(offset: int = Query(0, ge=0)):
    return db.rows("select * from audit order by id desc limit 50 offset ?", offset)


@api.get("/analytics")
async def analytics():
    samples = db.rows("select ts,data from metrics order by ts desc limit 120")
    result = {
        "history": [dict(ts=x["ts"], **json.loads(x["data"])) for x in samples],
        "shares": None,
        "transfers": db.rows(
            "select channel,direction,count(*) as count,sum(size) as bytes from transfer_events where ts>=? group by channel,direction",
            db.now() - 86400,
        ),
    }
    try:
        result["shares"] = await transfers.shares()
    except (httpx.HTTPError, HTTPException):
        pass
    return result


@api.get("/jobs/{jid}")
def job(jid: str):
    rows = db.rows("select * from jobs where id=?", jid)
    if not rows:
        raise HTTPException(404, "Unknown job")
    return rows[0]


@api.post("/services/{unit}/actions", status_code=202)
def action(unit: Literal["files", "gateway"], a: Action):
    if c.local and (unit != "files" or a.action in ("enable", "disable")):
        raise HTTPException(409, "Use the sharing controls")

    def perform():
        if a.action in ("stop", "restart"):
            if not a.confirm:
                raise HTTPException(409, "Confirm disruption")
            ctl.offline()
        ctl.command(unit, a.action)

    return ctl.job(unit + " " + a.action, perform)


@api.post("/modes", status_code=202)
def modes(m: Mode):
    if not m.confirm:
        raise HTTPException(409, "Explicit confirmation required")
    if m.mode == "online":
        expected = ctl.generation
        return ctl.job(m.kind, lambda: ctl.online(m.kind, m.minutes, expected))
    ctl.close()
    if m.mode == "emergency":
        ctl.offline("emergency")
        return {"mode": "emergency"}
    return ctl.job(m.mode, lambda: ctl.offline(m.mode))


@api.post("/tunnels/quick/start", status_code=202)
def quick(s: Schedule, confirm: bool = False):
    return modes(Mode(mode="online", minutes=s.minutes, confirm=confirm))


@api.post("/tunnels/stop", status_code=202)
def stop(b: Confirm):
    return modes(Mode(mode="private", confirm=True))


@api.get("/tunnels")
@api.get("/tunnels/health")
def tunnels():
    return ctl.tunnel()


@api.get("/tunnels/oauth/status")
def oauth_status(request: Request):
    return oauth.status(request.cookies["oc"])


@api.post("/tunnels/oauth/start")
def oauth_start(request: Request):
    return {"url": oauth.start(request.cookies["oc"])}


@api.post("/tunnels/oauth/disconnect")
def oauth_disconnect(request: Request):
    oauth.forget(request.cookies["oc"])
    return {"connected": False}


@app.get("/oauth/cloudflare/callback")
def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    # Cloudflare's cross-site redirect may not include the strict session cookie.
    # The random state is single-use and binds the callback to the original valid session.
    oauth.exchange("" if error else code, state, request.cookies.get("oc"))
    return RedirectResponse("/#Tunnels", status_code=303)


def cloud(b: Token, request: Request):
    return provider.Cloud(b.token or oauth.access(request.cookies["oc"]))


@api.post("/tunnels/named/zones")
def zones(b: Token, request: Request):
    return cloud(b, request).zones()


@api.post("/tunnels/named/preview")
def preview(b: Plan, request: Request):
    plan = cloud(b, request).preview(b.zone, b.hostname)
    key = db.nonce()
    db.put("preview", [plan, db.digest(key), db.now() + 300])
    return dict(plan, confirmation=key, target=c.target)


@api.post("/tunnels/named/apply", status_code=202)
def apply(b: Apply, request: Request):
    plan, key, end = db.get("preview", [None, "", 0])
    if db.now() >= end or not hmac.compare_digest(db.digest(b.confirmation), key):
        raise HTTPException(409, "Preview again")

    client = cloud(b, request)

    def create():
        db.put("preview", [None, "", 0])
        client.apply(plan)

    return ctl.job("provision DNS", create)


@api.post("/tunnels/named/cleanup", status_code=202)
def cleanup(b: Token, request: Request, confirm: bool = False):
    if not confirm or db.get("intent"):
        raise HTTPException(409, "Go private and confirm cleanup")
    client = cloud(b, request)
    return ctl.job("remove DNS", client.cleanup)


class Backup(Strict):
    settings: Settings
    schedule: Schedule
    budget: Budget
    version: Literal[1]


@api.get("/backups")
def backups():
    return db.rows("select id,ts from backups order by rowid desc")


@api.post("/backups")
def backup():
    with db.db() as src, sqlite3.connect(":memory:") as snap:
        src.backup(snap)
        data = {
            k: json.loads(v)
            for k, v in snap.execute(
                "select k,v from settings where k in ('settings','budget','schedule')"
            )
        }
    data.setdefault("budget", Budget().model_dump())
    data.setdefault("schedule", Schedule().model_dump())
    raw = Backup(version=1, **data).model_dump_json()
    with db.db() as d:
        d.execute(
            "insert into backups values(?,?,?,?)",
            (db.nonce(), db.now(), raw, db.digest(raw)),
        )
        d.execute(
            "delete from backups where rowid not in (select rowid from backups order by rowid desc limit 25)"
        )
    return backups()


@api.post("/backups/{bid}/restore")
def restore(bid: str, b: Confirm):
    if db.get("intent"):
        raise HTTPException(409, "Go private before restoring")
    rows = db.rows("select * from backups where id=?", bid)
    if not rows:
        raise HTTPException(404, "Backup not found")
    row = rows[0]
    if db.digest(row["data"]) != row["checksum"]:
        raise HTTPException(409, "Corrupt backup")
    try:
        payload = Backup.model_validate_json(row["data"])
    except ValidationError:
        raise HTTPException(409, "Unsupported backup")
    payload.settings.checked()
    with db.db() as d:
        for k, v in payload.model_dump(exclude={"version"}).items():
            db.put(k, v, d)
    return settings()


app.include_router(api)
