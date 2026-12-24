"""Disposable local integration. Only --live explicitly enables an external test."""

import io
import os
import socket
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import httpx


def free(ip):
    with socket.socket() as s:
        s.bind((ip, 0))
        return str(s.getsockname()[1])


def check(live=False):
    with tempfile.TemporaryDirectory() as name, tempfile.TemporaryDirectory() as disk:
        home = Path(name)
        for d in ("shared", "data", "run", "vault"):
            (home / d).mkdir(mode=0o700)
        os.environ.update(
            OC_LOCAL="1",
            OC_RUN=str(home / "run"),
            OC_STATE=str(home / "data"),
            OC_STORAGE=str(home / "shared"),
            OC_STATUS=str(home / "run"),
            OC_CONNECTOR=str(home / "data"),
            OC_FILES=free("127.0.0.1"),
            OC_PUBLIC=free("127.0.0.2"),
            OC_METRICS=free("127.0.0.2"),
        )
        import config as c
        import control as ctl
        import provision
        import store as db
        import transfers

        db.init()
        provision.seed(home / "vault", c.state / "vault.key")
        stop = threading.Event()
        monitor = threading.Thread(target=ctl.monitor, args=(stop,), daemon=True)
        monitor.start()
        try:
            ctl.command("files", "start")
            import storage_choice
            from unittest.mock import patch
            with patch.object(storage_choice, "pick_parent", return_value=Path(disk)):
                result = storage_choice.change(db.bootstrap_token())
            assert result["changed"] and c.storage == Path(disk) / storage_choice.FOLDER
            assert (c.state / "storage-root").read_text() == str(c.storage)
            print("First-run custom storage relocation verified", flush=True)
            folder = c.storage / "check"
            folder.mkdir()
            content = b"OLISEYENUM CLOUD temporary connectivity check.\n"
            (folder / "hello.txt").write_bytes(content)
            with httpx.Client(trust_env=False, headers=transfers.headers()) as user:
                r = user.post(
                    c.api + "/user/shares",
                    json={
                        "name": "Check",
                        "scope": 1,
                        "paths": ["/check"],
                        "expires_at": int(time.time() + 180) * 1000,
                        "max_tokens": 6,
                    },
                )
                assert r.is_success, r.status_code
                sid = user.get(c.api + "/user/shares").json()[0]["id"]

            def verify(base):
                with httpx.Client(trust_env=False, timeout=10) as h:
                    for route in ["/", "/api/v1/setup", "/web/admin", "/metrics"]:
                        r = h.get(base + route)
                        assert r.status_code == 404, (route, r.status_code)
                    r = h.get(base + "/s/" + sid)
                    assert r.is_success, r.status_code
                    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
                        files = [i for i in archive.infolist() if not i.is_dir()]
                        assert (
                            len(files) == 1
                            and files[0].filename.split("/")[-1] == "hello.txt"
                        )
                        assert archive.read(files[0]) == content

            ctl.command("gateway", "start")
            ctl.renew(dict(id=db.nonce(), mode="quick", until=db.now() + 15))
            with httpx.Client(trust_env=False) as probe:
                assert probe.get(c.target + "/s/" + sid).status_code == 404
                assert probe.get(c.target + "/").headers["x-oc-window"] == db.digest(
                    c.lease()["id"]
                )
            c.atomic(c.run / "confirmed", c.lease()["id"])
            verify(c.target)
            ctl.offline()
            print("Private gateway isolation and ZIP verified", flush=True)
            if live:
                ctl.online("quick", 2, ctl.generation)
                url = ctl.tunnel()["url"]
                assert url
                print("Connector ready", flush=True)
                verify(url)
                print(
                    "External ZIP bytes and rejected non-share routes verified",
                    flush=True,
                )
        finally:
            diag = c.run / "connector-error"
            if diag.exists():
                print("Connector diagnostics:", diag.read_text(), flush=True)
            stop.set()
            ctl.offline("eco")
            monitor.join(5)
            assert not c.lease()
            for ip, port in [
                ("127.0.0.2", c.public),
                ("127.0.0.2", c.metrics),
                ("127.0.0.1", c.files),
            ]:
                with socket.socket() as sock:
                    assert sock.connect_ex((ip, port)) != 0
            print("All test listeners closed", flush=True)


if __name__ == "__main__":
    check(sys.argv[1:] == ["--live"])
