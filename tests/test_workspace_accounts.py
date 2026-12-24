import base64
import io
import zipfile
import os
import secrets

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config as c
import gateway
import workspace_accounts as w


@pytest.fixture
def env(tmp_path,monkeypatch):
    storage=tmp_path/"storage"
    state=tmp_path/"state"
    storage.mkdir()
    state.mkdir()
    (storage/"alpha").mkdir()
    (storage/"beta").mkdir()
    (storage/"alpha"/"sub").mkdir()
    (storage/"alpha"/"hello.txt").write_bytes(b"hello")
    (storage/"beta"/"not-yours.txt").write_bytes(b"secret")
    (storage/"alpha"/"symlink").symlink_to(storage/"beta", target_is_directory=True)
    (storage/"alpha"/"filelink").symlink_to(storage/"beta"/"not-yours.txt")
    os.link(storage/"beta"/"not-yours.txt",storage/"beta"/"hardlink")
    monkeypatch.setattr(c,"local",True)
    monkeypatch.setattr(c,"storage",storage)
    monkeypatch.setattr(c,"state",state)
    monkeypatch.setattr(c,"lease",lambda:{"id":"test-window"})
    monkeypatch.setattr(c,"verified",lambda _:True)
    monkeypatch.setattr(w,"public_origin",lambda _:"https://test.example")
    admin=FastAPI()
    admin.include_router(w.admin_router)
    public=gateway.app
    with TestClient(admin) as a, TestClient(public,base_url="https://test.example") as u:
        yield a,u,storage


def ok(r):
    assert r.is_success, (r.status_code,r.text)
    return r


def user(a,folder="/alpha",approval=True,quota=1_000_000,perms=None,username="alice"):
    password="Fresh-"+secrets.token_hex(16)
    account=ok(a.post("/accounts",json={"username":username,"password":password,"folder":folder,
        "permissions":perms or ["view","upload","download","edit","share"],"approval":approval,"quota_bytes":quota})).json()
    assert "password" not in account and "hash" not in account
    return account,password


def login(client,account,password):
    r=ok(client.post("/account/api/login",json={"username":account["username"],"password":password},headers={"Origin":"https://test.example"}))
    assert "HttpOnly" in r.headers["set-cookie"] and "Secure" in r.headers["set-cookie"]
    return {"Origin":"https://test.example","X-CSRF":r.json()["csrf"]}


def policy(account,**overrides):
    result={k:account[k] for k in ("folder","permissions","approval","quota_bytes","enabled")}
    result.update(overrides)
    return result


