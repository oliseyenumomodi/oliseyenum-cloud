import fcntl
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import time
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException

import config as c

ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)


@contextmanager
def authlock():
    with (c.state / "auth.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def now():
    return int(time.time())


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def nonce():
    return secrets.token_urlsafe(32)


@contextmanager
def db():
    con = sqlite3.connect(c.state / "cloud.sqlite", timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        with con:
            yield con
    finally:
        con.close()


def init():
    os.umask(0o077)
    with db() as d:
        if d.execute("pragma user_version").fetchone()[0] > 1:
            raise RuntimeError("Unsupported schema")
        d.executescript("""
  BEGIN IMMEDIATE;
  CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY CHECK(id=1),password_hash TEXT,created INTEGER);
  CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,created INTEGER,seen INTEGER);
  CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
  CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,ts INTEGER,action TEXT,result TEXT,request_id TEXT);
  CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,ts INTEGER,operation TEXT,status TEXT);
  CREATE TABLE IF NOT EXISTS transfer_events(id TEXT PRIMARY KEY,ts INTEGER,channel TEXT,direction TEXT,size INTEGER);
  CREATE TABLE IF NOT EXISTS metrics(ts INTEGER PRIMARY KEY,data TEXT);
  CREATE TABLE IF NOT EXISTS backups(id TEXT PRIMARY KEY,ts INTEGER,data TEXT,checksum TEXT);
  PRAGMA user_version=1;
  COMMIT;
  """)


def rows(sql, *args):
    with db() as d:
        return [dict(x) for x in d.execute(sql, args)]


def execute(sql, *args):
    with db() as d:
        return d.execute(sql, args).rowcount


def get(k, default=None):
    r = rows("select v from settings where k=?", k)
    return json.loads(r[0]["v"]) if r else default


def put(k, v, d=None):
    (d.execute if d else lambda sql, args: execute(sql, *args))(
        "insert or replace into settings values(?,?)", (k, json.dumps(v))
    )


def audit(action, result="ok", rid="system"):
    execute(
        "insert into audit(ts,action,result,request_id) values(?,?,?,?)",
        now(),
        action,
        str(result),
        rid,
    )
    execute("delete from audit where id<=(select max(id)-5000 from audit)")


def strong(p):
    # Length and a small common-password denylist, rather than composition
    # requirements. Ordinary words, spaces, repeated letters and digits work.
    low = p.strip().casefold()
    common = {
        "password", "password1", "password123", "12345678", "123456789",
        "1234567890", "0123456789", "qwerty123", "qwertyuiop", "qwerty12345",
        "letmein123", "iloveyou", "welcome123", "oliseyenum", "admin123",
        "abcdefgh", "abc12345",
    }
    repeated = any(len(low) % n == 0 and low == low[:n] * (len(low) // n)
                   for n in (1, 2) if low)
    if len(p.strip()) < 8 or len(p) > 256 or low in common or repeated:
        raise HTTPException(422, "Use at least 8 characters and avoid common or easily guessed passwords")
    return ph.hash(p)


def verify(encoded, p):
    try:
        return ph.verify(encoded, p)
    except VerificationError:
        return False


def bootstrap_token():
    if rows("select id from admins"):
        raise RuntimeError("Already configured")
    t = nonce()
    put("proof", [digest(t), now() + 900])
    return t


def throttle():
    count, until = get("fail", [0, 0])
    if now() < until:
        raise HTTPException(429, "Wait before retrying")
    put(
        "fail",
        [count + 1, now() + (min(300, 2 ** min(9, count - 3)) if count >= 4 else 0)],
    )


def login(password, proof=None, settings=None):
    with authlock():
        throttle()
        a = rows("select * from admins")
        if proof is not None:
            if a:
                raise HTTPException(409, "Already configured")
            hashed, until = get("proof", ["", 0])
            if now() >= until or not hmac.compare_digest(hashed, digest(proof)):
                raise HTTPException(401, "Invalid or expired proof")
            encoded = strong(password)
            with db() as d:
                d.execute("insert into admins values(1,?,?)", (encoded, now()))
                put("settings", settings, d)
                d.execute("delete from settings where k='proof'")
        else:
            if not a or not verify(a[0]["password_hash"], password):
                raise HTTPException(401, "Invalid credentials")
            if ph.check_needs_rehash(a[0]["password_hash"]):
                execute("update admins set password_hash=?", ph.hash(password))
        put("fail", [0, 0])
        sid = nonce()
        with db() as d:
            d.execute("delete from sessions")
            d.execute("insert into sessions values(?,?,?)", (digest(sid), now(), now()))
        return sid


def valid(sid):
    return bool(
        sid
        and execute(
            "update sessions set seen=? where id=? and seen>? and created>?",
            now(),
            digest(sid),
            now() - 1800,
            now() - 43200,
        )
    )


def change(p, old=None):
    with authlock():
        if old is not None:
            throttle()
            if not verify(rows("select * from admins")[0]["password_hash"], old):
                raise HTTPException(401, "Invalid credentials")
        encoded = strong(p)
        with db() as d:
            if not d.execute("update admins set password_hash=?", (encoded,)).rowcount:
                raise RuntimeError("Bootstrap first")
            d.execute("delete from sessions")
            put("fail", [0, 0], d)
        audit("password reset")


if __name__ == "__main__":
    init()
    if sys.argv[1:] == ["bootstrap"] and sys.stdout.isatty():
        print(bootstrap_token())
    elif sys.argv[1:] == ["reset"] and sys.stdin.isatty():
        p = getpass.getpass("New passphrase: ")
        if p != getpass.getpass("Repeat: "):
            sys.exit("Mismatch")
        change(p)
    else:
        sys.exit("Use bootstrap or reset on a terminal")
