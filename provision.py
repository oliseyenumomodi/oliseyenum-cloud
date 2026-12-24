"""Run once as the isolated storage identity in an empty private data directory."""

import json
import secrets
import shutil
import subprocess
import time
from pathlib import Path

import httpx

import config as c


def configure(folder):
    def binding(port):
        return {"address": "127.0.0.1", "port": port}

    config = {
        "sftpd": {"bindings": [binding(0)]},
        "ftpd": {"bindings": [binding(0)]},
        "webdavd": {"bindings": [binding(0)]},
        "telemetry": binding(0),
        "httpd": {
            "bindings": [
                dict(
                    binding(c.files),
                    enable_web_admin=False,
                    enable_web_client=False,
                    enable_rest_api=True,
                    render_openapi=False,
                )
            ],
            "templates_path": "/usr/share/sftpgo/templates",
            "static_files_path": "/usr/share/sftpgo/static",
            "openapi_path": "/usr/share/sftpgo/openapi",
        },
        "data_provider": {
            "driver": "sqlite",
            "name": str(folder / "data.db"),
            "create_default_admin": True,
        },
        "common": {"upload_mode": 1},
    }
    path = folder / "sftpgo.json"
    with path.open("x") as f:
        json.dump(config, f)
    return path


def seed(folder, out):
    password = secrets.token_urlsafe(40)
    path = configure(folder)
    env = {
        "HOME": str(folder),
        "SFTPGO_DEFAULT_ADMIN_USERNAME": "seed",
        "SFTPGO_DEFAULT_ADMIN_PASSWORD": password,
    }
    p = subprocess.Popen(
        [
            shutil.which("sftpgo"),
            "serve",
            "-c",
            str(folder),
            "--config-file",
            str(path),
            "--log-file-path",
            "",
        ],
        cwd=folder,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(base_url=c.api + "/", trust_env=False) as h:
            for _ in range(100):
                if p.poll() is not None:
                    raise RuntimeError("Storage process exited")
                try:
                    if h.get(c.api.split("/api")[0] + "/healthz").is_success:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Storage did not start")
            token = (
                h.get("token", auth=("seed", password))
                .raise_for_status()
                .json()["access_token"]
            )
            h.headers["Authorization"] = "Bearer " + token
            user = {
                "username": "vault",
                "status": 1,
                "home_dir": str(c.storage),
                "password": secrets.token_urlsafe(40),
                "permissions": {"/": ["list", "download", "upload", "create_dirs"]},
                "filters": {
                    "allow_api_key_auth": True,
                    "max_upload_file_size": 100000000,
                },
                "quota_size": 10737418240,
                "quota_files": 10000,
            }
            h.post("users", json=user).raise_for_status()
            key = (
                h.post("apikeys", json={"name": "console", "scope": 2, "user": "vault"})
                .raise_for_status()
                .json()
            )
            h.get(
                "user/dirs",
                params={"path": "/"},
                headers={"Authorization": "", "X-SFTPGO-API-KEY": key["key"]},
            ).raise_for_status()
            c.atomic(out, key["key"])
    finally:
        p.terminate()
        p.wait(timeout=20)


if __name__ == "__main__":
    seed(Path.cwd(), Path.cwd() / "vault.key")
