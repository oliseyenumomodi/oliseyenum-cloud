"""Desktop-only friendly aliases for explicit scoped folder shares."""
import re
import sqlite3
import time
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field

import config as c
from transfers import ID, Strict, call, clean

SLUG = r"[a-z0-9][a-z0-9-]{2,47}"
REDACTED = "[**redacted**]"
admin_router = APIRouter()
public_router = APIRouter()


@contextmanager
def database():
    if not c.local:
        raise HTTPException(404, "Desktop edition only")
    path = c.state / "share-aliases.sqlite"
    if path.is_symlink():
        raise HTTPException(503, "Alias storage unavailable")
    d = sqlite3.connect(path, timeout=5)
    d.row_factory = sqlite3.Row
    try:
        with d:
            d.execute("""CREATE TABLE IF NOT EXISTS aliases(
                slug TEXT PRIMARY KEY, share_id TEXT UNIQUE NOT NULL,
                scope INTEGER NOT NULL CHECK (scope IN (1,2,3)))""")
            yield d
    finally:
        d.close()


def lookup():
    if not c.local:
        return {}
    with database() as d:
        return {row["share_id"]: row["slug"] for row in d.execute("SELECT share_id,slug FROM aliases")}


def remove(sid):
    if c.local:
        with database() as d:
            d.execute("DELETE FROM aliases WHERE share_id=?", (sid,))


def protected(row):
    # The provider replaces stored hashes with this documented redaction marker.
    return row.get("password") == REDACTED


class Alias(Strict):
    slug: str = Field(max_length=48)
    password: str = Field(default="", max_length=256)
    confirm_public: bool = False
    remove_password: bool = False


@admin_router.put("/shares/{sid}/alias")
async def update(sid: str, data: Alias):
    if not c.local or not re.fullmatch(ID, sid):
        raise HTTPException(404, "Share unavailable")
    slug = "-".join(data.slug.strip().lower().split())
    if not re.fullmatch(SLUG, slug):
        raise HTTPException(422, "Use 3–48 letters, numbers or hyphens")
    row = await call("GET", "shares/" + sid)
    if row.get("id") != sid or row.get("scope") not in (1, 2, 3) or len(row.get("paths", [])) != 1 or clean(row["paths"][0]) == "/":
        raise HTTPException(422, "Select a specific folder share")
    expires = row.get("expires_at") or 0
    if expires and expires <= time.time() * 1000:
        raise HTTPException(409, "Share expired")
    if data.password and data.remove_password:
        raise HTTPException(422, "Choose either set or remove password")
    if data.password and (len(data.password.strip()) < 8 or data.password == REDACTED):
        raise HTTPException(422, "An optional password must be at least 8 characters")
    if (data.remove_password or (not data.password and not protected(row))) and not data.confirm_public:
        raise HTTPException(422, "Confirm that anyone who knows or guesses this link can access the shared folder")
    # Validate collision before editing the native share. A later concurrent
    # collision is also caught by the UNIQUE constraint.
    with database() as d:
        match = d.execute("SELECT share_id FROM aliases WHERE slug=?", (slug,)).fetchone()
        if match and match["share_id"] != sid:
            raise HTTPException(409, "That friendly name is already in use")
    if data.password or data.remove_password:
        # Preserve expiry, scope, path, token limits and allowed IP restrictions.
        payload = {k: row[k] for k in ("name","description","scope","paths","expires_at","max_tokens","allow_from") if k in row}
        payload["password"] = data.password
        await call("PUT", "shares/" + sid, json=payload)
        row = await call("GET", "shares/" + sid)
        if protected(row) != bool(data.password):
            raise HTTPException(409, "Password setting could not be confirmed")
    try:
        with database() as d:
            d.execute("DELETE FROM aliases WHERE share_id=?", (sid,))
            d.execute("INSERT INTO aliases VALUES(?,?,?)", (slug,sid,row["scope"]))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "That friendly name is already in use") from None
    return {"alias":slug,"password_protected":protected(row)}


@admin_router.delete("/shares/{sid}/alias")
def delete(sid: str):
    if not c.local or not re.fullmatch(ID, sid):
        raise HTTPException(404, "Share unavailable")
    remove(sid)
    return {"removed": True}


def public_path(req):
    return bool(c.local and req.method == "GET" and not req.url.query and
                re.fullmatch(rb"/f/" + SLUG.encode(), req.scope["raw_path"]))


@public_router.get("/f/{slug}")
def resolve(slug: str, req: Request):
    if not public_path(req):
        raise HTTPException(404, "Share unavailable")
    lease = c.lease()
    if not lease or not c.verified(lease):
        raise HTTPException(404, "Share unavailable")
    with database() as d:
        row = d.execute("SELECT share_id,scope FROM aliases WHERE slug=?", (slug,)).fetchone()
    if not row or not re.fullmatch(ID, row["share_id"]):
        raise HTTPException(404, "Share unavailable")
    sid, scope = row["share_id"], row["scope"]
    return RedirectResponse("/w/" + sid if scope == 2 else "/b/" + sid + ("/rw" if scope == 3 else ""), status_code=307)
