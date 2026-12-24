import json
import shutil
import socket
import subprocess
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config as c
import gateway
import provision
import transfers


@pytest.mark.parametrize(
    "p",
    [
        "/api/v2",
        "/metrics",
        "/web/admin",
        "/s/%61dmin123",
        "/s/abcdefgh%2F..",
        "/s/abcdefgh?url=test",
        "//s/abcdef",
        "/s/..%252fadmin",
    ],
)
def test_guard(p, monkeypatch):
    monkeypatch.setattr(c, "lease", lambda: True)
    assert TestClient(gateway.app).get(p).status_code == 404


@pytest.mark.skipif(not shutil.which("sftpgo"), reason="requires SFTPGo 2.8")
def test_storage(tmp_path, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    for k, v in dict(
        state=tmp_path,
        run=tmp_path,
        files=port,
        api=f"http://127.0.0.1:{port}/api/v2",
        storage=tmp_path / "shared",
        gate=tmp_path / "gate",
    ).items():
        monkeypatch.setattr(c, k, v)
    c.storage.mkdir()
    provision.seed(tmp_path, tmp_path / "vault.key")
    p = subprocess.Popen(
        ["sftpgo", "serve", "-c", str(tmp_path), "-l", ""],
        cwd=tmp_path,
        env={"HOME": str(tmp_path)},
        stdout=subprocess.DEVNULL,
    )
    try:
        a = FastAPI()
        a.include_router(transfers.router)
        h = TestClient(a)
        g = TestClient(gateway.app)
        for _ in range(100):
            try:
                if h.get("/files").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.1)

        def ok(r):
            assert r.is_success, (r.status_code, r.text[:200])
            return r

        ok(h.post("/folders?path=/docs"))
        ok(h.post("/upload?path=/docs/a.txt", content=b"proof"))
        assert ok(h.get("/download?path=/docs/a.txt")).content == b"proof"
        assert ok(h.get("/files?path=/docs")).json()[0]["size"] == 5
        (c.storage / "escape").symlink_to(tmp_path / "vault.key")
        assert h.get("/download?path=/escape").status_code >= 400
        for bad in ["/../etc", "/%2f", "/a//b", "/a\\b"]:
            assert h.get("/files", params={"path": bad}).status_code == 422
        pw = "temporary-test-only"
        for scope in (1, 2):
            assert h.post("/shares", json=dict(path="/", scope=scope, minutes=0)).status_code == 422
        persistent = ok(h.post("/shares", json=dict(path="/docs", scope=1, minutes=0))).json()
        permanent = next(x for x in persistent if x["scope"] == 1)
        assert permanent["expires_at"] in (None, 0)
        c.atomic(c.gate, json.dumps(dict(until=0, heartbeat=time.time() + 60)))
        assert ok(g.get("/s/" + permanent["id"])).content.startswith(b"PK")
        ok(h.delete("/shares/" + permanent["id"]))
        assert g.get("/s/" + permanent["id"]).status_code >= 400
        c.gate.unlink()

        def share(scope):
            rows = ok(
                h.post(
                    "/shares",
                    json=dict(path="/docs", scope=scope, password=pw, minutes=1),
                )
            ).json()
            return next(r["id"] for r in rows if r["scope"] == scope)

        sid = share(1)
        url = "/s/" + sid
        assert g.get(url).status_code == 404
        c.atomic(
            c.gate, json.dumps(dict(until=time.time() + 60, heartbeat=time.time() + 60))
        )
        assert g.get(url).status_code == 401
        g.auth = ("guest", pw)
        assert ok(g.get(url)).content.startswith(b"PK")
        assert (
            g.post("/w/" + sid, headers={"X-File": "b"}, content=b"x").status_code
            >= 400
        )
        ok(h.delete("/shares/" + sid))
        assert g.get(url).status_code >= 400
        sid = share(2)
        assert g.get("/s/" + sid).status_code >= 400
        ok(g.post("/w/" + sid, headers={"X-File": "b"}, content=b"x"))
        assert (c.storage / "docs/b").read_bytes() == b"x"
        # Use the native API to exercise a real short expiry without waiting a minute.
        response = httpx.post(
            c.api + "/user/shares",
            headers=transfers.headers(),
            json={
                "scope": 1,
                "name": "Expiring",
                "paths": ["/docs"],
                "expires_at": int(time.time() + 3) * 1000,
            },
            trust_env=False,
        )
        ok(response)
        sid = next(x["id"] for x in ok(h.get("/shares")).json() if x["scope"] == 1)
        assert ok(g.get("/s/" + sid)).content.startswith(b"PK")
        time.sleep(3.2)
        assert g.get("/s/" + sid).status_code >= 400
        assert (
            h.post("/upload?path=/docs/a.txt", content=b"overwrite").status_code >= 400
        )
        assert (c.storage / "docs/a.txt").read_bytes() == b"proof"
    finally:
        p.terminate()
        p.wait(timeout=15)
