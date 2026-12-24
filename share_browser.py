"""Recipient-only browser over SFTPGo's scoped public-share API.

No user/admin API credential, filesystem access or arbitrary upstream targets.
"""
import re
import tempfile
import zipfile
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

import config as c
import events
from transfers import ID, check, clean

router = APIRouter()
LIMIT = 100_000_000
PREVIEW_LIMIT = 25_000_000
MAX_SELECTION = 100
MODE_DIR = 2147483648
MODE_TYPE = 2401763328


def allowed(req):
    match = re.fullmatch(rb"/b/" + ID.encode() + rb"(?:/(list|file|zip|all|rw|upload))?", req.scope["raw_path"])
    if not match or len(req.url.query) > 4096:
        return False
    action = (match.group(1) or b"").decode()
    queries = list(req.query_params.multi_items())
    expected = {"list": {"path"}, "file": {"path", "preview"}}.get(action, set())
    if any(k not in expected for k, _ in queries) or len({k for k, _ in queries}) != len(queries):
        return False
    if action == "file" and ("path" not in req.query_params or req.query_params.get("preview", "0") not in ("0", "1")):
        return False
    return req.method == ("POST" if action in ("zip", "upload") else "GET")


def enforce():
    lease = c.lease()
    if not lease or not c.verified(lease):
        raise HTTPException(403, "Sharing is offline")


def auth(request):
    value = request.headers.get("authorization", "")
    return {"Authorization": value} if value.startswith("Basic ") and len(value) < 2048 else {}


def relpath(path):
    # Leading slash is our virtual UI root only, never the vault filesystem root.
    if not isinstance(path, str):
        raise HTTPException(422, "Invalid file path")
    clean(path)
    if len(path.split("/")) > 34:
        raise HTTPException(422, "Path is too deep")
    return path[1:]


def endpoint(sid, action, path=None):
    if not re.fullmatch(ID, sid):
        raise HTTPException(404)
    base = c.api + "/shares/" + sid + ("/" + action if action else "")
    return httpx.URL(base, params={"path": relpath(path)}) if path is not None else httpx.URL(base)


async def listing(h, sid, path, headers):
    enforce()
    url = endpoint(sid, "dirs", path)
    res = await h.get(url, headers=headers)
    check(res)
    enforce()
    rows = res.json()
    if not isinstance(rows, list) or len(rows) > 10000:
        raise HTTPException(413, "Folder contains too many entries")
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name, mode = row.get("name"), row.get("mode")
        if not isinstance(name, str) or "/" in name or not isinstance(mode, int):
            continue
        try:
            relpath("/" + name)
        except HTTPException:
            continue
        kind = mode & MODE_TYPE
        if kind not in (0, MODE_DIR):
            continue  # Never follow a symlink, socket, device or other special entry.
        size = row.get("size", 0)
        if not isinstance(size, int) or size < 0:
            continue
        out.append({"name": name, "directory": kind == MODE_DIR, "size": size if not kind else 0})
    return out


async def validate_path(h, sid, path, headers, directory=False):
    relpath(path)
    if path == "/":
        if directory:
            return
        raise HTTPException(422, "Select a file")
    parent = "/"
    parts = relpath(path).split("/")
    for i, part in enumerate(parts):
        rows = await listing(h, sid, parent, headers)
        entry = next((row for row in rows if row["name"] == part), None)
        must_dir = directory or i < len(parts) - 1
        if not entry or entry["directory"] != must_dir:
            raise HTTPException(404, "File or folder not available")
        parent = (parent.rstrip("/") + "/" + part)
    return entry


def filename_header(name, inline=False):
    return ("inline" if inline else "attachment") + "; filename*=UTF-8''" + quote(name, safe="")


def identified_mime(header):
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    return None


