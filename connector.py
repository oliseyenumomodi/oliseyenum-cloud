import json
import os
import re
import subprocess
import threading
import time

import config as c


def quick(line):
    m = re.search(
        r"(?<!\S)https://[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com(?=\s|$)", line
    )
    return m.group() if m else None


def consume(proc):
    for line in proc.stdout:
        for label in (
            "failed to request quick tunnel",
            "timeout",
            "no such host",
            "connection refused",
            "certificate",
            "failed to dial",
            "failed to serve",
            "error parsing",
            "unknown flag",
            "incorrect usage",
            "rate limit",
            "unable to reach",
            "failed to unmarshal",
            "failed to resolve",
            "403 forbidden",
            "too many requests",
            "context deadline exceeded",
        ):
            if label in line.lower():
                c.atomic(c.status.parent / "connector-error", label, 0o600)
                break
        url = quick(line)
        if url:
            c.atomic(c.status, url, 0o644)


def main():
    c.status.unlink(missing_ok=True)
    (c.status.parent / "connector-error").unlink(missing_ok=True)
    data = c.lease()
    if not data:
        return
    if data["mode"] not in ("quick", "named"):
        return 1
    isolated = c.status.parent / "quick-only.yaml"
    if data["mode"] == "quick":
        c.atomic(isolated, "{}\n")
    cmd = [
        "/usr/local/bin/cloudflared",
        "tunnel",
        "--no-autoupdate",
        "--metrics",
        f"127.0.0.2:{c.metrics}",
    ]
    if data["mode"] == "quick":
        cmd += ["--config", str(isolated), "--protocol", "http2", "--url", c.target]
    elif c.local:
        import provider
        import store as db

        owned = db.get("owned") or {}
        if not owned.get("ready") or not c.connector.is_file():
            return 1
        tunnel = provider.require(owned["tunnel"], provider.uuid)
        host = provider.require(owned["hostname"], r"[a-z0-9.-]{3,253}")
        cfg = c.status.parent / "named-only.json"
        c.atomic(cfg, json.dumps({"tunnel": tunnel, "credentials-file": str(c.connector), "ingress": [{"hostname": host, "service": c.target}, {"service": "http_status:404"}]}), 0o600)
        cmd += ["--config", str(cfg), "--protocol", "http2", "run", tunnel]
    else:
        cmd += ["run", "--token-file", str(c.connector)]
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={"HOME": str(c.status.parent)},
        cwd=c.status.parent,
    )
    threading.Thread(target=consume, args=(p,), daemon=True).start()
    while p.poll() is None:
        if c.lease().get("id") != data["id"]:
            p.terminate()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
            break
        time.sleep(0.5)
    c.status.unlink(missing_ok=True)
    return p.wait()


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
