"""Separate desktop-only recipient accounts. No admin API key is used here."""
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import config as c
import events
import store as db

admin_router = APIRouter()
public_router = APIRouter()
MAX_FILE = 100_000_000
MAX_STORAGE = 10 * 1024**3
MAX_ENTRIES = 10_000
UID = r"[a-f0-9]{32}"
TOKEN = r"[A-Za-z0-9_-]{43}"
SLUG = r"[a-z0-9][a-z0-9-]{2,47}"
LINK_CODE = "(?:"+TOKEN+"|"+SLUG+")"
USERNAME = r"[a-z0-9][a-z0-9_.-]{2,63}"
Perm = Literal["view", "upload", "download", "edit", "share"]
COOKIE = "__Secure-oc-workspace"
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def enabled():
    if not c.local:
        raise HTTPException(404, "Desktop edition only")


def now():
    return int(time.time())


def token():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def path_parts(path):
    if path == "/":
        return []
    if not isinstance(path, str) or not path.startswith("/") or len(path.encode()) > 1024:
        raise HTTPException(422, "Invalid path")
    pieces = path[1:].split("/")
    if len(pieces) > 32 or any(not valid_name(p) for p in pieces):
        raise HTTPException(422, "Invalid path")
    return pieces


def valid_name(name):
    return bool(name and name not in (".", "..") and not name.startswith(".oc-stage-")
                and len(name.encode()) <= 255 and not re.search(r"[/\\%\x00-\x1f\x7f]", name))


def pathstr(parts):
    return "/" + "/".join(parts)


def assigned(folder):
    parts = path_parts(folder)
    if not parts:
        raise HTTPException(422, "Choose a specific folder; the storage root is private")
    return parts


def open_dir(parts, parent=None):
    fd = os.open(c.storage, DIR) if parent is None else os.dup(parent)
    base_dev = os.fstat(fd).st_dev
    try:
        for piece in parts:
            nxt = os.open(piece, DIR, dir_fd=fd)
            os.close(fd)
            fd = nxt
            if os.fstat(fd).st_dev != base_dev:
                raise OSError("Filesystem boundary")
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def directory(parts, parent=None):
    try:
        fd = open_dir(parts, parent)
    except OSError:
        raise HTTPException(404, "Folder unavailable") from None
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def scoped(account, relative="/"):
    with directory(assigned(account["folder"])) as root:
        st = os.fstat(root)
        if (st.st_dev, st.st_ino) != (account["dev"], account["ino"]):
            raise HTTPException(409, "Assigned folder changed; contact the administrator")
        with directory(path_parts(relative), root) as fd:
            yield fd


def open_file(account, path):
    pieces = path_parts(path)
    if not pieces:
        raise HTTPException(422, "Choose a file")
    with scoped(account, pathstr(pieces[:-1])) as fd:
        try:
            f = os.open(pieces[-1], READ, dir_fd=fd)
        except OSError:
            raise HTTPException(404, "File unavailable") from None
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_dev != os.fstat(fd).st_dev:
            os.close(f)
            raise HTTPException(404, "File unavailable")
    return f, st


def contents(account, path):
    with scoped(account, path) as fd:
        out = []
        with os.scandir(fd) as entries:
            for entry in entries:
                if len(out) >= MAX_ENTRIES:
                    raise HTTPException(413, "Folder has too many entries")
                if not valid_name(entry.name):
                    continue
                try:
                    s = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if s.st_dev != os.fstat(fd).st_dev:
                    continue
                folder = stat.S_ISDIR(s.st_mode)
                if not folder and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1):
                    continue
                out.append({"name": entry.name, "folder": folder,
                            "size": 0 if folder else s.st_size,
                            "modified": int(s.st_mtime)})
        return sorted(out, key=lambda x: (not x["folder"], x["name"].casefold()))


def usage(fd):
    """Bounded nofollow walk; fail closed for inaccessible/oversized trees."""
    total = count = 0
    device = os.fstat(fd).st_dev
    def walk(directory_fd, depth):
        nonlocal total, count
        if depth > 48:
            raise HTTPException(409, "Storage tree is too deep")
        with os.scandir(directory_fd) as entries:
            for entry in entries:
                count += 1
                if count > MAX_ENTRIES:
                    raise HTTPException(409, "Storage entry limit reached")
                s = entry.stat(follow_symlinks=False)
                if s.st_dev != device:
                    raise HTTPException(409, "Mount inside storage")
                if stat.S_ISDIR(s.st_mode):
                    child = os.open(entry.name, DIR, dir_fd=directory_fd)
                    try:
                        if os.fstat(child).st_dev != device:
                            raise HTTPException(409, "Mount inside storage")
                        walk(child, depth + 1)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(s.st_mode):
                    total += s.st_size
    try:
        walk(fd, 0)
    except OSError:
        raise HTTPException(409, "Storage changed during quota check") from None
    return total, count


