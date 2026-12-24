import io
import json
import shutil
import socket
import subprocess
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

import config as c
import gateway
import provision


@pytest.fixture
def public_storage(tmp_path, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    for k, v in dict(
        local=False, state=tmp_path, run=tmp_path, files=port,
        api=f"http://127.0.0.1:{port}/api/v2", storage=tmp_path / "shared",
        gate=tmp_path / "gate",
    ).items():
        monkeypatch.setattr(c, k, v)
    c.storage.mkdir()
    folder = c.storage / "docs"
    folder.mkdir()
    (folder / "sub").mkdir()
    (folder / "one.txt").write_text("one")
    (folder / "sub" / "two.txt").write_text("two")
    (folder / "image.png").write_bytes(b"\x89PNG\r\n\x1a\nsynthetic")
    (folder / "evil.png").write_text("<script>alert(1)</script>")
    (c.storage / "other").mkdir()
    (c.storage / "other" / "secret.txt").write_text("must not leak")
    (folder / "escape").symlink_to(c.storage / "other", target_is_directory=True)
    provision.seed(tmp_path, tmp_path / "vault.key")
    p = subprocess.Popen(["sftpgo", "serve", "-c", str(tmp_path), "-l", ""],
                         cwd=tmp_path, env={"HOME": str(tmp_path)}, stdout=subprocess.DEVNULL)
    try:
        with httpx.Client(trust_env=False, timeout=5) as h:
            headers = {"X-SFTPGO-API-KEY": (tmp_path / "vault.key").read_text()}
            for _ in range(100):
                try:
                    if h.get(c.api + "/user/dirs", headers=headers).is_success:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                pytest.fail("SFTPGo did not start")
            c.atomic(c.gate, json.dumps(dict(until=0, heartbeat=time.time() + 180)))
            yield h, headers
    finally:
        p.terminate()
        p.wait(timeout=15)


def new_share(h, headers, scope, password="", expiry=0):
    label = f"synthetic-{scope}-{time.monotonic_ns()}"
    r = h.post(c.api + "/user/shares", headers=headers, json={
        "name": label, "paths": ["/docs"], "scope": scope,
        "password": password, "expires_at": expiry,
    })
    assert r.is_success, r.text
    return next(row["id"] for row in h.get(c.api + "/user/shares", headers=headers).json()
                if row["name"] == label)


@pytest.mark.skipif(not shutil.which("sftpgo"), reason="requires native SFTPGo")
def test_public_folder_browser(public_storage):
    h, hdr = public_storage
    g = TestClient(gateway.app)
    sid = new_share(h, hdr, 1, "synthetic-passphrase")
    listed = next(row for row in h.get(c.api + "/user/shares", headers=hdr).json() if row["id"] == sid)
    detailed = h.get(c.api + "/user/shares/" + sid, headers=hdr)
    assert listed.get("password") == "[**redacted**]"
    assert detailed.is_success and detailed.json().get("password") == "[**redacted**]"
    link = "/b/" + sid
    r = g.get(link)
    assert r.is_success and "Shared files" in r.text and "script-src 'nonce-" in r.headers["content-security-policy"]
    assert "one.txt" not in r.text
    assert g.get(link + "/list").status_code == 401
    g.auth = ("guest", "incorrect")
    assert g.get(link + "/list").status_code == 401
    g.auth = ("guest", "synthetic-passphrase")
    r = g.get(link + "/list")
    assert r.is_success, r.text
    assert {f["name"] for f in r.json()} == {"sub", "one.txt", "image.png", "evil.png"}
    r = g.get(link + "/list", params={"path": "/sub"})
    assert r.is_success and r.json()[0]["name"] == "two.txt", r.text
    assert g.get(link + "/file", params={"path": "/sub/two.txt"}).content == b"two"
    r = g.get(link + "/file", params={"path": "/image.png", "preview": "1"})
    assert r.is_success and r.headers["content-type"] == "image/png"
    assert g.get(link + "/file", params={"path": "/evil.png", "preview": "1"}).status_code == 415
    for path in ["/../other/secret.txt", "/escape/secret.txt", "/%2e%2e/other/secret.txt", "/sub//two.txt", "/other/secret.txt", "/"]:
        assert g.get(link + "/file", params={"path": path}).status_code >= 400, path
    assert g.get(link + "/list", params={"path": "/escape"}).status_code >= 400
    assert g.get(link + "/list", params={"path": "/", "extra": "bad"}).status_code == 404
    assert g.get(link + "/list?path=%2F&path=%2Fsub").status_code == 404
    assert g.get("/b/%61bcdef/list").status_code == 404
    assert g.get("/api/v1/users").status_code == 404
    paths = {"paths": ["/one.txt", "/sub/two.txt"]}
    assert g.post(link + "/zip", json=paths).status_code == 403
    r = g.post(link + "/zip", json=paths, headers={"X-OC-Share": "1"})
    assert r.is_success, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert set(z.namelist()) == {"one.txt", "sub/two.txt"}
        assert z.read("one.txt") == b"one" and z.read("sub/two.txt") == b"two"
    assert g.post(link + "/zip", json={"paths":["/escape/secret.txt"]}, headers={"X-OC-Share":"1"}).status_code >= 400
    assert g.post(link + "/upload", content=b"test", headers={"X-OC-Share":"1", "X-File":"new.txt"}).status_code >= 400
    assert g.get("/s/" + sid).content.startswith(b"PK")
    assert h.delete(c.api + "/user/shares/" + sid, headers=hdr).is_success
    assert g.get(link + "/list").status_code >= 400
    assert g.get(link + "/file", params={"path": "/one.txt"}).status_code >= 400
    write_sid = new_share(h, hdr, 2)
    rw_sid = new_share(h, hdr, 3)
    g.auth = None
    assert g.get("/b/" + write_sid + "/list").status_code >= 400
    assert g.get("/b/" + rw_sid + "/rw").is_success
    assert g.get("/b/" + rw_sid + "/list").is_success
    r = g.post("/b/" + rw_sid + "/upload", content=b"new", headers={"X-OC-Share":"1", "X-File":"new.txt"})
    assert r.is_success, r.text
    assert g.get("/b/" + rw_sid + "/file", params={"path": "/new.txt"}).content == b"new"
    assert g.post("/b/" + rw_sid + "/upload", content=b"overwrite", headers={"X-OC-Share":"1", "X-File":"new.txt"}).status_code >= 400
    expiry_sid = new_share(h, hdr, 1, expiry=int(time.time() + 3) * 1000)
    assert g.get("/b/" + expiry_sid + "/list").is_success
    time.sleep(3.1)
    assert g.get("/b/" + expiry_sid + "/list").status_code >= 400
    c.gate.unlink()
    assert g.get("/b/" + rw_sid + "/list").status_code == 404
    assert g.get("/b/" + rw_sid + "/rw").status_code == 404


def test_browser_ui(public_storage, tmp_path):
    """Optional actual Chromium UI smoke: OC_PLAYWRIGHT_MODULE=/path/to/playwright."""
    import os
    import threading

    import uvicorn

    module = os.getenv("OC_PLAYWRIGHT_MODULE")
    chrome = os.getenv("OC_CHROME", "/usr/bin/google-chrome")
    if not module or not shutil.which("node") or not shutil.which(chrome):
        pytest.skip("Set OC_PLAYWRIGHT_MODULE and provide Node/Chromium")
    h, hdr = public_storage
    sid = new_share(h, hdr, 3, "synthetic-passphrase")
    public_sid = new_share(h, hdr, 1)
    upload_sid = new_share(h, hdr, 2)
    upload_protected_sid = new_share(h, hdr, 2, "safepass")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    url = origin + f"/b/{sid}/rw"
    server = uvicorn.Server(uvicorn.Config(gateway.app, access_log=False, log_level="warning"))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    js = r"""
const {chromium}=require(process.argv[1]), fs=require("fs"), assert=require("assert");
(async()=>{
const b=await chromium.launch({executablePath:process.argv[2],headless:true,args:["--disable-background-networking","--no-sandbox"]});
try{
const p=await b.newPage({viewport:{width:390,height:844},acceptDownloads:true});
p.setDefaultTimeout(8000);const errors=[];p.on("pageerror",e=>errors.push(e.message));
await p.goto(process.argv[3]);
await p.getByText("Password required or incorrect.",{exact:false}).waitFor();
await p.locator("#password").fill("synthetic-passphrase");
await p.getByRole("button",{name:"Open folder"}).click();
await p.getByText("one.txt",{exact:true}).waitFor();
assert(await p.locator("#authPanel").isHidden(),"password form hidden after unlock");
await p.screenshot({path:process.argv[7]+"/recipient-mobile.png",fullPage:true});
assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),"mobile overflow");
const first=p.locator(".file-row").filter({hasText:"one.txt"});
await first.getByRole("checkbox").check();
const d1=p.waitForEvent("download");await p.getByRole("button",{name:"Download selected (1)"}).click();
assert.equal(fs.readFileSync(await (await d1).path()).subarray(0,2).toString(),"PK");
await p.locator(".file-row").filter({hasText:"sub"}).getByRole("button",{name:"Open",exact:true}).click();
await p.getByText("two.txt",{exact:true}).waitFor();
const d2=p.waitForEvent("download");await p.getByRole("button",{name:"Download",exact:true}).click();
assert.equal(fs.readFileSync(await (await d2).path()).toString(),"two");
await p.getByRole("button",{name:"↑ Up",exact:true}).click();
await first.waitFor();
await p.locator("#uploadFile").setInputFiles({name:"browser.txt",mimeType:"text/plain",buffer:Buffer.from("from browser")});
await p.getByRole("button",{name:"Upload",exact:true}).click();
await p.locator(".file-row").filter({hasText:"browser.txt"}).waitFor();
assert(await p.getByRole("button",{name:"Upload",exact:true}).isDisabled(),"Upload should wait until a new file is chosen");
await p.setViewportSize({width:1280,height:950});
assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),"desktop overflow");
await p.screenshot({path:process.argv[7]+"/recipient-desktop.png",fullPage:true});
await p.goto(process.argv[4]);
await p.getByText("one.txt",{exact:true}).waitFor();
assert(await p.locator("#authPanel").isHidden(),"unprotected share should not show password");
assert(await p.locator("#uploadPanel").isHidden(),"read-only share should not show upload");
await p.goto(process.argv[5]);
assert(await p.locator("#authPanel").isHidden(),"unprotected upload page should not show password");
await p.locator("#file").setInputFiles({name:"open-upload.txt",mimeType:"text/plain",buffer:Buffer.from("open upload")});
await p.getByRole("button",{name:"Upload",exact:true}).click();
await p.getByText("Uploaded successfully.",{exact:true}).waitFor();
await p.screenshot({path:process.argv[7]+"/upload-desktop.png",fullPage:true});
await p.setViewportSize({width:390,height:844});
await p.goto(process.argv[6]);
assert(await p.locator("#authPanel").isHidden(),"protected upload prompt must stay hidden until needed");
await p.locator("#file").setInputFiles({name:"secure-upload.txt",mimeType:"text/plain",buffer:Buffer.from("secure upload")});
await p.getByRole("button",{name:"Upload",exact:true}).click();
await p.getByText("Password required or incorrect.",{exact:true}).waitFor();
await p.locator("#p").fill("safepass");
await p.getByRole("button",{name:"Upload",exact:true}).click();
await p.getByText("Uploaded successfully.",{exact:true}).waitFor();
assert(await p.locator("#authPanel").isHidden(),"password hidden after upload");
assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),"mobile upload overflow");
await p.screenshot({path:process.argv[7]+"/upload-mobile.png",fullPage:true});
assert.deepEqual(errors,[]);
console.log("Chrome mobile/desktop shared browser and legacy upload: conditional password, navigation, selection ZIP, individual download and protected/unprotected uploads passed");
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exit(1)});
"""
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        else:
            pytest.fail("Gateway did not start")
        result = subprocess.run(
            ["node", "-e", js, module, chrome, url, origin + f"/b/{public_sid}", origin + f"/w/{upload_sid}", origin + f"/w/{upload_protected_sid}", str(tmp_path)], capture_output=True, text=True, timeout=90
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert (c.storage / "docs" / "browser.txt").read_text() == "from browser"
        assert (c.storage / "docs" / "open-upload.txt").read_text() == "open upload"
        assert (c.storage / "docs" / "secure-upload.txt").read_text() == "secure upload"
        print(result.stdout.strip())
        print("Synthetic screenshots:", tmp_path)
    finally:
        server.should_exit = True
        t.join(10)
        sock.close()
