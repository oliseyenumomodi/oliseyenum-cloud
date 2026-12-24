"""Synthetic recipient portal over isolated HTTPS with real Secure cookies."""
import os
import shutil
import socket
import subprocess
import threading
import time

import pytest
import uvicorn

import gateway
from tests.test_workspace_accounts import env, user, ok


def test_recipient_portal_browser(env, tmp_path):
    module=os.getenv("OC_PLAYWRIGHT_MODULE")
    chrome=os.getenv("OC_CHROME","/usr/bin/google-chrome")
    if not module or not shutil.which("node") or not shutil.which(chrome) or not shutil.which("openssl"):
        pytest.skip("Set OC_PLAYWRIGHT_MODULE and install Node/Chromium/OpenSSL")
    admin,_,storage=env
    account,pw=user(admin)
    key,cert=tmp_path/"tls.key",tmp_path/"tls.crt"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=test.example","-addext","subjectAltName=DNS:test.example","-keyout",str(key),"-out",str(cert)],capture_output=True,check=True)
    sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(gateway.app,access_log=False,log_level="warning",ssl_keyfile=str(key),ssl_certfile=str(cert)))
    t=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);t.start()
    js=r"""
const {chromium}=require(process.argv[1]),assert=require("assert"),fs=require("fs");
(async()=>{
  const b=await chromium.launch({executablePath:process.argv[2],headless:true,args:["--disable-background-networking","--no-sandbox","--no-proxy-server","--host-resolver-rules=MAP test.example 127.0.0.1:"+process.argv[3]]});
  try {
    const context=await b.newContext({ignoreHTTPSErrors:true,viewport:{width:390,height:844},acceptDownloads:true});
    const p=await context.newPage();p.setDefaultTimeout(10000);
    const errors=[];p.on("pageerror",e=>errors.push(e.message));
    const trace=[];p.on("response",r=>{const url=new URL(r.url());if(url.pathname.startsWith("/account"))trace.push([url.pathname,r.status()])});
    await p.goto("https://test.example/account");
    await p.locator("#username").fill("alice");
    await p.locator("#password").fill(process.argv[4]);
    await p.getByRole("button",{name:"Sign in",exact:true}).click();
    try{await p.getByText("hello.txt",{exact:true}).waitFor()}catch(e){console.error("portal-body",await p.locator("body").innerText(),"pageerrors",errors,"network",trace);await p.screenshot({path:process.argv[5]+"/error.png"});throw e}
    assert.equal(await p.getByText("not-yours.txt",{exact:true}).count(),0);
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"mobile overflow");
    await p.locator("#mark").click();
    let d=p.waitForEvent("download");await p.locator("#zip").click();
    assert.equal(fs.readFileSync(await (await d).path()).subarray(0,2).toString(),"PK");
    await p.screenshot({path:process.argv[5]+"/account-mobile.png"});
    await p.locator("#uploadOpen").click();
    await p.locator("#file").setInputFiles({name:"approval.txt",mimeType:"text/plain",buffer:Buffer.from("pending")});
    await p.getByRole("button",{name:"Upload",exact:true}).click();
    await p.getByText("Upload submitted for administrator approval.",{exact:true}).waitFor();
    assert.equal(await p.getByText("approval.txt",{exact:true}).count(),0);
    await p.locator("#shareOpen").click();
    await p.locator("#minutes").fill("0");
    await p.locator("#alias").fill("Friendly Files");
    p.once("dialog",async d=>{assert(d.message().includes("guesses"));await d.accept()});
    await p.locator("#createLink").click();
    await p.getByRole("link",{name:"https://test.example/account/share/friendly-files"}).waitFor();
    const guest=await b.newContext({ignoreHTTPSErrors:true,viewport:{width:390,height:844},acceptDownloads:true});
    const g=await guest.newPage();g.setDefaultTimeout(10000);g.on("pageerror",e=>errors.push(e.message));
    await g.goto("https://test.example/account/share/friendly-files");
    await g.getByText("hello.txt",{exact:true}).waitFor();
    assert.equal(await g.getByText("not-yours.txt",{exact:true}).count(),0);
    assert(!await g.locator("#uploadOpen").isVisible(),"read-only share exposes upload");
    assert(await g.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"delegated mobile overflow");
    await g.screenshot({path:process.argv[5]+"/delegated-mobile.png"});await guest.close();
    await p.locator("#sharePanel").getByRole("button",{name:"Close",exact:true}).last().click();
    await p.locator("#shareOpen").click();
    await p.locator("#alias").fill("protected-files");
    await p.locator("#linkPassword").fill("marmaram");
    p.once("dialog",async d=>{assert(d.message().includes("password"));await d.accept()});
    await p.locator("#createLink").click();
    await p.getByRole("link",{name:"https://test.example/account/share/protected-files"}).waitFor();
    await p.locator("#sharePanel").getByRole("button",{name:"Close",exact:true}).last().click();
    await p.locator("#linksOpen").click();
    const row=p.locator(".link-line").filter({hasText:"protected-files"});
    await row.getByRole("button",{name:"Change link"}).click();
    await p.locator("#changeAlias").fill("protected-rename");
    p.once("dialog",async d=>{assert(!d.message().includes("without a password"));await d.accept()});
    await p.locator("#saveLink").click();
    await p.getByRole("link",{name:"https://test.example/account/share/protected-rename"}).waitFor();
    const protectedGuest=await b.newContext({ignoreHTTPSErrors:true,httpCredentials:{username:"guest",password:"marmaram"},viewport:{width:1280,height:900}});
    const gp=await protectedGuest.newPage();gp.setDefaultTimeout(10000);gp.on("pageerror",e=>errors.push(e.message));
    await gp.goto("https://test.example/account/share/protected-rename");
    await gp.getByText("hello.txt",{exact:true}).waitFor();await gp.screenshot({path:process.argv[5]+"/delegated-desktop.png"});await protectedGuest.close();
    await p.locator("#changePanel").getByRole("button",{name:"Close",exact:true}).last().click();
    await p.setViewportSize({width:1280,height:900});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"desktop overflow");
    await p.screenshot({path:process.argv[5]+"/account-desktop.png"});
    assert.deepEqual(errors,[]);
    await p.locator("#logout").click();
    await p.getByRole("button",{name:"Sign in",exact:true}).waitFor();
  }finally{await b.close()}
})().catch(e=>{console.error(e);process.exit(1)});
"""
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.05)
        else:pytest.fail("Gateway did not start")
        result=subprocess.run(["node","-e",js,module,chrome,str(port),pw,str(tmp_path)],capture_output=True,text=True,timeout=90)
        assert result.returncode==0,result.stdout+result.stderr
        pending=ok(admin.get("/account-uploads")).json()
        assert len(pending)==1 and pending[0]["path"]=="/approval.txt"
        assert not (storage/"alpha"/"approval.txt").exists()
    finally:
        server.should_exit=True;t.join(10);sock.close()
