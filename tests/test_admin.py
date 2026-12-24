import json
import threading
import time

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app
import broker
import config as c
import connector
import control as ctl
import provider
import store as db


@pytest.fixture
def home(tmp_path, monkeypatch):
    for k, v in dict(
        state=tmp_path,
        run=tmp_path,
        gate=tmp_path / "lease",
        connector=tmp_path / "key",
    ).items():
        monkeypatch.setattr(c, k, v)
    db.init()
    return tmp_path


@pytest.fixture
def client(home):
    with TestClient(app.app, base_url=c.origin) as h:
        h.headers["origin"] = c.origin
        h.headers["x-csrf"] = h.get("/api/v1/setup").json()["csrf"]
        yield h


def start(h):
    b = dict(
        password=db.nonce(),
        proof=db.bootstrap_token(),
        settings={"name": "Lab", "interface": "lo"},
    )
    r = h.post("/api/v1/bootstrap", json=b)
    assert r.status_code == 200, r.text
    h.headers["x-csrf"] = r.json()["csrf"]
    return b


def test_auth(client):
    h = client
    assert h.get("/api/v1/overview").status_code == 401
    assert h.get("/api/v1/setup", headers={"host": "invalid"}).status_code == 403
    b = start(h)
    assert h.post("/api/v1/bootstrap", json=b).status_code == 409
    assert (
        h.post(
            "/api/v1/auth/logout", headers={"origin": "https://evil.invalid"}
        ).status_code
        == 403
    )
    assert h.post("/api/v1/auth/logout", headers={"x-csrf": "bad"}).status_code == 403
    assert "paths" in h.get("/api/v1/openapi.json").json()
    old = h.cookies["oc"]
    assert h.post(
        "/api/v1/auth/password",
        json={"current": b["password"], "password": "Another long & safer new phrase"},
    ).is_success
    assert not db.valid(old)
    assert b["password"].encode() not in (c.state / "cloud.sqlite").read_bytes()


def test_sessions(client):
    b = start(client)
    old = client.cookies["oc"]
    r = client.post("/api/v1/auth/login", json={"password": b["password"]})
    assert r.is_success and not db.valid(old)
    db.execute("update sessions set seen=0")
    assert client.get("/api/v1/settings").status_code == 401


def test_timeout(client):
    proof = db.bootstrap_token()
    db.put("proof", [db.digest(proof), db.now() - 1])
    with pytest.raises(HTTPException):
        db.login("foo", proof, {})
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"password": "bad"})
    assert r.status_code == 429


def test_backup(client):
    start(client)
    bid = client.post("/api/v1/backups").json()[0]["id"]
    assert client.put(
        "/api/v1/settings", json={"name": "Second", "interface": "lo"}
    ).is_success
    path = "/api/v1/backups/" + bid + "/restore"
    assert client.post(path, json={"confirm": True}).json()["name"] == "Lab"
    db.execute("update backups set data='{}'")
    assert client.post(path, json={"confirm": True}).status_code == 409
    assert client.post("/api/v1/modes", json={"mode": "online"}).status_code == 409
    assert (
        client.post(
            "/api/v1/services/apache/actions", json={"action": "start"}
        ).status_code
        == 422
    )


def test_scheduler(home, monkeypatch):
    calls = []
    monkeypatch.setattr(ctl, "command", lambda *a: calls.append(a))
    db.put("intent", {"until": db.now() - 1})
    ctl.tick()
    assert not c.lease() and calls == [("tunnel", "stop")]
    db.put("budget", dict(period="day", limit=10, action="offline"))
    assert ctl.blocked({"day": 10}) and ctl.blocked({}) and not ctl.blocked({"day": 9})
    assert (
        b"tunnel enable" not in broker.commands
        and b"files start --force" not in broker.commands
    )
    assert (
        connector.quick(" | https://foo-bar.trycloudflare.com |")
        == "https://foo-bar.trycloudflare.com"
    )
    assert connector.quick("https://foo.trycloudflare.com.bad") is None
    hold = threading.Event()
    ctl.job("waiting", lambda: hold.wait(1))
    with pytest.raises(HTTPException):
        ctl.job("busy", lambda: None)
    hold.set()
    time.sleep(0.05)


