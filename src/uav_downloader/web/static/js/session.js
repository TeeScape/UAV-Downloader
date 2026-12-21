"use strict";
function switchTab(tab) {
  activeTab = tab;
  $("tab-downloads").classList.toggle("active", tab === "downloads");
  $("tab-library").classList.toggle("active", tab === "library");
  if ($("tab-files")) $("tab-files").classList.toggle("active", tab === "files");
  $("tab-pikpak").classList.toggle("active", tab === "pikpak");
  if ($("tab-history")) $("tab-history").classList.toggle("active", tab === "history");
  if ($("tab-tasks") && $("tab-tasks").classList) $("tab-tasks").classList.toggle("active", tab === "tasks");
  if ($("tasks-view")) $("tasks-view").hidden = tab !== "tasks";
  if ($("tab-admin")) $("tab-admin").classList.toggle("active", tab === "admin");
  $("workspace").hidden = tab !== "downloads";
  $("library-view").hidden = tab !== "library";
  if ($("files-view")) $("files-view").hidden = tab !== "files";
  $("pikpak-view").hidden = tab !== "pikpak";
  if ($("history-view")) $("history-view").hidden = tab !== "history";
  if ($("admin-view")) $("admin-view").hidden = tab !== "admin";
  if (tab === "library" && token) { if ($("global-jobs")) $("global-jobs").hidden = true; refreshLibrary(); }
  else if (token) refreshSystem();
  if (tab === "files" && token) loadFiles(fmPath);
  if (tab === "pikpak" && token) { refreshPikPakStatus(); loadPikPakFolder(ppPath[ppPath.length - 1].id, "", false); }
  if (tab === "history" && token) refreshHistory();
  if (tab === "tasks" && token) refreshTasks();
  if (tab === "admin" && token) { switchAdminSection(activeAdminSec); refreshAdmin(); }
}
async function refresh() {
  if (!watchTimer && token) watchTimer = setTimeout(loadWatches, 1200); clearTimeout(timer);if(!token)return;const id=++readSeq;try{const data=await api("/api/queue");if(id===readSeq)render(data);}catch(error){if(id===readSeq)notice(error.message);}finally{if(token&&id===readSeq&&!document.hidden)timer=setTimeout(refresh,2000);}}
// Close an open row menu when clicking elsewhere or pressing Escape.
if (document.addEventListener) document.addEventListener("click", event => {
  for (const open of document.querySelectorAll(".row-more[open]")) if (!open.contains(event.target)) open.open = false;
});
if (document.addEventListener) document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  for (const open of document.querySelectorAll(".row-more[open]")) { open.open = false; const s = open.querySelector("summary"); if (s) s.focus(); }
});
// Polling stops while the page is hidden and catches up once when it is shown again.
function onVisibility() {
  if (document.hidden) { for (const t of [timer, sysTimer, watchTimer, tasksTimer, libTimer, ppTimer]) clearTimeout(t); watchTimer = null; return; }
  if (!token) return;
  refresh(); refreshSystem();
  if (activeTab === "tasks") refreshTasks();
  if (activeTab === "library") refreshLibrary(true);
  if (activeTab === "pikpak") refreshPikPakStatus();
}
if (document.addEventListener) document.addEventListener("visibilitychange", onVisibility);
async function action(path,body,okMessage) {if(busy)return false;const active=session;busy=true;try{await api(path,body);if(active===session){await refresh();notice(okMessage || "", !!okMessage);return true;}return false;}catch(error){if(active===session)notice(error.message);return false;}finally{if(active===session)busy=false;}}
async function connectWithBasic(user, pass, silent, preEncoded) {
  if($("connect").disabled)return;
  const active=++session;
  $("connect").disabled=true;
  const cleanUser=String(user||"admin").trim()||"admin";
  authUser=cleanUser;
  token=preEncoded ? String(preEncoded) : toBase64Utf8(cleanUser + ":" + String(pass||""));
  $("token").value="";
  // Only a typed login can be a wrong password; a saved one that is rejected has expired.
  loggingIn=!preEncoded;
  try{
    const data=await api("/api/queue");
    if(active===session)loggingIn=false;
    if(active!==session)return;
    saveAuth(token, cleanUser);
    $("auth").hidden=true;
    $("app-shell").hidden=false;
    if($("nav-tabs"))$("nav-tabs").hidden=false;
    $("workspace").hidden=activeTab!=="downloads";
    if($("admin-view"))$("admin-view").hidden=activeTab!=="admin";
    $("disconnect").hidden=false;
    if($("notify-btn"))$("notify-btn").hidden=false;
    if($("admin-user-pill")){$("admin-user-pill").textContent=cleanUser;$("admin-user-pill").hidden=false;}
    notice("");
    render(data);
    timer=setTimeout(refresh,2000);
    sysTimer=setTimeout(refreshSystem,200);
  }catch(error){
    if(active===session){ disconnect(); if(!silent)notice(error.message); }
  }finally{
    if(active===session)loggingIn=false;
    if(active===session)$("connect").disabled=false;
  }
}
$("connect").onclick=()=>connectWithBasic(($("auth-user")?$("auth-user").value:"admin"), $("token").value, false, "");
{ const saved = loadAuth(); if (saved) connectWithBasic(saved.user, "", true, saved.basic); }
$("token").onkeydown=event=>{if(event.key==="Enter")$("connect").click();};
if($("auth-user"))$("auth-user").onkeydown=event=>{if(event.key==="Enter")$("token").focus();};
$("disconnect").onclick=disconnect;
$("tab-downloads").onclick=()=>switchTab("downloads");
$("tab-library").onclick=()=>switchTab("library");
if ($("tab-files")) $("tab-files").onclick=()=>switchTab("files");
$("tab-pikpak").onclick=()=>switchTab("pikpak");
if ($("tab-history")) $("tab-history").onclick=()=>switchTab("history");
if ($("tab-tasks")) $("tab-tasks").onclick=()=>switchTab("tasks");
if ($("tasks-refresh")) $("tasks-refresh").onclick=()=>refreshTasks();
if ($("tab-admin")) $("tab-admin").onclick=()=>switchTab("admin");