def database():
    enabled()
    p = c.state / "workspace.sqlite"
    if p.is_symlink():
        raise HTTPException(503, "Account storage unavailable")
    d = sqlite3.connect(p, timeout=10)
    p.chmod(0o600)
    d.row_factory = sqlite3.Row
    d.execute("PRAGMA foreign_keys=ON")
    d.executescript("""
        CREATE TABLE IF NOT EXISTS account(
            id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, hash TEXT NOT NULL,
            folder TEXT NOT NULL, dev INTEGER NOT NULL, ino INTEGER NOT NULL,
            permissions TEXT NOT NULL, approval INTEGER NOT NULL,
            quota_bytes INTEGER NOT NULL, enabled INTEGER NOT NULL,
            generation INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS session(
            id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES account(id),
            csrf TEXT NOT NULL, lease TEXT NOT NULL, seen INTEGER NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS pending(
            id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES account(id),
            path TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL,
            generation INTEGER NOT NULL, ready INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS link(
            id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES account(id),
            path TEXT NOT NULL, expires INTEGER NOT NULL, generation INTEGER NOT NULL,
            password_hash TEXT NOT NULL DEFAULT '', alias TEXT NOT NULL DEFAULT '', dev INTEGER NOT NULL, ino INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS native_reservation(
            id TEXT PRIMARY KEY, size INTEGER NOT NULL, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS history(
            account_id TEXT NOT NULL REFERENCES account(id), created INTEGER NOT NULL,
            action TEXT NOT NULL, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS throttles(key TEXT PRIMARY KEY, tries INTEGER NOT NULL, until INTEGER NOT NULL);
    """)
    return d


@contextmanager
def locked():
    enabled()
    # One lock shared by the local admin and public processes. Only app-owned files.
    fd = os.open(c.state / "workspace.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = database()
        try:
            d.execute("BEGIN IMMEDIATE")
            d.execute("DELETE FROM native_reservation WHERE expires<=?",(now(),))
            stale=d.execute("SELECT id FROM pending WHERE ready=0 AND created<?",(now()-86400,)).fetchall()
            for old in stale:
                if re.fullmatch(UID,old["id"]):
                    (stage_path()/old["id"]).unlink(missing_ok=True)
                d.execute("DELETE FROM pending WHERE id=?",(old["id"],))
            yield d
            d.commit()
        except BaseException:
            d.rollback()
            raise
        finally:
            d.close()


def audit(d, account, action, path=""):
    d.execute("INSERT INTO history VALUES(?,?,?,?)", (account["id"], now(), action, path))
    d.execute("DELETE FROM history WHERE account_id=? AND rowid NOT IN (SELECT rowid FROM history WHERE account_id=? ORDER BY rowid DESC LIMIT 1000)", (account["id"], account["id"]))


def info(a):
    return {"id": a["id"], "username": a["username"], "folder": a["folder"],
            "permissions": json.loads(a["permissions"]), "approval": bool(a["approval"]),
            "quota_bytes": a["quota_bytes"], "enabled": bool(a["enabled"])}


def account(d, aid):
    a = d.execute("SELECT * FROM account WHERE id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Account unavailable")
    return a


def permissions(a, *needed):
    if not a["enabled"] or not set(needed).issubset(json.loads(a["permissions"])):
        raise HTTPException(403, "Permission denied")


def check_folder(d, folder, aid=None):
    parts = assigned(folder)
    with directory(parts) as fd:
        st = os.fstat(fd)
    for a in d.execute("SELECT id,folder,dev,ino FROM account"):
        if aid == a["id"]:
            continue
        other = assigned(a["folder"])
        common = min(len(parts), len(other))
        if parts[:common] == other[:common] or (st.st_dev, st.st_ino) == (a["dev"], a["ino"]):
            raise HTTPException(409, "Folder overlaps another account assignment")
    return st.st_dev, st.st_ino


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Policy(Strict):
    folder: str = Field(max_length=1024)
    permissions: list[Perm] = Field(min_length=1, max_length=5)
    approval: bool = True
    quota_bytes: int = Field(ge=1, le=MAX_STORAGE)
    enabled: bool = True


class Create(Policy):
    username: str = Field(pattern="^" + USERNAME + "$")
    password: str = Field(min_length=8, max_length=256)


class Change(Policy):
    password: str | None = Field(default=None, max_length=256)


class Decision(Strict):
    approve: bool


@admin_router.get("/accounts")
def accounts():
    with locked() as d:
        return [info(a) for a in d.execute("SELECT * FROM account ORDER BY username")]


@admin_router.post("/accounts")
def create(b: Create):
    enabled()
    encoded = db.strong(b.password)
    with locked() as d:
        dev, ino = check_folder(d, b.folder)
        aid = secrets.token_hex(16)
        try:
            d.execute("INSERT INTO account VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                      (aid, b.username, encoded, b.folder, dev, ino,
                       json.dumps(sorted(set(b.permissions))), b.approval, b.quota_bytes, b.enabled))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Username already exists") from None
        return info(account(d, aid))