def test_assigned_scope_approval_permissions_and_sessions(env):
    a,u,s=env
    acc,password=user(a)
    assert u.get("/account/api/files").status_code==401
    assert u.get("/accounts").status_code==404
    assert u.get("/").status_code==404
    assert a.post("/accounts",json={**policy(acc),"folder":"/","username":"other","password":password}).status_code==422
    assert a.post("/accounts",json={**policy(acc),"folder":"/alpha/sub","username":"other","password":password}).status_code==409
    assert a.post("/accounts",json={**policy(acc),"folder":"/alpha/symlink","username":"other","password":password}).status_code==404
    assert "Private workspace" in ok(u.get("/account")).text
    headers=login(u,acc,password)
    assert [x["name"] for x in ok(u.get("/account/api/files")).json()]==["sub","hello.txt"]
    assert ok(u.get("/account/api/download",params={"path":"/hello.txt"})).content==b"hello"
    zipped=ok(u.post("/account/api/zip",json={"paths":["/hello.txt"]},headers=headers))
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as z:
        assert z.namelist()==["hello.txt"] and z.read("hello.txt")==b"hello"
    assert u.post("/account/api/zip",json={"paths":["/hello.txt","/../beta/not-yours.txt"]},headers=headers).status_code==422
    for p in ("/../beta/not-yours.txt","/symlink/not-yours.txt","/filelink","/beta/not-yours.txt"):
        assert u.get("/account/api/download",params={"path":p}).status_code>=400
    assert u.get("/account/api/files",params={"path":"/","unknown":"a"}).status_code==404
    payload=b"await approval"
    assert u.post("/account/api/upload",params={"path":"/staged.txt"},content=payload).status_code==403
    r=ok(u.post("/account/api/upload",params={"path":"/staged.txt"},content=payload,headers=headers))
    assert r.json()["pending"] and not (s/"alpha"/"staged.txt").exists()
    assert u.get("/account/api/download",params={"path":"/staged.txt"}).status_code==404
    queue=ok(a.get("/account-uploads")).json()
    assert len(queue)==1 and queue[0]["size"]==len(payload)
    assert ok(a.get("/account-uploads/"+queue[0]["id"]+"/download")).content==payload
    ok(a.post("/account-uploads/"+queue[0]["id"]+"/decision",json={"approve":True}))
    assert (s/"alpha"/"staged.txt").read_bytes()==payload
    ok(u.post("/account/api/mkdir",json={"path":"/newdir"},headers=headers))
    assert (s/"alpha"/"newdir").is_dir()
    ok(u.post("/account/api/rename",json={"path":"/staged.txt","name":"renamed.txt"},headers=headers))
    assert (s/"alpha"/"renamed.txt").read_bytes()==payload
    r=ok(u.post("/account/api/links",json={"path":"/sub","minutes":0},headers=headers)).json()
    link=r["url"].removeprefix("https://test.example")
    assert ok(u.get(link)).status_code==200
    assert ok(u.get(link+"/files")).json()==[]
    assert u.get(link+"/download",params={"path":"/../hello.txt"}).status_code==422
    ok(u.post("/account/api/revoke",json={"id":r["id"]},headers=headers))
    assert u.get(link+"/files").status_code==404
    r=ok(u.post("/account/api/links",json={"path":"/","minutes":0,"password":"marmaram"},headers=headers)).json()
    link=r["url"].removeprefix("https://test.example")
    challenge=u.get(link)
    assert challenge.status_code==401 and challenge.headers["WWW-Authenticate"].startswith("Basic")
    auth={"Authorization":"Basic "+base64.b64encode(b"guest:marmaram").decode()}
    assert ok(u.get(link+"/download",params={"path":"/hello.txt"},headers=auth)).content==b"hello"
    zipped=ok(u.post(link+"/zip",json={"paths":["/hello.txt"]},headers={**auth,"Origin":"https://test.example"}))
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as z:
        assert z.read("hello.txt")==b"hello"
    assert u.post("/account/api/links",json={"path":"/","alias":"abc","password":"a123456"},headers=headers).status_code==422
    assert u.post("/account/api/links",json={"path":"/","alias":"sample-link"},headers=headers).status_code==422
    public=ok(u.post("/account/api/links",json={"path":"/sub","alias":"abc","confirm_public":True,"minutes":0},headers=headers)).json()
    public_path=public["url"].removeprefix("https://test.example")
    assert public_path=="/account/share/abc"
    assert ok(u.get(public_path+"/files")).json()==[]
    assert u.get(public_path+"/download",params={"path":"/../hello.txt"}).status_code==422
    assert u.post("/account/api/alias",json={"id":public["id"],"alias":"abcd"},headers=headers).status_code==422
    public=ok(u.post("/account/api/alias",json={"id":public["id"],"alias":"abcd","confirm_public":True},headers=headers)).json()
    assert u.get(public_path).status_code==404
    assert ok(u.get(public["url"].removeprefix("https://test.example"))).status_code==200
    alias=ok(u.post("/account/api/alias",json={"id":r["id"],"alias":"sample-link"},headers=headers)).json()
    assert u.get(link).status_code==404
    link=alias["url"].removeprefix("https://test.example")
    assert link=="/account/share/sample-link" and u.get(link).status_code==401
    assert ok(u.get(link+"/files",headers=auth)).json()
    assert u.get(link+"/download",headers=auth,params={"path":"/../beta/not-yours.txt"}).status_code==422
    assert u.post("/account/api/alias",json={"id":alias["id"],"alias":"sample-link","remove_password":True},headers=headers).status_code==422
    assert u.get(link).status_code==401
    unprotected=ok(u.post("/account/api/alias",json={"id":alias["id"],"alias":"sample-link","remove_password":True,"confirm_public":True},headers=headers)).json()
    assert unprotected["url"].endswith("/sample-link")
    assert ok(u.get(link+"/download",params={"path":"/hello.txt"})).content==b"hello"
    updated=ok(a.patch("/accounts/"+acc["id"],json=policy(acc,permissions=["view"]))).json()
    assert u.get("/account/api/files").status_code==401
    assert u.get(link+"/files",headers=auth).status_code==404
    headers=login(u,updated,password)
    assert u.get("/account/api/download",params={"path":"/hello.txt"}).status_code==403
    assert u.post("/account/api/upload",params={"path":"/blocked.txt"},content=b"x",headers=headers).status_code==403
    assert ok(a.get("/accounts/"+acc["id"]+"/history")).json()


def test_quota_hardlinks_no_overwrite_and_lease(env,monkeypatch):
    a,u,s=env
    acc,pw=user(a,folder="/beta",approval=False,quota=20)
    headers=login(u,acc,pw)
    assert ok(u.get("/account/api/files")).json()==[]  # existing files are hardlinks
    assert u.get("/account/api/download",params={"path":"/hardlink"}).status_code==404
    assert ok(u.post("/account/api/upload",params={"path":"/new.txt"},content=b"123",headers=headers)).json()["pending"] is False
    assert (s/"beta"/"new.txt").read_bytes()==b"123"
    assert u.post("/account/api/upload",params={"path":"/new.txt"},content=b"overwrite",headers=headers).status_code==409
    assert u.post("/account/api/upload",params={"path":"/too-much.txt"},content=b"x"*100,headers=headers).status_code==413
    assert u.post("/account/api/upload",params={"path":"/new2.txt"},content=b"x",headers={**headers,"Origin":"https://evil.example"}).status_code==403
    monkeypatch.setattr(c,"lease",lambda:{})
    assert u.get("/account/api/files").status_code==404
    assert u.get("/account").status_code==404


def test_native_reservation_prevents_concurrent_quota_overcommit(env,monkeypatch):
    a,u,s=env
    acc,pw=user(a,quota=1000,approval=False)
    headers=login(u,acc,pw)
    monkeypatch.setattr(w,"MAX_STORAGE",50)
    rid=w.reserve_native_upload(25)
    with pytest.raises(Exception) as e:
        w.reserve_native_upload(20)
    assert e.value.status_code==413
    assert u.post("/account/api/upload",params={"path":"/test.txt"},content=b"x"*20,headers=headers).status_code==413
    w.release_native_upload(rid)
    assert ok(u.post("/account/api/upload",params={"path":"/test.txt"},content=b"x"*20,headers=headers)).json()["uploaded"]
