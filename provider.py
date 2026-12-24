import base64
import hmac
import json
import re
import secrets

import httpx
from fastapi import HTTPException

import config as c
import store as db

hexid = r"[0-9a-f]{32}"
uuid = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


def require(value, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise HTTPException(422, "Invalid provider identifier or hostname")
    return value


def hostname(value, zone):
    require(value, r"[a-z0-9.-]{3,253}")
    if not value.endswith("." + zone) or any(
        not re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
        for part in value.split(".")
    ):
        raise HTTPException(422, "Use a subdomain in the selected zone")
    return value


class Cloud:
    def __init__(self, token, transport=None):
        self.token = require(token, r"[A-Za-z0-9._~+/-]{20,16384}={0,2}")
        self.transport = transport

    def api(self, method, path, **kw):
        with httpx.Client(
            base_url="https://api.cloudflare.com/client/v4/",
            headers={"Authorization": "Bearer " + self.token},
            timeout=12,
            trust_env=False,
            transport=self.transport,
        ) as h:
            r = h.request(method, path, **kw)
            if r.status_code in (401, 403):
                raise HTTPException(403, "Check token permissions")
            if method == "DELETE" and r.status_code == 404:
                return None
            if not r.is_success or not r.json().get("success"):
                raise HTTPException(502, "Provider refused request")
            return r.json()["result"]

    def zones(self):
        return [
            {"zone": x["id"], "name": x["name"]}
            for x in self.api(
                "GET", "zones", params={"status": "active", "per_page": 50}
            )
        ]

    def preview(self, zone, host):
        z = "zones/" + require(zone, hexid)
        data = self.api("GET", z)
        if data["id"] != zone or data["status"] != "active":
            raise HTTPException(409, "Zone inactive")
        hostname(host, data["name"])
        if self.api("GET", z + "/dns_records", params={"name": host}):
            raise HTTPException(409, "DNS already exists")
        plan = dict(
            account=require(data["account"]["id"], hexid), zone=zone, hostname=host
        )
        return plan

    def apply(self, plan):
        if db.get("owned"):
            raise HTTPException(409, "Clean up previous resources first")
        if self.preview(plan["zone"], plan["hostname"]) != plan:
            raise HTTPException(409, "Preview changed")
        root = "accounts/" + plan["account"] + "/cfd_tunnel"
        name = "oc-" + secrets.token_hex(10)
        # A desktop connector uses locally managed ingress, never provider-editable origin targets.
        secret = base64.b64encode(secrets.token_bytes(32)).decode("ascii") if c.local else None
        create = {"name": name, "config_src": "local" if c.local else "cloudflare"}
        if secret:
            create["tunnel_secret"] = secret
        tunnel = self.api("POST", root, json=create)
        obj = dict(plan, name=name, tunnel=require(tunnel["id"], uuid), ready=False)
        db.put("owned", obj)
        try:
            path = root + "/" + obj["tunnel"]
            if c.local:
                c.atomic(c.connector, json.dumps({"AccountTag": obj["account"], "TunnelID": obj["tunnel"], "TunnelSecret": secret}), 0o600)
            else:
                self.api(
                    "PUT",
                    path + "/configurations",
                    json={"config": {"ingress": [{"hostname": obj["hostname"], "service": c.target}, {"service": "http_status:404"}]}},
                )
                token = self.api("GET", path + "/token")
                c.atomic(c.connector, require(token, r"[A-Za-z0-9_+/=.-]{30,8192}"), 0o640)
            record = self.api(
                "POST",
                "zones/" + obj["zone"] + "/dns_records",
                json={
                    "name": obj["hostname"],
                    "type": "CNAME",
                    "content": obj["tunnel"] + ".cfargotunnel.com",
                    "proxied": True,
                    "comment": name,
                },
            )
            obj.update(dns=require(record["id"], hexid), ready=True)
            db.put("owned", obj)
        except Exception:
            self.cleanup()
            raise

    def cleanup(self):
        obj = db.get("owned")
        if not obj:
            raise HTTPException(409, "No tracked tunnel")
        obj["ready"] = False
        db.put("owned", obj)
        t = require(obj["tunnel"], uuid)
        root = "accounts/" + require(obj["account"], hexid) + "/cfd_tunnel/" + t
        if obj.get("dns"):
            path = (
                "zones/"
                + require(obj["zone"], hexid)
                + "/dns_records/"
                + require(obj["dns"], hexid)
            )
            r = self.api("GET", path)
            if (r["type"], r["name"], r["content"], r.get("comment")) != (
                "CNAME",
                obj["hostname"],
                t + ".cfargotunnel.com",
                obj["name"],
            ):
                raise HTTPException(409, "DNS changed. Review manually.")
            self.api("DELETE", path)
            obj.pop("dns")
            db.put("owned", obj)
        if not hmac.compare_digest(self.api("GET", root)["name"], obj["name"]):
            raise HTTPException(409, "Tunnel ownership changed")
        self.api("DELETE", root)
        c.connector.unlink(missing_ok=True)
        db.put("owned", None)
