"""Real Chromium local admin flow on an isolated, synthetic storage instance."""
import os
import shutil
import socket
import subprocess
import threading
import time

import pytest
import uvicorn

import app
import config as c
import local_runtime
import store as db
from tests.test_share_browser import public_storage


def test_management_browser(public_storage, monkeypatch):
    module = os.getenv("OC_PLAYWRIGHT_MODULE")
    chrome = os.getenv("OC_CHROME", "/usr/bin/google-chrome")
    if not module or not shutil.which("node") or not shutil.which(chrome):
        pytest.skip("Set OC_PLAYWRIGHT_MODULE and install Node/Chromium")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setattr(c,"local",True)
    monkeypatch.setattr(c,"origin",origin)
    monkeypatch.setattr(c,"admin",sock.getsockname()[1])
    monkeypatch.setattr(local_runtime,"alive",lambda:True)
    monkeypatch.setattr(app.ctl,"monitor",lambda stop:stop.wait())
    monkeypatch.setattr(app.ctl,"tunnel",lambda:dict(mode="private",url=None,connected=False,storage=True,owned=None,until=None))
    monkeypatch.setattr(app.ctl,"services",lambda:{"files":{"running":"active","boot":"desktop login","memory":1000}})
    db.init()
    proof=db.bootstrap_token()
    server=uvicorn.Server(uvicorn.Config(app.app,access_log=False,log_level="warning"))
    t=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    t.start()
    js=r"""
const {chromium}=require(process.argv[1]), assert=require('assert');
(async()=>{
  const b=await chromium.launch({executablePath:process.argv[2],headless:true,args:['--disable-background-networking','--no-sandbox']});
  try {
    const p=await b.newPage({viewport:{width:1280,height:900}});
    p.setDefaultTimeout(10000);
    const errors=[];p.on('pageerror',e=>errors.push(e.message));p.on("response",async r=>{if(r.status()>=400&&r.url().includes("/api/v1/"))console.error("API",r.status(),r.url(),await r.text());});
    const fill=(name,value)=>p.locator('input[name="'+name+'"]').fill(value);
    const button=(name)=>p.getByRole('button',{name,exact:true});
    const go=async(name)=>{await p.locator('nav').getByText(name,{exact:true}).click();await p.getByRole('heading',{name,exact:true}).waitFor();await p.getByText('Loading…',{exact:true}).waitFor({state:'hidden'});};
    await p.goto(process.argv[3]+'/#setup='+process.argv[4]);
    await fill("password","synthetic admin secret 12345");
    await fill("name","Fixture cloud");
    await button("Create administrator").click();
    await p.getByRole("heading",{name:"Overview",exact:true}).waitFor();
    await p.getByText("Loading…",{exact:true}).waitFor({state:"hidden"});
    if(process.env.OC_ADMIN_SCREENSHOT_DIR)await p.screenshot({path:process.env.OC_ADMIN_SCREENSHOT_DIR+"/admin-overview.png"});
    await go("Users");
    await fill("username","fixtureuser");
    await fill("password","synthetic user secret 12345");
    await button("Choose folder").click();
    await p.getByText("Storage root",{exact:true}).waitFor();
    assert.equal(await button("Select this folder").count(),0);
    await p.locator(".folder-picker-panel").locator(".entry").filter({hasText:"docs"}).getByRole("button",{name:"Open",exact:true}).click();
    await p.getByText("/docs",{exact:true}).waitFor();
    await button("Select this folder").click();
    await p.getByText("Selected: /docs",{exact:true}).waitFor();
    await p.locator("input[name=permission_upload]").check();
    await p.locator("input[name=permission_share]").check();
    await button("Create account").click();
    await button("Confirm").click();
    try{await p.getByText("fixtureuser · /docs · Enabled",{exact:true}).waitFor();}catch(e){console.error("NOTICE",await p.locator("#notice").innerText(),"VIEW",await p.locator("#view").innerText());throw e;}
    await p.getByText("fixtureuser · /docs · Enabled",{exact:true}).click();
    await p.getByText("Permissions: download, share, upload, view",{exact:false}).waitFor();
    const user=p.locator("details").filter({hasText:"fixtureuser"});
    await user.getByRole("button",{name:"Access history"}).click();
    await user.getByText("Recent activity",{exact:true}).waitFor();
    await p.setViewportSize({width:390,height:844});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"Users mobile overflow");
    await go("Files");
    if(process.env.OC_ADMIN_SCREENSHOT_DIR){
      await p.screenshot({path:process.env.OC_ADMIN_SCREENSHOT_DIR+"/admin-files-mobile.png"});
      await p.setViewportSize({width:1280,height:900});
      await p.screenshot({path:process.env.OC_ADMIN_SCREENSHOT_DIR+"/admin-files-desktop.png"});
      await p.setViewportSize({width:390,height:844});
    }
    await button("New folder").click();await fill("folder","new-fixture");await button("Create folder").click();
    await p.locator(".file-row").filter({hasText:"new-fixture"}).waitFor();
    await p.getByRole("searchbox",{name:"Search this folder"}).fill("docs");
    assert.equal(await p.locator(".file-row").count(),1);
    await p.locator(".file-row").filter({hasText:"docs"}).getByRole("button",{name:"Open",exact:true}).click();
    await p.getByRole("heading",{name:"/docs",exact:true}).waitFor();
    await p.locator(".file-row").filter({hasText:"one.txt"}).waitFor();
    await button("Upload files").click();
    await p.locator("input[type=file]").setInputFiles({name:"new-test.txt",mimeType:"text/plain",buffer:Buffer.from("admin upload")});
    await button("Upload").click();
    await p.locator(".file-row").filter({hasText:"new-test.txt"}).waitFor();
    await button("Share folder").click();
    await p.getByRole("heading",{name:"Sharing",exact:true}).waitFor();
    await p.getByText("Selected: /docs",{exact:true}).waitFor();
    await button("Create share").click();await button("Confirm").click();
    await p.getByText("Create a friendly link",{exact:true}).click();
    await fill("slug","fixture-files");
    await button("Save friendly link").click();
    await p.getByText("Make friendly link public?",{exact:true}).waitFor();
    await button("Confirm").click();
    await p.getByText("Edit friendly link · /f/fixture-files",{exact:true}).waitFor();
    await p.getByText("Public link",{exact:false}).first().waitFor();
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"Sharing mobile overflow");
    await go("Tunnels");
    await p.getByText("Internet access is off.",{exact:true}).waitFor();
    await button("Start sharing").waitFor();
    await p.getByText("● Private",{exact:true}).waitFor();
    await p.getByText("● Storage running",{exact:true}).waitFor();
    assert.equal(await button("Private").count(),0);
    assert.equal(await button("Eco").count(),0);
    assert.equal(await button("Emergency stop").count(),0);
    await p.route("**/api/v1/tunnels",route=>route.fulfill({json:{mode:"named",connected:true,url:"https://fixture.example",storage:true,until:0,owned:{hostname:"fixture.example",ready:true}}}));
    await button("Refresh").click();
    await p.getByText("● Public online",{exact:true}).waitFor();
    await button("Stop sharing").waitFor();
    await p.getByText("● Cloudflare connected",{exact:true}).waitFor();
    await p.getByRole("link",{name:"Open user dashboard"}).waitFor();
    assert.equal(await button("Start sharing").count(),0);
    assert.equal(await button("Connect Cloudflare").count(),0);
    await p.unroute("**/api/v1/tunnels");
    await p.route("**/api/v1/tunnels",route=>route.fulfill({json:{mode:"private",connected:false,url:null,storage:true,until:null,owned:{hostname:"fixture.example",ready:true}}}));
    await button("Refresh").click();
    await p.getByText("● Cloudflare configured",{exact:true}).waitFor();
    await button("Start sharing").waitFor();
    assert.equal(await p.locator('select[name=kind]').inputValue(),"named");
    await p.unroute("**/api/v1/tunnels");
    await go("Services");
    await button("Emergency stop").waitFor();
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"Services mobile overflow");
    for(const tab of ["Overview","Network","Analytics","Security","Backups","Logs","Settings"]){
      await go(tab);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),tab+" mobile overflow");
    }
    await button("Theme").click();
    await go("Files");
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"Dark Files mobile overflow");
    assert.deepEqual(errors,[]);
  }finally{await b.close()}
})().catch(e=>{console.error(e);process.exit(1)});
"""
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.05)
        else:pytest.fail("Local console did not start")
        r=subprocess.run(["node","-e",js,module,chrome,origin,proof],capture_output=True,text=True,timeout=120)
        assert r.returncode==0,r.stdout+r.stderr
    finally:
        server.should_exit=True
        t.join(10)
        sock.close()
