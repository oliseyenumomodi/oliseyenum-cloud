import json
import os
import secrets
import time
from pathlib import Path

state = Path(os.getenv("OC_STATE", "/var/lib/oliseyenum-cloud"))
run = Path(os.getenv("OC_RUN", "/run/oc-admin"))
storage = Path(os.getenv("OC_STORAGE", "/srv/oliseyenum-cloud/shared"))
admin = int(os.getenv("OC_ADMIN", "9091"))
public = int(os.getenv("OC_PUBLIC", "9092"))
files = int(os.getenv("OC_FILES", "9093"))
metrics = int(os.getenv("OC_METRICS", "9094"))
local = os.getenv("OC_LOCAL") == "1"
admin_host = "127.0.0.3" if local else "127.0.0.1"
origin = f"http://{admin_host}:{admin}"
target = f"http://127.0.0.2:{public}"
api = f"http://127.0.0.1:{files}/api/v2"
gate = run / "lease"


def atomic(path, value, mode=0o600):
    tmp = path.with_name(secrets.token_hex(16))
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "w") as f:
        os.fchmod(f.fileno(), mode)
        f.write(value)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def lease():
    try:
        data = json.loads(gate.read_text())
        now = time.time()
        until = data["until"]
        if now < data["heartbeat"] and (until == 0 or now < until):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


connector = Path(os.getenv("OC_CONNECTOR", "/var/lib/oc-link")) / "connector.token"
status = Path(os.getenv("OC_STATUS", "/run/oc-tunnel")) / "url"


def verified(data):
    if not local:
        return True
    try:
        return bool(data.get("id")) and (run / "confirmed").read_text() == data["id"]
    except OSError:
        return False