@admin_router.patch("/accounts/{aid}")
def change(aid: str, b: Change):
    enabled()
    encoded = db.strong(b.password) if b.password else None
    with locked() as d:
        a = account(d, aid)
        dev, ino = ((a["dev"], a["ino"]) if not b.enabled and b.folder == a["folder"] else check_folder(d, b.folder, aid))
        d.execute("""UPDATE account SET folder=?,dev=?,ino=?,permissions=?,approval=?,quota_bytes=?,enabled=?,
                  hash=?,generation=generation+1 WHERE id=?""",
                  (b.folder,dev,ino,json.dumps(sorted(set(b.permissions))),b.approval,b.quota_bytes,
                   b.enabled,encoded or a["hash"],aid))
        d.execute("DELETE FROM session WHERE account_id=?", (aid,))
        d.execute("DELETE FROM link WHERE account_id=?", (aid,))
        audit(d, a, "policy updated")
        return info(account(d, aid))


@admin_router.get("/accounts/{aid}/history")
def history(aid: str):
    with locked() as d:
        account(d, aid)
        return [dict(x) for x in d.execute("SELECT created,action,path FROM history WHERE account_id=? ORDER BY rowid DESC LIMIT 100", (aid,))]


@admin_router.get("/account-uploads")
def pending():
    with locked() as d:
        return [dict(x) for x in d.execute("""SELECT p.id,p.account_id,a.username,p.path,p.size,p.created
            FROM pending p JOIN account a ON a.id=p.account_id WHERE p.ready=1 ORDER BY p.created DESC""")]


def stage_path():
    p = c.state / "workspace-pending"
    p.mkdir(mode=0o700, exist_ok=True)
    if p.is_symlink() or not p.is_dir():
        raise HTTPException(503, "Upload staging unavailable")
    return p


def quota(d, a, incoming=0, excluded=None):
    own_pending = d.execute("SELECT COALESCE(SUM(size),0) FROM pending WHERE account_id=? AND id!=?", (a["id"], excluded or "")).fetchone()[0]
    total_pending, pending_count = d.execute("SELECT COALESCE(SUM(size),0), COUNT(*) FROM pending WHERE id!=?", (excluded or "",)).fetchone()
    native_bytes,native_count=d.execute("SELECT COALESCE(SUM(size),0),COUNT(*) FROM native_reservation").fetchone()
    with scoped(a) as fd:
        own, count = usage(fd)
    with directory([]) as fd:
        total, count = usage(fd)
        free = os.fstatvfs(fd).f_bavail * os.fstatvfs(fd).f_frsize
    if own + own_pending + incoming > a["quota_bytes"]:
        raise HTTPException(413, "Account storage quota exceeded")
    if total + total_pending + native_bytes + incoming > MAX_STORAGE or count + pending_count + native_count >= MAX_ENTRIES or free < incoming + 5_000_000:
        raise HTTPException(413, "Storage limit reached")


def reserve_native_upload(size):
    """A cross-process reservation for a legacy SFTPGo upload. Desktop only."""
    if type(size) is not int or not 0<size<=MAX_FILE:
        raise HTTPException(413,"Invalid upload size")
    with locked() as d:
        pending_bytes,pending_count=d.execute("SELECT COALESCE(SUM(size),0),COUNT(*) FROM pending").fetchone()
        native_bytes,native_count=d.execute("SELECT COALESCE(SUM(size),0),COUNT(*) FROM native_reservation").fetchone()
        with directory([]) as fd:
            total,count=usage(fd)
            disk=os.fstatvfs(fd)
            free=disk.f_bavail*disk.f_frsize
        if (total+pending_bytes+native_bytes+size>MAX_STORAGE or
                count+pending_count+native_count>=MAX_ENTRIES or
                free< size+5_000_000):
            raise HTTPException(413,"Storage limit reached")
        rid=secrets.token_hex(16)
        # Long enough for bounded slow transfers; crash reservations expire safely.
        d.execute("INSERT INTO native_reservation VALUES(?,?,?)",(rid,size,now()+86400))
        return rid


def release_native_upload(rid):
    if isinstance(rid,str) and re.fullmatch(UID,rid):
        with locked() as d:
            d.execute("DELETE FROM native_reservation WHERE id=?",(rid,))


def target(account, path):
    pieces = path_parts(path)
    if not pieces:
        raise HTTPException(422, "Choose a file name")
    return pathstr(pieces[:-1]), pieces[-1]


