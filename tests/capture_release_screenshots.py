"""Capture the public documentation screenshots of the actual release UI.

Only synthetic fixture data is used. Runs a disposable native SFTPGo process,
a private admin console and a local HTTPS gateway; never starts Cloudflare or
reads the user's installed configuration. Resource metrics and tunnel status
are explicitly illustrative. No application source is altered.
Run: OC_PLAYWRIGHT_MODULE=/path/to/playwright python -m tests.capture_release_screenshots
"""
import asyncio
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import tempfile
import threading
import time
import zlib

import httpx
import uvicorn


OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
HOST = "files.demo.example"
PUBLIC = "https://" + HOST
GIB = 1024**3
MIB = 1024**2


def bound():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


def start_server(app, sock, **kwargs):
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning", **kwargs))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            return server, thread
        time.sleep(.05)
    raise RuntimeError("Disposable screenshot server did not start")


def sample_pdf():
    """Minimal valid one-page synthetic PDF, no external or personal assets."""
    stream = b"BT /F1 20 Tf 65 760 Td (Project Atlas - sample brief) Tj 0 -40 Td /F1 12 Tf (Demonstration content for documentation.) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(document))
        document += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(document)
    document += f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    document += b"".join(f"{n:010d} 00000 n \n".encode() for n in offsets[1:])
    document += f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(document)


def sample_png():
    """Synthetic geometric thumbnail using only the standard library."""
    width, height = 640, 360
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content))
    rows = []
    for y in range(height):
        pixels = bytearray()
        for x in range(width):
            if 64 < x < 575 and 52 < y < 310:
                color = (20, 36, 56)
                if 99 < x < 240 and 88 < y < 260 or 265 < x < 400 and 129 < y < 260 or 425 < x < 540 and 172 < y < 260:
                    color = (196, 168, 117)
            else:
                color = (239, 242, 246)
            pixels.extend(color)
        rows.append(b"\x00" + pixels)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def populate(storage):
    project = storage / "Project Atlas"
    project.mkdir()
    (project / "References").mkdir()
    (project / "Exports").mkdir()
    (project / "References" / "Reference index.txt").write_text("Sample reference list\n")
    (project / "Exports" / "Delivery notes.txt").write_text("Synthetic export\n")
    (project / "Project brief.pdf").write_bytes(sample_pdf())
    (project / "Budget overview.csv").write_text("item,quantity,unit_cost\n" + "".join(f"Example item {i},{i+1},{(i+1)*12}\n" for i in range(64)))
    (project / "Meeting notes.txt").write_text("Project Atlas · demo meeting notes\n" + "Review milestones and delivery schedule.\n" * 40)
    (project / "Workflow outline.png").write_bytes(sample_png())
    for directory in ("Team Archive", "Incoming Deliverables"):
        (storage / directory).mkdir()
    (storage / "Team Archive" / "Archive index.txt").write_text("Synthetic archive only\n")
    (storage / "README.txt").write_text("Fictional release documentation workspace; no real user data.\n")


