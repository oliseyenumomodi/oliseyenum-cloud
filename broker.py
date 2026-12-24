"""Root-only socket activation. No imports from writable state."""

import socket
import subprocess

units = {
    "files": "oc-files.service",
    "gateway": "oc-gateway.service",
    "tunnel": "oc-tunnel.service",
}
commands = {
    f"{k} {a}".encode(): ["/usr/bin/systemctl", a, v]
    for k, v in units.items()
    for a in ("start", "stop", "restart", "enable", "disable")
    if k != "tunnel" or a in ("start", "stop")
}


def handle(conn):
    conn.settimeout(35)
    data = bytearray()
    while len(data) < 64:
        part = conn.recv(64)
        if not part:
            break
        data.extend(part)
    cmd = commands.get(bytes(data))
    if (
        cmd
        and subprocess.run(
            cmd, timeout=30, env={"LANG": "C"}, capture_output=True
        ).returncode
        == 0
    ):
        conn.sendall(b"ok")
    else:
        conn.sendall(b"denied")


if __name__ == "__main__":
    s = socket.socket(fileno=3)
    while True:
        with s.accept()[0] as conn:
            try:
                handle(conn)
            except (OSError, subprocess.TimeoutExpired):
                pass