async def copy_file(h, sid, path, headers, target, limit):
    enforce()
    total = 0
    async with h.stream("GET", endpoint(sid, "files", path), headers=headers) as res:
        check(res)
        size = res.headers.get("content-length")
        if size and (not size.isdecimal() or int(size) > limit):
            raise HTTPException(413, "File exceeds the transfer limit")
        async for chunk in res.aiter_bytes():
            enforce()
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, "Selection exceeds the transfer limit")
            target.write(chunk)
    enforce()
    return total


def stream_file(file, name, content_type, inline=False):
    file.seek(0)
    async def chunks():
        total = 0
        try:
            while True:
                enforce()
                part = file.read(65536)
                if not part:
                    break
                total += len(part)
                yield part
            events.emit(True, "download", total)
        finally:
            file.close()
    return StreamingResponse(chunks(), media_type=content_type, headers={
        "Content-Disposition": filename_header(name, inline),
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/b/{sid}")
@router.get("/b/{sid}/rw")
async def page(sid: str, request: Request):
    enforce()
    if not re.fullmatch(ID, sid):
        raise HTTPException(404)
    # No share metadata or credentials in HTML. All contents are authorised by SFTPGo.
    return HTMLResponse(HTML.replace("__NONCE__", request.state.nonce).replace("__RW__", "true" if request.url.path.endswith("/rw") else "false"))


@router.get("/b/{sid}/list")
async def browse(sid: str, request: Request, path: str = "/"):
    headers = auth(request)
    async with httpx.AsyncClient(trust_env=False, timeout=20) as h:
        await validate_path(h, sid, path, headers, True)
        return await listing(h, sid, path, headers)


@router.get("/b/{sid}/file")
async def file_get(sid: str, request: Request, path: str, preview: int = 0):
    headers = auth(request)
    limit = PREVIEW_LIMIT if preview else LIMIT
    file = tempfile.SpooledTemporaryFile(max_size=4_000_000)
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=60) as h:
            entry = await validate_path(h, sid, path, headers)
            if entry["size"] > limit:
                raise HTTPException(413, "File exceeds the transfer limit")
            await copy_file(h, sid, path, headers, file, limit)
        mime = "application/octet-stream"
        if preview:
            file.seek(0)
            mime = identified_mime(file.read(32))
            if not mime:
                raise HTTPException(415, "Only supported images or PDFs can be previewed")
        return stream_file(file, PurePosixPath(path).name, mime, inline=bool(preview))
    except BaseException:
        file.close()
        raise


@router.get("/b/{sid}/all")
async def all_files(sid: str, request: Request):
    # Native ZIP API retains existing expiry, scope and use limits; SFTPGo only
    # archives regular files and directories. Maintain the existing stream.
    from transfers import relay
    enforce()
    return await relay(request, str(endpoint(sid, "")), auth(request), True)


def check_write(request, max_size):
    enforce()
    # Browser cross-origin JS cannot send this custom header without CORS preflight.
    if request.headers.get("x-oc-share") != "1" or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Open the share page to perform this action")
    n = request.headers.get("content-length", "")
    if not n.isdecimal() or len(n) > 9 or not 0 < int(n) <= max_size or "transfer-encoding" in request.headers:
        raise HTTPException(413, "Invalid request size")


@router.post("/b/{sid}/zip")
async def selection(sid: str, request: Request):
    check_write(request, 120000)
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415)
    try:
        payload = await request.json()
        paths = payload["paths"]
        if not isinstance(payload, dict) or set(payload) != {"paths"} or not isinstance(paths, list) or not 1 <= len(paths) <= MAX_SELECTION:
            raise ValueError()
        for p in paths:
            relpath(p)
            if p == "/":
                raise ValueError()
        if len(set(paths)) != len(paths):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "Select between 1 and 100 distinct files") from None
    headers = auth(request)
    out = tempfile.SpooledTemporaryFile(max_size=4_000_000)
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=60) as h:
            entries = []
            claimed = 0
            for p in paths:
                e = await validate_path(h, sid, p, headers)
                claimed += e["size"]
                if claimed > LIMIT:
                    raise HTTPException(413, "Selection exceeds 100 MB")
                entries.append(p)
            remaining = LIMIT
            with zipfile.ZipFile(out, mode="w", compression=zipfile.ZIP_STORED) as archive:
                for p in entries:
                    # Archive member names are relative path-checked; no dangerous '..'.
                    with archive.open(relpath(p), "w") as member:
                        remaining -= await copy_file(h, sid, p, headers, member, remaining)
        enforce()
        return stream_file(out, "selection.zip", "application/zip")
    except BaseException:
        out.close()
        raise