BROWSER = r"""
const {chromium}=require(process.argv[1]),assert=require('assert');
const [chrome,adminURL,port,adminPassword,userPassword,out]=process.argv.slice(2);
const PUBLIC='https://files.demo.example';
(async()=>{
 const browser=await chromium.launch({executablePath:chrome,headless:true,args:['--disable-background-networking','--no-sandbox','--no-proxy-server','--host-resolver-rules=MAP files.demo.example 127.0.0.1:'+port]});
 const errs=[];
 try{
  const adminContext=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:'light'});
  const userContext=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:'light',ignoreHTTPSErrors:true});
  const guestContext=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:'light',ignoreHTTPSErrors:true});
  const admin=await adminContext.newPage(), user=await userContext.newPage(), guest=await guestContext.newPage();
  for(const p of [admin,user,guest]){p.setDefaultTimeout(12000);p.on('pageerror',e=>errs.push(e.message))}
  async function shot(page,name){await page.mouse.move(1,1);await page.evaluate(()=>document.activeElement?.blur());await page.waitForTimeout(200);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),name+' horizontal overflow');await page.screenshot({path:out+'/'+name+'.png',animations:'disabled',caret:'hide',fullPage:name.includes('mobile')||name==='admin-sharing-desktop'});console.log(name+'.png')}
  const btn=(p,name)=>p.getByRole('button',{name,exact:true});
  const go=async(name)=>{await admin.locator('nav').getByText(name,{exact:true}).click();await admin.getByRole('heading',{name,exact:true}).waitFor();await admin.getByText('Loading…',{exact:true}).waitFor({state:'hidden'});await admin.evaluate(()=>window.scrollTo(0,0))};
  // Actual password authentication; no credential fields are captured.
  await admin.goto(adminURL);
  await admin.locator('input[name=password]').fill(adminPassword);
  await btn(admin,'Sign in').click();
  await admin.getByRole('heading',{name:'Overview',exact:true}).waitFor();
  await admin.getByText('Loading…',{exact:true}).waitFor({state:'hidden'});
  await admin.getByText('Public sharing is on',{exact:true}).waitFor();
  await shot(admin,'admin-overview-desktop');
  await go('Files');
  await admin.locator('.file-row').filter({hasText:'Project Atlas'}).getByRole('button',{name:'Open',exact:true}).click();
  await admin.getByRole('heading',{name:'/Project Atlas',exact:true}).waitFor();
  await admin.locator('.file-row').filter({hasText:'Project brief.pdf'}).waitFor();
  await shot(admin,'admin-files-desktop');
  await admin.setViewportSize({width:390,height:844});
  await shot(admin,'admin-files-mobile');
  await admin.setViewportSize({width:1440,height:1000});
  await go('Sharing');
  await admin.getByText('Edit friendly link · /f/project-atlas',{exact:true}).waitFor();
  await shot(admin,'admin-sharing-desktop');
  // Actual registered portal authentication through a locally mapped, inert .example domain.
  await user.goto(PUBLIC+'/account');
  await user.locator('#username').fill('atlas-reviewer');
  await user.locator('#password').fill(userPassword);
  await btn(user,'Sign in').click();
  await user.getByText('Project brief.pdf',{exact:true}).waitFor();
  await shot(user,'workspace-desktop');
  await user.setViewportSize({width:390,height:844});
  await shot(user,'workspace-mobile');
  // Real isolated upload approval workflow, with a synthetic pending file.
  await user.locator('#uploadOpen').click();
  await user.locator('#file').setInputFiles({name:'Review comments.txt',mimeType:'text/plain',buffer:Buffer.from('Synthetic pending approval for Project Atlas.')});
  await user.getByRole('button',{name:'Upload',exact:true}).click();
  await user.getByText('Upload submitted for administrator approval.',{exact:true}).waitFor();
  await go('Users');
  await admin.getByText(/atlas-reviewer · \/Review comments.txt/).waitFor();
  await shot(admin,'admin-user-review-desktop');
  // Friendly, unprotected share link hits the actual gateway; .example is non-routable.
  await guest.goto(PUBLIC+'/f/project-atlas');
  await guest.getByText('Budget overview.csv',{exact:true}).waitFor();
  await guest.locator('.file-row').filter({hasText:'Budget overview.csv'}).getByRole('checkbox').check();
  await guest.locator('.file-row').filter({hasText:'Project brief.pdf'}).getByRole('checkbox').check();
  await shot(guest,'shared-folder-desktop');
  await guest.setViewportSize({width:390,height:844});
  await shot(guest,'shared-folder-mobile');
  // Upload-only page, chosen synthetic filename, no actual upload or host metadata.
  await guest.goto(PUBLIC+'/f/incoming-deliverables');
  await guest.getByRole('heading',{name:'Upload files',exact:true}).waitFor();
  await guest.locator('#file').setInputFiles({name:'Delivery checklist.txt',mimeType:'text/plain',buffer:Buffer.from('Synthetic checklist')});
  await shot(guest,'upload-only-mobile');
  assert.deepEqual(errs,[]);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)})
"""


