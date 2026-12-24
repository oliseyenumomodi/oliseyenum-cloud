import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config as c
import gateway
import local_runtime
import share_aliases
import transfers
from tests.test_share_browser import public_storage, new_share


@pytest.mark.usefixtures("public_storage")
def test_friendly_alias(public_storage, monkeypatch):
    h, hdr = public_storage
    monkeypatch.setattr(c, "local", True)
    monkeypatch.setattr(c, "verified", lambda lease: bool(lease))
    monkeypatch.setattr(local_runtime, "alive", lambda: True)
    app = FastAPI()
    app.include_router(share_aliases.admin_router)
    app.include_router(transfers.router)
    private, public = TestClient(app), TestClient(gateway.app)
    expiry = int(time.time()+300)*1000
    raw = h.post(c.api+"/user/shares",headers=hdr,json={"name":"alias-limit-fixture","scope":1,"paths":["/docs"],"expires_at":expiry,"max_tokens":10})
    assert raw.is_success
    first = next(x["id"] for x in h.get(c.api+"/user/shares",headers=hdr).json() if x["name"]=="alias-limit-fixture")
    assert public.get("/s/"+first).is_success
    before=h.get(c.api+"/user/shares/"+first,headers=hdr).json()["used_tokens"]
    assert before >= 1
    route = "/shares/"+first+"/alias"
    assert private.put(route,json={"slug":"team-files"}).status_code == 422
    assert public.get("/f/team-files").status_code == 404
    assert private.put(route,json={"slug":"Team Files","confirm_public":True}).is_success
    public_alias=public.get("/f/team-files",follow_redirects=False)
    assert public_alias.status_code==307
    assert public.get(public_alias.headers["location"]+"/list").is_success
    before=h.get(c.api+"/user/shares/"+first,headers=hdr).json()["used_tokens"]
    password = "maraQ123"
    assert private.put(route,json={"slug":"team-files","password":password}).is_success
    updated = h.get(c.api+"/user/shares/"+first,headers=hdr).json()
    assert updated["max_tokens"] == 10 and updated["used_tokens"] == before
    r = public.get("/f/team-files",follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/b/"+first
    assert public.get(r.headers["location"]+"/list").status_code == 401
    public.auth = ("guest",password)
    assert public.get(r.headers["location"]+"/list").is_success
    stored = h.get(c.api+"/user/shares/"+first,headers=hdr).json()
    assert stored["password"] == "[**redacted**]" and stored["expires_at"] == expiry and stored["scope"] == 1
    second = new_share(h,hdr,1,password=password)
    assert private.put("/shares/"+second+"/alias",json={"slug":"team-files"}).status_code == 409
    assert private.put(route,json={"slug":"project-files"}).is_success
    assert public.get("/f/team-files").status_code == 404
    assert public.get("/f/project-files",follow_redirects=False).status_code == 307
    assert h.get(c.api+"/user/shares/"+first,headers=hdr).json()["password"]=="[**redacted**]"
    assert private.put(route,json={"slug":"project-files","remove_password":True}).status_code==422
    assert private.put(route,json={"slug":"project-files","remove_password":True,"confirm_public":True}).is_success
    public.auth=None
    assert public.get("/b/"+first+"/list").is_success
    assert public.get("/f/project-files?other=x").status_code == 404
    assert public.get("/f/%70roject-files",follow_redirects=False).status_code == 404
    assert private.delete("/shares/"+first).is_success
    assert public.get("/f/project-files").status_code == 404
    assert private.put("/shares/"+second+"/alias",json={"slug":"project-files"}).is_success
    assert private.delete("/shares/"+second+"/alias").is_success
    assert public.get("/f/project-files").status_code == 404