def destination_free(a, path):
    parent, name = target(a, path)
    with scoped(a, parent) as fd:
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        raise HTTPException(409, "Name already exists")


def promote(a, path, source):
    parent, name = target(a, path)
    with scoped(a, parent) as fd:
        temp = ".oc-stage-" + secrets.token_hex(16)
        dest = None
        src = None
        try:
            src = os.open(source, READ)
            s = os.fstat(src)
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                raise HTTPException(409, "Invalid staging file")
            dest = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            while chunk := os.read(src, 1024 * 1024):
                view = memoryview(chunk)
                while view:
                    view = view[os.write(dest, view):]
            os.fsync(dest)
            os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.fsync(fd)
        except FileExistsError:
            raise HTTPException(409, "Name already exists") from None
        finally:
            if src is not None:
                os.close(src)
            if dest is not None:
                os.close(dest)
                os.unlink(temp, dir_fd=fd)


@admin_router.post("/account-uploads/{pid}/decision")
def decide(pid: str, b: Decision):
    if not re.fullmatch(UID, pid):
        raise HTTPException(404, "Upload unavailable")
    with locked() as d:
        p = d.execute("SELECT * FROM pending WHERE id=? AND ready=1", (pid,)).fetchone()
        if not p:
            raise HTTPException(404, "Upload unavailable")
        a = account(d, p["account_id"])
        source = stage_path() / pid
        if b.approve:
            permissions(a, "upload")
            if p["generation"] != a["generation"]:
                raise HTTPException(409, "Policy changed; reject this upload and request a new one")
            quota(d, a, p["size"], pid)
            promote(a, p["path"], source)
        d.execute("DELETE FROM pending WHERE id=?", (pid,))
        source.unlink(missing_ok=True)
        audit(d, a, "upload approved" if b.approve else "upload rejected", p["path"])
    if b.approve:
        events.emit(False, "upload", p["size"])
    return {"approved": b.approve}


@admin_router.get("/account-uploads/{pid}/download")
def inspect_upload(pid: str):
    if not re.fullmatch(UID, pid):
        raise HTTPException(404, "Upload unavailable")
    with locked() as d:
        p = d.execute("SELECT * FROM pending WHERE id=? AND ready=1", (pid,)).fetchone()
        if not p:
            raise HTTPException(404, "Upload unavailable")
        try:
            fd = os.open(stage_path() / pid, READ)
        except OSError:
            raise HTTPException(404, "Upload unavailable") from None
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size != p["size"]:
            os.close(fd)
            raise HTTPException(404, "Upload unavailable")
        name = path_parts(p["path"])[-1]
    def chunks():
        try:
            while chunk := os.read(fd, 262144):
                yield chunk
        finally:
            os.close(fd)
    return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''"+quote(name,safe=""),
        "Content-Length":str(st.st_size)})


def public_origin(lease):
    if lease.get("mode") == "named":
        owned = db.get("owned") or {}
        host = owned.get("hostname", "")
        if owned.get("ready") and re.fullmatch(r"[a-z0-9.-]{3,253}", host):
            return "https://" + host
    elif lease.get("mode") == "quick":
        from connector import quick
        try:
            return quick(c.status.read_text())
        except OSError:
            pass
    return None


def require_public(req, write=False):
    enabled()
    lease = c.lease()
    if not lease or not c.verified(lease):
        raise HTTPException(404, "Service unavailable")
    origin = public_origin(lease)
    if not origin or req.headers.get("host") != origin[8:] or len(req.headers.getlist("host")) != 1:
        raise HTTPException(403, "Unexpected host")
    if write and req.headers.get("origin") != origin:
        raise HTTPException(403, "Refresh your session")
    return lease


def public_path(req):
    """Exact raw paths and methods; gateway middleware uses this to admit requests."""
    if not c.local:
        return False
    raw = req.scope["raw_path"]
    method = req.method
    # Public routes use strict query sets rather than forwarding arbitrary URLs.
    query_fields = []
    if raw == b"/account" and method == "GET":
        pass
    elif raw in (b"/account/api/login", b"/account/api/logout", b"/account/api/mkdir",
                 b"/account/api/rename", b"/account/api/links", b"/account/api/revoke", b"/account/api/alias", b"/account/api/zip") and method == "POST":
        pass
    elif raw in (b"/account/api/me", b"/account/api/links") and method == "GET":
        pass
    elif raw in (b"/account/api/files", b"/account/api/download") and method == "GET":
        query_fields = ["path"]
    elif raw == b"/account/api/upload" and method == "POST":
        query_fields = ["path"]
    elif re.fullmatch(rb"/account/share/" + LINK_CODE.encode(), raw) and method == "GET":
        pass
    elif re.fullmatch(rb"/account/share/" + LINK_CODE.encode() + rb"/(?:files|download)", raw) and method == "GET":
        query_fields = ["path"]
    elif re.fullmatch(rb"/account/share/" + LINK_CODE.encode() + rb"/zip", raw) and method == "POST":
        pass
    else:
        return False
    if len(req.scope.get("query_string", b"")) > 4096 or any(k not in query_fields for k in req.query_params.keys()):
        return False
    if any(len(req.query_params.getlist(k)) != 1 for k in req.query_params.keys()):
        return False
    if method == "POST":
        n = req.headers.get("content-length", "")
        max_size = MAX_FILE if raw == b"/account/api/upload" else 16384
        if len(req.headers.getlist("content-length")) != 1 or not re.fullmatch(r"[0-9]{1,9}", n) or int(n) > max_size or "transfer-encoding" in req.headers:
            return False
    return True


