"""Unprivileged edition. Manage only child processes started by this instance."""

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import psutil
from fastapi import HTTPException

import config as c

lock = threading.RLock()
child = None
children = {}


def sharing_alive():
    return alive() and all(
        k in children and children[k].poll() is None for k in ("gateway", "tunnel")
    )


def stop_process(proc):
    if proc is None or proc.poll() is not None:
        return
    # The connector sees lease removal and stops its own child first.
    if proc is children.get("tunnel"):
        try:
            proc.wait(5)
            return
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(proc.pid, 15)
    except ProcessLookupError:
        return
    try:
        proc.wait(4)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, 9)
        proc.wait(3)


def share_process(unit, action):
    if action == "stop":
        stop_process(children.get(unit))
        children.pop(unit, None)
        return
    if action != "start" or not alive():
        raise HTTPException(409, "Start local storage first")
    if unit in children and children[unit].poll() is None:
        return
    base = Path(__file__).resolve().parent
    options = dict(
        cwd=base,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env={
            **{k: v for k, v in os.environ.items() if k.startswith("OC_")},
            "PATH": "/usr/bin:/bin",
            "HOME": str(c.run),
        },
    )
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.2", c.public if unit == "gateway" else c.metrics))
        if unit == "gateway":
            sock.listen(64)
            fd = sock.fileno()
            children[unit] = subprocess.Popen(
                [sys.executable, "serve.py", "gateway", str(fd)],
                pass_fds=(fd,),
                **options,
            )
        else:
            if (
                c.lease().get("mode") not in ("quick", "named")
                or "gateway" not in children
                or children["gateway"].poll() is not None
            ):
                raise HTTPException(409, "Missing public sharing window")
            c.status.unlink(missing_ok=True)
            sock.close()
            children[unit] = subprocess.Popen(
                [sys.executable, "connector.py"], **options
            )
    if unit == "gateway":
        with httpx.Client(trust_env=False, timeout=1) as h:
            for _ in range(30):
                if children[unit].poll() is not None:
                    break
                try:
                    if h.get(c.target + "/").status_code == 404:
                        return
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
        raise HTTPException(503, "Recipient service failed to start")


def alive():
    return child is not None and child.poll() is None


def services():
    with lock:
        try:
            mem = psutil.Process(child.pid).memory_info().rss if alive() else None
        except psutil.Error:
            mem = None
        result = {
            "files": {
                "running": "active" if alive() else "inactive",
                "boot": "desktop login"
                if (
                    Path.home() / ".config/autostart/oliseyenum-cloud-alpha.desktop"
                ).is_file()
                else "manual",
                "memory": mem,
            }
        }

        for k in ("gateway", "tunnel"):
            proc = children.get(k)
            up = proc is not None and proc.poll() is None
            result[k] = {
                "running": "active" if up else "inactive",
                "boot": "manual",
                "memory": None,
            }
        return result


def command(unit, action):
    if unit in ("gateway", "tunnel"):
        with lock:
            return share_process(unit, action)
    global child
    if unit != "files" or action not in ("start", "stop", "restart"):
        raise HTTPException(409, "Only local storage is available in this installation")
    with lock:
        if action in ("stop", "restart") and alive():
            child.terminate()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(5)
        if action == "stop" or alive():
            return
        folder = c.state.parent / "vault"
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", c.files))
        child = subprocess.Popen(
            [
                "/usr/bin/sftpgo",
                "serve",
                "-c",
                str(folder),
                "--config-file",
                str(folder / "sftpgo.json"),
                "-l",
                "",
            ],
            cwd=folder,
            env={"HOME": str(folder)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(trust_env=False, timeout=1) as h:
                for _ in range(100):
                    if not alive():
                        break
                    try:
                        if (
                            h.get(c.api.split("/api")[0] + "/healthz").is_success
                            and alive()
                        ):
                            return
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
            raise HTTPException(503, "Private storage failed its health check")
        except Exception:
            command("files", "stop")
            raise
