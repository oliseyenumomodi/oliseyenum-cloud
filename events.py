"""Best-effort local transfer accounting. No paths or client identity on the wire."""

import grp
import os
import re
import secrets
import socket
from contextlib import contextmanager

import config as c
import store as db


@contextmanager
def event_address():
    path = c.run / "events"
    # Linux pathname sockets limit their sockaddr length to 108 bytes. Resolve
    # long private directories through an open directory FD instead of moving
    # the socket to a publicly writable path or an unprotected abstract socket.
    if len(os.fsencode(path)) < 100:
        yield str(path)
    else:
        fd = os.open(c.run, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield f"/proc/self/fd/{fd}/events"
        finally:
            os.close(fd)


def emit(public, direction, size):
    msg = f"{secrets.token_hex(16)} {'public' if public else 'local'} {direction} {size}".encode()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            with event_address() as addr:
                s.sendto(msg, addr)
    except OSError:
        return


@contextmanager
def listen():
    path = c.run / "events"
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        with event_address() as addr:
            s.bind(addr)
        if c.run.as_posix() == "/run/oc-admin":
            os.chown(path, -1, grp.getgrnam("oc-gateway").gr_gid)
        path.chmod(0o660)
        s.settimeout(0.5)
        try:
            yield s
        finally:
            path.unlink(missing_ok=True)


def record(msg):
    match = re.fullmatch(
        rb"([a-f0-9]{32}) (public|local) (upload|download) ([0-9]{1,15})", msg
    )
    if match:
        uid, channel, direction, size = [v.decode() for v in match.groups()]
        db.execute(
            "insert or ignore into transfer_events values(?,?,?,?,?)",
            uid,
            db.now(),
            channel,
            direction,
            int(size),
        )


def collect(sock, stop):
    while not stop.is_set():
        try:
            record(sock.recv(128))
        except TimeoutError:
            continue