def authenticated(d, req, *needed, write=False):
    lease = require_public(req, write)
    value = req.cookies.get(COOKIE, "")
    if not re.fullmatch(TOKEN, value):
        raise HTTPException(401, "Sign in required")
    s = d.execute("SELECT * FROM session WHERE id=?", (digest(value),)).fetchone()
    if not s or s["lease"] != lease.get("id") or s["seen"] <= now()-1800 or s["created"] <= now()-43200:
        raise HTTPException(401, "Sign in required")
    if write and not hmac.compare_digest(req.headers.get("x-csrf", ""), s["csrf"]):
        raise HTTPException(403, "Refresh your session")
    a = account(d, s["account_id"])
    permissions(a, *needed)
    d.execute("UPDATE session SET seen=? WHERE id=?", (now(), s["id"]))
    return a, s


class Login(Strict):
    username: str = Field(pattern="^" + USERNAME + "$")
    password: str = Field(max_length=256)


@public_router.post("/account/api/login")
def login(req: Request, b: Login):
    lease = require_public(req, True)
    ok = False
    sid = token()
    csrf = token()
    with locked() as d:
        # Limit work globally and per account. Never key on spoofable proxy headers.
        for k, threshold in (("global",30),("login-"+b.username,5)):
            r = d.execute("SELECT * FROM throttles WHERE key=?", (k,)).fetchone()
            count = r["tries"] if r and r["until"] > now() else 0
            if count >= threshold:
                raise HTTPException(429, "Wait before trying again")
            d.execute("INSERT OR REPLACE INTO throttles VALUES(?,?,?)", (k,count+1,now()+60))
        d.execute("DELETE FROM throttles WHERE until<=?", (now(),))
        a = d.execute("SELECT * FROM account WHERE username=?", (b.username,)).fetchone()
        # Argon2 even on missing user or disabled account where practical.
        encoded = a["hash"] if a else db.ph.hash("unknown-account-" + secrets.token_hex(12))
        ok = db.verify(encoded,b.password) and bool(a and a["enabled"])
        if ok:
            d.execute("DELETE FROM session WHERE account_id=?", (a["id"],))
            d.execute("INSERT INTO session VALUES(?,?,?,?,?,?)", (digest(sid),a["id"],csrf,lease["id"],now(),now()))
            d.execute("DELETE FROM throttles WHERE key=?", ("login-"+b.username,))
            audit(d,a,"sign in")
            result = _me(a,csrf)
    if not ok:
        raise HTTPException(401, "Invalid credentials")
    r = JSONResponse(result)
    r.set_cookie(COOKIE,sid,secure=True,httponly=True,samesite="strict",path="/account",max_age=43200)
    return r


def _me(a, csrf):
    return {k:v for k,v in info(a).items() if k not in ("folder","id","enabled")} | {"csrf":csrf}


@public_router.get("/account/api/me")
def me(req: Request):
    with locked() as d:
        a,s = authenticated(d,req)
        return _me(a,s["csrf"])


@public_router.post("/account/api/logout")
def logout(req: Request):
    with locked() as d:
        a,s = authenticated(d,req,write=True)
        d.execute("DELETE FROM session WHERE id=?", (s["id"],))
        audit(d,a,"sign out")
    r = JSONResponse({"signed":False})
    r.delete_cookie(COOKIE,path="/account",secure=True,httponly=True,samesite="strict")
    return r


@public_router.get("/account/api/files")
def files(req: Request, path: str = "/"):
    with locked() as d:
        a,_ = authenticated(d,req,"view")
        return contents(a,path)


def stream_file(req, a, path, validate):
    fd, st = open_file(a,path)
    name = path_parts(path)[-1]
    def chunks():
        size=0
        try:
            while chunk := os.read(fd, 262144):
                try:
                    validate()
                except (HTTPException, sqlite3.Error):
                    return
                size += len(chunk)
                yield chunk
            events.emit(True,"download",size)
        finally:
            os.close(fd)
    return StreamingResponse(chunks(),media_type="application/octet-stream",
                             headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(name,safe=""),
                                      "Content-Length":str(st.st_size)})


