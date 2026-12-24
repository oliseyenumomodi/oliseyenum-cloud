import pytest
from fastapi import HTTPException

import store as db
from tests.test_admin import home, client
from tests.test_workspace_accounts import env, login

SYNTHETIC = "N7!qP2vZ"


def test_password_policy_boundary():
    encoded = db.strong(SYNTHETIC)
    assert db.verify(encoded, SYNTHETIC)
    for flexible in ("marmaram", "two words", "notes1234"):
        assert db.verify(db.strong(flexible), flexible)
    for weak in (SYNTHETIC[:7], "password", "12345678", "aaaaaaaa"):
        with pytest.raises(HTTPException):
            db.strong(weak)


def test_admin_eight_character_bootstrap(client):
    payload = dict(password=SYNTHETIC, proof=db.bootstrap_token(), settings={"name":"Synthetic cloud","interface":"lo"})
    r=client.post("/api/v1/bootstrap",json=payload)
    assert r.is_success,r.text
    client.headers["x-csrf"]=r.json()["csrf"]
    r=client.post("/api/v1/auth/logout")
    assert r.is_success
    client.headers["x-csrf"]=client.get("/api/v1/setup").json()["csrf"]
    assert client.post("/api/v1/auth/login",json={"password":SYNTHETIC}).is_success


def test_registered_eight_character_password(env):
    admin,public,_=env
    payload={"username":"short-test","password":SYNTHETIC,"folder":"/alpha","permissions":["view"],"approval":True,"quota_bytes":1000}
    r=admin.post("/accounts",json=payload)
    assert r.is_success,r.text
    headers=login(public,r.json(),SYNTHETIC)
    assert public.get("/account/api/files",headers=headers).is_success
    payload.update(username="weak-test",folder="/beta",password="12345678")
    assert admin.post("/accounts",json=payload).status_code==422
