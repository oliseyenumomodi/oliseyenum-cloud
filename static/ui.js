"use strict";
const $ = (s) => document.querySelector(s),
  view = $("#view"),
  notice = $("#notice"),
  header = $("header"),
  aside = $("aside");
let launchProof = null;
if (location.hash.startsWith("#setup=")) {
  launchProof = location.hash.slice(7);
  history.replaceState(null, "", location.pathname);
}
let setup,
  csrf,
  settings,
  path = "/",
  page,
  offset = 0;
const el = (tag, text = "", cls = "") => {
  let n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  return n;
};
const group = (tag, ...kids) => {
  let n = el(tag);
  n.append(...kids);
  return n;
};
const row = (...kids) => {
  let n = group("div", ...kids);
  n.className = "row";
  return n;
};
const card = (title, ...kids) => group("article", el("h2", title), ...kids);
const p = (t) => el("p", t),
  txt = (t) => el("span", t);
const date = (t) => new Date(t * 1000).toLocaleString();
function bytes(n) {
  if (n == null) return "Unavailable";
  let i = Math.min(4, Math.floor(Math.log2(Math.max(1, n)) / 10));
  return (
    (n / 1024 ** i).toFixed(i ? 1 : 0) +
    " " +
    ["B", "KiB", "MiB", "GiB", "TiB"][i]
  );
}
async function api(route, data, method = data === undefined ? "GET" : "POST") {
  let r = await fetch("/api/v1/" + route, {
    method,
    headers: {
      "X-CSRF": csrf || "",
      "Content-Type":
        data instanceof File ? "application/octet-stream" : "application/json",
    },
    body: data instanceof File ? data : JSON.stringify(data),
  });
  let j = await r.json();
  if (!r.ok) {
    if (r.status === 401 && setup?.signed) location.reload();
    throw Error(j.message || "Request failed");
  }
  if (r.status === 202 && j.id) {
    notice.textContent = "Waiting for service…";
    do {
      await new Promise((done) => setTimeout(done, 700));
      j = await api("jobs/" + j.id);
    } while (j.status === "running");
    if (j.status !== "complete") throw Error(j.status);
  }
  return j;
}
async function perform(fn, n) {
  if (n) n.disabled = true;
  notice.textContent = "";
  try {
    await fn();
  } catch (e) {
    notice.textContent = e.message;
  } finally {
    if (n) n.disabled = false;
  }
}
const hint = el("div");
hint.id = "hint";
hint.hidden = true;
document.body.append(hint);
function help(b, t) {
  b.title = t;
  b.setAttribute("aria-description", t);
  b.onfocus = b.onmouseenter = () => {
    hint.textContent = t;
    hint.hidden = false;
  };
  b.onblur = b.onmouseleave = () => (hint.hidden = true);
  b.addEventListener("click", () => (hint.hidden = true));
  return b;
}
function button(label, fn, t, cls = "") {
  let b = el("button", label, cls);
  b.type = "button";
  help(b, t || label);
  b.onclick = () => perform(fn, b);
  return b;
}
function ask(title, msg, ok = "Confirm") {
  let d = $("dialog");
  $("dialog h2").textContent = title;
  $("dialog p").textContent = msg;
  $("dialog .primary").textContent = ok;
  return new Promise((resolve) => {
    d.onclose = () => resolve(d.returnValue === "yes");
    d.querySelector("button").onclick = () => d.close("no");
    d.querySelector("form").onsubmit = (e) => {
      e.preventDefault();
      d.close("yes");
    };
    d.returnValue = "";
    d.showModal();
  });
}
function field(name, title, type = "text", v = "", required = true) {
  let n = el(Array.isArray(type) ? "select" : "input");
  n.name = name;
  n.required = required;
  if (Array.isArray(type)) {
    for (let item of type) {
      let o = el("option", Array.isArray(item) ? item[1] : item);
      o.value = Array.isArray(item) ? item[0] : item;
      n.append(o);
    }
  } else n.type = type;
  if (v !== "") n.value = v;
  return group("label", title, n);
}
function form(fields, label, fn) {
  let b = help(el("button", label, "primary"), label),
    f = group("form", ...fields, b);
  f.onsubmit = (e) => {
    e.preventDefault();
    hint.hidden = true;
    let data = Object.fromEntries(new FormData(f));
    for (let n of f.querySelectorAll("input[type=number]"))
      data[n.name] = Number(n.value);
    perform(() => fn(data), b);
  };
  return f;
}
const password = (key = "password", title = "Passphrase") =>
  field(key, title, "password");