@public_router.get("/account/api/download")
def download(req: Request, path:str):
    with locked() as d:
        a,_ = authenticated(d,req,"download")
        audit(d,a,"download",path)
        def validate():
            with locked() as fresh:
                latest,_ = authenticated(fresh,req,"download")
                if latest["generation"] != a["generation"]:
                    raise HTTPException(403)
        return stream_file(req,a,path,validate)


class ZipSelection(Strict):
    paths:list[str]=Field(min_length=1,max_length=100)


def selection_zip(a, paths, validate, base="/"):
    if len(set(paths)) != len(paths):
        raise HTTPException(422,"Duplicate file selection")
    # Bounded anonymous temporary archive; no recipient-accessible scratch files.
    limit=100_000_000
    archive=tempfile.TemporaryFile(dir=c.state)
    total=0
    try:
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
            for path in paths:
                validate()
                relative=path_parts(path)
                if not relative:
                    raise HTTPException(422,"Choose individual files")
                full=pathstr(path_parts(base)+relative)
                fd,st=open_file(a,full)
                try:
                    if total+st.st_size>limit:
                        raise HTTPException(413,"Selected files exceed 100 MB")
                    # Copy exactly the fstat'd size, then check for a concurrent append.
                    copied=0
                    with z.open("/".join(relative),"w") as out:
                        while chunk:=os.read(fd,262144):
                            validate()
                            copied+=len(chunk)
                            total+=len(chunk)
                            if total>limit or copied>st.st_size:
                                raise HTTPException(409,"File changed during download")
                            out.write(chunk)
                    if copied!=st.st_size:
                        raise HTTPException(409,"File changed during download")
                finally:
                    os.close(fd)
        length=archive.tell()
        archive.seek(0)
    except BaseException:
        archive.close()
        raise
    def chunks():
        sent=0
        try:
            while chunk:=archive.read(262144):
                try:
                    validate()
                except (HTTPException,sqlite3.Error):
                    return
                sent+=len(chunk)
                yield chunk
            events.emit(True,"download",sent)
        finally:
            archive.close()
    return StreamingResponse(chunks(),media_type="application/zip",
        headers={"Content-Disposition":"attachment; filename=selected-files.zip","Content-Length":str(length)})


@public_router.post("/account/api/zip")
def zip_account(req:Request,b:ZipSelection):
    with locked() as d:
        a,_=authenticated(d,req,"download",write=True)
        audit(d,a,"selected ZIP")
    def validate():
        with locked() as fresh:
            latest,_=authenticated(fresh,req,"download",write=True)
            if latest["generation"]!=a["generation"]:
                raise HTTPException(403)
    return selection_zip(a,b.paths,validate)


@public_router.post("/account/api/upload")
async def upload(req: Request, path:str):
    n = req.headers.get("content-length","")
    if not re.fullmatch(r"[0-9]{1,9}",n) or not 0 < int(n) <= MAX_FILE:
        raise HTTPException(413,"File must be between 1 and 100 MB")
    size = int(n)
    staging = None
    with locked() as d:
        a,_ = authenticated(d,req,"upload",write=True)
        destination_free(a,path)
        quota(d,a,size)
        pid=secrets.token_hex(16)
        staging=stage_path()/pid
        disk=os.statvfs(staging.parent)
        if disk.f_bavail*disk.f_frsize < size + 5_000_000:
            raise HTTPException(413,"Upload staging is out of space")
        # Reserve quota before receiving the body. No visibility to recipient until commit.
        d.execute("INSERT INTO pending(id,account_id,path,size,created,generation) VALUES(?,?,?,?,?,?)",(pid,a["id"],path,size,now(),a["generation"]))
    try:
        written=0
        with staging.open("xb") as f:
            os.chmod(staging,0o600)
            async for chunk in req.stream():
                require_public(req,True)
                written += len(chunk)
                if written > size:
                    raise HTTPException(413,"Invalid file length")
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        if written != size:
            raise HTTPException(400,"Upload incomplete")
        with locked() as d:
            latest,_=authenticated(d,req,"upload",write=True)
            if latest["generation"] != a["generation"]:
                raise HTTPException(403,"Policy changed")
            if not d.execute("SELECT id FROM pending WHERE id=?",(pid,)).fetchone():
                raise HTTPException(409,"Upload cancelled")
            if latest["approval"]:
                d.execute("UPDATE pending SET ready=1 WHERE id=?",(pid,))
                audit(d,latest,"upload pending approval",path)
            else:
                quota(d,latest,size,pid)
                promote(latest,path,staging)
                d.execute("DELETE FROM pending WHERE id=?",(pid,))
                staging.unlink()
                audit(d,latest,"upload",path)
                events.emit(True,"upload",size)
        return {"uploaded":True,"pending":bool(latest["approval"])}
    except BaseException:
        with locked() as d:
            d.execute("DELETE FROM pending WHERE id=?",(pid,))
            staging.unlink(missing_ok=True)
        raise


