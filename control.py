import datetime
import json
import shutil
import socket
import subprocess
import threading
import time

import httpx
import psutil
from fastapi import HTTPException

import broker
import config as c
import store as db
from connector import quick

lock = threading.Lock()
lifecycle = threading.RLock()
samples = {}
generation = 0


def run(args):
    return subprocess.run(
        args, timeout=4, capture_output=True, text=True, check=True
    ).stdout


def services():
    if c.local:
        import local_runtime

        return local_runtime.services()
    result = {}
    for k, name in broker.units.items():
        try:
            raw = run(
                [
                    "/usr/bin/systemctl",
                    "show",
                    name,
                    "-p",
                    "ActiveState,UnitFileState,MemoryCurrent",
                ]
            )
            v = dict(line.split("=", 1) for line in raw.splitlines())
            mem = v.get("MemoryCurrent", "")
            result[k] = {
                "running": v["ActiveState"],
                "boot": v.get("UnitFileState", "static"),
                "memory": int(mem) if mem.isdigit() else None,
            }
        except (KeyError, OSError, subprocess.SubprocessError):
            result[k] = {"running": "unknown", "boot": "unknown", "memory": None}
    return result


def command(unit, action):
    if c.local:
        import local_runtime

        return local_runtime.command(unit, action)
    msg = f"{unit} {action}".encode()
    if msg not in broker.commands:
        raise HTTPException(422, "Unsupported service operation")
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(36)
        s.connect("/run/oc-broker.sock")
        s.sendall(msg)
        s.shutdown(socket.SHUT_WR)
        if s.recv(32) != b"ok":
            raise HTTPException(503, "Service operation failed")


def ready(url):
    try:
        transport = httpx.HTTPTransport(
            local_address="127.0.0.2" if url.startswith("http://127.0.0.2:") else None
        )
        with httpx.Client(transport=transport, timeout=1, trust_env=False) as h:
            return h.get(url).is_success
    except httpx.HTTPError:
        return False


def verify_public(url, intent):
    if intent.get("mode") == "named":
        owned = db.get("owned") or {}
        if not owned.get("ready") or url != "https://" + owned.get("hostname", ""):
            raise HTTPException(503, "Unexpected custom domain")
    elif quick(url) != url:
        raise HTTPException(503, "Invalid temporary URL")
    for _ in range(16):
        if c.lease().get("id") != intent["id"]:
            raise HTTPException(409, "Window closed")
        try:
            r = httpx.get(url + "/", trust_env=False, follow_redirects=False, timeout=4)
            if r.status_code == 404 and r.headers.get("x-oc-window") == db.digest(
                intent["id"]
            ):
                with lifecycle:
                    if c.lease().get("id") != intent["id"]:
                        raise HTTPException(409, "Window closed")
                    c.atomic(c.run / "confirmed", intent["id"])
                return
        except httpx.HTTPError:
            pass
        time.sleep(5)
    raise HTTPException(
        503, "Public address not reachable. Check DNS or retry later. Sharing closed."
    )


def tunnel(probing=False):
    data = c.lease()
    owned = db.get("owned")
    url = None
    if data:
        if data["mode"] == "named" and owned:
            url = "https://" + owned["hostname"]
        else:
            try:
                url = quick(c.status.read_text())
            except OSError:
                pass
    healthy = bool(data and ready(f"http://127.0.0.2:{c.metrics}/ready"))
    if c.local and not probing and not c.verified(data):
        healthy = False
    return dict(
        mode=data.get("mode", "private"),
        until=data.get("until"),
        url=url if healthy else None,
        connected=healthy,
        owned=owned,
        storage=ready(c.api.split("/api")[0] + "/healthz"),
    )


def job(label, fn):
    if not lock.acquire(False):
        raise HTTPException(409, "Another operation is running")
    jid = db.nonce()

    def worker():
        status = "complete"
        try:
            fn()
        except HTTPException as e:
            status = "failed: " + e.detail
        except Exception as e:
            status = "failed: " + type(e).__name__
        finally:
            lock.release()
            db.execute("update jobs set status=? where id=?", status, jid)
            db.audit(label, status, jid)

    try:
        db.execute("insert into jobs values(?,?,?,?)", jid, db.now(), label, "running")
        threading.Thread(target=worker, daemon=True).start()
    except Exception:
        lock.release()
        raise
    return {"id": jid}


def network():
    iface = db.get("settings", {}).get("interface")
    counters = psutil.net_io_counters(pernic=True, nowrap=False).get(iface)
    result = dict(interface=iface, rx=None, tx=None, day=None, month=None)
    if not counters:
        return result
    t = time.monotonic()
    last = samples.get(iface)
    if not last or t - last[0] >= 1:
        samples[iface] = (t, counters)
        if last:
            for name, attr in (("rx", "bytes_recv"), ("tx", "bytes_sent")):
                delta = getattr(counters, attr) - getattr(last[1], attr)
                result[name] = round(delta / (t - last[0])) if delta >= 0 else None
        samples[("rates", iface)] = (result["rx"], result["tx"])
    else:
        result["rx"], result["tx"] = samples.get(("rates", iface), (None, None))
    date = datetime.date.today()
    for period in ("day", "month"):
        try:
            item = json.loads(
                run(["/usr/bin/vnstat", "-i", iface, "--json", period[0], "1"])
            )["interfaces"][0]
            row = item["traffic"][period][-1]
            if item["name"] == iface and all(
                row["date"][part] == getattr(date, part)
                for part in (
                    ["month", "year", "day"] if period == "day" else ["month", "year"]
                )
            ):
                result[period] = int(row["rx"]) + int(row["tx"])
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            subprocess.SubprocessError,
        ):
            pass
    return result