const preferences = (s = {}) => [
  field("name", "Server name", "text", s.name || "My cloud"),
  field(
    "interface",
    "Network interface",
    setup.interfaces,
    s.interface || setup.interfaces.find((i) => i !== "lo"),
  ),
  field(
    "mode",
    "Preferred access · always starts private",
    [
      ["local", "Local only"],
      ["quick", "Temporary link"],
      ["named", "Custom domain"],
    ],
    s.mode,
  ),
  field(
    "logo",
    "Brand artwork",
    [
      ["original", "Original mark"],
      ["icon", "Compact icon"],
    ],
    s.logo,
  ),
];
function auth() {
  let f = setup.first,
    box = el("div", "", "auth"),
    img = el("img");
  img.src = "/assets/logo.webp";
  img.alt = "";
  box.append(
    img,
    el("h1", "OLISEYENUM CLOUD"),
    p("Your machine. Your files. Your cloud."),
    el("h2", f ? "Set up your server" : "Administrator sign in"),
  );
  let storageLabel = p("Dedicated storage · " + setup.root);
  let fields = f
    ? [
        ...(launchProof ? [field("proof", "", "hidden", launchProof), p("Setup verified by the desktop app.")] : [password("proof", "One-time setup code"), p("Open Oliseyenum Cloud from your application menu to start guided setup.")]),
        password("password", "New passphrase · at least 8 characters"),
        ...preferences(),
        storageLabel,
        ...(setup.local ? [button("Choose storage folder", async () => {
          const proof = box.querySelector('input[name="proof"]')?.value;
          if (!proof) throw Error("Open the desktop app to verify setup first.");
          const result = await api("setup/storage", {proof});
          setup.root = result.root; storageLabel.textContent = "Dedicated storage · " + result.root;
        }, "Pick a parent folder on your local disk", "secondary")] : []),
        p(
          Object.entries(setup.ports)
            .map(([k, v]) => k + " " + v)
            .join("  ·  "),
        ),
      ]
    : [password()];
  box.append(
    form(
      fields,
      f ? "Create administrator" : "Sign in",
      async ({ proof, password, ...rest }) => {
        await api(
          f ? "bootstrap" : "auth/login",
          f ? { proof, password, settings: rest } : { password },
        );
        location.reload();
      },
    ),
    el("small", "OLISEYENUM STUDIO"),
  );
  view.replaceChildren(box);
}
const sections = [
  "Overview",
  "Files",
  "Sharing",
  "Users",
  "Tunnels",
  "Services",
  "Network",
  "Analytics",
  "Security",
  "Backups",
  "Logs",
  "Settings",
];
const paths = [
  "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  "M2 6h8l2 3h10v11H2z",
  "M9 15l6-6M7 11l-3 3a5 5 0 0 0 7 7l3-3M17 13l3-3a5 5 0 0 0-7-7l-3 3",
  "M15 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM5 20v-2a7 7 0 0 1 14 0v2M20 8h3M21.5 6.5v3",
  "M2 12h20M12 2a10 10 0 1 0 .01 0M12 2q-8 10 0 20q8-10 0-20",
  "M3 3h18v7H3zM3 14h18v7H3zM7 6v1m0 10v1",
  "M2 12h5l3-8 4 16 3-8h5",
  "M4 20V9m8 11V3m8 17v-7",
  "M12 2l9 4v6q-1 7-9 10-8-3-9-10V6z",
  "M3 7h18v14H3zM2 3h20v4H2zM9 12h6",
  "M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h4",
  "M3 7h18M3 17h18M8 4v6m8 4v6",
];
function shell() {
  aside.hidden = header.hidden = false;
  $(".brand img").src =
    settings.logo === "icon" ? "/assets/icon.png" : "/assets/logo.webp";
  sections.forEach((s, i) => {
    if(s === "Users" && !setup.local) return;
    const groupLabel={"Files":"Storage","Tunnels":"Connection","Analytics":"System"}[s];
    if(groupLabel) $("nav").append(el("small",groupLabel,"nav-label"));
    let a = el("a", s);
    a.href = "#" + s;
    let svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"),
      line = document.createElementNS(svg.namespaceURI, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    line.setAttribute("d", paths[i]);
    line.setAttribute("stroke", "currentColor");
    line.setAttribute("stroke-width", "1.7");
    line.setAttribute("fill", "none");
    svg.append(line);
    a.prepend(svg);
    $("nav").append(a);
  });
  header.replaceChildren(
    el("strong", settings.name),
    button("Refresh", render, "Reload this view"),
    button(
      "Theme",
      () => {
        document.documentElement.classList.toggle("light");
        localStorage.light =
          document.documentElement.classList.contains("light");
      },
      "Switch light and dark appearance",
    ),
    button(
      "Help",
      () =>
        ask(
          "Console help",
          "Select Services to start local files. Create a folder share, then use Tunnels to open access. Stop sharing closes the public tunnel and leaves local storage running. Emergency stop under Services stops all file access. Keyboard focus shows each action’s explanation.",
          "Close",
        ),
      "Show touch and keyboard help",
    ),
    button(
      "Sign out",
      async () => {
        await api("auth/logout", {});
        location.reload();
      },
      "Revoke your session",
    ),
  );
}
function entry(title, ...kids) {
  let n = row(txt(title), ...kids);
  n.classList.add("entry");
  return n;
}
function metric(title, value, percent) {
  let n = group("article", el("small", title), el("b", value));
  n.className = "metric";
  if (percent != null) {
    let bar = el("progress");
    bar.max = 100;
    bar.value = percent;
    bar.setAttribute("aria-label", title);
    n.append(bar);
  }
  return n;
}
function grid(...a) {
  let n = group("div", ...a);
  n.className = "grid";
  return n;
}
function copy(url) {
  return button(
    "Copy link",
    async () => {
      await navigator.clipboard.writeText(url);
      notice.textContent = "Link copied";
    },
    "Copy this URL to your clipboard",
  );
}
const disrupt = "Active transfers may be interrupted.";
function emergencyStop() {
  return button("Emergency stop",async()=>{
    if(await ask("Stop all sharing and storage?","Public access and local file services will stop immediately. "+disrupt)){
      await api("modes",{mode:"emergency",confirm:true});await render();
    }
  },"Immediately stop public access and local file service","danger");
}
function status(t) {
  const sharing=t.mode!=="private", storage=t.storage;
  let box=card(
    t.connected?"Public sharing is on":sharing?"Public connection unavailable":"Private access",
    p(t.connected?"Anyone with a valid share link or authorised user account can connect.":sharing?"Public sharing is not verified. Stop sharing or check the tunnel.":"Internet access is off."),
    el("p",storage?"Local storage is running.":"Local storage is stopped. Use Services to start it.",storage?"":"muted")
  );
  const badges=row(el("span",t.connected?"● Public online":sharing?"● Connection unavailable":"● Private", "access-badge "+(t.connected?"live":sharing?"warning":"private")),
    el("span",storage?"● Storage running":"● Storage stopped","access-badge "+(storage?"live":"warning")));
  badges.setAttribute("role","status");badges.setAttribute("aria-live","polite");
  box.prepend(el("div","Access status","kicker"),badges);
  box.className="hero";
  if(t.url)box.append(row(txt(t.url),button("Copy a folder link",()=>location.hash="Sharing","Choose a specific share to copy")));
  if(t.until===0 && sharing)box.append(p("Unlimited duration · stop sharing when you are finished."));
  else if(t.until){const timer=el("small");timer.dataset.end=t.until;box.append(timer);}
  if(sharing)box.append(row(button("Stop sharing",async()=>{
    if(await ask("Stop internet sharing?","Local files stay available. "+disrupt)){
      await api("modes",{mode:"private",confirm:true});await render();
    }
  },"Disconnect the public tunnel","primary")));
  else if(page!=="Tunnels")box.append(row(button("Start sharing",()=>location.hash="Tunnels","Choose a tunnel and sharing duration","primary")));
  return box;
}
setInterval(() => {
  let timer = $("[data-end]");
  if (timer) {
    let s = Math.max(0, Math.ceil(+timer.dataset.end - Date.now() / 1000));
    timer.textContent =
      "Time remaining · " + Math.floor(s / 60) + "m " + (s % 60) + "s";
    if (!s) perform(render);
  }
}, 1000);
function units(data, controls = false) {
  let box = card("Managed services");
  if (!Object.keys(data).length) box.append(p("Service status unavailable."));
  for (let [name, v] of Object.entries(data)) {
    let line = entry(
      {
        files: "SFTPGo storage",
        gateway: "Recipient gateway",
        tunnel: "Cloudflare tunnel",
      }[name],
      el("span", v.running, v.running === "active" ? "good" : ""),
      el("small", "Boot · " + v.boot + "   /   RAM · " + bytes(v.memory)),
    );
    box.append(line);
    if (controls && name !== "tunnel" && (!setup.local || name === "files"))
      box.append(
        row(
          ...(setup.local
            ? ["start", "stop", "restart"]
            : ["start", "stop", "restart", "enable", "disable"]
          ).map((action) => {
            let msg = {
              start: "Start this service locally.",
              stop: "Go private and stop this service. " + disrupt,
              restart: "Go private and restart this service. " + disrupt,
              enable: "Start locally at boot. Public access remains private.",
              disable: "Remove boot startup without stopping the service.",
            }[action];
            return button(
              action,
              async () => {
                if (
                  ["stop", "restart"].includes(action) &&
                  !(await ask(action + " " + name, msg))
                )
                  return;
                await api("services/" + name + "/actions", {
                  action,
                  confirm: true,
                });
                await render();
              },
              msg,
            );
          }),
        ),
      );
  }
  return box;
}
function netgrid(net) {
  return grid(
    ...["rx", "tx", "day", "month"].map((k, i) =>
      metric(
        ["Receiving", "Sending", "Today", "This month"][i],
        bytes(net[k]) + (i < 2 && net[k] != null ? "/s" : ""),
      ),
    ),
  );
}
async function files() {
  let content=card(path==="/"?"My storage":path),join=n=>(path==="/"?"":path)+"/"+n;
  function open(dir){path=dir;return render();}
  const crumbs=el("div","","breadcrumbs");
  crumbs.append(button("Storage",()=>open("/"),"Open storage root"));
  let dir="";
  for(const part of path.split("/").filter(Boolean)){
    dir+="/"+part;const dest=dir;
    crumbs.append(txt("/"),button(part,()=>open(dest),"Open "+dest));
  }
  const toolbar=el("div","","file-toolbar");
  const tools=el("div","","file-tools");
  tools.hidden=true;
  const folderForm=form([field("folder","New folder name")],"Create folder",async d=>{
    await api("folders?path="+encodeURIComponent(join(d.folder)),{});await render();
  });
  const uploadForm=form([field("file","Upload file · up to 100 MB","file")],"Upload",async d=>{
    notice.textContent="Uploading…";await api("upload?path="+encodeURIComponent(join(d.file.name)),d.file);await render();
  });
  function chooseTool(which){
    tools.hidden=false;folderForm.hidden=which!=="folder";uploadForm.hidden=which!=="upload";
    (which==="folder"?folderForm:uploadForm).querySelector("input").focus();
  }
  toolbar.append(crumbs,button("New folder",()=>chooseTool("folder"),"Create a folder in "+path),button("Upload files",()=>chooseTool("upload"),"Upload into "+path,"primary"));
  if(path!=="/")toolbar.append(button("Up one level",()=>open(path.slice(0,path.lastIndexOf("/"))||"/")),button("Share folder",()=>location.hash="Sharing","Create a link for "+path));
  tools.append(folderForm,uploadForm,button("Cancel",()=>{tools.hidden=true;},"Close file creation or upload"));
  content.append(toolbar,tools);
  view.append(content);
  let entries=await api("files?path="+encodeURIComponent(path));
  const search=el("input");search.type="search";search.placeholder="Search this folder";search.setAttribute("aria-label","Search this folder");
  const top=el("div","","file-list-top"), count=el("strong");
  top.append(count,search);content.append(top);
  const list=el("div","","file-list");content.append(list);
  function paint(){
    list.replaceChildren();
    const query=search.value.trim().toLowerCase();
    const rows=entries.filter(f=>f.name.toLowerCase().includes(query)).sort((a,b)=>((b.mode>>>31)-(a.mode>>>31))||a.name.localeCompare(b.name));
    count.textContent=rows.length+" item"+(rows.length===1?"":"s");
    const hd=el("div","","file-list-header");hd.append(txt("Name"),txt("Size"),txt("Actions"));list.append(hd);
    if(!rows.length){list.append(p(query?"No matching files or folders.":"This folder is empty."));return;}
    for(const f of rows){
      const directory=!!(f.mode>>>31), item=el("div","","file-row"), name=el("div","","file-name");
      name.append(el("span","","file-glyph "+(directory?"folder":"file")),txt(f.name));
      let action;
      if(directory)action=button("Open",()=>open(join(f.name)),"Open "+f.name);
      else{action=el("a","Download","link");action.download=f.name;action.href="/api/v1/download?path="+encodeURIComponent(join(f.name));}
      action.classList.add("file-action");
      item.append(name,el("span",directory?"—":bytes(f.size),"file-size"),action);list.append(item);
    }
  }
  search.oninput=paint;paint();
}
async function sharing() {
  view.append(
    card(
      "Share a folder",
      p(
        "Select a specific folder in Files; the storage root cannot be shared. Anyone with a live link can use it unless you set a password.",
      ),
      form(
        [
          accountFolderPicker(path === "/" ? "" : path,[],"path","Folder to share"),
          field("scope", "Access", [
            [1, "Browse & download"],
            [3, "Browse, download & upload"],
            [2, "Upload only"],
          ]),
          field("minutes", "Expiry in minutes · 0 = never expires", "number", 60),
          field("uses", "Use limit · 0 for unlimited", "number", 0),
          field(
            "password",
            "Optional password · 8+ characters",
            "password",
            "",
            false,
          ),
        ],
        "Create share",
        async (d) => {
          if(!d.path||d.path==="/")throw Error("Choose a folder to share.");
          const protection=d.password?"Password-protected. ":"Anyone with the link can access the folder while sharing is online. ";
          if (
            await ask(
              "Share " + d.path + "?",
              protection+(d.minutes === 0 ? "This link never expires; revoke it manually." : "The link expires after "+d.minutes+" minutes."),
            )
          ) {
            await api("shares", { ...d, scope: +d.scope });
            await render();
          }
        },
      ),
    ),
  );
  let t = await api("tunnels"),
    links = await api("shares"),
    box = card(
      "Folder links",
      p(
        t.url
          ? "Use guest as the username for protected downloads."
          : "Links become available when the tunnel is connected.",
      ),
    );
  if (!links.length) box.append(p("No shares yet."));
  for (let s of links) {
    const line=el("div","","share-row"), title=el("div");
    const scope=s.scope===1?"Browse & download":s.scope===2?"Upload only":"Browse & upload";
    title.append(el("strong",s.paths.join(", ")),el("span",scope+" · "+(s.password_protected?"Password protected":"Public link")+" · "+(s.used_tokens??0)+" uses · "+(s.expires_at?"Expires "+date(s.expires_at/1000):"Never expires"),"share-meta"));
    if(s.alias)title.append(el("span","/f/"+s.alias,"share-meta"));
    let url=t.url+(s.scope===2?"/w/":"/b/")+s.id+(s.scope===3?"/rw":"");
    let actions=el("div","","share-actions");
    if(t.url){
      actions.append(copy(s.alias?t.url+"/f/"+s.alias:url));
      if(s.scope!==2)actions.append(button("Copy ZIP link",async()=>{await navigator.clipboard.writeText(t.url+"/s/"+s.id);notice.textContent="ZIP link copied."}));
    }else actions.append(txt("Offline"));
    actions.append(button("Revoke",async()=>{if(await ask("Revoke share?",disrupt)){await api("shares/"+s.id,{},"DELETE");await render();}},"Revoke this share","danger"));
    line.append(title,actions);
    if(setup.local){
      const details=el("details"),password=field("password",s.password_protected?"Change password (optional)":"Password (optional · 8+ characters)","password","",false);
      password.querySelector("input").minLength=8;password.querySelector("input").autocomplete="new-password";
      const fields=[field("slug","Friendly name (letters, numbers, hyphens)","text",s.alias||""),password];
      if(s.password_protected)fields.push(checkField("remove_password","Remove existing password (make link public)"));
      details.append(el("summary",s.alias?"Edit friendly link · /f/"+s.alias:"Create a friendly link"),
        p("A memorable name is optional. Passwords are your choice. Anyone who knows or guesses an unprotected link can access this folder."),
        form(fields,"Save friendly link",async data=>{
          const remove=!!data.remove_password;
          if(remove&&data.password)throw Error("Choose either a new password or removal, not both.");
          const isPublic=remove||(!s.password_protected&&!data.password);
          if(isPublic&&!await ask("Make friendly link public?","Anyone who knows or guesses this readable URL can access the shared folder when internet sharing is online."))return;
          if(data.password&&!await ask("Set share password?","This password will also protect the original share link."))return;
          await api("shares/"+s.id+"/alias",{slug:data.slug.trim().toLowerCase().replace(/ +/g,"-"),password:data.password,remove_password:remove,confirm_public:isPublic},"PUT");
          await render();
        }));
      if(s.alias)details.append(button("Remove friendly name",async()=>{if(await ask("Remove friendly link?","The friendly name will stop working, but the original share remains available.")){await api("shares/"+s.id+"/alias",{},"DELETE");await render();}}));
      line.append(details);
    }
    box.append(line);
  }
  view.append(box);
}

const accountPermissions = [
  ["view", "Browse assigned folder"],
  ["download", "Download files"],
  ["upload", "Upload files"],
  ["edit", "Create folders and rename"],
  ["share", "Create share links"],
];
function checkField(name, title, checked=false) {
  const input=el("input");
  input.type="checkbox"; input.name=name; input.checked=checked;
  const label=group("label", input, txt(title)); label.className="check-row";
  return label;
}
function accountFolderPicker(initial,otherAccounts,inputName="folder",label="Assigned folder") {
  const box=el("div","","folder-picker"), selected=el("p"), input=el("input"), panel=el("div","","folder-picker-panel");
  input.name=inputName;input.type="hidden";input.value=initial||"";
  selected.setAttribute("role","status");
  panel.hidden=true;
  const conflicts=folder=>otherAccounts.some(a=>a.folder===folder || a.folder.startsWith(folder+"/") || folder.startsWith(a.folder+"/"));
  const showSelected=()=>selected.textContent=input.value?"Selected: "+input.value:"No folder selected";
  function choose(folder){
    if(folder==="/"||conflicts(folder))throw Error("Choose an available folder, not the storage root.");
    input.value=folder;showSelected();panel.hidden=true;
  }
  async function browseFolder(folder){
    panel.hidden=false;panel.replaceChildren(p("Loading folders…"));
    const entries=await api("files?path="+encodeURIComponent(folder));
    const bar=row(txt(folder==="/"?"Storage root":folder));
    if(folder!=="/"){
      const parent=folder.substring(0,folder.lastIndexOf("/"))||"/";
      bar.append(button("Up",()=>browseFolder(parent)));
      if(!conflicts(folder))bar.append(button("Select this folder",()=>choose(folder)));
      else bar.append(txt("Already assigned or overlaps another account"));
    }
    panel.replaceChildren(bar);
    const dirs=entries.filter(f=>(f.mode>>>31)===1);
    if(!dirs.length)panel.append(p("No subfolders here. Create a folder from Files if needed."));
    for(const f of dirs){
      const child=(folder==="/"?"":folder)+"/"+f.name;
      const controls=[button("Open",()=>browseFolder(child),"Open "+f.name)];
      if(!conflicts(child))controls.push(button("Select "+f.name,()=>choose(child)));
      else controls.push(txt("Unavailable for assignment"));
      panel.append(entry("📁 "+f.name,...controls));
    }
    panel.append(button("Close picker",()=>{panel.hidden=true;}));
  }
  box.append(el("h3",label),input,selected,button("Choose folder",()=>browseFolder("/"),"Browse the actual storage folders"),panel);
  showSelected();
  return box;
}
function accountForm(account=null,accounts=[]) {
  const edit=!!account, pass=field("password",edit?"New passphrase (optional)":"Initial passphrase (8+ characters)","password","",!edit);
  pass.querySelector("input").autocomplete="new-password";
  pass.querySelector("input").minLength=8;
  const permissions=account?.permissions || ["view","download"];
  const formFields=[
    ...(!edit?[field("username","Username","text")]:[]),pass,
    accountFolderPicker(account?.folder || "", accounts.filter(a=>a.id!==account?.id)),
    field("quota_mb","Storage limit (MiB)","number",account?Math.ceil(account.quota_bytes/1048576):512),
    ...accountPermissions.map(([name,title])=>checkField("permission_"+name,title,permissions.includes(name))),
    checkField("approval","Require admin approval for uploads",account?.approval??true),
    ...(edit?[checkField("enabled","Account enabled",account.enabled)]:[])
  ];
  const f=form(formFields, edit?"Save access":"Create account", async (data)=>{
    if(!data.folder||data.folder==="/")throw Error("Select an available folder first.");
    const policy={
      folder:data.folder, quota_bytes:data.quota_mb*1048576,
      permissions:accountPermissions.filter(([name])=>data["permission_"+name]).map(([name])=>name),
      approval:!!data.approval,
    };
    if(edit){policy.enabled=!!data.enabled;if(data.password)policy.password=data.password;}
    else{policy.username=data.username;policy.password=data.password;}
    if(!await ask(edit?"Update "+account.username+"?":"Create "+data.username+"?",edit?"The new access rules apply immediately. Disabling an account removes access to its workspace and delegated links.":"This person will only have access to the assigned folder and the permissions selected."))return;
    await api(edit?"accounts/"+encodeURIComponent(account.id):"accounts",policy,edit?"PATCH":"POST");
    await render();
  });
  f.classList.add("account-form");
  return f;
}
async function managedUsers(){
  if(!setup.local){view.append(p("Managed user accounts are available in the local desktop edition."));return;}
  const [accounts,pending,t]=await Promise.all([api("accounts"),api("account-uploads"),api("tunnels")]);
  view.append(card("User access",p("Create accounts for specific folders. Permissions and upload approval are enforced by the server. The storage root and administrator console stay private."),
      t.url?row(txt("Sign-in portal"),copy(t.url+"/account")):p("The user portal is available while a verified public tunnel is active."),
      grid(metric("Accounts",accounts.length),metric("Pending uploads",pending.length))));
  const review=card("Upload review",p("Files awaiting approval are isolated and will not appear in shared folders."));
  if(!pending.length)review.append(p("No pending files."));
  for(const x of pending) {
    const download=el("a","Inspect file","link");
    download.href="/api/v1/account-uploads/"+encodeURIComponent(x.id)+"/download"; download.download="";
    review.append(entry(x.username+" · "+x.path+" · "+bytes(x.size),row(download,
      button("Approve",async()=>{if(await ask("Approve upload?","The file will become visible in its assigned folder.")){await api("account-uploads/"+encodeURIComponent(x.id)+"/decision",{approve:true});await render();}}),
      button("Reject",async()=>{if(await ask("Reject upload?","The pending copy will not be added to the assigned folder.")){await api("account-uploads/"+encodeURIComponent(x.id)+"/decision",{approve:false});await render();}},"Reject pending file","danger"))));
  }
  view.append(review,card("New user",accountForm(null,accounts)));
  const list=card("Managed accounts");
  if(!accounts.length)list.append(p("No accounts yet. Add a user and assign a folder above."));
  for(const a of accounts) {
    const details=el("details"), summary=el("summary",a.username+" · "+a.folder+" · "+(a.enabled?"Enabled":"Disabled")), hist=el("div");
    details.append(summary,p("Permissions: "+(a.permissions.join(", ")||"None")+" · Storage quota "+bytes(a.quota_bytes)+(a.approval?" · Upload approval":"")),accountForm(a,accounts),button("Access history",async()=>{
      const history=await api("accounts/"+encodeURIComponent(a.id)+"/history");hist.replaceChildren(el("h3","Recent activity"));if(!history.length)hist.append(p("No events yet."));for(const event of history)hist.append(entry(date(event.created)+" · "+event.action,txt(event.path || "")));
    }),hist);
    list.append(details);
  }
  view.append(list);
}

async function tunnels() {
  let t = await api("tunnels"),
    s = await api("schedule");
  view.append(status(t));
  if(t.mode === "private") view.append(
    card(
      "Start internet sharing",
      p(
        "Cloudflare processes traffic. Temporary URLs change after restart, have no SLA and are intended for testing. Sleep or loss of connectivity interrupts sharing.",
      ),
      form(
        [
          field(
            "kind",
            "Connection",
            [
              ["quick", "Temporary · no domain"],
              ["named", "Custom domain"],
            ],
            t.owned?.ready || settings.mode === "named" ? "named" : "quick",
          ),
          field("minutes", "Duration · 0 = unlimited; 1–1440 minutes", "number", s.minutes),
        ],
        "Start sharing",
        async (d) => {
          if (
            await ask(
              "Enable public sharing?",
              d.kind +
                " · All unexpired shares may be reachable for " +
                (d.minutes === 0 ? "an unlimited period until you stop sharing." : d.minutes + " minutes."),
            )
          ) {
            await api("modes", { ...d, mode: "online", confirm: true });
            await render();
          }
        },
      ),
    ),
  );
  let auth=await api("tunnels/oauth/status");
  const box=card("Cloudflare custom domain");
  const provisioned=!!t.owned?.ready;
  const namedConnected=provisioned&&t.mode==="named"&&t.connected;
  let manage=box;
  if(t.owned){
    const title=namedConnected?"Cloudflare connected":provisioned?"Cloudflare configured":"Cleanup required";
    const connection=el("span","● "+title,"access-badge "+(namedConnected?"live":provisioned?"private":"warning"));
    connection.setAttribute("role","status");
    box.append(row(connection),el("h3",t.owned.hostname),
      p(namedConnected?"The named tunnel is online. No Cloudflare sign-in is needed to keep it running.":provisioned?"Your custom domain and tunnel are saved. Start custom-domain sharing whenever you need it. No sign-in is required again.":"The saved tunnel needs cleanup before a new connection can be created."));
    if(namedConnected){
      const portal=el("a","Open user dashboard","link");
      portal.href=t.url+"/account";portal.target="_blank";portal.rel="noopener noreferrer";
      box.append(row(portal,copy(t.url+"/account")));
    }
    manage=el("details");
    manage.append(el("summary","Manage Cloudflare resources"),
      p("Cloudflare management authorisation is temporary and separate from the provisioned tunnel. Authorise only when changing or removing DNS and tunnel resources."));
    box.append(manage);
  }else{
    box.append(p("Connect your Cloudflare account, select your domain and choose an available hostname. The connection is saved once provisioned."));
  }
  if(auth.configured){
    manage.append(p(auth.connected?"Management session authorised.":t.owned?"Management session not authorised. Your existing tunnel is unaffected.":"Sign in to Cloudflare and approve the requested tunnel and DNS permissions."));
    manage.append(auth.connected?button("End management session",async()=>{
      await api("tunnels/oauth/disconnect",{});await render();
    },"End the temporary Cloudflare authorisation, not the connector"):button(t.owned?"Authorise management":"Connect Cloudflare",async()=>{
      const result=await api("tunnels/oauth/start",{});location.assign(result.url);
    },"Authorise through Cloudflare","primary"));
  }else manage.append(p("One-click Cloudflare management is not configured in this build."));
  const cfLink=el("a","Manual setup: Cloudflare API tokens");
  cfLink.href="https://dash.cloudflare.com/profile/api-tokens";cfLink.target="_blank";cfLink.rel="noopener noreferrer";
  manage.append(cfLink);
  const token=field("token","Manual provisioning token","password","",false),
    value=()=>auth.connected?"":token.querySelector("input").value;
  token.querySelector("input").autocomplete="new-password";
  if(!auth.connected)manage.append(token);
  if(t.owned){
    if(t.mode!=="private")manage.append(p("Stop sharing before removing Cloudflare resources."));
    else manage.append(button("Remove resources",async()=>{
      if(await ask("Remove owned DNS and tunnel?",t.owned.hostname)){
        await api("tunnels/named/cleanup?confirm=true",{token:value()});await render();
      }
    },"Remove the saved DNS and tunnel","danger"));
  }
  else
    box.append(
      button(
        "Find zones",
        async () => {
          let zones = await api("tunnels/named/zones", { token: value() });
          if (!zones.length) throw Error("No active zones visible.");
          box.querySelector("form")?.remove();
          box.append(
            form(
              [
                field(
                  "zone",
                  "Zone",
                  zones.map((z) => [z.zone, z.name]),
                ),
                field("hostname", "Full hostname"),
              ],
              "Preview changes",
              async (d) => {
                let plan = await api("tunnels/named/preview", {
                  ...d,
                  token: value(),
                });
                if (
                  await ask(
                    "Create tunnel and proxied CNAME?",
                    plan.hostname +
                      " → " +
                      plan.target +
                      " · A new Cloudflare tunnel and DNS record will be created.",
                  )
                ) {
                  await api("tunnels/named/apply", {
                    token: value(),
                    confirmation: plan.confirmation,
                  });
                  await render();
                }
              },
            ),
          );
        },
        "List active zones without making changes",
      ),
    );
  view.append(box);
}
async function render() {
  hint.hidden = true;
  notice.textContent = "";
  page = sections.includes(location.hash.slice(1))
    ? location.hash.slice(1)
    : "Overview";
  for (let a of $("nav").children) {
    if (a.textContent === page) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  view.replaceChildren(el("div", "Local console", "kicker"), el("h1", page));
  let load = p("Loading…");
  view.append(load);
  try {
    if (page === "Overview") {
      let x = await api("overview");
      view.append(
        status(x.tunnel),
        grid(
          metric("CPU", x.cpu + "%", x.cpu),
          metric("Memory", x.ram + "%", x.ram),
          metric(
            "Disk available",
            bytes(x.disk.free),
            (100 * x.disk.used) / x.disk.total,
          ),
          metric(
            "Uptime",
            Math.floor(x.uptime / 3600) +
              "h " +
              Math.floor((x.uptime % 3600) / 60) +
              "m",
          ),
        ),
        units(x.services),
        el("h2", "Interface · " + x.network.interface),
        netgrid(x.network),
        p("Budget · " + x.budget),
      );
    } else if (page === "Services")
      view.append(
        card(
          "Sharing stack",
          p(
            setup.local
              ? "Manage your local file server here. Use Tunnels for time-limited public access."
              : "Start files to browse local storage. The tunnel runs only during a confirmed sharing window.",
          ),
        ),
        units(await api("services"), true),
        card("Safety controls",p("Emergency stop immediately disconnects the public tunnel and stops local storage. Use only when you need to stop all file access."),emergencyStop()),
      );
    else if (page === "Files") await files();
    else if (page === "Sharing") await sharing();
    else if (page === "Users") await managedUsers();
    else if (page === "Tunnels") await tunnels();
    else if (page === "Network") {
      let n = await api("network"),
        b = await api("budget");
      view.append(
        p(
          n.interface +
            " · Interface traffic includes other apps. Totals come from vnStat and can differ from carrier bills.",
        ),
        netgrid(n),
        card(
          "Data budget",
          p(
            "Automatic offline closes the tunnel when totals reach your limit or become unavailable.",
          ),
          form(
            [
              field("period", "Reset period", ["day", "month"], b.period),
              field("limit", "Bytes · 0 disables budget", "number", b.limit),
              field(
                "action",
                "Policy",
                [
                  ["warn", "Warn locally"],
                  ["offline", "Automatically go private"],
                ],
                b.action,
              ),
            ],
            "Save budget",
            async (d) => {
              await api("budget", d, "PUT");
              notice.textContent = "Budget saved";
            },
          ),
        ),
      );
    } else if (page === "Analytics") {
      let a = await api("analytics"),
        box = card("Resource history", p("Latest samples · every 30 seconds"));
      view.append(
        card(
          "Share use",
          p(
            a.shares
              ? a.shares.reduce((sum, s) => sum + (s.used_tokens??0), 0) +
                  " uses across " +
                  a.shares.length +
                  " current shares. Uses may include interrupted transfers."
              : "Start storage to read share counters.",
          ),
        ),
        card(
          "Completed streams · last 24 hours",
          ...(a.transfers.length
            ? a.transfers.map((t) =>
                entry(
                  t.channel + " " + t.direction,
                  txt(t.count + " transfers"),
                  txt(bytes(t.bytes)),
                ),
              )
            : [p("No transfers recorded.")]),
        ),
        box,
      );
      if (!a.history.length) box.append(p("Waiting for the first sample."));
      for (let x of a.history)
        box.append(
          entry(
            date(x.ts),
            txt("CPU " + x.cpu + "%"),
            txt("RAM " + x.ram + "%"),
            txt("Received " + bytes(x.network.rx) + "/s"),
          ),
        );
    } else if (page === "Security")
      view.append(
        card(
          "Administrator",
          p("Changing your passphrase revokes all sessions."),
          form(
            [
              password("current", "Current passphrase"),
              password("password", "New passphrase · 8+ characters"),
            ],
            "Change passphrase",
            async (d) => {
              await api("auth/password", d);
              location.reload();
            },
          ),
        ),
      );
    else if (page === "Backups") {
      let box = card(
        "Configuration snapshots",
        p(
          "Keeps the latest 25 local settings, schedule and budget snapshots. Files, credentials, shares and Cloudflare resources are excluded.",
        ),
        button(
          "Create snapshot",
          async () => {
            await api("backups", {});
            await render();
          },
          "Save the current configuration",
          "primary",
        ),
      );
      view.append(box);
      let rows = await api("backups");
      if (!rows.length) box.append(p("No snapshots yet."));
      for (let r of rows)
        box.append(
          entry(
            date(r.ts),
            button("Restore", async () => {
              if (await ask("Restore configuration?", date(r.ts))) {
                await api("backups/" + r.id + "/restore", { confirm: true });
                location.reload();
              }
            }),
          ),
        );
    } else if (page === "Logs") {
      let box = card("Audit history"),
        list = await api("audit?offset=" + offset);
      for (let r of list)
        box.append(entry(date(r.ts), txt(r.action), txt(r.result)));
      if (offset)
        box.append(
          button("Newer", () => {
            offset -= 50;
            return render();
          }),
        );
      if (list.length === 50)
        box.append(
          button("Older", () => {
            offset += 50;
            return render();
          }),
        );
      view.append(box);
    } else if (page === "Settings") {
      let s = await api("schedule");
      view.append(
        card(
          "Server preferences",
          p("Storage · " + setup.root),
          form(preferences(settings), "Save settings", async (d) => {
            await api("settings", d, "PUT");
            location.reload();
          }),
        ),
        card(
          "Default timer",
          form(
            [field("minutes", "Minutes per new tunnel · 0 = unlimited", "number", s.minutes)],
            "Save timer",
            async (d) => {
              await api("schedule", d, "PUT");
              notice.textContent = "Timer saved";
            },
          ),
        ),
      );
    }
  } finally {
    load.remove();
  }
}
document.documentElement.classList.toggle(
  "light",
  localStorage.light !== "false",
);
perform(async () => {
  setup = await api("setup");
  csrf = setup.csrf;
  if (!setup.signed) return auth();
  settings = await api("settings");
  shell();
  window.onhashchange = () => perform(render);
  await render();
});