@pytest.mark.parametrize(
    "outcome", ["success", "conflict", "refused", "rollback", "changed"]
)
@pytest.mark.parametrize("local", [False, True])
def test_cloud(home, outcome, local, monkeypatch):
    monkeypatch.setattr(c, "local", local)
    zone = "a" * 32
    uid = "abcdef01-0000-0000-0000-000000000000"
    state = {}
    deleted = []

    def handler(req):
        import json

        path = req.url.path
        result = {}
        if outcome == "refused":
            return httpx.Response(403)
        if req.method == "DELETE":
            deleted.append(path)
        elif path.endswith(zone):
            result = {
                "name": "example.org",
                "id": zone,
                "status": "active",
                "account": {"id": "b" * 32},
            }
        elif path.endswith("/dns_records"):
            if req.method == "GET":
                result = [{}] if outcome == "conflict" else []
            elif outcome == "rollback":
                return httpx.Response(500)
            else:
                state["dns"] = json.loads(req.content)
                result = {"id": "c" * 32}
        elif path.endswith("/cfd_tunnel"):
            state.update(json.loads(req.content))
            result = {"id": uid}
        elif path.endswith("/token"):
            result = "x" * 50
        elif path.endswith(uid):
            result = state
        elif path.endswith("c" * 32):
            result = state["dns"]
        return httpx.Response(200, json={"success": True, "result": result})

    cloud = provider.Cloud("T" * 40, httpx.MockTransport(handler))
    if outcome in ("conflict", "refused"):
        with pytest.raises(HTTPException):
            cloud.preview(zone, "test.example.org")
        return
    plan = cloud.preview(zone, "test.example.org")
    if outcome == "rollback":
        with pytest.raises(HTTPException):
            cloud.apply(plan)
        assert len(deleted) == 1 and not db.get("owned")
        return
    cloud.apply(plan)
    assert c.connector.stat().st_mode & 0o777 == (0o600 if local else 0o640)
    if local:
        import json, base64
        cred = json.loads(c.connector.read_text())
        assert state["config_src"] == "local"
        assert len(base64.b64decode(cred["TunnelSecret"])) == 32
        assert cred["TunnelID"] == uid and cred["AccountTag"] == "b" * 32
        assert state["tunnel_secret"] == cred["TunnelSecret"]
    if outcome == "changed":
        state["dns"]["name"] = "other"
        with pytest.raises(HTTPException):
            cloud.cleanup()
        assert not deleted
    else:
        cloud.cleanup()
        assert len(deleted) == 2 and not c.connector.exists()


def test_keys(home):
    from cryptography.exceptions import InvalidTag

    import recovery

    vault = home / "vault.key"
    value = db.nonce()
    vault.write_text(value)
    pw = db.nonce()
    recovery.save(pw)
    vault.unlink()
    assert value.encode() not in (home / "recovery.enc").read_bytes()
    with pytest.raises(InvalidTag):
        recovery.restore("wrong")
    recovery.restore(pw)
    assert vault.read_text() == value


def test_events(home):
    import events

    with events.listen() as sock:
        events.emit(True, "upload", 17)
        msg = sock.recv(128)
        events.record(msg)
        events.record(msg)
        events.record(b"invalid")
    assert db.rows("select channel,size from transfer_events") == [
        dict(channel="public", size=17)
    ]


@pytest.mark.parametrize(
    "host",
    [
        "example.org",
        "files.example.org.evil.org",
        "huge..example.org",
        "-x.example.org",
        "user@x.example.org",
        "../example.org",
    ],
)
def test_host(host):
    with pytest.raises(HTTPException):
        provider.hostname(host, "example.org")


def test_policy(home):
    from argon2 import PasswordHasher

    weak = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)
    pw = db.nonce()
    old = weak.hash(pw)
    db.execute("insert into admins values(1,?,0)", old)
    db.login(pw)
    new = db.rows("select password_hash from admins")[0]["password_hash"]
    assert new != old and new.startswith("$argon2id$") and db.verify(new, pw)
    db.init()
    assert db.rows("pragma user_version")[0]["user_version"] == 1


def test_budget_counter(home, monkeypatch):
    import datetime
    import json

    db.put("settings", dict(interface="lo"))
    now = datetime.date.today()

    def counters(args):
        unit = "day" if args[-2] == "d" else "month"
        return json.dumps(
            {
                "interfaces": [
                    {
                        "name": "lo",
                        "traffic": {
                            unit: [
                                dict(
                                    rx=10,
                                    tx=4,
                                    date=dict(
                                        year=now.year, month=now.month, day=now.day
                                    ),
                                )
                            ]
                        },
                    }
                ]
            }
        )

    monkeypatch.setattr(ctl, "run", counters)
    assert ctl.network()["day"] == 14 and ctl.network()["month"] == 14


def test_emergency(home, monkeypatch):
    calls = []
    monkeypatch.setattr(ctl, "command", lambda *a: calls.append(a))
    previous = ctl.generation
    ctl.offline("emergency")
    with pytest.raises(HTTPException):
        ctl.online("quick", 5, previous)
    assert calls == [("tunnel", "stop"), ("gateway", "stop"), ("files", "stop")]
    assert not c.lease()


def test_broker_socket(monkeypatch):
    import socket

    calls = []
    monkeypatch.setattr(broker.subprocess, "run", lambda *a, **kw: calls.append(a))
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"files start")
        left.sendall(b" extra")
        left.shutdown(socket.SHUT_WR)
        broker.handle(right)
        assert left.recv(32) == b"denied" and not calls