def budget_state(net):
    b = db.get("budget", {})
    if not b.get("limit"):
        return "disabled"
    used = net.get(b["period"])
    return "unknown" if used is None else "exceeded" if used >= b["limit"] else "within"


def blocked(net):
    return db.get("budget", {}).get("action") == "offline" and budget_state(net) in (
        "unknown",
        "exceeded",
    )


def snapshot():
    net = network()
    return dict(
        cpu=psutil.cpu_percent(interval=0.15),
        ram=psutil.virtual_memory().percent,
        disk=shutil.disk_usage(c.storage if c.storage.exists() else c.state)._asdict(),
        uptime=db.now() - int(psutil.boot_time()),
        network=net,
        budget=budget_state(net),
        services=services(),
        tunnel=tunnel(),
    )


def close():
    global generation
    with lifecycle:
        generation += 1
        c.gate.unlink(missing_ok=True)
        if c.local:
            (c.run / "confirmed").unlink(missing_ok=True)
        db.put("intent", None)


def offline(mode="private"):
    close()
    failures = []
    for k in (
        ["tunnel", "gateway", "files"]
        if mode in ("eco", "emergency")
        else (["tunnel", "gateway"] if c.local else ["tunnel"])
    ):
        try:
            command(k, "stop")
        except Exception:
            failures.append(k)
    if failures:
        raise HTTPException(503, "Check units " + ", ".join(failures))


def renew(intent):
    c.atomic(c.gate, json.dumps(dict(intent, heartbeat=db.now() + 15)), 0o644)


def online(mode, minutes, expected):
    if mode == "named" and not (db.get("owned") or {}).get("ready"):
        raise HTTPException(409, "Provision a named tunnel first")
    if blocked(network()):
        raise HTTPException(409, "Network budget prevents sharing")
    with lifecycle:
        if expected != generation:
            raise HTTPException(409, "Cancelled")
        if db.get("intent"):
            raise HTTPException(409, "Go private first")
        intent = dict(id=db.nonce(), mode=mode, until=db.now() + 60 * minutes if minutes else 0)
        db.put("intent", intent)
    try:
        command("tunnel", "stop")
        for k in ("files", "gateway"):
            if expected != generation:
                raise HTTPException(409, "Cancelled")
            command(k, "start")
        for _ in range(20):
            if ready(c.api.split("/api")[0] + "/healthz"):
                try:
                    with socket.create_connection(("127.0.0.2", c.public), 1):
                        pass
                    break
                except OSError:
                    pass
            time.sleep(0.5)
        else:
            raise HTTPException(503, "Storage unavailable")
        with lifecycle:
            if db.get("intent") != intent:
                raise HTTPException(409, "Cancelled")
            renew(intent)
        command("tunnel", "start")
        for _ in range(30):
            if not c.lease():
                raise HTTPException(409, "Lease closed")
            if c.local:
                import local_runtime

                if not local_runtime.sharing_alive():
                    raise HTTPException(503, "Cloudflare Tunnel failed to connect")
            url = (tunnel(probing=True) if c.local else tunnel())["url"]
            if url:
                if c.local:
                    for _ in range(12):
                        if not c.lease():
                            raise HTTPException(409, "Window closed")
                        time.sleep(1)
                    verify_public(url, intent)
                return
            time.sleep(1)
        raise HTTPException(503, "Connector did not become ready")
    except Exception:
        offline()
        raise


def tick():
    with lifecycle:
        intent = db.get("intent")
        if not intent:
            return
        failed = False
        if c.local and c.gate.exists() and not lock.locked():
            import local_runtime

            failed = not local_runtime.sharing_alive()
        if (
            failed
            or (intent["until"] != 0 and intent["until"] <= db.now())
            or blocked(network())
            or (c.gate.exists() and not c.lease())
        ):
            close()
            db.audit("automatic offline")
            command("tunnel", "stop")
            if c.local:
                command("gateway", "stop")
        elif c.gate.exists():
            renew(intent)


def monitor(stop):
    n = 0
    while not stop.wait(3):
        try:
            tick()
            if n % 10 == 0:
                db.execute(
                    "insert or replace into metrics values(?,?)",
                    db.now(),
                    json.dumps(snapshot()),
                )
                db.execute("delete from metrics where ts<?", db.now() - 604800)
                db.execute("delete from jobs where ts<?", db.now() - 604800)
                db.execute("delete from transfer_events where ts<?", db.now() - 604800)
            n += 1
        except Exception as e:
            db.audit("monitor", type(e).__name__)
