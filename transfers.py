import re
import stat
import time
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

import config as c
import events

router = APIRouter()
ID = r"[A-Za-z0-9_-]{6,96}"


def clean(path):
    if path == "/":
        return path
    if (
        len(path) > 1024
        or not path.startswith("/")
        or any(
            x in ("", ".", "..") or len(x.encode()) > 255 for x in path.split("/")[1:]
        )
        or re.search(r"[\\%\x00-\x1f\x7f]", path)
    ):
        raise HTTPException(422, "Unsafe path")
    return path


def headers():
    if c.local:
        import local_runtime

        if not local_runtime.alive():
            raise HTTPException(503, "Start files in Services")
    try:
        return {"X-SFTPGO-API-KEY": (c.state / "vault.key").read_text().strip()}
    except OSError:
        raise HTTPException(503, "Storage not provisioned")


def check(r):
    if not r.is_success:
        raise HTTPException(
            r.status_code if 400 <= r.status_code < 500 else 502,
            "Storage rejected request",
        )


async def call(method, url, **kw):
    async with httpx.AsyncClient(trust_env=False, timeout=15) as h:
        r = await h.request(method, c.api + "/user/" + url, headers=headers(), **kw)
        check(r)
        return r.json() if r.content else {}


async def relay(req, url, auth, public=False):
    def enforce():
        if public and not c.lease():
            raise HTTPException(403, "Offline")

    async def body():
        async for chunk in req.stream():
            enforce()
            yield chunk

    upload = req.method == "POST"
    if upload:
        n = req.headers.get("content-length", "")
        if not re.fullmatch("[0-9]{1,9}", n) or not 0 < int(n) <= 100000000:
            raise HTTPException(413, "Supply 1–100000000 bytes")
        auth.update({"Content-Length": n, "Content-Type": "application/octet-stream"})
    reservation = None
    if upload and c.local:
        from workspace_accounts import reserve_native_upload
        reservation = reserve_native_upload(int(n))
    h = httpx.AsyncClient(trust_env=False, timeout=60)
    try:
        r = await h.send(
            h.build_request(
                req.method, url, headers=auth, content=body() if upload else None
            ),
            stream=True,
        )
        if upload or not r.is_success:
            await r.aclose()
            check(r)
            await h.aclose()
            events.emit(public, "upload", int(n))
            return {"uploaded": True}
    except BaseException:
        await h.aclose()
        raise
    finally:
        if reservation:
            from workspace_accounts import release_native_upload
            release_native_upload(reservation)

    async def chunks():
        size = 0
        try:
            async for chunk in r.aiter_bytes():
                size += len(chunk)
                enforce()
                yield chunk
            events.emit(public, "download", size)
        finally:
            await r.aclose()
            await h.aclose()

    return StreamingResponse(
        chunks(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment"
            + ('; filename="share.zip"' if public else "")
        },
    )


@router.get("/files")
async def browse(path: str = "/"):
    return await call("GET", "dirs", params={"path": clean(path)})


@router.post("/folders")
async def folder(path: str):
    return await call("POST", "dirs", params={"path": clean(path)})


@router.get("/download")
@router.post("/upload")
async def transfer(request: Request, path: str):
    url = c.api + "/user/files" + ("/upload" if request.method == "POST" else "")
    return await relay(request, httpx.URL(url, params={"path": clean(path)}), headers())


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Share(Strict):
    path: str
    scope: Literal[1, 2, 3]
    minutes: int = Field(ge=0, le=43200)
    password: str = Field(default="", max_length=256)
    uses: int = Field(default=0, ge=0, le=100000)


@router.post("/shares")
async def share(s: Share):
    if s.password and (len(s.password.strip()) < 8 or s.password == "[**redacted**]"):
        raise HTTPException(422, "An optional password must be at least 8 characters")
    if clean(s.path) == "/":
        raise HTTPException(422, "Choose a specific folder; the storage root cannot be shared")
    if c.local:
        # Do not create a share rooted at a symlink or special file. Each
        # component must be a real directory under the selected storage root.
        current = c.storage
        try:
            for part in s.path.lstrip("/").split("/"):
                current = current / part
                if not stat.S_ISDIR(current.lstat().st_mode):
                    raise HTTPException(422, "Choose a regular folder")
        except OSError:
            raise HTTPException(422, "Folder unavailable") from None
    await browse(s.path)
    await call(
        "POST",
        "shares",
        json=dict(
            name="Shared folder",
            paths=[s.path],
            scope=s.scope,
            expires_at=int(time.time() + s.minutes * 60) * 1000 if s.minutes else 0,
            password=s.password,
            max_tokens=s.uses,
        ),
    )
    return await shares()


@router.get("/shares")
async def shares():
    rows = await call("GET", "shares", params={"limit": 500})
    from share_aliases import lookup, protected
    aliases = lookup()
    return [
        {
            **{k: r.get(k) for k in ("id", "paths", "scope", "expires_at", "max_tokens", "used_tokens")},
            "alias": aliases.get(r.get("id")), "password_protected": protected(r),
        }
        for r in rows
    ]


@router.delete("/shares/{sid}")
async def revoke(sid: str):
    if not re.fullmatch(ID, sid):
        raise HTTPException(422, "Invalid share")
    result = await call("DELETE", "shares/" + sid)
    from share_aliases import remove
    remove(sid)
    return result