def main():
    module = os.environ.get("OC_PLAYWRIGHT_MODULE")
    if not module:
        raise SystemExit("Set OC_PLAYWRIGHT_MODULE to the installed Node Playwright module")
    chrome = os.environ.get("OC_CHROME", "/usr/bin/google-chrome")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="oc-release-") as root:
        root = Path(root)
        data, storage = root / "state", root / "storage"
        data.mkdir()
        storage.mkdir()
        populate(storage)
        admin_sock, public_sock, file_sock, metrics_sock = [bound() for _ in range(4)]
        admin_port, public_port, file_port, metrics_port = [s.getsockname()[1] for s in (admin_sock,public_sock,file_sock,metrics_sock)]
        file_sock.close()
        metrics_sock.close()
        os.environ.update(OC_STATE=str(data), OC_RUN=str(data), OC_STORAGE=str(storage),
                          OC_ADMIN=str(admin_port), OC_FILES=str(file_port), OC_PUBLIC=str(public_port),
                          OC_METRICS=str(metrics_port), OC_LOCAL="1", OC_CONNECTOR=str(data), OC_STATUS=str(data))
        # Import the actual app after redirecting every private state path.
        import app
        import config as c
        import gateway
        import local_runtime
        import provision
        import share_aliases
        import store as db
        import workspace_accounts as w

        c.origin = f"http://127.0.0.1:{admin_port}"
        assert c.state == data and c.storage == storage and c.run == data
        local_runtime.alive = lambda: True
        app.ctl.monitor = lambda stop: stop.wait()   # no actual OS or Cloudflare monitoring
        c.lease = lambda: {"id":"release-doc-demo","mode":"named","until":0}
        c.verified = lambda _: True
        owned = {"hostname":HOST,"ready":True}
        tunnel = dict(mode="named", until=0, url=PUBLIC, connected=True, owned=owned, storage=True)
        services = {
            "files":{"running":"active","boot":"desktop login","memory":42*MIB},
            "gateway":{"running":"active","boot":"manual","memory":18*MIB},
            "tunnel":{"running":"active","boot":"manual","memory":16*MIB},
        }
        network = dict(interface="example0",rx=240_000,tx=82_000,day=780*MIB,month=6*GIB)
        app.ctl.tunnel = lambda *args, **kwargs: dict(tunnel)
        app.ctl.services = lambda: services
        app.ctl.network = lambda: network
        app.ctl.snapshot = lambda: dict(cpu=12,ram=41,disk={"total":512*GIB,"used":120*GIB,"free":392*GIB},uptime=12*3600+34*60,network=network,budget="within",services=services,tunnel=tunnel)

        provision.seed(data,data/"vault.key")
        process=subprocess.Popen(["sftpgo","serve","-c",str(data),"-l",""],cwd=data,env={"HOME":str(root)},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        servers = []
        try:
            with httpx.Client(trust_env=False,timeout=3) as h:
                header={"X-SFTPGO-API-KEY":(data/"vault.key").read_text()}
                for _ in range(150):
                    try:
                        if h.get(c.api+"/user/dirs",headers=header).is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError("Disposable SFTPGo did not start")
                for scope,path,slug in [(1,"/Project Atlas","project-atlas"),(2,"/Incoming Deliverables","incoming-deliverables")]:
                    r=h.post(c.api+"/user/shares",headers=header,json=dict(name=slug,paths=[path],scope=scope,expires_at=0))
                    r.raise_for_status()
                    sid=next(row["id"] for row in h.get(c.api+"/user/shares",headers=header).json() if row["name"]==slug)
                    asyncio.run(share_aliases.update(sid,share_aliases.Alias(slug=slug,confirm_public=True)))
                    # Use the synthetic link only; a real public request exercises its permission.
                    if scope == 1:
                        h.get(c.api+"/shares/"+sid).raise_for_status()
                    else:
                        h.post(c.api+"/shares/"+sid+"/Sample submission.txt",content=b"Fictional submission").raise_for_status()
            db.init()
            admin_password,user_password=secrets.token_urlsafe(24),secrets.token_urlsafe(24)
            db.login(admin_password,db.bootstrap_token(),{"name":"Demo workspace","interface":"lo","mode":"named","logo":"icon"})
            db.put("owned",owned)
            for username,folder,perms,quota,approval,pw in [
                ("atlas-reviewer","/Project Atlas",["view","upload","download","edit","share"],2*GIB,True,user_password),
                ("archive-reader","/Team Archive",["view","download"],GIB,False,secrets.token_urlsafe(24)),
                ("intake-partner","/Incoming Deliverables",["view","upload"],GIB,True,secrets.token_urlsafe(24)),
            ]:
                w.create(w.Create(username=username,password=pw,folder=folder,permissions=perms,quota_bytes=quota,approval=approval))
            key,cert=root/"demo.key",root/"demo.crt"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+HOST,
                            "-addext","subjectAltName=DNS:"+HOST,"-keyout",str(key),"-out",str(cert)],capture_output=True,check=True)
            servers.append(start_server(app.app, admin_sock))
            servers.append(start_server(gateway.app, public_sock, ssl_keyfile=str(key), ssl_certfile=str(cert)))
            result=subprocess.run(["node","-e",BROWSER,module,chrome,c.origin,str(public_port),admin_password,user_password,str(OUTPUT)],
                                  capture_output=True,text=True,timeout=180)
            if result.returncode:
                raise RuntimeError("Screenshot capture failed: " + result.stderr)
            print(result.stdout.strip())
        finally:
            for server,thread in reversed(servers):
                server.should_exit=True
                thread.join(10)
            admin_sock.close()
            public_sock.close()
            process.terminate()
            process.wait(timeout=15)


if __name__ == "__main__":
    main()
