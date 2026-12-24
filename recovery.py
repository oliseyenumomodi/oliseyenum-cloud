"""Optional offline credential recovery for the same storage database and tunnel."""

import getpass
import json
import os
import secrets
import sys

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

import config as c
import store as db

magic = b"OC-KEYS-1"


def derive(password, salt):
    return Argon2id(
        salt=salt, length=32, iterations=3, lanes=1, memory_cost=65536
    ).derive(password.encode())


def seal(password, raw):
    salt = secrets.token_bytes(16)
    iv = secrets.token_bytes(12)
    return magic + salt + iv + AESGCM(derive(password, salt)).encrypt(iv, raw, magic)


def unseal(password, blob):
    if not blob.startswith(magic) or not 54 <= len(blob) <= 32768:
        raise ValueError("Invalid archive")
    return AESGCM(derive(password, blob[9:25])).decrypt(blob[25:37], blob[37:], magic)


def save(password):
    archive = c.state / "recovery.enc"
    if archive.exists():
        raise ValueError("Move the previous archive first")
    obj = db.get("owned") or {}
    payload = {
        "vault": (c.state / "vault.key").read_text(),
        "id": obj.get("tunnel"),
        "connector": c.connector.read_text() if obj.get("ready") else None,
    }
    data = seal(password, json.dumps(payload).encode())
    with archive.open("xb") as f:
        f.write(data)


def restore(password):
    archive = c.state / "recovery.enc"
    with archive.open("rb") as f:
        data = json.loads(unseal(password, f.read(32769)))
    if data["id"] != (db.get("owned") or {}).get("tunnel"):
        raise ValueError("Tunnel mismatch")
    if data["connector"]:
        c.atomic(c.connector, data["connector"], 0o640)
    c.atomic(c.state / "vault.key", data["vault"])
    db.execute("delete from sessions")
    db.audit("credential recovery")


if __name__ == "__main__":
    os.umask(0o077)
    if not sys.stdin.isatty() or c.lease():
        sys.exit("Use an offline terminal")
    secret = getpass.getpass("Independent archive passphrase: ")
    try:
        if sys.argv[1:] == ["save"]:
            if len(secret) < 20 or secret != getpass.getpass("Repeat: "):
                sys.exit("Need 20+ characters and matching entries")
            save(secret)
        elif (
            sys.argv[1:] == ["restore"]
            and input("Replace credentials? Type RESTORE: ") == "RESTORE"
        ):
            restore(secret)
        else:
            sys.exit("Cancelled")
    except (InvalidTag, ValueError, KeyError):
        sys.exit(
            "Cannot process archive. Check passphrase, existing file and tunnel ID."
        )