class Location(Strict):
    path:str=Field(max_length=1024)


class Rename(Location):
    name:str=Field(max_length=255)


@public_router.post("/account/api/mkdir")
def mkdir(req:Request,b:Location):
    with locked() as d:
        a,_=authenticated(d,req,"edit",write=True)
        quota(d,a)
        parent,name=target(a,b.path)
        with scoped(a,parent) as fd:
            try: os.mkdir(name,0o700,dir_fd=fd)
            except FileExistsError: raise HTTPException(409,"Name already exists") from None
        audit(d,a,"create folder",b.path)
        return {"created":True}


@public_router.post("/account/api/rename")
def rename(req:Request,b:Rename):
    # File rename only, no overwrite. Directory rename could invalidate pending uploads and delegated links.
    if not valid_name(b.name):
        raise HTTPException(422,"Invalid name")
    with locked() as d:
        a,_=authenticated(d,req,"edit",write=True)
        parent,name=target(a,b.path)
        with scoped(a,parent) as fd:
            try:
                s=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:
                    raise HTTPException(409,"Only ordinary files can be renamed")
                os.link(name,b.name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                os.unlink(name,dir_fd=fd)
            except FileExistsError: raise HTTPException(409,"Name already exists") from None
            except FileNotFoundError: raise HTTPException(404,"File unavailable") from None
        audit(d,a,"rename",b.path)
        return {"renamed":True}


class Link(Location):
    minutes:int=Field(default=60,ge=0,le=43200)
    password:str=Field(default="",max_length=256)
    alias:str=Field(default="",max_length=48)
    confirm_public:bool=False


@public_router.post("/account/api/links")
def new_link(req:Request,b:Link):
    with locked() as d:
        a,_=authenticated(d,req,"view","download","share",write=True)
        # A recipient can choose a directory inside their assignment, never the actual server root.
        with scoped(a,b.path) as targetfd:
            identity=os.fstat(targetfd)
        if b.password and len(b.password)<8:
            raise HTTPException(422,"Use at least 8 characters")
        if b.alias and not re.fullmatch(SLUG,b.alias):
            raise HTTPException(422,"Custom names need 3–48 lowercase letters, numbers or hyphens")
        if b.alias and not b.password and not b.confirm_public:
            raise HTTPException(422,"Confirm that anyone who guesses or knows this readable link can access the folder")
        code=b.alias or token()
        pwh=db.ph.hash(b.password) if b.password else ""
        try:
            d.execute("INSERT INTO link VALUES(?,?,?,?,?,?,?,?,?)",(digest(code),a["id"],b.path,now()+b.minutes*60 if b.minutes else 0,a["generation"],pwh,b.alias,identity.st_dev,identity.st_ino))
        except sqlite3.IntegrityError:
            raise HTTPException(409,"Link name is unavailable") from None
        audit(d,a,"create link",b.path)
        return {"id":digest(code),"path":b.path,"url":public_origin(c.lease())+"/account/share/"+code}



@public_router.get("/account/api/links")
def links(req:Request):
    with locked() as d:
        a,_=authenticated(d,req,"share")
        return [dict(x) for x in d.execute("SELECT id,path,expires,alias,CASE WHEN password_hash='' THEN 0 ELSE 1 END AS protected FROM link WHERE account_id=? AND (expires=0 OR expires>?)",(a["id"],now()))]


class Revoke(Strict):
    id:str=Field(pattern=r"^[a-f0-9]{64}$")


@public_router.post("/account/api/revoke")
def revoke(req:Request,b:Revoke):
    with locked() as d:
        a,_=authenticated(d,req,"share",write=True)
        d.execute("DELETE FROM link WHERE id=? AND account_id=?",(b.id,a["id"]))
        audit(d,a,"revoke link")
        return {"revoked":True}


class Alias(Revoke):
    alias:str=Field(max_length=48)
    password:str=Field(default="",max_length=256)
    remove_password:bool=False
    confirm_public:bool=False


@public_router.post("/account/api/alias")
def edit_alias(req:Request,b:Alias):
    if b.alias and not re.fullmatch(SLUG,b.alias):
        raise HTTPException(422,"Choose 3–48 lowercase letters, numbers or hyphens")
    if b.password and len(b.password)<8:
        raise HTTPException(422,"Use at least 8 characters")
    if b.remove_password and b.password:
        raise HTTPException(422,"Choose either a new password or explicit removal")
    with locked() as d:
        a,_=authenticated(d,req,"view","download","share",write=True)
        link=d.execute("SELECT * FROM link WHERE id=? AND account_id=?",(b.id,a["id"])).fetchone()
        if not link or (link["expires"] and link["expires"]<=now()):
            raise HTTPException(404,"Link unavailable")
        pwh="" if b.remove_password else db.ph.hash(b.password) if b.password else link["password_hash"]
        if not pwh and (b.alias or b.remove_password) and not b.confirm_public:
            raise HTTPException(422,"Confirm that anyone who guesses or knows this link can access the folder")
        code=b.alias or token()
        key=digest(code)
        try:
            d.execute("UPDATE link SET id=?,alias=?,password_hash=? WHERE id=?",(key,b.alias,pwh,b.id))
        except sqlite3.IntegrityError:
            raise HTTPException(409,"Link name is unavailable") from None
        audit(d,a,"edit link name",link["path"])
        return {"id":key,"path":link["path"],"url":public_origin(c.lease())+"/account/share/"+code}


def delegated(d,req,code,authenticate=True):
    require_public(req)
    if not re.fullmatch(LINK_CODE,code):
        raise HTTPException(404,"Link unavailable")
    l=d.execute("SELECT * FROM link WHERE id=?",(digest(code),)).fetchone()
    if not l or (l["expires"] and l["expires"] <= now()):
        raise HTTPException(404,"Link unavailable")
    a=account(d,l["account_id"])
    permissions(a,"view","download","share")
    if a["generation"]!=l["generation"]:
        raise HTTPException(404,"Link unavailable")
    with scoped(a,l["path"]) as targetfd:
        identity=os.fstat(targetfd)
        if (identity.st_dev,identity.st_ino)!=(l["dev"],l["ino"]):
            raise HTTPException(404,"Link folder changed")
    if authenticate and l["password_hash"]:
        import base64
        raw=req.headers.get("authorization","")
        try:
            assert raw.startswith("Basic ") and len(raw)<2048
            user,pw=base64.b64decode(raw[6:],validate=True).decode().split(":",1)
            assert user=="guest"
        except (ValueError,AssertionError):
            raise HTTPException(401,"Enter share password",headers={"WWW-Authenticate":'Basic realm="Cloud workspace share"'}) from None
        key="link-"+l["id"]
        r=d.execute("SELECT * FROM throttles WHERE key=?",(key,)).fetchone()
        count=r["tries"] if r and r["until"]>now() else 0
        if count>=5:
            raise HTTPException(429,"Wait before trying again")
        if not db.verify(l["password_hash"],pw):
            d.execute("INSERT OR REPLACE INTO throttles VALUES(?,?,?)",(key,count+1,now()+60))
            d.commit()
            raise HTTPException(401,"Enter share password",headers={"WWW-Authenticate":'Basic realm="Cloud workspace share"'})
        d.execute("DELETE FROM throttles WHERE key=?",(key,))
    return a,l


def prefix(link,path):
    return pathstr(path_parts(link["path"])+path_parts(path))


@public_router.get("/account/share/{code}/files")
def shared_files(req:Request,code:str,path:str="/"):
    with locked() as d:
        a,l=delegated(d,req,code)
        return contents(a,prefix(l,path))


@public_router.get("/account/share/{code}/download")
def shared_download(req:Request,code:str,path:str):
    with locked() as d:
        a,l=delegated(d,req,code)
        full=prefix(l,path)
        audit(d,a,"shared download",full)
        def validate():
            # Password already checked on this request; revocation/permission checked every chunk.
            with locked() as fresh:
                _,current=delegated(fresh,req,code,False)
                if dict(current)!=dict(l):
                    raise HTTPException(403,"Link changed")
        return stream_file(req,a,full,validate)


@public_router.post("/account/share/{code}/zip")
def shared_zip(req:Request,code:str,b:ZipSelection):
    require_public(req,True)
    with locked() as d:
        a,l=delegated(d,req,code)
        audit(d,a,"shared selected ZIP",l["path"])
    def validate():
        with locked() as fresh:
            _,current=delegated(fresh,req,code,False)
            if dict(current)!=dict(l):
                raise HTTPException(403,"Link changed")
    return selection_zip(a,b.paths,validate,l["path"])


def page(req,share=False):
    require_public(req)
    nonce=req.state.nonce
    html=Path(__file__).with_name("static").joinpath("workspace-account.html").read_text()
    return HTMLResponse(html.replace("__OC_NONCE__",nonce).replace("__OC_SHARE__","true" if share else "false"))


@public_router.get("/account")
def portal(req:Request):
    return page(req)


@public_router.get("/account/share/{code}")
def share_page(req:Request,code:str):
    with locked() as d:
        delegated(d,req,code)
    return page(req,True)