@router.post("/b/{sid}/upload")
async def upload(sid: str, request: Request):
    check_write(request, LIMIT)
    from transfers import relay
    name = unquote(request.headers.get("x-file", ""))
    if not name or "/" in name:
        raise HTTPException(422, "Choose a file")
    relpath("/" + name)
    return await relay(request, c.api + "/shares/" + sid + "/" + quote(name, safe=""), auth(request), True)


HTML = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Shared files · Oliseyenum Cloud</title>
<style nonce="__NONCE__">
:root{color-scheme:light;font:14px/1.5 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;--bg:#fff;--surface:#f8f9fc;--ink:#171d30;--muted:#606a80;--line:#e3e7ef;--accent:#613cb5;--accent-bg:#f2edfc;--action:#6338b6;--action-ink:#fff;--hover:#f6f4fc;--danger:#a43252}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#0e1421;--surface:#131c2e;--ink:#edf1ff;--muted:#a0acc3;--line:#29344a;--accent:#c5b1ff;--accent-bg:#272245;--action:#baa3f8;--action-ink:#141027;--hover:#172236;--danger:#ff9bad}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink)}[hidden]{display:none!important}button,input{font:inherit}.top{height:61px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;padding:0 clamp(18px,4vw,54px);gap:12px}.brand{display:flex;align-items:center;gap:10px;white-space:nowrap;font-weight:660;letter-spacing:-.2px;font-size:15px}.mark{display:grid;place-items:center;width:30px;height:30px;border-radius:7px;background:var(--accent-bg);color:var(--accent);font-size:12px;font-weight:850;letter-spacing:-.6px}.secure{font-size:12px;color:var(--muted);white-space:nowrap}.secure:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#35a66f;margin-right:7px;vertical-align:1px}
main{max-width:1120px;padding:26px clamp(16px,3vw,36px) 40px;margin:auto}.heading{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;margin-bottom:18px}h1{font-size:26px;line-height:1.25;letter-spacing:-.75px;margin:0 0 4px}.sub{color:var(--muted);font-size:12px}.heading p,.sub{margin:0}.toolbar,.pathbar,.uploadline{display:flex;align-items:center;gap:8px;min-width:0}.toolbar{padding:10px 0;justify-content:space-between;flex-wrap:wrap;border-top:1px solid var(--line)}.tool-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.pathbar{min-height:44px;border-block:1px solid var(--line)}button,.choose{color:var(--ink);border:1px solid var(--line);background:var(--bg);border-radius:6px;cursor:pointer;padding:7px 12px;white-space:nowrap;min-height:34px;transition:background .12s}.tool{border:0;background:transparent;color:var(--muted);padding:7px 9px}.tool:hover,button:hover,.choose:hover{background:var(--hover);color:var(--accent)}button:focus-visible,.choose:focus-within,a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}button:disabled{opacity:.45;cursor:default}.primary{color:var(--action-ink);background:var(--action);border-color:var(--action);font-weight:660}.primary:hover:enabled{filter:brightness(.95);background:var(--action);color:var(--action-ink)}
.path{flex:1;display:flex;align-items:center;gap:4px;min-width:0;overflow:auto;scrollbar-width:thin;padding:4px 0}.path button{border:0;background:transparent;padding:3px 4px;color:var(--muted);min-height:32px;max-width:245px;text-overflow:ellipsis;overflow:hidden}.path button:last-child{font-weight:650;color:var(--ink)}.sep{color:var(--muted);user-select:none}.refresh{margin-left:auto}
.file-row,.list-head{display:grid;grid-template-columns:30px minmax(0,1fr) 112px minmax(170px,auto);align-items:center;gap:10px}.list-head{background:var(--surface);color:var(--muted);font-size:11px;font-weight:650;text-transform:uppercase;letter-spacing:.035em;min-height:38px;padding:0 12px;border-bottom:1px solid var(--line)}.list-head label{display:flex;align-items:center;justify-content:center}.file-row{min-height:56px;padding:8px 12px;border-bottom:1px solid var(--line);font-size:14px}.file-row:hover{background:var(--hover)}.file-row:has(input:checked){background:var(--accent-bg)}.marker{display:grid;place-items:center}.marker input,.list-head input{width:16px;height:16px;accent-color:var(--accent);cursor:pointer}.file-label{min-width:0;display:flex;align-items:center;gap:11px;text-align:left}.file-label strong{font-weight:560;overflow-wrap:anywhere}.icon{position:relative;flex:0 0 20px;width:20px;height:23px;border-radius:3px;border:1.5px solid #aab3c9;background:var(--surface)}.icon:after{content:"";position:absolute;top:4px;left:4px;right:4px;height:1px;box-shadow:0 5px 0 #aab3c9,0 10px 0 #aab3c9;background:#aab3c9}.icon.folder{height:16px;margin-top:4px;background:#e5b45f;border:0;border-radius:3px}.icon.folder:before{content:"";position:absolute;left:0;top:-4px;width:9px;height:6px;background:#e5b45f;border-radius:3px 3px 0 0}.icon.folder:after{display:none}.file-size{color:var(--muted);font-size:12px;text-align:left}.actions{display:flex;gap:4px;justify-content:flex-end;flex-wrap:wrap}.actions button{color:var(--accent);border-color:transparent;background:transparent;font-size:12px;font-weight:620;padding:6px 9px;min-height:32px}.actions button:hover{background:var(--accent-bg)}.list-head .last{text-align:right}.empty{color:var(--muted);padding:32px 12px;text-align:center;border-bottom:1px solid var(--line)}
#status{font-size:12px;color:var(--muted);min-height:20px;margin:9px 0}#status:empty{display:none}#status.error{color:var(--danger)}#authPanel{width:min(100%,420px);padding:20px 0;border-block:1px solid var(--line);margin-bottom:22px}#authPanel h2{font-size:17px;margin:0 0 6px;font-weight:650}.authline{display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap;margin-top:16px}.authline label{flex:1;min-width:165px}.authline label span{display:block;font-size:12px;font-weight:650;margin-bottom:5px}input[type=password]{width:100%;min-height:36px;border:1px solid var(--line);border-radius:6px;color:var(--ink);background:var(--bg);padding:7px 10px}
#uploadPanel{border-bottom:1px solid var(--line);padding:12px 0}.uploadline{flex-wrap:wrap}.uploadline .sub{overflow-wrap:anywhere;flex:1;min-width:80px}.choose{display:inline-flex;align-items:center;justify-content:center;position:relative;font-weight:650}.choose input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}.upload-note{margin:3px 0 0}.previewpane{border-top:1px solid var(--line);margin-top:18px;padding-top:12px}.preview-head{display:flex;align-items:center;justify-content:space-between;gap:8px}.preview-head strong{overflow-wrap:anywhere}#preview{max-width:100%;max-height:500px;display:block;object-fit:contain;margin:14px auto}#previewMessage a,.direct{color:var(--accent)}footer{margin-top:24px;padding-top:10px;font-size:12px;color:var(--muted);display:flex;gap:14px;justify-content:space-between;flex-wrap:wrap}
@media(max-width:650px){.top{height:56px;padding:0 16px}.brand{font-size:14px}.secure{font-size:11px}.heading{margin-bottom:12px}h1{font-size:23px}main{padding-top:20px}.toolbar{gap:9px}.tool-actions{width:100%;gap:7px}.tool-actions button{flex:1;padding:7px 8px;font-size:12px}.pathbar{gap:2px}.path button{max-width:170px}.file-row,.list-head{grid-template-columns:22px minmax(0,1fr) 56px;gap:6px;padding-inline:5px}.file-row{min-height:64px;padding-block:9px}.file-label{gap:7px;font-size:13px}.file-size{font-size:11px;text-align:right}.actions{grid-column:2/4;justify-content:flex-start;gap:5px;margin-top:-3px}.actions button{min-height:28px;padding:3px 9px 3px 0}.list-head .last{display:none}.list-head span:nth-child(3){text-align:right}.icon{flex-basis:16px;width:16px;height:19px}.icon:after{left:3px;right:3px;top:3px;box-shadow:0 4px 0 #aab3c9,0 8px 0 #aab3c9}.icon.folder{height:13px}.uploadline .sub{order:3;flex-basis:100%}.previewpane{margin-top:12px}.heading .sub{font-size:12px}}
</style>
<header class="top"><div class="brand"><span class="mark" aria-hidden="true">OC</span> Oliseyenum Cloud</div><span class="secure">Secure sharing</span></header>
<main><div class="heading"><div><h1>Shared files</h1><p class="sub">Browse and download files shared with you.</p></div></div>
<div id="status" role="status">Opening folder…</div>
<div id="authPanel" hidden><h2>This folder is password protected</h2><p class="sub">Enter the share password to continue.</p><div class="authline"><label><span>Share password</span><input id="password" type="password" autocomplete="off" maxlength="256"></label><button id="unlock" class="primary">Open folder</button></div></div>
<div id="workspace" hidden>
<div class="toolbar"><span id="summary" class="sub">Files in this folder</span><div class="tool-actions"><button id="selected" class="primary" disabled>Download selected</button><button id="all">Download entire folder ZIP</button></div></div>
<div class="pathbar"><button id="back" class="tool" disabled>↑ Up</button><nav class="path" id="crumb" aria-label="Folder breadcrumb">Shared folder</nav><button id="refresh" class="tool refresh">Refresh</button></div>
<div id="uploadPanel" hidden><div class="uploadline"><label class="choose">Choose file<input type="file" id="uploadFile"></label><button id="send">Upload</button><span id="uploadName" class="sub">New files go to the shared folder; existing files are never overwritten.</span></div></div>
<div class="list-head"><label title="Select all files here"><input id="markAll" type="checkbox" aria-label="Select all files here"></label><span>Name</span><span>Size</span><span class="last">Actions</span></div>
<div id="files" aria-label="Files"></div>
<div id="previewPane" class="previewpane" hidden><div class="preview-head"><strong id="previewTitle">Preview</strong><button id="closePreview" class="tool">Close preview</button></div><img id="preview" hidden alt="File preview"><p id="previewMessage"></p></div>
<footer><span>Access is limited to this shared folder.</span><a id="directZip" class="direct" href="#">Direct ZIP for large folders</a></footer>
</div></main>
<script nonce="__NONCE__">
"use strict";
const $=id=>document.getElementById(id), base=location.pathname.replace(/\/rw$/,''), readWrite=__RW__;
let current="/", rows=[], chosen=new Set(), busy=false, epoch=0, objectURL=null;
$("uploadPanel").hidden=!readWrite;
$("directZip").href="/s/"+base.split("/").pop();
function message(t,error=false){$("status").textContent=t;$("status").className=error?"error":""}
function headers(extra={}){let h={...extra};let p=$("password").value;if(p)h.Authorization="Basic "+btoa(String.fromCharCode(...new TextEncoder().encode("guest:"+p)));return h}
function pathFor(name){return (current==="/"?"":current)+"/"+name}
function setButtons(){$("summary").textContent=rows.length+" item"+(rows.length===1?"":"s")+(chosen.size?" · "+chosen.size+" selected":"");let files=rows.filter(r=>!r.directory);$("markAll").checked=files.length>0&&files.every(f=>chosen.has(pathFor(f.name)));$("markAll").disabled=!files.length||busy;$("selected").disabled=!chosen.size||busy;$("selected").textContent=chosen.size?"Download selected ("+chosen.size+")":"Download selected";$("back").disabled=current==="/"||busy;$("all").disabled=busy;$("send").disabled=busy||!$("uploadFile").files.length}
function make(tag,text){let x=document.createElement(tag);if(text)x.textContent=text;return x}
function button(label,fn){let x=make("button",label);x.onclick=fn;return x}
function size(n){return n<1024?n+" B":n<1048576?(n/1024).toFixed(1)+" KB":(n/1048576).toFixed(1)+" MB"}
function renderBreadcrumb(){let crumb=$("crumb");crumb.replaceChildren();let root=button("Shared folder",()=>load("/"));crumb.append(root);let full="";for(let part of current.split("/").filter(Boolean)){full+="/"+part;let p=full, sep=make("span","/");sep.className="sep";sep.setAttribute("aria-hidden","true");crumb.append(sep,button(part,()=>load(p)))}}
function render(){let container=$("files");container.replaceChildren();renderBreadcrumb();$("summary").textContent=rows.length+" item"+(rows.length===1?"":"s")+(chosen.size?" · "+chosen.size+" selected":"");
if(!rows.length){let empty=make("p","This folder is empty.");empty.className="empty";container.append(empty)}
for(let f of rows.sort((a,b)=>Number(b.directory)-Number(a.directory)||a.name.localeCompare(b.name))){
let file=pathFor(f.name), row=make("div");row.className="file-row";
let marker=make("span");marker.className="marker";if(!f.directory){let box=make("input");box.type="checkbox";box.checked=chosen.has(file);box.setAttribute("aria-label","Select "+f.name);box.onchange=()=>{if(box.checked){if(chosen.size>=100){box.checked=false;message("Select at most 100 files.",true);return}chosen.add(file)}else chosen.delete(file);setButtons()};marker.append(box)}
let name=make("div"), icon=make("span");name.className="file-label";icon.className=f.directory?"icon folder":"icon";icon.setAttribute("aria-hidden","true");name.append(icon,make("strong",f.name));let meta=make("span",f.directory?"Folder":size(f.size));meta.className="file-size";let actions=make("div");actions.className="actions";
if(f.directory)actions.append(button("Open",()=>load(file)));
else {actions.append(button("Download",()=>download(file,false)));if(/\.(png|jpe?g|gif|webp|pdf)$/i.test(f.name))actions.append(button("Preview",()=>download(file,true)))}
row.append(marker,name,meta,actions);container.append(row)}setButtons()}
async function response(r){if(r.ok)return r;if(r.status===401){$("authPanel").hidden=false;$("workspace").hidden=true;$("password").focus();throw Error("Password required or incorrect. Enter the share password.")}if(r.status===404||r.status===403)throw Error("This share or item is not available.");if(r.status===413)throw Error("This selection exceeds the transfer limit.");if(r.status===415)throw Error("This file cannot be previewed.");throw Error("Request failed ("+r.status+").")}
async function load(path){clearPreview();let job=++epoch;busy=true;setButtons();message("Opening folder…");try{let r=await response(await fetch(base+"/list?path="+encodeURIComponent(path),{headers:headers(),cache:"no-store"}));let list=await r.json();if(job!==epoch)return;current=path;rows=list;$("authPanel").hidden=true;$("workspace").hidden=false;message("");render()}catch(e){if(job!==epoch)return;rows=[];chosen.clear();$("files").replaceChildren();message(e.message,true)}finally{if(job===epoch){busy=false;setButtons()}}}
async function withBusy(task){if(busy)return;busy=true;setButtons();message("Preparing…");try{await task()}catch(e){message(e.message||"Transfer failed",true)}finally{busy=false;setButtons()}}
async function save(r,name){let reader=r.body.getReader(), chunks=[],total=0;try{for(;;){let {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>100000000){await reader.cancel();throw Error("This folder is too large for browser buffering. Use the direct ZIP link or select fewer files.")}chunks.push(value)}}finally{reader.releaseLock()}let blob=new Blob(chunks,{type:r.headers.get("content-type")||"application/octet-stream"}), url=URL.createObjectURL(blob),a=make("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);message("Download ready: "+name)}
function clearPreview(){$("previewPane").hidden=true;if(objectURL){URL.revokeObjectURL(objectURL);objectURL=null}$("preview").hidden=true;$("previewMessage").replaceChildren()}
function download(path,preview){withBusy(async()=>{let r=await response(await fetch(base+"/file?path="+encodeURIComponent(path)+(preview?"&preview=1":""),{headers:headers(),cache:"no-store"}));
if(!preview)return save(r,path.split("/").pop());clearPreview();let b=await r.blob();if(!["image/jpeg","image/png","image/gif","image/webp","application/pdf"].includes(b.type))throw Error("Preview format not allowed.");objectURL=URL.createObjectURL(b);$("previewTitle").textContent=path.split("/").pop();$("previewPane").hidden=false;
if(b.type.startsWith("image/")){$("preview").src=objectURL;$("preview").hidden=false;message("Preview ready")}else{let a=make("a","Open PDF in a new tab");a.href=objectURL;a.target="_blank";a.rel="noopener noreferrer";$("previewMessage").append(a);message("PDF preview ready")}})}
$("closePreview").onclick=clearPreview;$("uploadFile").onchange=()=>{$("uploadName").textContent=$("uploadFile").files[0]?.name||"New files go to the shared folder; existing files are never overwritten.";setButtons()};
$("unlock").onclick=()=>{chosen.clear();clearPreview();load("/")};$("password").onkeydown=e=>{if(e.key==="Enter")$("unlock").click()};$("refresh").onclick=()=>load(current);$("back").onclick=()=>load(current.slice(0,current.lastIndexOf("/"))||"/");
$("markAll").onchange=()=>{let files=rows.filter(r=>!r.directory);if($("markAll").checked){if(new Set([...chosen,...files.map(f=>pathFor(f.name))]).size>100){message("Select at most 100 files.",true);setButtons();return}for(let f of files)chosen.add(pathFor(f.name))}else for(let f of files)chosen.delete(pathFor(f.name));render()};
$("selected").onclick=()=>withBusy(async()=>{let r=await response(await fetch(base+"/zip",{method:"POST",headers:headers({"Content-Type":"application/json","X-OC-Share":"1"}),body:JSON.stringify({paths:[...chosen]})}));await save(r,"selection.zip")});
$("all").onclick=()=>{if(!$("password").value){location.assign("/s/"+base.split("/").pop());return}withBusy(async()=>{let r=await response(await fetch(base+"/all",{headers:headers()}));let n=r.headers.get("content-length");if(n&&Number(n)>100000000)throw Error("Use the direct ZIP link for large folders.");await save(r,"shared-folder.zip")})};
$("send").onclick=()=>withBusy(async()=>{let f=$("uploadFile").files[0];if(!f)throw Error("Choose a file.");if(f.size===0||f.size>100000000)throw Error("Choose a non-empty file up to 100 MB.");await response(await fetch(base+"/upload",{method:"POST",headers:headers({"X-OC-Share":"1","X-File":encodeURIComponent(f.name)}),body:f}));$("uploadFile").value="";$("uploadFile").dispatchEvent(new Event("change"));message("Uploaded");load(current)});
load("/");
</script></html>"""