@pytest.mark.parametrize("mode", ["quick", "named"])
def test_lifecycle_order(home, monkeypatch, mode):
    import json
    from contextlib import nullcontext

    calls = []
    db.put("owned", {"ready": True, "hostname": "test.example.org"})
    monkeypatch.setattr(c, "status", home / "url")
    c.status.write_text("https://temporary-demo.trycloudflare.com")
    monkeypatch.setattr(ctl, "ready", lambda _: True)
    monkeypatch.setattr(ctl.socket, "create_connection", lambda *args: nullcontext())
    monkeypatch.setattr(ctl, "command", lambda *args: calls.append(args))
    ctl.online(mode, 1, ctl.generation)
    assert calls == [
        ("tunnel", "stop"),
        ("files", "start"),
        ("gateway", "start"),
        ("tunnel", "start"),
    ]
    assert ctl.tunnel()["url"] == (
        "https://test.example.org" if mode == "named" else c.status.read_text()
    )
    data = json.loads(c.gate.read_text())
    data["heartbeat"] = 0
    c.gate.write_text(json.dumps(data))
    ctl.tick()
    assert (
        not c.lease() and db.get("intent") is None and calls[-1] == ("tunnel", "stop")
    )
    ctl.offline("eco")
    assert calls[-3:] == [("tunnel", "stop"), ("gateway", "stop"), ("files", "stop")]


def test_partial_start(home, monkeypatch):
    log = []

    def fail(unit, action):
        log.append((unit, action))
        if unit == "gateway":
            raise OSError()

    monkeypatch.setattr(ctl, "command", fail)
    with pytest.raises(OSError):
        ctl.online("quick", 1, ctl.generation)
    assert log[-1] == ("tunnel", "stop") and ("tunnel", "start") not in log
    assert db.get("intent") is None and not c.lease()


def test_public_confirmation(home, monkeypatch):
    monkeypatch.setattr(c, "local", True)
    data = {"id": db.nonce(), "until": db.now() + 60, "mode": "quick"}
    ctl.renew(data)
    assert not c.verified(data)
    monkeypatch.setattr(ctl.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        ctl.httpx,
        "get",
        lambda *a, **k: httpx.Response(404, headers={"X-OC-Window": "wrong"}),
    )
    with pytest.raises(HTTPException):
        ctl.verify_public("https://example-check.trycloudflare.com", data)
    assert not c.verified(data)
    monkeypatch.setattr(
        ctl.httpx,
        "get",
        lambda *a, **k: httpx.Response(
            404, headers={"X-OC-Window": db.digest(data["id"])}
        ),
    )
    ctl.verify_public("https://example-check.trycloudflare.com", data)
    assert c.verified(data)
    assert not c.verified({"id": db.nonce()})
    ctl.close()
    assert not c.verified(data) and not c.lease()


def test_named_public_confirmation(home, monkeypatch):
    monkeypatch.setattr(c, "local", True)
    db.put("owned", {"ready": True, "hostname": "files.example.org"})
    data = {"id": db.nonce(), "until": db.now() + 60, "mode": "named"}
    ctl.renew(data)
    monkeypatch.setattr(ctl.time, "sleep", lambda seconds: None)
    seen = []
    def get(url, **kw):
        seen.append(url)
        assert kw["follow_redirects"] is False
        return httpx.Response(404, headers={"X-OC-Window": db.digest(data["id"])})
    monkeypatch.setattr(ctl.httpx, "get", get)
    with pytest.raises(HTTPException):
        ctl.verify_public("https://wrong.example.org", data)
    assert not seen
    ctl.verify_public("https://files.example.org", data)
    assert seen == ["https://files.example.org/"] and c.verified(data)
    ctl.close()
    assert not c.verified(data)


def test_long_private_socket_path(home, monkeypatch):
    import events
    long = home / ('a' * 90) / ('b' * 90)
    long.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(c, 'run', long)
    with events.listen() as sock:
        events.emit(True, 'upload', 17)
        assert b'public upload 17' in sock.recv(128)
    assert not (long / 'events').exists()


def test_storage_choice_private_new_folder(home, monkeypatch):
    import storage_choice
    parent = home / 'disk'
    parent.mkdir(mode=0o700)
    root = storage_choice.new_root(parent, home / 'app')
    assert root.name == 'Oliseyenum Cloud' and root.stat().st_mode & 0o777 == 0o700
    with pytest.raises(HTTPException):
        storage_choice.new_root(parent, home / 'app')
    with pytest.raises(HTTPException):
        storage_choice.new_root(parent, home)
    monkeypatch.setattr(c, 'local', True)
    with pytest.raises(HTTPException):
        storage_choice.change('incorrect setup proof')


def test_unlimited_lease(home, monkeypatch):
    calls = []
    monkeypatch.setattr(ctl, "command", lambda *a: calls.append(a))
    monkeypatch.setattr(ctl, "network", lambda: {})
    intent = dict(id=db.nonce(), until=0, mode="named")
    db.put("intent", intent)
    ctl.renew(intent)
    assert c.lease()["until"] == 0
    ctl.tick()
    assert c.lease() and not calls
    c.atomic(c.gate, json.dumps(dict(intent, heartbeat=db.now() - 1)))
    assert not c.lease()
    ctl.tick()
    assert not db.get("intent") and calls == [("tunnel", "stop")]
    assert app.Schedule(minutes=0).minutes == 0
