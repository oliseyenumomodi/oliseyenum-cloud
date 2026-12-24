"""Scoped recipient routes only; no admin API, admin cookies or arbitrary upstream paths."""

import re
import secrets
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

import config as c
from transfers import ID, clean, relay
import share_browser
import workspace_accounts
import share_aliases

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
app.include_router(share_browser.router)
app.include_router(workspace_accounts.public_router)
app.include_router(share_aliases.public_router)


@app.middleware("http")
async def guard(req, handler):
    req.state.nonce = secrets.token_urlsafe(18)
    raw = req.scope["raw_path"]
    window = c.lease()
    if c.local and window and req.method == "GET" and raw == b"/" and not req.url.query:
        # A random per-window marker on the otherwise empty denial proves correct routing.
        import hashlib

        return Response(
            status_code=404,
            headers={
                "Cache-Control": "no-store",
                "X-OC-Window": hashlib.sha256(window["id"].encode()).hexdigest(),
            },
        )
    if (
        not (
            (not req.url.query and re.fullmatch(rb"/[sw]/" + ID.encode(), raw))
            or share_browser.allowed(req)
            or (c.local and (workspace_accounts.public_path(req) or share_aliases.public_path(req)))
        )
        or not window
        or not c.verified(window)
    ):
        return Response(status_code=404)
    try:
        res = await handler(req)
    except httpx.HTTPError:
        return Response(status_code=502)
    res.headers.update(
        {
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{req.state.nonce}'; style-src 'nonce-{req.state.nonce}'; connect-src 'self'; img-src 'self' blob: data:; frame-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        }
    )
    if res.status_code == 401 and re.fullmatch(rb"/[sw]/" + ID.encode(), raw):
        res.headers["WWW-Authenticate"] = 'Basic realm="Share"'
    return res


def auth(req):
    value = req.headers.get("authorization", "")
    return (
        {"Authorization": value}
        if value.startswith("Basic ") and len(value) < 2048
        else {}
    )


@app.get("/s/{sid}")
async def read(sid: str, request: Request):
    return await relay(request, c.api + "/shares/" + sid, auth(request), True)


@app.get("/w/{sid}")
def form(sid: str, request: Request):
    return HTMLResponse(
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Upload files · Oliseyenum Cloud</title>
<style nonce="__NONCE__">
:root{color-scheme:light;font:14px/1.5 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;--bg:#fff;--surface:#f8f9fc;--ink:#171d30;--muted:#606a80;--line:#e3e7ef;--accent:#613cb5;--accent-bg:#f2edfc;--action:#6338b6;--action-ink:#fff;--hover:#f6f4fc;--danger:#a43252;--ok:#16744a}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#0e1421;--surface:#131c2e;--ink:#edf1ff;--muted:#a0acc3;--line:#29344a;--accent:#c5b1ff;--accent-bg:#272245;--action:#baa3f8;--action-ink:#141027;--hover:#172236;--danger:#ff9bad;--ok:#7de6af}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink)}[hidden]{display:none!important}.top{height:61px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;padding:0 clamp(18px,4vw,54px);gap:12px}.brand{display:flex;align-items:center;gap:10px;white-space:nowrap;font-weight:660;font-size:15px}.mark{display:grid;place-items:center;width:30px;height:30px;border-radius:7px;background:var(--accent-bg);color:var(--accent);font-size:12px;font-weight:850;letter-spacing:-.6px}.secure{font-size:12px;color:var(--muted);white-space:nowrap}.secure:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#35a66f;margin-right:7px;vertical-align:1px}
main{max-width:670px;margin:0 auto;padding:28px 20px 40px}h1{font-size:26px;line-height:1.25;letter-spacing:-.75px;margin:0 0 5px}.sub{color:var(--muted);font-size:13px;margin:0}.fileline{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:16px 0;border-block:1px solid var(--line);margin-top:24px}.fileline span{flex:1;min-width:80px;overflow-wrap:anywhere;color:var(--muted)}button,input{font:inherit}.choose,button{color:var(--ink);border:1px solid var(--line);background:var(--bg);border-radius:6px;cursor:pointer;padding:8px 13px;white-space:nowrap;min-height:36px}.choose{position:relative;display:inline-flex;align-items:center;font-weight:650}.choose input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}.choose:hover,button:hover{background:var(--hover);color:var(--accent)}button:focus-visible,.choose:focus-within,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}.primary{color:var(--action-ink);background:var(--action);border-color:var(--action);font-weight:660}.primary:hover:enabled{filter:brightness(.95);background:var(--action);color:var(--action-ink)}button:disabled{opacity:.45;cursor:default}.auth{border-bottom:1px solid var(--line);padding:16px 0}.auth label{display:block;font-weight:650;font-size:12px}.auth input{color:var(--ink);background:var(--bg);border:1px solid var(--line);padding:8px 10px;border-radius:6px;width:min(100%,340px);margin-top:6px}.auth p{margin-top:7px}.note{font-size:12px;color:var(--muted);margin:10px 0}#result{min-height:24px;font-size:13px;color:var(--muted);margin-top:18px}#result.error{color:var(--danger)}#result.ok{color:var(--ok)}footer{border-top:1px solid var(--line);padding-top:12px;margin-top:28px;font-size:12px;color:var(--muted)}
@media(max-width:480px){.top{height:56px;padding:0 16px}.brand{font-size:14px}.secure{font-size:11px}main{padding:22px 16px}h1{font-size:23px}.fileline{gap:8px}.fileline span{order:3;flex-basis:100%}}
</style>
<header class="top"><div class="brand"><span class="mark" aria-hidden="true">OC</span> Oliseyenum Cloud</div><span class="secure">Secure sharing</span></header>
<main><h1>Upload files</h1><p class="sub">Send files to the owner of this shared folder.</p>
<div class="fileline"><label class="choose">Choose file<input type="file" id="file"></label><span id="filename">No file selected</span><button id="send" class="primary" disabled>Upload</button></div>
<div class="auth" id="authPanel" hidden><label>Share password<input id="p" type="password" maxlength="256" autocomplete="off"></label><p class="sub">This share is password protected. Enter the password, then upload again.</p></div>
<p class="note">One non-empty file up to 100 MB. Existing files cannot be overwritten.</p><p role="status" id="result"></p>
<footer>Upload-only access. Files already in the folder are not visible.</footer></main>
<script nonce="__NONCE__">
"use strict";
const $=id=>document.getElementById(id),file=$("file"),field=$("p"),send=$("send"),result=$("result"),authPanel=$("authPanel");
function status(text,kind=""){result.textContent=text;result.className=kind}
file.onchange=()=>{let f=file.files[0];$("filename").textContent=f?f.name:"No file selected";send.disabled=!f;status("")};
send.onclick=async()=>{let f=file.files[0];if(!f)return;if(!f.size||f.size>100000000){status("Choose a non-empty file up to 100 MB.","error");return}send.disabled=true;status("Uploading…");try{
 let headers={"X-File":encodeURIComponent(f.name)};if(field.value)headers.Authorization="Basic "+btoa(String.fromCharCode(...new TextEncoder().encode("guest:"+field.value)));
 let r=await fetch(location.pathname,{method:"POST",body:f,headers,credentials:"omit"});
 if(r.ok){authPanel.hidden=true;file.value="";file.dispatchEvent(new Event("change"));status("Uploaded successfully.","ok")}
 else if(r.status===401){authPanel.hidden=false;field.focus();status("Password required or incorrect.","error")}
 else if(r.status===403||r.status===404){status("This share is unavailable or the file already exists.","error")}
 else if(r.status===413){status("This file exceeds the upload limit.","error")}
 else{status("Upload rejected ("+r.status+").","error")}
 }catch{status("Network error. Please try again.","error")}finally{send.disabled=!file.files.length}};
 field.onkeydown=e=>{if(e.key==="Enter")send.click()};
</script></html>""".replace("__NONCE__", request.state.nonce)
    )


@app.post("/w/{sid}")
async def write(sid: str, request: Request):
    from urllib.parse import unquote

    name = unquote(request.headers.get("x-file", ""))
    if "/" in name or not name:
        raise HTTPException(422)
    clean("/" + name)
    return await relay(
        request,
        c.api + "/shares/" + sid + "/" + quote(name, safe=""),
        auth(request),
        True,
    )
