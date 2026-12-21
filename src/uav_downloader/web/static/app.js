"use strict";
let token = "", authUser = "admin", activeAdminSec = "overview", timer = null, libTimer = null, ppTimer = null, sysTimer = null, activeTab = "downloads", busy = false, loggingIn = false;
let lastView = null, session = 0, readSeq = 0, libData = null, editingSubPath = "", subEditorDirty = false, histData = [], wmDragging = false, libPollRender = false, lastLibSig = "", libSearchTimer = null;
let fmPath = "", fmData = null, fmEditingPath = "";
let ppPath = [{id:"", name:"PikPak"}], ppItems = [], ppNext = "", ppTask = {status:"idle"}, ppConvTask = {status:"idle"}, ppExpTask = {status:"idle"};
const CONVERTOR_URL = "https://convertor.teerapol-k.com/";
let libBatchBusy = false;
const libSelected = new Set(), ppSelected = new Set(), fmSelected = new Set(), openStudios = new Set(), studioTabs = new Map(), wmState = new Map();
const AUTH_KEY = "uav_web_basic_v1", AUTH_TTL_MS = 365 * 24 * 60 * 60 * 1000;
function toBase64Utf8(str) {
  const utf8 = unescape(encodeURIComponent(String(str || "")));
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  let out = "", i = 0;
  while (i < utf8.length) {
    const c1 = utf8.charCodeAt(i++);
    const c2 = i < utf8.length ? utf8.charCodeAt(i++) : NaN;
    const c3 = i < utf8.length ? utf8.charCodeAt(i++) : NaN;
    const e1 = c1 >> 2;
    const e2 = ((c1 & 3) << 4) | (isNaN(c2) ? 0 : (c2 >> 4));
    const e3 = isNaN(c2) ? 64 : (((c2 & 15) << 2) | (isNaN(c3) ? 0 : (c3 >> 6)));
    const e4 = isNaN(c3) ? 64 : (c3 & 63);
    out += chars.charAt(e1) + chars.charAt(e2) + (e3 === 64 ? "=" : chars.charAt(e3)) + (e4 === 64 ? "=" : chars.charAt(e4));
  }
  return out;
}
function authHeader() { return "Basic " + token; }
function saveAuth(b64, user) { try { localStorage.setItem(AUTH_KEY, JSON.stringify({ basic: b64, user: user || "admin", expiresAt: Date.now() + AUTH_TTL_MS })); localStorage.removeItem("uav_web_auth_v1"); } catch (_) {} }
function clearToken() { try { localStorage.removeItem(AUTH_KEY); localStorage.removeItem("uav_web_auth_v1"); } catch (_) {} }
function loadAuth() { try { const raw = JSON.parse(localStorage.getItem(AUTH_KEY) || "null"); if (raw && typeof raw.basic === "string" && raw.basic && Number(raw.expiresAt) > Date.now()) return { basic: raw.basic, user: raw.user || "admin" }; clearToken(); } catch (_) { clearToken(); } return null; }
const $ = id => document.getElementById(id);
const labels = {pending:"Pending",running:"Running",cancelling:"Cancelling",completed:"Completed",failed:"Failed",cancelled:"Cancelled",interrupted:"Interrupted — retry"};
let noticeTimer = null;
function friendlyError(m) { m = String(m || ""); if (/Failed to fetch|NetworkError|Load failed|Failed to execute/i.test(m)) return "Cannot reach the server. Check your connection and try again."; return m; }
function notice(message, isOk) { clearTimeout(noticeTimer); const el = $("notice"); if (!isOk) message = friendlyError(message); el.textContent = message; el.className = isOk ? "ok" : ""; if (message && isOk) noticeTimer = setTimeout(() => { el.textContent = ""; el.className = ""; }, 4000); }
function fmtBytes(n) { const v = Number(n || 0); if (v >= 1073741824) return (v / 1073741824).toFixed(2) + " GB"; if (v >= 1048576) return (v / 1048576).toFixed(1) + " MB"; if (v >= 1024) return (v / 1024).toFixed(1) + " KB"; return v + " B"; }
function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : ""; }
function fmtSecShort(sec) { const s = Math.max(0, Math.floor(Number(sec || 0))); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60; const pad = n => String(n).padStart(2, "0"); return h ? h + ":" + pad(m) + ":" + pad(r) : pad(m) + ":" + pad(r); }
function disconnect() { session++; readSeq++; lastView=null; libData=null; histData=[]; fmPath=""; fmData=null; fmEditingPath=""; editingSubPath=""; wmDragging=false; libSelected.clear(); ppSelected.clear(); fmSelected.clear(); openStudios.clear(); studioTabs.clear(); wmState.clear(); ppPath=[{id:"",name:"PikPak"}]; ppItems=[]; ppNext=""; busy=false; token=""; clearToken(); $("token").value=""; clearTimeout(timer); clearTimeout(libTimer); clearTimeout(ppTimer); clearTimeout(sysTimer); clearTimeout(watchTimer); watchTimer=null; watchEditing.clear(); if($("watch-list"))$("watch-list").replaceChildren(); $("connect").disabled=false; $("app-shell").hidden=true; if($("nav-tabs"))$("nav-tabs").hidden=true; $("disconnect").hidden=true; if($("notify-btn"))$("notify-btn").hidden=true; if($("admin-user-pill"))$("admin-user-pill").hidden=true; if($("admin-view"))$("admin-view").hidden=true; if($("global-jobs")){$("global-jobs").hidden=true;$("global-jobs").replaceChildren();} $("sys-gauge").hidden=true; $("auth").hidden=false; $("jobs").replaceChildren(); $("lib-list").replaceChildren(); $("pp-list").replaceChildren(); if($("fm-list"))$("fm-list").replaceChildren(); if($("fm-editor"))$("fm-editor").hidden=true; if($("hist-list"))$("hist-list").replaceChildren(); $("lib-editor").hidden=true; closeVideoPlayer(); closeFmPlayer(); }
async function api(path, body) {
  const requestSession=session, sentToken=token;
  const response = await fetch(path, {method:body === undefined ? "GET" : "POST", cache:"no-store", credentials:"omit", headers:{"Authorization":"Basic " + sentToken,"X-Requested-With":"fetch","Content-Type":"application/json"}, body:body === undefined ? undefined : JSON.stringify(body)});
  // A poll sent with the old password can land after a credential change: only log out
  // when the rejected login is still the one in use.
  if (response.status === 401) { if(session===requestSession && token===sentToken){const typed=loggingIn;loggingIn=false;disconnect();notice(typed ? "Invalid username or password" : "Session expired. Sign in again.");} throw new Error("Unauthorized"); }
  let data;
  try { data = await response.json(); }
  catch (_) { throw new Error(response.ok ? "Unexpected server response" : "Server error (" + response.status + "). Try again in a moment."); }
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}
// Downloads go through a short-lived ticket so the browser streams the file to disk itself,
// instead of this page buffering the whole video in memory first.
async function startDownload(ticketPath, relPath, filename) {
  try {
    notice("Starting download: " + filename + "…", true);
    const ticket = await api(ticketPath, {path: relPath});
    const link = document.createElement("a");
    link.href = ticket.url; link.download = ticket.name || filename;
    document.body.appendChild(link); link.click(); link.remove();
    notice("Download started: " + (ticket.name || filename), true);
  } catch (error) { notice(error.message); }
}
function downloadFile(relPath, filename) { return startDownload("/api/library/download-ticket", relPath, filename); }
// Disable a button while its async click handler runs so a double click cannot submit twice.
function guardBusy(btn) {
  const handler = btn.onclick;
  btn.onclick = async event => {
    if (btn.disabled) return;
    btn.disabled = true;
    try { return await handler.call(btn, event); } finally { btn.disabled = false; }
  };
  return btn;
}
function node(tag, text, className) {const element=document.createElement(tag); if(text !== undefined)element.textContent=text;if(className)element.className=className;return element;}
// Inline SVG icons (Lucide-style, built with createElementNS so the strict CSP and DOM-only rendering rules hold).
const ICONS = {
  play: ["M6 3l14 9-14 9z"],
  sparkles: ["M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z", "M19 15v4", "M17 17h4"],
  zap: ["M13 2L3 14h9l-1 8 10-12h-9l1-8z"],
  rocket: ["M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z", "M12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z", "M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0", "M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"],
  server: ["M4 2h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z", "M4 14h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2z", "M6 6h.01", "M6 18h.01"],
  x: ["M18 6L6 18", "M6 6l12 12"],
  alert: ["M21.73 18l-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3z", "M12 9v4", "M12 17h.01"],
  folder: ["M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"],
  film: ["M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z", "M7 3v18", "M3 7.5h4", "M3 12h18", "M3 16.5h4", "M17 3v18", "M17 7.5h4", "M17 16.5h4"],
  file: ["M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z", "M14 2v4a2 2 0 0 0 2 2h4", "M10 9H8", "M16 13H8", "M16 17H8"],
  image: ["M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z", "M21 15l-3.09-3.09a2 2 0 0 0-2.82 0L6 21", "M9 7.5h.01"],
  box: ["M21 8l-9-5-9 5v8l9 5 9-5z", "M3.3 7L12 12l8.7-5", "M12 22V12"],
  chevron: ["M6 9l6 6 6-6"]
};
function icon(name, className) {
  if (!document.createElementNS) return node("span", undefined, "ic");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "ic" + (className ? " " + className : ""));
  for (const d of ICONS[name] || []) { const path = document.createElementNS("http://www.w3.org/2000/svg", "path"); path.setAttribute("d", d); svg.append(path); }
  return svg;
}
function iconBtn(name, text, className) { const b = node("button", undefined, className); b.append(icon(name), node("span", text)); return b; }
function switchAdminSection(sec) {
  activeAdminSec = sec;
  for (const k of ["overview", "account", "ai", "alerts", "network"]) {
    if ($("am-" + k)) $("am-" + k).classList.toggle("active", k === sec);
    if ($("admin-pane-" + k)) $("admin-pane-" + k).hidden = k !== sec;
  }
}
function renderHealth(h) {
  const list = $("health-list"), sum = $("health-summary"); if (!list || !sum) return;
  const state = h.running ? "Running…" : h.ok === true ? "All checks passing" : h.ok === false ? "FAILING" : "Not run yet";
  sum.textContent = state + (h.last_run ? " · last " + fmtTime(h.last_run) : "") + (h.next_run && !h.running ? " · next " + fmtTime(h.next_run) : "") + (h.note ? " · " + h.note : "");
  sum.className = "meta" + (h.ok === false && !h.running ? " health-bad" : "");
  if ($("health-run")) $("health-run").disabled = !!h.running;
  const frag = document.createDocumentFragment();
  for (const r of h.results || []) {
    const row = node("div", undefined, "health-row");
    row.append(node("span", r.status === "ok" ? "OK" : r.status === "fail" ? "FAIL" : "SKIP", "status " + (r.status === "ok" ? "completed" : r.status === "fail" ? "failed" : "cancelled")), node("strong", r.name), node("span", r.detail, "meta"));
    frag.append(row);
  }
  list.replaceChildren(frag);
}
function diskForecastText(s) {
  const g = s && s.disk_growth_per_day;
  if (g === null || g === undefined) return "";
  if (g <= 0) return " · not growing";
  const h = s.disk_full_in_hours;
  const eta = h === null || h === undefined ? "" : (h < 48 ? " · full in ~" + Math.round(h) + " h" : " · full in ~" + Math.round(h / 24) + " d");
  return " · +" + fmtBytes(g) + "/day" + eta;
}
let tasksTimer = null;
function taskBtn(label, title, fn, cls) {
  const b = node("button", label, cls); b.type = "button"; if (title) b.title = title;
  b.onclick = async () => { b.disabled = true; try { await fn(); } catch (e) { notice(e.message); } finally { b.disabled = false; } };
  return b;
}
async function taskAction(body) { renderTasks(await api("/api/tasks/action", body)); }
function renderTasks(d) {
  const list = $("tasks-list"); if (!list || !d) return;
  if ($("tasks-stats")) $("tasks-stats").textContent = d.total_running + " running · " + d.total_queued + " queued";
  const frag = document.createDocumentFragment();
  const idleLanes = [];
  for (const lane of d.lanes || []) {
    if (!lane.running && !lane.queued.length && !lane.paused) { idleLanes.push(lane); continue; }
    const box = node("article", undefined, "task-lane");
    const head = node("div", undefined, "task-lane-head");
    const title = node("strong", lane.label + (lane.queued.length ? " · " + lane.queued.length + " queued" : ""));
    if (lane.paused) title.append(node("span", "Paused", "task-paused"));
    head.append(title);
    const acts = node("div", undefined, "actions");
    if (lane.can_pause) acts.append(lane.paused
      ? taskBtn("Resume", "Start the next queued " + lane.label + " task", () => taskAction({kind: lane.kind, action: "resume"}), "primary")
      : taskBtn("Pause", "Let the running task finish, then hold the queue", () => taskAction({kind: lane.kind, action: "pause"})));
    if (lane.queued.length) acts.append(taskBtn("Clear queue", "Remove every queued " + lane.label + " task (the running one continues)", () => { if (confirm("Remove all queued " + lane.label + " tasks?")) return taskAction({kind: lane.kind, action: "clear"}); }));
    if (lane.running) acts.append(taskBtn("Stop all", "Cancel the running task and clear this queue", () => { if (confirm("Stop the running " + lane.label + " task and clear its queue?")) return taskAction({kind: lane.kind, action: "stop"}); }, "danger"));
    head.append(acts); box.append(head);
    if (lane.running) {
      const r = lane.running, run = node("div", undefined, "task-run");
      run.append(node("span", r.name, "task-name"));
      run.append(node("span", [r.detail, r.stage, r.percent + "%", r.eta ? "ETA ~" + r.eta : ""].filter(Boolean).join(" · "), "meta"));
      const bar = node("div", undefined, "task-bar"), fill = node("span", undefined, "w" + Math.max(0, Math.min(100, Math.round((r.percent || 0) / 5) * 5)));
      bar.append(fill); run.append(bar); box.append(run);
    } else if (!lane.queued.length) {
      const l = lane.last;
      box.append(node("p", (lane.paused ? "Paused · " : "") + (l ? "Idle · last " + l.status + ": " + l.name + (l.error ? " — " + l.error : "") : "Idle"), "task-idle"));
    } else if (lane.paused && !lane.running) {
      box.append(node("p", "Paused — queued tasks wait until you press Resume", "task-idle"));
    }
    if (lane.queued.length) {
      const ul = node("ul", undefined, "task-q");
      lane.queued.forEach((q, i) => {
        const li = node("li");
        li.append(node("span", String(i + 1), "task-pos"));
        const nm = node("span", q.name + (q.detail ? " · " + q.detail : ""), "task-qname"); nm.title = q.name;
        li.append(nm);
        if (i > 0) li.append(taskBtn("Top", "Run next", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "top"})), taskBtn("Up", "Move up", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "up"})));
        if (i < lane.queued.length - 1) li.append(taskBtn("Down", "Move down", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "down"})));
        li.append(taskBtn("Remove", "Remove from queue", () => taskAction({kind: lane.kind, action: "remove", id: q.id}), "danger"));
        ul.append(li);
      });
      box.append(ul);
    }
    frag.append(box);
  }
  if (idleLanes.length) {
    const box = node("article", undefined, "task-lane task-lane-idle");
    box.append(node("strong", idleLanes.length === (d.lanes || []).length ? "All idle" : "Idle"));
    const ul = node("ul", undefined, "task-idle-list");
    for (const lane of idleLanes) {
      const l = lane.last, li = node("li");
      li.append(node("span", lane.label, "task-idle-name"));
      li.append(node("span", l ? "last " + l.status + ": " + l.name + (l.error ? " — " + l.error : "") : "nothing yet", "meta"));
      ul.append(li);
    }
    box.append(ul); frag.append(box);
  }
  list.replaceChildren(frag);
}
async function refreshTasks() {
  clearTimeout(tasksTimer);
  if (!token || activeTab !== "tasks") return;
  try { renderTasks(await api("/api/tasks")); } catch (e) { notice(e.message); }
  if (!document.hidden) tasksTimer = setTimeout(refreshTasks, 3000);
}
let healthTimer = null;
async function loadHealth() {
  clearTimeout(healthTimer);
  if (!token || !$("health-list")) return;
  try { const h = await api("/api/health/subtitles"); renderHealth(h); if (h.running) healthTimer = setTimeout(loadHealth, 3000); } catch (_) {}
}
if ($("health-run")) $("health-run").onclick = async () => {
  try { notice(""); renderHealth(await api("/api/health/subtitles/run", {})); healthTimer = setTimeout(loadHealth, 3000); } catch (e) { notice(e.message); }
};
let backupTimer = null;
function renderBackup(b) {
  const el = $("bk-status"); if (!el || !b) return;
  const state = b.running ? "Backing up…" : b.ok === true ? "OK" : b.ok === false ? "FAILED" : "Not run yet";
  el.textContent = state + (b.detail ? " · " + b.detail : "") + (b.last_run ? " · last " + fmtTime(b.last_run) : "") + (b.remote ? " · " + b.remote : "");
  el.className = "meta" + (b.ok === false && !b.running ? " health-bad" : "");
  if ($("bk-run")) $("bk-run").disabled = !!b.running;
}
async function loadBackup() {
  clearTimeout(backupTimer);
  if (!token || !$("bk-status")) return;
  try { const b = await api("/api/backup/state"); renderBackup(b); if (b.running) backupTimer = setTimeout(loadBackup, 2000); } catch (_) {}
}
if ($("bk-run")) $("bk-run").onclick = async () => {
  try { notice(""); renderBackup(await api("/api/backup/state/run", {})); backupTimer = setTimeout(loadBackup, 1500); } catch (e) { notice(e.message); }
};
function fmtGB(b) { const n = b === null || b === undefined || b === "" ? NaN : Number(b); return Number.isFinite(n) && n >= 0 ? (n / 1073741824).toFixed(1) + " GB" : "?"; }
function glossaryToText(entries) {
  return (entries || []).map((e) => e.src + " = " + (e.th || "") + (e.en ? " | " + e.en : "") + (e.zh ? " | " + e.zh : "")).join("\n");
}
function glossaryFromText(text) {
  const out = [];
  String(text || "").split("\n").forEach((raw, i) => {
    const line = raw.trim();
    if (!line || line.startsWith("#")) return;
    const eq = line.indexOf("=");
    if (eq < 1) throw new Error("Line " + (i + 1) + ": use  Japanese = Thai | English");
    const parts = line.slice(eq + 1).split("|").map((p) => p.trim());
    out.push({src: line.slice(0, eq).trim(), th: parts[0] || "", en: parts[1] || "", zh: parts[2] || ""});
  });
  return out;
}
function renderGlossary(g) {
  if (!g) return;
  const n = (g.entries || []).length;
  if ($("gl-status")) $("gl-status").textContent = n + (n === 1 ? " term" : " terms") + " · max " + g.max_entries;
  if ($("gl-text") && document.activeElement !== $("gl-text")) $("gl-text").value = g.text || glossaryToText(g.entries);
}
async function loadGlossary() { if (!token || !$("gl-text")) return; try { renderGlossary(await api("/api/subtitle/glossary")); } catch (_) {} }
if ($("gl-save")) $("gl-save").onclick = async () => {
  let entries; const text = $("gl-text") ? $("gl-text").value : "";
  try { entries = glossaryFromText(text); } catch (e) { notice(e.message); return; }
  $("gl-save").disabled = true;
  try { notice(""); const g = await api("/api/subtitle/glossary", {entries, text}); renderGlossary(g); notice("Glossary saved", true); }
  catch (e) { notice(e.message); }
  finally { $("gl-save").disabled = false; }
};
let retentionTimer = null;
function rtDays() { return $("rt-days") ? Number($("rt-days").value) : 14; }
function retentionText(r) {
  const l = r.last || {};
  let t = (r.enabled ? "Daily · older than " + r.days + " d" : "Off") + " · checks " + r.remote;
  if (r.running) return t + " · running…";
  if (l.at) {
    t += " · last " + (l.mode === "delete" ? "run" : "preview") + " " + fmtTime(l.at) + ": ";
    t += l.error ? l.error : l.mode === "delete"
      ? l.deleted + " deleted, " + fmtGB(l.freed_bytes) + " freed"
      : l.matched + " files on Drive (" + fmtGB(l.bytes) + ")";
    if (!l.error) t += ", " + l.not_on_drive + " not on Drive" + (l.size_mismatch ? ", " + l.size_mismatch + " size differs" : "");
  }
  return t;
}
function renderRetention(r) {
  const el = $("rt-status"); if (!el || !r) return;
  el.textContent = retentionText(r);
  el.className = "meta" + (r.last && r.last.error && !r.running ? " health-bad" : "");
  if ($("rt-enabled")) $("rt-enabled").checked = !!r.enabled;
  if ($("rt-days") && document.activeElement !== $("rt-days")) $("rt-days").value = r.days;
  if ($("rt-run")) $("rt-run").disabled = !!r.running;
  if ($("rt-preview")) $("rt-preview").disabled = !!r.running;
}
let retentionWantList = false;
function renderRetentionList(res) {
  const box = $("rt-list"); if (!box) return;
  box.textContent = "";
  const files = res.files || [];
  if (!files.length) { box.hidden = true; return; }
  for (const f of files) {
    const row = document.createElement("div"); row.className = "rt-row";
    const a = document.createElement("span"); a.textContent = f.path; a.title = f.path;
    const b = document.createElement("span"); b.className = "meta"; b.textContent = fmtGB(f.size);
    row.append(a, b); box.append(row);
  }
  if (res.matched > files.length) { const m = document.createElement("div"); m.className = "meta"; m.textContent = "… and " + (res.matched - files.length) + " more"; box.append(m); }
  box.hidden = false;
}
async function loadRetention() {
  clearTimeout(retentionTimer);
  if (!token || !$("rt-status")) return;
  try {
    const r = await api("/api/retention"); renderRetention(r);
    if (r.running) { retentionTimer = setTimeout(loadRetention, 2000); return; }
    if (retentionWantList) { retentionWantList = false; renderRetentionList({files: r.files || [], matched: (r.last || {}).matched || 0}); }
  } catch (_) {}
}
if ($("rt-save")) $("rt-save").onclick = async () => {
  try { notice(""); renderRetention(await api("/api/retention", {enabled: !!($("rt-enabled") && $("rt-enabled").checked), days: rtDays()})); notice("Retention saved", true); } catch (e) { notice(e.message); }
};
if ($("rt-preview")) $("rt-preview").onclick = async () => {
  $("rt-preview").disabled = true; if ($("rt-status")) $("rt-status").textContent = "Checking Google Drive…";
  if ($("rt-list")) $("rt-list").hidden = true;
  try { notice(""); renderRetention(await api("/api/retention/run", {mode: "preview", days: rtDays()})); retentionWantList = true; retentionTimer = setTimeout(loadRetention, 1500); }
  catch (e) { notice(e.message); loadRetention(); }
};
if ($("rt-run")) $("rt-run").onclick = async () => {
  const days = rtDays();
  if (!confirm("Delete local files older than " + days + " days that are verified on Google Drive? This cannot be undone on the server.")) return;
  try { notice(""); renderRetention(await api("/api/retention/run", {mode: "delete", days})); retentionWantList = false; if ($("rt-list")) $("rt-list").hidden = true; retentionTimer = setTimeout(loadRetention, 2000); } catch (e) { notice(e.message); }
};
function renderRapidgator(st) {
  const el = $("rg-status"); if (!el) return;
  let txt = "Not configured", bad = false;
  if (st.configured) {
    if (st.is_premium) txt = "Premium · " + st.login_masked + " · traffic left " + fmtGB(st.traffic_left) + (st.premium_end ? " · until " + fmtTime(st.premium_end) : "");
    else { txt = st.login_masked + " · " + (st.last_error || "not verified"); bad = !!st.last_error; }
  }
  el.textContent = txt; el.className = "meta" + (bad ? " health-bad" : "");
  if ($("rg-login") && st.login_masked && !$("rg-login").value) $("rg-login").placeholder = st.login_masked + " (saved)";
}
async function loadRapidgator() { if (!token || !$("rg-status")) return; try { renderRapidgator(await api("/api/rapidgator")); } catch (_) {} }
if ($("rg-save")) $("rg-save").onclick = async () => {
  const login = ($("rg-login").value || "").trim(), password = $("rg-password").value || "";
  if (!login) { notice("Enter your Rapidgator login"); return; }
  $("rg-save").disabled = true;
  try {
    notice("");
    const body = {login}; if (password) body.password = password;
    const st = await api("/api/rapidgator", body);
    $("rg-password").value = "";
    renderRapidgator(st);
    if (st.error) notice(st.error); else notice("Rapidgator Premium verified", true);
  } catch (e) { notice(e.message); }
  finally { $("rg-save").disabled = false; }
};
if ($("rg-clear")) $("rg-clear").onclick = async () => {
  if (!confirm("Remove the saved Rapidgator account from this server?")) return;
  try { renderRapidgator(await api("/api/rapidgator", {clear: true})); $("rg-login").value = ""; $("rg-login").placeholder = "you@example.com"; notice("Rapidgator account removed", true); } catch (e) { notice(e.message); }
};
async function refreshAdmin() {
  loadHealth(); loadRapidgator(); loadBackup(); loadRetention(); loadGlossary();
  if (!token) return;
  try {
    const reqs = [api("/api/admin/info"), api("/api/notify/config"), api("/api/system")];
    if (!libData) reqs.push(api("/api/library").catch(() => null));
    const [info, cfg, sys, lib] = await Promise.all(reqs);
    if (lib) libData = lib;
    syncSettingsUI(libData && libData.subtitle_capabilities);
    authUser = (info && info.username) || authUser || "admin";
    if ($("admin-user-pill")) $("admin-user-pill").textContent = authUser;
    if ($("admin-side-user")) $("admin-side-user").textContent = authUser + " · Basic Auth";
    if ($("ad-stat-user")) $("ad-stat-user").textContent = authUser;
    if ($("ad-stat-auth")) $("ad-stat-auth").textContent = info.has_custom_credentials ? "Basic Auth (Custom)" : "Basic Auth (Default)";
    if ($("ad-stat-uptime")) $("ad-stat-uptime").textContent = fmtSecShort(info.uptime_seconds || 0);
    if ($("ad-stat-disk") && sys) $("ad-stat-disk").textContent = fmtBytes(sys.disk_free || 0) + " (" + Number(sys.disk_used_pct || 0).toFixed(0) + "% used)" + diskForecastText(sys);
    if ($("ad-new-user")) $("ad-new-user").value = authUser;
    const st = (info && info.settings) || {};
    if ($("ad-proxy-123av")) $("ad-proxy-123av").value = st.proxy_123av || "";
    if ($("ad-proxy-supjav")) $("ad-proxy-supjav").value = st.proxy_supjav || "";
    if ($("ad-disk-gb")) $("ad-disk-gb").value = st.disk_warn_gb || 15;
    if ($("ad-disk-pct")) $("ad-disk-pct").value = st.disk_warn_pct || 85;
    if ($("ad-missav-skip")) $("ad-missav-skip").checked = !!st.missav_skip_dead;
    if (cfg) {
      if ($("nt-enabled")) $("nt-enabled").checked = !!cfg.enabled;
      if ($("nt-discord")) $("nt-discord").value = cfg.discord_url || "";
      if ($("nt-generic")) $("nt-generic").value = cfg.generic_url || "";
      if ($("nt-tg-chat")) $("nt-tg-chat").value = cfg.telegram_chat_id || "";
      if ($("nt-tg-tok")) $("nt-tg-tok").value = "";
      const dv = cfg.delivery || {};
      const failedLast = dv.last_error && (dv.last_error_at || 0) >= (dv.last_ok_at || 0);
      if ($("nt-status")) $("nt-status").textContent = failedLast
        ? "Last alert NOT delivered (" + new Date(dv.last_error_at * 1000).toLocaleString() + "): " + dv.last_error
        : (cfg.telegram_configured ? "Telegram token saved." : "");
    }
  } catch (e) { notice(e.message); }
}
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
function render(data) {
  const view=JSON.stringify(data);
  if(view===lastView)return;
  if($("dl-badge")){const n=(data.jobs||[]).filter(j=>j.status==="running"||j.status==="pending"||j.status==="cancelling").length;$("dl-badge").textContent=String(n);$("dl-badge").hidden=!n;}
  $("halted").hidden=!data.halted;
  if($("disk-wait")){const dw=data.disk_wait;$("disk-wait").hidden=!dw;if(dw&&$("disk-wait-text")){const gb=b=>(Number(b)/1073741824).toFixed(1);$("disk-wait-text").textContent=`Low disk space: ${gb(dw.free_bytes)} GB free, below the ${gb(dw.floor_bytes)} GB floor. New downloads are on hold and start again on their own once space is freed.`;}}
  const container=$("jobs"), fragment=document.createDocumentFragment();
  const openLogs=new Set(), active=document.activeElement;
  let focusedJob=null, focusedControl=null;
  for(const card of container.querySelectorAll(".job")) {
    if(card.querySelector("details").open)openLogs.add(card.dataset.jobId);
    if(card.contains(active)) {focusedJob=card.dataset.jobId;focusedControl=active.dataset.control;}
  }
  if(!data.jobs.length) fragment.append(node("p","Your queue is empty. Add a video URL to begin.","hint"));
  for(const job of data.jobs) {
    const card=node("article",undefined,"job"), head=node("div",undefined,"job-head");
    card.dataset.jobId=job.id;
    const scheduled=job.status==="pending"&&job.start_at>0;
    const title=node("p",job.url,"job-url"), label=scheduled?"Scheduled":(labels[job.status]||job.status);
    head.append(title,node("span",label,"status "+(scheduled?"scheduled":job.status)));card.append(head);
    if(Array.isArray(job.actresses)&&job.actresses.length){const tags=node("div");for(const a of job.actresses)tags.append(node("span",a,"actress-tag"));card.append(tags);}
    const progress=node("progress");progress.setAttribute("aria-label","Download progress");progress.max=job.total||1;if(job.total)progress.value=Math.min(job.done,job.total);else if(job.status!=="running")progress.value=job.status==="completed"?1:0;
    const stopped=["failed","interrupted","cancelled"].includes(job.status);
    if(stopped&&!job.total)progress.hidden=true;
    card.append(progress);
    const count=job.total ? Math.floor(job.done)+" / "+Math.floor(job.total)+" "+job.unit : (job.status==="failed"||job.status==="interrupted" ? "No progress" : scheduled ? "Starts " + fmtTime(job.start_at) : job.status==="completed" ? "Done" : job.status==="queued" ? "Queued" : "Waiting for source/progress");
    const retryNote = (job.status === "failed" && job.next_retry_at > 0) ? (" · Auto-retry #" + (job.retry_count || 1) + "/" + (job.max_retries || 5) + " at " + fmtTime(job.next_retry_at)) : "";
    const speed=job.status==="running" ? " · "+(job.speed_bps/1048576).toFixed(2)+" MiB/s" : "";
    card.append(node("p",count+speed+" · "+job.resolution+retryNote,"meta"));
    // The reason is the newest log line that is not a bare status word or a retry note.
    const lastLog=(Array.isArray(job.logs) ? job.logs.slice().reverse().map(String).find(l=>l&&!(l in labels)&&l!==job.status&&!l.startsWith("Auto-retry")) : "")||"";
    if((job.status==="failed"||job.status==="interrupted")&&lastLog)card.append(node("p",lastLog,"job-error"));
    const actions=node("div",undefined,"actions");
    if(scheduled) {const nowBtn=node("button","Start now");nowBtn.dataset.control="start-now";nowBtn.onclick=()=>action("/api/start-now",{id:job.id});actions.append(nowBtn);}
    if(["pending","running"].includes(job.status)) {const button=node("button","Cancel");button.dataset.control="cancel";button.onclick=()=>action("/api/cancel",{id:job.id});actions.append(button);}
    if(["failed","cancelled","interrupted","completed"].includes(job.status)) {const button=node("button","Retry");button.dataset.control="retry";button.onclick=()=>action("/api/retry",{id:job.id});actions.append(button);const remBtn=node("button","Remove");remBtn.dataset.control="remove";remBtn.onclick=()=>action("/api/remove",{id:job.id});actions.append(remBtn);}
    if(job.status==="failed" && job.next_retry_at > 0) {const stopBtn=node("button","Stop auto-retry");stopBtn.dataset.control="stop-retry";stopBtn.onclick=()=>action("/api/cancel",{id:job.id});actions.append(stopBtn);}
    card.append(actions);
    const details=node("details"), summary=node("summary","Event log");
    details.open=openLogs.has(job.id);summary.dataset.control="log";
    details.append(summary,node("pre",job.logs.join("\n")));card.append(details);fragment.append(card);
  }
  container.replaceChildren(fragment);
  lastView=view;
  if(focusedJob) {
    const card=Array.from(container.querySelectorAll(".job")).find(item=>item.dataset.jobId===focusedJob);
    if(card) {
      const target=Array.from(card.querySelectorAll("[data-control]")).find(item=>item.dataset.control===focusedControl);
      (target||card.querySelector("summary")).focus({preventScroll:true});
    }
  }
}
function renderTaskBanner(el, text, isErr, cancelKind, pct, preview) {
  if (!el) return;
  if (!text) { el.hidden = true; el.replaceChildren(); return; }
  el.hidden = false;
  el.className = isErr ? "sub-banner error" : "sub-banner";
  const top = node("div", undefined, "b-top");
  top.append(node("span", text));
  if (cancelKind) {
    const btn = node("button", "Cancel", "danger");
    btn.type = "button";
    btn.onclick = async () => {
      // Cancel stops the running task AND clears everything queued behind it.
      const queued = / \(\+\d+ queued\)/.test(text);
      if (!confirm(queued ? "Stop the running task and clear its whole queue?" : "Stop the running task?")) return;
      try {
        await api("/api/library/cancel", {kind: cancelKind});
        refreshSystem();
        if (cancelKind === "pikpak") refreshPikPakStatus();
        else refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    top.append(btn);
  }
  const parts = [top];
  if (pct !== undefined && pct !== null && !isErr) {
    const bar = node("div", undefined, "b-bar");
    const fill = node("div", undefined, "b-fill");
    fill.style.width = Math.max(0, Math.min(100, Number(pct || 0))) + "%";
    bar.append(fill);
    parts.push(bar);
  }
  if (Array.isArray(preview) && preview.length) {
    const pbox = node("div", undefined, "b-preview");
    for (const pair of preview) {
      const ln = node("div", undefined, "b-prev-line");
      ln.append(node("span", pair.src || "", "b-prev-src"), node("span", "→", "meta"), node("span", pair.dst || "", "b-prev-dst"));
      pbox.append(ln);
    }
    parts.push(pbox);
  }
  el.replaceChildren(...parts);
}
function updateLibBatchBar() {
  const bar = $("lib-batch"), cnt = $("lib-batch-count");
  if (!bar || !cnt) return;
  const n = libSelected.size;
  bar.hidden = n === 0 && !libBatchBusy;
  if (!libBatchBusy) cnt.textContent = n + " selected";
}
function updatePpBatchBar() {
  const bar = $("pp-batch"), cnt = $("pp-batch-count");
  if (!bar || !cnt) return;
  const n = ppSelected.size;
  bar.hidden = n === 0;
  cnt.textContent = n + " selected";
}
function closeVideoPlayer() {
  const box = $("lib-player"), vid = $("lib-video");
  if (vid) {
    if (typeof vid.pause === "function") vid.pause();
    if (typeof vid.removeAttribute === "function") vid.removeAttribute("src");
    vid.replaceChildren();
    if (typeof vid.load === "function") vid.load();
  }
  if (box) box.hidden = true;
}
let playingPath = "", playingStreamUrl = "", lastPosSaveAt = 0;
function getPlayPosMap() {
  try { return JSON.parse(localStorage.getItem("uav_play_pos") || "{}") || {}; } catch (_) { return {}; }
}
function savePlayPos(path, sec) {
  if (!path || !Number.isFinite(sec)) return;
  try {
    const map = getPlayPosMap();
    if (sec < 5) delete map[path];
    else map[path] = Math.floor(sec);
    const keys = Object.keys(map);
    if (keys.length > 80) delete map[keys[0]];
    localStorage.setItem("uav_play_pos", JSON.stringify(map));
  } catch (_) {}
}
async function openVideoPlayer(relPath, startAt) {
  try {
    notice("");
    const res = await api("/api/library/stream-ticket", {path: relPath});
    const box = $("lib-player"), vid = $("lib-video");
    if (!box || !vid) return;
    playingPath = relPath;
    playingStreamUrl = (typeof location !== "undefined" && location.origin ? location.origin : "") + res.video_url;
    $("lib-player-title").textContent = "Playing: " + res.name;
    vid.pause();
    vid.replaceChildren();
    vid.src = res.video_url;
    if ($("lib-player-speed")) vid.playbackRate = Number($("lib-player-speed").value || 1) || 1;
    vid.onloadedmetadata = () => {
      if (Number.isFinite(startAt) && startAt >= 0) { try { vid.currentTime = Math.max(0, startAt - 1); vid.play().catch(() => {}); } catch (_) {} return; }
      const saved = Number(getPlayPosMap()[relPath] || 0);
      if (saved > 5 && (!vid.duration || saved < vid.duration - 10)) {
        try { vid.currentTime = saved; } catch (_) {}
      }
    };
    vid.ontimeupdate = () => {
      const now = Date.now();
      if (now - lastPosSaveAt > 3000) {
        lastPosSaveAt = now;
        savePlayPos(playingPath, vid.currentTime || 0);
      }
    };
    for (const s of res.subtitles || []) {
      const tr = document.createElement("track");
      tr.kind = "subtitles";
      tr.label = s.label;
      tr.srclang = s.lang;
      tr.src = s.url;
      if (s.lang.toLowerCase() === "th") tr.default = true;
      vid.append(tr);
    }
    box.hidden = false;
    box.scrollIntoView({behavior:"smooth", block:"nearest"});
    vid.play().catch(()=>{});
  } catch (e) { notice(e.message); }
}
if ($("lib-player-speed")) $("lib-player-speed").onchange = () => {
  const vid = $("lib-video");
  if (vid) vid.playbackRate = Number($("lib-player-speed").value || 1) || 1;
};
if ($("lib-player-copy")) $("lib-player-copy").onclick = async () => {
  if (!playingStreamUrl) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(playingStreamUrl);
      notice("Copied 6-hour stream URL for VLC / Infuse", true);
    } else {
      notice(playingStreamUrl, true);
    }
  } catch (_) { notice(playingStreamUrl, true); }
};
function syncSettingsUI(subCaps) {
  const sc = subCaps || {};
  if ($("groq-status")) $("groq-status").textContent = sc.groq_configured ? (sc.groq_masked_key || "Configured") : "Not configured";
  if ($("groq-model") && sc.groq_model) $("groq-model").value = sc.groq_model;
  if ($("tx-status")) {
    const txProv = sc.translator_provider || "local";
    const oaInfo = sc.openai_configured ? " (" + (sc.openai_masked_key || "key set") + ")" : "";
    $("tx-status").textContent = txProv + (txProv === "openai" ? oaInfo : "");
  }
  if ($("tx-provider") && sc.translator_provider) $("tx-provider").value = sc.translator_provider;
  if ($("tx-openai-model") && sc.openai_model) $("tx-openai-model").value = sc.openai_model;
  if ($("tx-groq-model") && sc.groq_llm_model) $("tx-groq-model").value = sc.groq_llm_model;
}
let libView = (() => { try { return localStorage.getItem("uav_lib_view") === "grid" ? "grid" : "list"; } catch (_) { return "list"; } })();
function setLibView(view) {
  libView = view === "grid" ? "grid" : "list";
  try { localStorage.setItem("uav_lib_view", libView); } catch (_) {}
  for (const [id, val] of [["lib-view-list", "list"], ["lib-view-grid", "grid"]]) {
    const b = $(id); if (!b) continue;
    b.className = libView === val ? "active" : ""; b.setAttribute("aria-selected", String(libView === val));
  }
  renderLibrary();
}
function libTagChip(t) {
  const b = node("button", t, "lib-tag" + ($("lib-tag-filter") && $("lib-tag-filter").value.toLowerCase() === t.toLowerCase() ? " on" : ""));
  b.type = "button"; b.title = "Show only videos tagged " + t;
  b.onclick = (e) => { e.stopPropagation(); const f = $("lib-tag-filter"); if (!f) return; f.value = f.value.toLowerCase() === t.toLowerCase() ? "" : t; renderLibrary(); };
  return b;
}
function syncTagFilter() {
  const sel = $("lib-tag-filter"); if (!sel || !libData) return;
  const cur = sel.value, opts = document.createDocumentFragment();
  const all = node("option", "All tags"); all.value = ""; opts.append(all);
  const dl = $("lib-tag-list"), dOpts = document.createDocumentFragment();
  for (const t of libData.all_tags || []) {
    const o = node("option", t.tag + " (" + t.count + ")"); o.value = t.tag; opts.append(o);
    const d = node("option"); d.value = t.tag; dOpts.append(d);
  }
  sel.replaceChildren(opts);
  if ((libData.all_tags || []).some((t) => t.tag === cur)) sel.value = cur;
  if (dl) dl.replaceChildren(dOpts);
}
function libTile(v) {
  const tile = node("article", undefined, "lib-tile" + (libSelected.has(v.path) ? " selected" : ""));
  tile.dataset.videoPath = v.path;
  const cover = node("button", undefined, "lib-tile-cover");
  cover.type = "button"; cover.title = "Play " + v.name;
  cover.onclick = () => openVideoPlayer(v.path);
  if (v.cover_url) {
    const img = document.createElement("img");
    img.loading = "lazy"; img.decoding = "async"; img.alt = ""; img.src = v.cover_url;
    img.onerror = () => img.replaceWith(node("span", "No cover", "lib-tile-nocover"));
    cover.append(img);
  } else cover.append(node("span", "No cover", "lib-tile-nocover"));
  const chk = document.createElement("input");
  chk.type = "checkbox"; chk.className = "sel-chk"; chk.checked = libSelected.has(v.path);
  chk.title = "Select"; chk.setAttribute("aria-label", "Select " + v.name);
  chk.onclick = e => e.stopPropagation();
  chk.onchange = () => { if (chk.checked) libSelected.add(v.path); else libSelected.delete(v.path); tile.className = "lib-tile" + (chk.checked ? " selected" : ""); updateLibBatchBar(); };
  const media = node("div", undefined, "lib-tile-media");
  media.append(cover, chk);
  const body = node("div", undefined, "lib-tile-body");
  body.append(node("span", v.code || (v.name.split(".").pop() || "").toUpperCase(), "lib-tile-code"));
  const title = node("p", v.name, "lib-tile-title"); title.title = v.name;
  body.append(title, node("span", fmtBytes(v.size) + " · " + fmtTime(v.mtime), "lib-tile-meta"));
  const tags = node("div", undefined, "lib-tile-tags");
  for (const a of (v.actresses || []).slice(0, 2)) tags.append(node("span", a, "actress-tag"));
  for (const bg of (v.badges || [])) tags.append(node("span", bg, "lib-badge"));
  for (const t of (v.tags || [])) tags.append(libTagChip(t));
  if (tags.childNodes.length) body.append(tags);
  const acts = node("div", undefined, "lib-tile-actions");
  const play = node("button", "Play"); play.type = "button"; play.onclick = () => openVideoPlayer(v.path);
  const more = node("button", "Studio"); more.type = "button"; more.title = "Open in list view with the Action Studio";
  more.onclick = () => { $("lib-search").value = v.code || v.stem || v.name; openStudios.add(v.path); setLibView("list"); };
  acts.append(play, more);
  body.append(acts);
  tile.append(media, body);
  return tile;
}
function renderLibrary() {
  if (!libData) return;
  const subCaps = libData.subtitle_capabilities || {};
  const eng = subCaps.whisper_engine ? " · ASR: " + subCaps.whisper_engine + (subCaps.groq_configured ? " (Groq ready)" : "") : "";
  $("lib-stats").textContent = libData.total_videos + " video(s) · " + fmtBytes(libData.total_bytes) + " used · " + fmtBytes(libData.disk_free_bytes) + " free on server" + eng;
  syncSettingsUI(subCaps);
  const ctask = libData.convert_task || {status:"idle"};
  if (ctask.status === "running") {
    const cq = ctask.queued ? " (+" + ctask.queued + " queued)" : "";
    renderTaskBanner($("lib-conv-banner"), "Converting (" + ctask.preset + ") " + ctask.path + " — " + (ctask.stage || "running") + " (" + (ctask.percent || 0) + "%)" + cq, false, "convert", ctask.percent);
  } else if (ctask.status === "completed") {
    renderTaskBanner($("lib-conv-banner"), "Converted (" + (ctask.stage || ctask.preset) + "): " + (ctask.output || ctask.path), false, "");
  } else if (ctask.status === "failed" || ctask.status === "cancelled") {
    renderTaskBanner($("lib-conv-banner"), "Convert " + ctask.status + " for " + ctask.path + ": " + (ctask.error || "Unknown error"), true, "");
  } else {
    renderTaskBanner($("lib-conv-banner"), "", false, "");
  }
  const task = libData.subtitle_task || {status:"idle"};
  if (task.status === "running") {
    const qNote = task.queued ? " (+" + task.queued + " queued)" : "";
    const cueNote = task.cues_total ? " · " + (task.cues_done || 0) + "/" + task.cues_total + " lines" : "";
    const etaNote = task.eta ? " · ETA ~" + task.eta : "";
    renderTaskBanner($("lib-sub-banner"), "AI Subtitle (" + task.mode + ") " + task.path + " — " + (task.stage || "running") + cueNote + etaNote + " (" + (task.percent || 0) + "%)" + qNote, false, "subtitle", task.percent, task.preview);
  } else if (task.status === "completed") {
    renderTaskBanner($("lib-sub-banner"), "AI subtitle completed for " + task.path + " (" + ((task.generated || []).join(", ") || "up to date") + ")", false, "");
  } else if (task.status === "failed" || task.status === "cancelled") {
    renderTaskBanner($("lib-sub-banner"), "AI subtitle " + task.status + " for " + task.path + ": " + (task.error || "Unknown error"), true, "");
  } else {
    renderTaskBanner($("lib-sub-banner"), "", false, "");
  }
  const etask = libData.enhance_task || {status:"idle"};
  if (etask.status === "running") {
    const eqNote = etask.queued ? " (+" + etask.queued + " queued)" : "";
    const eEta = etask.eta ? " · ETA ~" + etask.eta : "";
    renderTaskBanner($("lib-enh-banner"), "Enhancing (" + etask.preset + ") " + etask.path + " — " + (etask.stage || "running") + eEta + " (" + (etask.percent || 0) + "%)" + eqNote, false, "enhance", etask.percent);
  } else if (etask.status === "completed") {
    renderTaskBanner($("lib-enh-banner"), "Enhanced (" + etask.preset + "): " + (etask.output || etask.path), false, "");
  } else if (etask.status === "failed" || etask.status === "cancelled") {
    renderTaskBanner($("lib-enh-banner"), "Enhance " + etask.status + " for " + etask.path + ": " + (etask.error || "Unknown error"), true, "");
  } else {
    renderTaskBanner($("lib-enh-banner"), "", false, "");
  }
  const xtask = libData.export_task || {status:"idle"};
  if (xtask.status === "running") {
    const xq = xtask.queued ? " (+" + xtask.queued + " queued)" : "";
    renderTaskBanner($("lib-exp-banner"), "Exporting to " + xtask.dest + ": " + (xtask.stage || xtask.path) + " (" + (xtask.percent || 0) + "%)" + xq, false, "export", xtask.percent);
  } else if (xtask.status === "completed") {
    const cl = xtask.deleted_local ? " · local cleaned" : "";
    renderTaskBanner($("lib-exp-banner"), "Exported " + (xtask.file_count || 1) + " file(s) to " + ((xtask.uploaded_to || []).join(" & ") || xtask.dest) + cl, false, "");
  } else if (xtask.status === "failed" || xtask.status === "cancelled") {
    renderTaskBanner($("lib-exp-banner"), "Cloud export " + xtask.status + " for " + xtask.path + ": " + (xtask.error || "Unknown error"), true, "");
  } else {
    renderTaskBanner($("lib-exp-banner"), "", false, "");
  }
  const folderSel = $("lib-folder"), currentFolder = folderSel.value;
  const fOpts = document.createDocumentFragment();
  const allOpt = node("option", "All folders"); allOpt.value = ""; fOpts.append(allOpt);
  for (const f of libData.folders || []) { const o = node("option", f); o.value = f; fOpts.append(o); }
  folderSel.replaceChildren(fOpts);
  if ((libData.folders || []).includes(currentFolder)) folderSel.value = currentFolder;

  syncTagFilter();
  const q = $("lib-search").value.trim().toLowerCase();
  const folderFilter = folderSel.value;
  const tagFilter = $("lib-tag-filter") ? $("lib-tag-filter").value.toLowerCase() : "";
  const stFilter = $("lib-status-filter") ? $("lib-status-filter").value : "";
  const sortBy = $("lib-sort") ? $("lib-sort").value : "newest";
  const filtered = (libData.videos || []).filter(v => {
    if (folderFilter && v.folder !== folderFilter) return false;
    if (stFilter === "th" && !v.has_th_sub) return false;
    if (stFilter === "noth" && v.has_th_sub) return false;
    if (stFilter === "enhanced" && !v.is_enhanced) return false;
    if (tagFilter && !(v.tags || []).some((t) => t.toLowerCase() === tagFilter)) return false;
    if (!q) return true;
    const hay = (v.name + " " + (v.code || "") + " " + v.folder + " " + (v.actresses || []).join(" ") + " " + (v.tags || []).join(" ")).toLowerCase();
    const compact = hay.replace(/[^a-z0-9\u0080-\uffff]+/g, "");
    return q.split(/\s+/).every(t => hay.includes(t) || compact.includes(t.replace(/[^a-z0-9\u0080-\uffff]+/g, "")));
  });
  if (sortBy === "largest") filtered.sort((a, b) => (b.size || 0) - (a.size || 0));
  else if (sortBy === "name") filtered.sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
  // Converted copies follow their original (when it is in the list).
  const shown = new Set(filtered.map(v => v.path)), copies = new Map();
  for (const v of filtered) if (v.variant_of && shown.has(v.variant_of)) {
    if (!copies.has(v.variant_of)) copies.set(v.variant_of, []);
    copies.get(v.variant_of).push(v);
  }
  const ordered = [];
  for (const v of filtered) if (!(v.variant_of && shown.has(v.variant_of))) ordered.push(v, ...(copies.get(v.path) || []));
  const validPaths = new Set((libData.videos || []).map(v => v.path));
  for (const p of Array.from(libSelected)) { if (!validPaths.has(p)) libSelected.delete(p); }
  const list = $("lib-list"), frag = document.createDocumentFragment();
  // A progress poll must not rebuild an open Studio: that resets its
  // presets, typed segments/trim times and open sections.
  if (wmDragging || (libPollRender && openStudios.size)) { updateLibBatchBar(); return; }
  if (!filtered.length) {
    frag.append(node("p", libData.total_videos ? "No videos match your filter." : "No downloaded videos on the server yet.", "hint"));
    list.replaceChildren(frag);
    return;
  }
  if (libView === "grid") {
    list.className = "lib-grid";
    for (const v of ordered) frag.append(libTile(v));
    list.replaceChildren(frag);
    updateLibBatchBar();
    return;
  }
  list.className = "";
  for (const v of ordered) {
    const isOpen = openStudios.has(v.path);
    const isCopy = !!(v.variant_of && shown.has(v.variant_of));
    const card = node("article", undefined, "lib-card" + (isOpen ? " studio-open" : "") + (isCopy ? " lib-copy" : ""));
    card.dataset.videoPath = v.path;
    const topRow = node("div", undefined, "lib-row-top");
    const infoCol = node("div", undefined, "lib-row-info");
    const titleRow = node("div", undefined, "title-row");
    const chk = document.createElement("input");
    chk.type = "checkbox"; chk.className = "sel-chk";
    chk.checked = libSelected.has(v.path); chk.setAttribute("aria-label", "Select " + v.name);
    chk.onchange = () => { if (chk.checked) libSelected.add(v.path); else libSelected.delete(v.path); updateLibBatchBar(); };
    const titleWrap = node("p", v.name, "lib-title");
    const ext = (v.name.split(".").pop() || "").toLowerCase();
    if (ext) titleWrap.append(node("span", ext, "ext-badge" + (ext === "mp4" ? " mp4" : "")));
    if (v.variant_of) titleWrap.append(node("span", "Copy", "lib-badge"));
    for (const bg of (v.badges || [])) {
      titleWrap.append(node("span", bg, "lib-badge"));
    }
    for (const t of (v.tags || [])) titleWrap.append(libTagChip(t));
    titleRow.append(chk, titleWrap);
    infoCol.append(titleRow);
    const meta = fmtBytes(v.size) + " · " + (v.folder ? v.folder : "Root") + " · " + fmtTime(v.mtime);
    infoCol.append(node("p", meta, "meta"));
    if (v.actresses && v.actresses.length) {
      const tags = node("div");
      for (const a of v.actresses) tags.append(node("span", a, "actress-tag"));
      infoCol.append(tags);
    }
    const pills = node("div", undefined, "sub-pills");
    if (v.subtitles && v.subtitles.length) {
      for (const s of v.subtitles) {
        const pill = node("button", s.lang.toUpperCase() + " (" + fmtBytes(s.size) + ")", "sub-pill");
        pill.type = "button";
        pill.title = "View or edit " + s.name;
        pill.onclick = () => openSubtitleEditor(s.path, s.name);
        pills.append(pill);
      }
    } else {
      pills.append(node("span", "No subtitles yet", "meta"));
    }
    infoCol.append(pills);

    const subSel = node("select"); subSel.setAttribute("aria-label", "Subtitle language to generate");
    for (const [val, txt] of [["th","Thai (.th.srt)"],["ja","Japanese (.ja.srt)"],["en","English (.en.srt)"],["zh","Chinese (.zh-TW.srt)"]]) {
      const opt = node("option", txt); opt.value = val; subSel.append(opt);
    }
    const asrSel = node("select");
    asrSel.title = "Speech-to-Text Engine";
    for (const [val, txt] of [["auto","ASR: Auto (Local)"],["local","ASR: Local Whisper"],["groq","ASR: Groq (~$0.04/hr)"]]) {
      const opt = node("option", txt); opt.value = val; asrSel.append(opt);
    }
    try {
      const savedAsr = localStorage.getItem("uav_asr_engine");
      asrSel.value = ["auto","local","groq"].includes(savedAsr) ? savedAsr : (subCaps.groq_configured ? "groq" : "auto");
    } catch (_) { asrSel.value = subCaps.groq_configured ? "groq" : "auto"; }
    asrSel.onchange = () => { try { localStorage.setItem("uav_asr_engine", asrSel.value); } catch (_) {} };
    const txSel = node("select");
    txSel.title = "Subtitle Translator (JA → TH)";
    for (const [val, txt] of [["auto","Translator: Saved Default"],["local","Translator: Local"],["openai","Translator: GPT-4o-mini"],["groq","Translator: Groq LLM"]]) {
      const opt = node("option", txt); opt.value = val; txSel.append(opt);
    }
    try {
      const savedTx = localStorage.getItem("uav_tx_provider");
      txSel.value = ["auto","local","openai","groq"].includes(savedTx) ? savedTx : "auto";
    } catch (_) { txSel.value = "auto"; }
    txSel.onchange = () => { try { localStorage.setItem("uav_tx_provider", txSel.value); } catch (_) {} };
    const genBtn = node("button", task.status === "running" ? "Queue Sub" : "Generate Sub", "primary");
    genBtn.type = "button";
    genBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/subtitle/generate", {path: v.path, mode: subSel.value, asr_engine: asrSel.value, translator: txSel.value});
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    const moveBtn = node("button", "Move / Rename");
    moveBtn.type = "button";
    moveBtn.onclick = async () => {
      const newFolder = prompt("Actress folder name (leave blank for root):", v.folder || (v.actresses && v.actresses[0]) || "");
      if (newFolder === null) return;
      const newName = prompt("Video filename (without extension):", v.stem);
      if (newName === null) return;
      try {
        notice("");
        libData = await api("/api/library/move", {path: v.path, folder: newFolder, name: newName});
        renderLibrary();
      } catch (e) { notice(e.message); }
    };
    const dlBtn = node("button", "Download Video");
    dlBtn.type = "button";
    dlBtn.onclick = () => downloadFile(v.path, v.name);
    const delBtn = node("button", "Delete", "danger");
    delBtn.type = "button";
    delBtn.onclick = async () => {
      if (!confirm("Delete " + v.name + " and its subtitles/metadata from the server?")) return;
      try {
        notice("");
        libData = await api("/api/library/delete", {path: v.path, include_sidecars: true});
        if (editingSubPath && editingSubPath.startsWith(v.folder ? v.folder + "/" + v.stem : v.stem)) closeSubtitleEditor();
        renderLibrary();
      } catch (e) { notice(e.message); }
    };
    const enhSel = node("select"); enhSel.setAttribute("aria-label", "Enhancement preset");
    for (const [val, txt] of [
      ["upscale_cinema_1080p","AI Upscale: Cinema 1080p (+Face)"],
      ["upscale_cinema_4k","AI Upscale: Cinema 4K (+Face)"],
      ["upscale_face_2x","AI Upscale 2x + Face Restore"],
      ["upscale_general_2x","AI Upscale 2x (General)"],
      ["upscale_anime_2x","AI Upscale 2x (Fast)"],
      ["upscale_general_4x","AI Upscale 4x (General)"],
      ["demosaic_hq","De-mosaic: Realistic HQ"],
      ["demosaic_ultra","De-mosaic: Ultra Stable (Clip 300)"],
      ["demosaic_fast","De-mosaic: Fast"],
      ["demosaic_upscale2x","De-mosaic HQ + Upscale 2x (+Face)"]
    ]) {
      const opt = node("option", txt); opt.value = val; enhSel.append(opt);
    }
    const dmStart = document.createElement("input");
    dmStart.type = "text"; dmStart.placeholder = "Start 00:00"; dmStart.title = "Start timestamp (MM:SS or HH:MM:SS)";
    const dmDur = document.createElement("input");
    dmDur.type = "number"; dmDur.min = "1"; dmDur.max = "3600"; dmDur.placeholder = "Sec (Full)"; dmDur.title = "Clip duration in seconds (blank = full video)";
    const dmTex = node("select"); dmTex.setAttribute("aria-label", "De-mosaic grain");
    for (const [val, txt] of [["medium","Grain: Medium"],["subtle","Grain: Subtle"],["crisp","Grain: Crisp"],["off","Grain: Off"]]) {
      const opt = node("option", txt); opt.value = val; dmTex.append(opt);
    }
    const dmFaceLbl = node("label", undefined, "toggle");
    const dmFaceChk = document.createElement("input"); dmFaceChk.type = "checkbox";
    dmFaceLbl.append(dmFaceChk, node("span", "Ignore face mosaic"));
    const dmSbsLbl = node("label", undefined, "toggle");
    const dmSbsChk = document.createElement("input"); dmSbsChk.type = "checkbox";
    dmSbsLbl.append(dmSbsChk, node("span", "Before/After split"));
    const dmDeintLbl = node("label", undefined, "toggle");
    const dmDeintChk = document.createElement("input"); dmDeintChk.type = "checkbox";
    dmDeintLbl.append(dmDeintChk, node("span", "Deinterlace"));
    const dmFpsLbl = node("label", undefined, "toggle");
    const dmFpsChk = document.createElement("input"); dmFpsChk.type = "checkbox";
    dmFpsLbl.append(dmFpsChk, node("span", "60→30fps (2× faster)"));
    const dmSeg = document.createElement("input");
    dmSeg.type = "text"; dmSeg.className = "dm-seg-input"; dmSeg.placeholder = "Segments e.g. 12:00-25:00, 48:00-1:05:00";
    dmSeg.title = "Multi-segment ranges to de-mosaic (other parts kept original)";
    const dmChunk = node("select"); dmChunk.setAttribute("aria-label", "Checkpoint chunk size");
    for (const [val, txt] of [["5","Checkpoint: 5m chunks (Resume)"],["10","Checkpoint: 10m chunks"],["0","Checkpoint: Off (single pass)"]]) {
      const opt = node("option", txt); opt.value = val; dmChunk.append(opt);
    }
    const buildEnhPayload = isPreview => {
      const p = {
        path: v.path,
        preset: enhSel.value,
        preview: !!isPreview,
        texture_strength: dmTex.value,
        detect_face_mosaics: dmFaceChk.checked,
        compare_side_by_side: dmSbsChk.checked,
        deinterlace: dmDeintChk.checked,
        cap_30fps: dmFpsChk.checked,
      };
      if (dmStart.value.trim()) p.start_time = dmStart.value.trim();
      if (!isPreview && dmDur.value.trim()) p.duration = Number(dmDur.value);
      if (!isPreview && dmSeg.value.trim()) p.segments = dmSeg.value.trim();
      if (!isPreview && Number(dmChunk.value) > 0 && enhSel.value.startsWith("demosaic_") && enhSel.value !== "demosaic_upscale2x") {
        p.chunk_minutes = Number(dmChunk.value);
      }
      return p;
    };
    const enhBtn = node("button", etask.status === "running" ? "Queue Enhance" : "Enhance", "primary");
    enhBtn.type = "button";
    enhBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/enhance", buildEnhPayload(false));
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    const prevBtn = node("button", "Preview 10s");
    prevBtn.type = "button";
    prevBtn.title = "Test 10 seconds from Start time with these settings";
    prevBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/enhance", buildEnhPayload(true));
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    const convSel = node("select"); convSel.setAttribute("aria-label", "Conversion preset");
    for (const [val, txt] of [
      ["mp4_smart","Smart MP4 (auto remux/H.264)"],
      ["mp4_h264","MP4 H.264 (CRF 20)"],
      ["mp4_h264_1080p","MP4 H.264 1080p"],
      ["mp4_hevc","MP4 HEVC (smaller)"],
      ["mp4_remux","MP4 Remux Copy (fastest)"],
      ["mux_softsub","Mux Softsub into MP4 (fast copy)"],
      ["burn_hardsub","Burn Hardsub into MP4 (H.264)"]
    ]) {
      const opt = node("option", txt); opt.value = val; convSel.append(opt);
    }
    const convBtn = node("button", ctask.status === "running" ? "Queue Convert" : "Convert", "primary");
    convBtn.type = "button";
    convBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/convert", {path: v.path, preset: convSel.value, delete_source: false});
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    const expSel = node("select"); expSel.setAttribute("aria-label", "Export destination");
    for (const [val, txt] of [
      ["pikpak","PikPak (/converted)"],
      ["gdrive","Google Drive (gdrive:)"],
      ["both","Both PikPak + GDrive"]
    ]) {
      const opt = node("option", txt); opt.value = val; expSel.append(opt);
    }
    const expBtn = node("button", xtask.status === "running" ? "Queue Upload" : "Upload");
    expBtn.type = "button";
    expBtn.title = "Uploads video + matching .srt subtitles";
    const expCleanLbl = node("label", undefined, "toggle toggle-inline");
    const expCleanChk = document.createElement("input"); expCleanChk.type = "checkbox";
    expCleanLbl.append(expCleanChk, node("span", "Auto-clean"));
    expBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/export", {path: v.path, dest: expSel.value, include_subtitles: true, delete_after_export: expCleanChk.checked});
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };

    const rowActions = node("div", undefined, "lib-row-actions");
    const playBtn = iconBtn("play", "Play");
    playBtn.type = "button";
    playBtn.onclick = () => openVideoPlayer(v.path);
    const studioBtn = iconBtn("sparkles", "Studio", "studio-btn" + (isOpen ? " open" : " primary"));
    if (isOpen) studioBtn.append(icon("chevron"));
    studioBtn.type = "button";
    studioBtn.onclick = () => {
      if (openStudios.has(v.path)) openStudios.delete(v.path);
      else openStudios.add(v.path);
      renderLibrary();
    };
    rowActions.append(playBtn, studioBtn);
    if (ext && ext !== "mp4") {
      const qConv = node("button", "→ MP4");
      qConv.type = "button";
      qConv.title = "Quick Convert to Smart MP4";
      qConv.onclick = async () => {
        try {
          notice("");
          await api("/api/library/convert", {path: v.path, preset: "mp4_smart", delete_source: false});
          notice("Queued Smart MP4 conversion", true);
          await refreshLibrary();
        } catch (e) { notice(e.message); }
      };
      guardBusy(qConv);
      rowActions.append(qConv);
    }
    dlBtn.textContent = "Download";
    moveBtn.textContent = "Move";
    // Convertor (same VPS) reads this downloads folder in place: open the file
    // there as an input; its results are saved back beside the video.
    const openConv = node("button", "Open in Convertor");
    openConv.type = "button";
    openConv.title = "Open in Convertor (results are saved next to this video)";
    openConv.onclick = () => window.open(CONVERTOR_URL + "?uav=" + encodeURIComponent(v.path), "_blank", "noopener");
    const driveBtn = node("button", "Upload to Drive");
    driveBtn.type = "button";
    driveBtn.title = "Upload this video + its subtitles to Google Drive (keeps the local copy)";
    driveBtn.onclick = async () => {
      driveBtn.disabled = true;
      try {
        notice("");
        await api("/api/library/export", {path: v.path, dest: "gdrive", include_subtitles: true});
        notice("Uploading to Google Drive: " + v.name, true);
        await refreshLibrary();
      } catch (e) { notice(e.message); }
      finally { driveBtn.disabled = false; }
    };
    // Play and Studio stay in view; the rest sit in a menu, with Delete last and set apart.
    const more = node("details", undefined, "row-more");
    const moreSummary = node("summary", "More");
    moreSummary.setAttribute("aria-label", "More actions for " + v.name);
    const menu = node("div", undefined, "row-more-menu");
    delBtn.classList.add("menu-danger");
    menu.append(dlBtn, moveBtn, driveBtn, openConv, delBtn);
    menu.onclick = event => { if (event.target.closest("button")) more.open = false; };
    more.append(moreSummary, menu);
    rowActions.append(more);
    topRow.append(infoCol, rowActions);
    for (const b of [genBtn, moveBtn, delBtn, enhBtn, prevBtn, convBtn, expBtn]) guardBusy(b);
    card.append(topRow);

    if (isOpen) {
      const activeTool = studioTabs.get(v.path) || "sub";
      const studio = node("div", undefined, "studio-panel");
      const tabBar = node("div", undefined, "studio-tabs");
      const paneSub = node("div", undefined, "studio-pane");
      const paneEnh = node("div", undefined, "studio-pane");
      const paneConv = node("div", undefined, "studio-pane");
      const paneCloud = node("div", undefined, "studio-pane");
      const paneWm = node("div", undefined, "studio-pane");
      const panes = { sub: paneSub, enhance: paneEnh, convert: paneConv, cloud: paneCloud, watermark: paneWm };
      const tabDefs = [
        ["sub", "1. AI Subtitles"],
        ["enhance", "2. De-mosaic & Upscale"],
        ["convert", "3. Convert MP4"],
        ["cloud", "4. Cloud Backup"],
        ["watermark", "5. Remove Watermark"],
      ];
      let triggerWmLoad = () => {};
      const tabButtons = {};
      const setStudioTab = key => {
        studioTabs.set(v.path, key);
        for (const [k] of tabDefs) {
          tabButtons[k].className = "studio-tab" + (k === key ? " active" : "");
          panes[k].hidden = k !== key;
        }
        if (key === "watermark") triggerWmLoad(false);
      };
      for (const [k, label] of tabDefs) {
        const tb = node("button", label, "studio-tab" + (k === activeTool ? " active" : ""));
        tb.type = "button";
        tb.onclick = () => setStudioTab(k);
        tabButtons[k] = tb;
        tabBar.append(tb);
        panes[k].hidden = k !== activeTool;
      }
      studio.append(tabBar);

      // Tab 1: Smart Subtitle Recipes + Collapsible Custom
      const recipeDefs = [
        { id: "best", icon: "zap", title: "Fast & Best Thai", price: "~$0.13", desc: "Groq Whisper + GPT-4o-mini · ~3 min, natural Thai", asr: "groq", tx: "openai" },
        { id: "groq", icon: "rocket", title: "1-Key Groq All-in", price: "~$0.15", desc: "Groq Whisper + Groq LLM · 1 key, no 18+ filter", asr: "groq", tx: "groq" },
        { id: "local", icon: "server", title: "Free Local VPS", price: "Free", desc: "faster-whisper + Local · 100% private on server", asr: "local", tx: "local" },
      ];
      const recipeGrid = node("div", undefined, "recipe-cards");
      const recipeBtns = [];
      const syncRecipeHighlight = () => {
        for (const item of recipeBtns) {
          const match = (asrSel.value === item.def.asr && txSel.value === item.def.tx) ||
            (item.def.id === "local" && asrSel.value === "auto" && txSel.value === "auto" && !subCaps.groq_configured);
          item.el.className = "recipe-card" + (match ? " active" : "");
        }
      };
      for (const rdef of recipeDefs) {
        const rb = node("button", undefined, "recipe-card");
        rb.type = "button";
        const rtop = node("div", undefined, "rc-top");
        const rtitle = node("span"); rtitle.append(icon(rdef.icon), node("span", rdef.title));
        rtop.append(rtitle, node("span", rdef.price, "rc-price"));
        rb.append(rtop, node("div", rdef.desc, "rc-desc"));
        rb.onclick = () => {
          asrSel.value = rdef.asr;
          txSel.value = rdef.tx;
          try { localStorage.setItem("uav_asr_engine", rdef.asr); localStorage.setItem("uav_tx_provider", rdef.tx); } catch (_) {}
          syncRecipeHighlight();
        };
        recipeBtns.push({ def: rdef, el: rb });
        recipeGrid.append(rb);
      }
      syncRecipeHighlight();
      asrSel.onchange = () => { try { localStorage.setItem("uav_asr_engine", asrSel.value); } catch (_) {} syncRecipeHighlight(); };
      txSel.onchange = () => { try { localStorage.setItem("uav_tx_provider", txSel.value); } catch (_) {} syncRecipeHighlight(); };
      const subAdv = node("details", undefined, "studio-adv");
      subAdv.append(node("summary", "Custom ASR / Translator options"));
      const subAdvCtrl = node("div", undefined, "dm-opts");
      subAdvCtrl.append(asrSel, txSel);
      subAdv.append(subAdvCtrl);
      const subFoot = node("div", undefined, "studio-footer");
      const subLangWrap = node("div", undefined, "actions");
      subLangWrap.append(node("span", "Language:", "meta"), subSel);
      subFoot.append(subLangWrap, genBtn);
      paneSub.append(recipeGrid, subAdv, subFoot);
      if (v.subtitles && v.subtitles.length) {
        const muxBar = node("div", undefined, "sub-mux-bar");
        const muxLeft = node("div", undefined, "actions");
        const muxSubSel = node("select"); muxSubSel.setAttribute("aria-label", "Subtitle to mux");
        for (const s of v.subtitles) {
          const opt = node("option", (s.lang || "srt").toUpperCase() + " — " + s.name);
          opt.value = s.path;
          muxSubSel.append(opt);
        }
        const muxModeSel = node("select"); muxModeSel.setAttribute("aria-label", "Mux mode");
        for (const [mv, ml] of [
          ["mux_softsub", "Softsub (fast copy, toggleable)"],
          ["burn_hardsub", "Hardsub (burn into video)"]
        ]) {
          const opt = node("option", ml); opt.value = mv; muxModeSel.append(opt);
        }
        muxLeft.append(node("span", "Mux MP4:", "meta"), muxSubSel, muxModeSel);
        const muxBtn = node("button", ctask.status === "running" ? "Queue Mux" : "Mux into MP4");
        muxBtn.type = "button";
        muxBtn.onclick = async () => {
          try {
            notice("");
            await api("/api/library/convert", {path: v.path, preset: muxModeSel.value, sub_path: muxSubSel.value, delete_source: false});
            await refreshLibrary();
          } catch (e) { notice(e.message); }
        };
        muxBar.append(muxLeft, muxBtn);
        paneSub.append(muxBar);
      }

      // Tab 2: De-mosaic & Upscale (Simple 2-field + Collapsible Pro Options)
      const enhGrid = node("div", undefined, "studio-grid-2");
      const enhLbl1 = node("label");
      enhLbl1.append(node("span", "1. Preset / Quality"), enhSel);
      const enhLbl2 = node("label");
      enhLbl2.append(node("span", "2. Segments (optional — leave blank for full video)"), dmSeg);
      enhGrid.append(enhLbl1, enhLbl2);
      const enhAdv = node("details", undefined, "studio-adv");
      enhAdv.append(node("summary", "Advanced Options (Start/Duration, Grain, Checkpoint, Deinterlace, 30fps, Split)"));
      const dmOptRow = node("div", undefined, "dm-opts");
      dmOptRow.append(dmStart, dmDur, dmTex, dmChunk, dmDeintLbl, dmFpsLbl, dmFaceLbl, dmSbsLbl);
      enhAdv.append(dmOptRow);
      const enhFoot = node("div", undefined, "studio-footer");
      enhFoot.append(node("span", "Tip: Use Preview 10s with Before/After split first", "meta"));
      const enhBtns = node("div", undefined, "actions");
      enhBtns.append(prevBtn, enhBtn);
      enhFoot.append(enhBtns);
      paneEnh.append(enhGrid, enhAdv, enhFoot);

      // Tab 3: Convert MP4 + Lossless Trim
      const convFoot = node("div", undefined, "studio-footer");
      const convLeft = node("div", undefined, "actions");
      convLeft.append(convSel);
      convFoot.append(convLeft, convBtn);
      const trimBar = node("div", undefined, "sub-mux-bar");
      const trimLeft = node("div", undefined, "actions");
      const trimStart = document.createElement("input");
      trimStart.type = "text"; trimStart.className = "trim-input"; trimStart.placeholder = "Start (00:00)";
      const trimEnd = document.createElement("input");
      trimEnd.type = "text"; trimEnd.className = "trim-input"; trimEnd.placeholder = "End (optional)";
      trimLeft.append(node("span", "Lossless Trim:", "meta"), trimStart, trimEnd);
      const trimBtn = node("button", ctask.status === "running" ? "Queue Trim" : "Trim MP4");
      trimBtn.type = "button";
      trimBtn.onclick = async () => {
        try {
          notice("");
          await api("/api/library/convert", {
            path: v.path, preset: "trim_lossless",
            start_time: trimStart.value.trim(), end_time: trimEnd.value.trim(),
            delete_source: false,
          });
          await refreshLibrary();
        } catch (e) { notice(e.message); }
      };
      trimBar.append(trimLeft, trimBtn);
      paneConv.append(convFoot, trimBar);

      // Tab 4: Cloud Backup
      const cloudFoot = node("div", undefined, "studio-footer");
      const cloudLeft = node("div", undefined, "actions");
      cloudLeft.append(expSel, expCleanLbl);
      cloudFoot.append(cloudLeft, expBtn);
      paneCloud.append(cloudFoot);

      // Tab 5: Interactive Drag-to-Select Watermark / Text Removal
      if (!wmState.has(v.path)) {
        wmState.set(v.path, { boxes: [], url: "", img: null, width: 1280, height: 720, duration: 0, time: 10, mode: "delogo", sbs: true });
      }
      const wst = wmState.get(v.path);
      const wmSeek = node("div", undefined, "wm-seek");
      const wmRange = document.createElement("input");
      wmRange.type = "range"; wmRange.className = "wm-range";
      wmRange.min = "0"; wmRange.max = String(Math.max(10, Math.floor(wst.duration || 100))); wmRange.value = String(Math.floor(wst.time || 0));
      const wmTimeIn = document.createElement("input");
      wmTimeIn.type = "text"; wmTimeIn.className = "wm-time"; wmTimeIn.value = fmtSecShort(wst.time || 0);
      wmTimeIn.title = "Frame timestamp (MM:SS or HH:MM:SS)";
      const wmLoadBtn = node("button", "Load Frame");
      wmLoadBtn.type = "button";
      const wmStatus = node("span", wst.url ? (wst.width + "×" + wst.height + " · drag to draw box") : "Loading preview frame…", "meta");
      wmSeek.append(wmRange, wmTimeIn, wmLoadBtn);
      for (const [lbl, frac] of [["0:10", -10], ["25%", 0.25], ["50%", 0.5], ["75%", 0.75]]) {
        const jb = node("button", lbl);
        jb.type = "button";
        jb.onclick = () => {
          const t = frac < 0 ? 10 : Math.floor((wst.duration || 120) * frac);
          wmTimeIn.value = fmtSecShort(t);
          triggerWmLoad(true, t);
        };
        wmSeek.append(jb);
      }

      const wmStage = node("div", undefined, "wm-stage");
      const wmCanvas = document.createElement("canvas");
      wmCanvas.className = "wm-canvas";
      wmCanvas.width = 960;
      wmCanvas.height = 540;
      wmStage.append(wmCanvas);

      const wmChips = node("div", undefined, "wm-chips");
      let wmImg = wst.img || null, dragStart = null, dragCur = null;
      if (wmImg && wmImg.complete && wmImg.naturalWidth) {
        wmCanvas.width = wmImg.naturalWidth;
        wmCanvas.height = wmImg.naturalHeight;
      }

      const drawWm = () => {
        if (typeof wmCanvas.getContext !== "function") return;
        const ctx = wmCanvas.getContext("2d");
        if (!ctx) return;
        const cw = wmCanvas.width, ch = wmCanvas.height;
        ctx.clearRect(0, 0, cw, ch);
        if (wmImg && wmImg.complete && wmImg.naturalWidth) {
          ctx.drawImage(wmImg, 0, 0, cw, ch);
        } else {
          ctx.fillStyle = "#16181d";
          ctx.fillRect(0, 0, cw, ch);
          ctx.fillStyle = "#9aa0a6";
          ctx.font = "600 18px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.fillText("Click 'Load Frame' to preview video frame", cw / 2, ch / 2);
        }
        const drawBox = (b, label, isDraft) => {
          const rx = b.x * cw, ry = b.y * ch, rw = b.w * cw, rh = b.h * ch;
          ctx.save();
          ctx.fillStyle = isDraft ? "rgba(0, 122, 255, 0.25)" : "rgba(255, 59, 48, 0.28)";
          ctx.fillRect(rx, ry, rw, rh);
          ctx.strokeStyle = isDraft ? "#0a84ff" : "#ff3b30";
          ctx.lineWidth = Math.max(2, Math.round(cw / 420));
          ctx.setLineDash(isDraft ? [6, 4] : [8, 4]);
          ctx.strokeRect(rx, ry, rw, rh);
          if (label) {
            ctx.setLineDash([]);
            ctx.fillStyle = "#ff3b30";
            const bh = Math.max(20, Math.round(cw / 42));
            const bw = bh * 1.6;
            const ly = ry >= bh + 2 ? ry - bh : ry;
            ctx.fillRect(rx, ly, bw, bh);
            ctx.fillStyle = "#ffffff";
            ctx.font = "700 " + Math.round(bh * 0.65) + "px system-ui, sans-serif";
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillText(label, rx + 5, ly + bh / 2);
          }
          ctx.restore();
        };
        wst.boxes.forEach((b, i) => drawBox(b, "#" + (i + 1), false));
        if (dragStart && dragCur) {
          const bx = Math.min(dragStart.x, dragCur.x);
          const by = Math.min(dragStart.y, dragCur.y);
          const bw = Math.abs(dragCur.x - dragStart.x);
          const bh = Math.abs(dragCur.y - dragStart.y);
          if (bw > 0.003 && bh > 0.003) drawBox({ x: bx, y: by, w: bw, h: bh }, "", true);
        } else if (!wst.boxes.length && wmImg && wmImg.complete && wmImg.naturalWidth) {
          ctx.save();
          ctx.fillStyle = "rgba(0,0,0,0.58)";
          ctx.fillRect(14, 14, Math.min(cw - 28, 430), 34);
          ctx.fillStyle = "#ffffff";
          ctx.font = "600 15px system-ui, sans-serif";
          ctx.textAlign = "left";
          ctx.textBaseline = "middle";
          ctx.fillText("Drag mouse / finger over watermark or text to select zone", 26, 31);
          ctx.restore();
        }
      };

      const addZoneBtn = () => {
        const b = node("button", "Add zone"); b.type = "button";
        b.title = "Add a zone you can size with the numeric fields (keyboard-friendly alternative to dragging)";
        b.disabled = wst.boxes.length >= 8;
        b.onclick = () => { if (wst.boxes.length >= 8) return; wst.boxes.push({ x: 0.35, y: 0.82, w: 0.3, h: 0.1 }); renderWmChips(); drawWm(); };
        return b;
      };
      const zoneField = (idx, key, label) => {
        const wrap = node("label", undefined, "wm-field"); wrap.append(node("span", label));
        const inp = document.createElement("input");
        inp.type = "number"; inp.className = "wm-num"; inp.min = "0"; inp.max = "100"; inp.step = "0.5"; inp.inputMode = "decimal";
        inp.value = String(Math.round(wst.boxes[idx][key] * 1000) / 10);
        inp.setAttribute("aria-label", "Zone " + (idx + 1) + " " + ({x: "left", y: "top", w: "width", h: "height"})[key] + " (percent of frame)");
        inp.oninput = () => {
          const v = parseFloat(inp.value); const b = wst.boxes[idx];
          if (!b || !isFinite(v)) return;
          let n = Math.max(0, Math.min(100, v)) / 100;
          if (key === "w") n = Math.max(0.008, Math.min(n, 1 - b.x));
          else if (key === "h") n = Math.max(0.008, Math.min(n, 1 - b.y));
          else if (key === "x") n = Math.min(n, 1 - b.w);
          else n = Math.min(n, 1 - b.h);
          b[key] = Number(n.toFixed(4)); drawWm();
        };
        inp.onchange = () => { const b = wst.boxes[idx]; if (b) inp.value = String(Math.round(b[key] * 1000) / 10); };
        wrap.append(inp);
        return wrap;
      };
      const renderWmChips = () => {
        wmChips.replaceChildren();
        if (!wst.boxes.length) {
          wmChips.append(node("span", "No zones yet — drag on the video frame above, or add one and type its position (up to 8 zones).", "meta"), addZoneBtn());
          return;
        }
        wst.boxes.forEach((b, idx) => {
          const chip = node("span", undefined, "wm-chip");
          chip.append(node("strong", "#" + (idx + 1), "wm-chip-id"), zoneField(idx, "x", "X"), zoneField(idx, "y", "Y"), zoneField(idx, "w", "W"), zoneField(idx, "h", "H"));
          const xBtn = node("button", "×", "wm-chip-del");
          xBtn.type = "button"; xBtn.title = "Remove zone #" + (idx + 1); xBtn.setAttribute("aria-label", "Remove zone " + (idx + 1));
          xBtn.onclick = () => { wst.boxes.splice(idx, 1); renderWmChips(); drawWm(); };
          chip.append(xBtn);
          wmChips.append(chip);
        });
        const undoBtn = node("button", "Undo");
        undoBtn.type = "button";
        undoBtn.onclick = () => { wst.boxes.pop(); renderWmChips(); drawWm(); };
        const clrBtn = node("button", "Clear All");
        clrBtn.type = "button";
        clrBtn.onclick = () => { wst.boxes = []; renderWmChips(); drawWm(); };
        wmChips.append(addZoneBtn(), undoBtn, clrBtn);
      };

      const ptrToNorm = ev => {
        const rect = wmCanvas.getBoundingClientRect();
        const x = rect.width ? (ev.clientX - rect.left) / rect.width : 0;
        const y = rect.height ? (ev.clientY - rect.top) / rect.height : 0;
        return { x: Math.max(0, Math.min(1, x)), y: Math.max(0, Math.min(1, y)) };
      };
      wmCanvas.onpointerdown = ev => {
        if (wst.boxes.length >= 8) { notice("Maximum 8 watermark zones reached"); return; }
        ev.preventDefault();
        if (typeof wmCanvas.setPointerCapture === "function") { try { wmCanvas.setPointerCapture(ev.pointerId); } catch (_) {} }
        wmDragging = true;
        dragStart = ptrToNorm(ev);
        dragCur = dragStart;
        drawWm();
      };
      wmCanvas.onpointermove = ev => {
        if (!dragStart) return;
        dragCur = ptrToNorm(ev);
        drawWm();
      };
      const finishDrag = ev => {
        if (!dragStart) return;
        if (ev) dragCur = ptrToNorm(ev);
        const bx = Math.min(dragStart.x, dragCur.x);
        const by = Math.min(dragStart.y, dragCur.y);
        const bw = Math.abs(dragCur.x - dragStart.x);
        const bh = Math.abs(dragCur.y - dragStart.y);
        dragStart = null; dragCur = null; wmDragging = false;
        if (bw >= 0.008 && bh >= 0.008) {
          wst.boxes.push({
            x: Number(bx.toFixed(4)),
            y: Number(by.toFixed(4)),
            w: Number(bw.toFixed(4)),
            h: Number(bh.toFixed(4)),
          });
          renderWmChips();
        }
        drawWm();
      };
      wmCanvas.onpointerup = finishDrag;
      wmCanvas.onpointercancel = () => { dragStart = null; dragCur = null; wmDragging = false; drawWm(); };

      const loadWmImage = url => {
        if (!url || typeof Image === "undefined") { drawWm(); return; }
        if (wst.img && wst.img.src && wst.img.src.endsWith(url) && wst.img.complete && wst.img.naturalWidth) {
          wmImg = wst.img;
          wmCanvas.width = wmImg.naturalWidth;
          wmCanvas.height = wmImg.naturalHeight;
          drawWm();
          return;
        }
        const img = new Image();
        img.onload = () => {
          wmImg = img;
          wst.img = img;
          wmCanvas.width = img.naturalWidth || 960;
          wmCanvas.height = img.naturalHeight || 540;
          drawWm();
        };
        img.onerror = () => { wst.url = ""; wst.img = null; wmStatus.textContent = "Frame preview expired — click Load Frame"; drawWm(); };
        img.src = url;
      };

      triggerWmLoad = async (force, explicitTime) => {
        if (!force && wst.url) { loadWmImage(wst.url); return; }
        const reqTime = explicitTime !== undefined ? explicitTime : (wmTimeIn.value.trim() || 10);
        wmLoadBtn.disabled = true;
        wmStatus.textContent = "Extracting video frame…";
        try {
          const res = await api("/api/library/frame", { path: v.path, time: reqTime });
          wst.url = res.url || "";
          wst.width = res.width || 1280;
          wst.height = res.height || 720;
          wst.duration = res.duration || 0;
          wst.time = res.time || 0;
          wmRange.max = String(Math.max(10, Math.floor(wst.duration || 100)));
          wmRange.value = String(Math.floor(wst.time || 0));
          wmTimeIn.value = fmtSecShort(wst.time || 0);
          wmStatus.textContent = wst.width + "×" + wst.height + " · " + fmtSecShort(wst.time) + (wst.duration ? " / " + fmtSecShort(wst.duration) : "") + " · Drag to mark watermark/text";
          loadWmImage(wst.url);
        } catch (e) {
          wmStatus.textContent = e.message;
        } finally {
          wmLoadBtn.disabled = false;
        }
      };
      wmLoadBtn.onclick = () => triggerWmLoad(true);
      wmTimeIn.onkeydown = ev => { if (ev.key === "Enter") { ev.preventDefault(); triggerWmLoad(true); } };
      wmRange.oninput = () => { wmTimeIn.value = fmtSecShort(wmRange.value); };
      wmRange.onchange = () => triggerWmLoad(true, Number(wmRange.value));

      const wmModeSel = node("select"); wmModeSel.setAttribute("aria-label", "Removal method");
      for (const [val, txt] of [
        ["delogo", "Smart Inpaint (delogo — best for logos/text)"],
        ["blur", "Soft Blur (gblur — best for big banners)"],
        ["solid", "Solid Matte Cover (opaque black)"],
      ]) {
        const opt = node("option", txt); opt.value = val; wmModeSel.append(opt);
      }
      wmModeSel.value = wst.mode || "delogo";
      wmModeSel.onchange = () => { wst.mode = wmModeSel.value; };
      const wmSbsLbl = node("label", undefined, "toggle toggle-inline");
      const wmSbsChk = document.createElement("input"); wmSbsChk.type = "checkbox"; wmSbsChk.checked = !!wst.sbs;
      wmSbsChk.onchange = () => { wst.sbs = wmSbsChk.checked; };
      wmSbsLbl.append(wmSbsChk, node("span", "Before/After split (Preview)"));

      const submitWm = async isPreview => {
        if (!wst.boxes.length) { notice("Drag at least one box over the watermark or text first"); return; }
        try {
          notice("");
          await api("/api/library/enhance", {
            path: v.path,
            preset: "remove_watermark",
            preview: !!isPreview,
            start_time: isPreview ? (wst.time || 0) : 0,
            compare_side_by_side: isPreview ? wmSbsChk.checked : false,
            delogo_boxes: wst.boxes,
            delogo_mode: wmModeSel.value,
          });
          notice(isPreview ? "Queued 10s watermark removal preview" : "Queued full watermark removal", true);
          await refreshLibrary();
        } catch (e) { notice(e.message); }
      };
      const wmPrevBtn = node("button", "Preview 10s");
      wmPrevBtn.type = "button";
      wmPrevBtn.onclick = () => submitWm(true);
      const wmRunBtn = node("button", etask.status === "running" ? "Queue Remove" : "Remove Watermark", "primary");
      wmRunBtn.type = "button";
      wmRunBtn.onclick = () => submitWm(false);

      const wmFoot = node("div", undefined, "studio-footer");
      const wmLeft = node("div", undefined, "actions");
      wmLeft.append(wmModeSel, wmSbsLbl);
      const wmRight = node("div", undefined, "actions");
      wmRight.append(wmPrevBtn, wmRunBtn);
      wmFoot.append(wmLeft, wmRight);
      renderWmChips();
      paneWm.append(wmSeek, wmStatus, wmStage, wmChips, wmFoot);
      if (activeTool === "watermark") triggerWmLoad(false);

      studio.append(paneSub, paneEnh, paneConv, paneCloud, paneWm);
      card.append(studio);
    }
    frag.append(card);
  }
  list.replaceChildren(frag);
  updateLibBatchBar();
}
function confirmDiscardSub() { return !subEditorDirty || confirm("Discard unsaved subtitle edits?"); }
async function openSubtitleEditor(relPath, name) {
  if (editingSubPath && editingSubPath !== relPath && !confirmDiscardSub()) return;
  try {
    notice("");
    const res = await api("/api/library/subtitle/read", {path: relPath});
    editingSubPath = res.path;
    subEditorDirty = false;
    $("lib-editor-title").textContent = "Editing: " + name + " (" + res.path + ")";
    $("lib-sub-text").value = res.content;
    $("lib-editor").hidden = false;
    renderSubTable(); setSubView(subView);
    $("lib-editor").scrollIntoView({behavior:"smooth", block:"nearest"});
  } catch (e) { notice(e.message); }
}
function closeSubtitleEditor() { editingSubPath = ""; subEditorDirty = false; $("lib-editor").hidden = true; $("lib-sub-text").value = ""; subCues = []; if ($("lib-sub-table")) $("lib-sub-table").replaceChildren(); }
// ---- Subtitle cue table editor ----
let subCues = [], subView = "table", subActiveIdx = -1;
const SRT_TIME_RE = /^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})(.*)$/;
function srtMs(h, m, s, ms) { return ((+h * 60 + +m) * 60 + +s) * 1000 + +String(ms).padEnd(3, "0"); }
function fmtSrtTime(total) {
  total = Math.max(0, Math.round(total));
  const ms = total % 1000, s = Math.floor(total / 1000) % 60, m = Math.floor(total / 60000) % 60, h = Math.floor(total / 3600000);
  const p = (n, w) => String(n).padStart(w, "0");
  return p(h, 2) + ":" + p(m, 2) + ":" + p(s, 2) + "," + p(ms, 3);
}
function parseSrtTime(v) {
  const m = /^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*$/.exec(v || "");
  return m ? srtMs(m[1], m[2], m[3], m[4]) : null;
}
function parseSrtCues(text) {
  const blocks = String(text || "").replace(/\r\n?/g, "\n").replace(/^﻿/, "").split(/\n[ \t]*\n+/);
  const cues = []; let skipped = 0;
  for (const b of blocks) {
    if (!b.trim()) continue;
    const lines = b.replace(/^\n+/, "").split("\n");
    const ti = lines.findIndex((l) => SRT_TIME_RE.test(l));
    if (ti < 0 || ti > 1) { skipped++; continue; }
    const m = SRT_TIME_RE.exec(lines[ti]);
    cues.push({start: srtMs(m[1], m[2], m[3], m[4]), end: srtMs(m[5], m[6], m[7], m[8]), extra: m[9] || "", text: lines.slice(ti + 1).join("\n")});
  }
  return {cues, skipped};
}
function serializeSrtCues(cues) {
  return cues.map((c, i) => (i + 1) + "\n" + fmtSrtTime(c.start) + " --> " + fmtSrtTime(c.end) + c.extra + "\n" + c.text).join("\n\n") + (cues.length ? "\n" : "");
}
function syncSubTextFromCues() { $("lib-sub-text").value = serializeSrtCues(subCues); subEditorDirty = true; }
function subVideo() { const box = $("lib-player"), vid = $("lib-video"); return box && !box.hidden && vid && vid.getAttribute && vid.getAttribute("src") ? vid : null; }
function seekSubCue(i) {
  const vid = subVideo();
  if (!vid) { notice("Open the video with Play first to seek"); return; }
  vid.currentTime = subCues[i].start / 1000 + 0.001;
  if (typeof vid.play === "function") { const p = vid.play(); if (p && p.catch) p.catch(() => {}); }
}
function makeTimeInput(i, key) {
  const inp = document.createElement("input");
  inp.type = "text"; inp.className = "sub-time"; inp.value = fmtSrtTime(subCues[i][key]); inp.spellcheck = false;
  inp.setAttribute("aria-label", (key === "start" ? "Start" : "End") + " time of cue " + (i + 1));
  inp.onchange = () => {
    const v = parseSrtTime(inp.value);
    if (v === null) { inp.classList.add("invalid"); return; }
    inp.classList.remove("invalid"); subCues[i][key] = v; inp.value = fmtSrtTime(v);
    const row = inp.closest(".sub-row");
    if (row) row.classList.toggle("bad", subCues[i].end <= subCues[i].start);
    syncSubTextFromCues();
  };
  return inp;
}
function renderSubTable() {
  const box = $("lib-sub-table"); if (!box) return;
  const res = parseSrtCues($("lib-sub-text").value);
  subCues = res.cues; subActiveIdx = -1;
  if ($("lib-sub-count")) $("lib-sub-count").textContent = subCues.length + " cues" + (res.skipped ? " · " + res.skipped + " unparsed block(s) — edit in Raw" : "");
  const frag = document.createDocumentFragment();
  subCues.forEach((c, i) => {
    const row = document.createElement("div"); row.className = "sub-row" + (c.end <= c.start ? " bad" : ""); row.dataset.idx = String(i);
    const seek = document.createElement("button"); seek.type = "button"; seek.className = "sub-seek"; seek.textContent = String(i + 1);
    seek.title = "Seek video to this cue"; seek.onclick = () => seekSubCue(i);
    const times = document.createElement("div"); times.className = "sub-times";
    times.append(makeTimeInput(i, "start"), makeTimeInput(i, "end"));
    const ta = document.createElement("textarea"); ta.className = "sub-cue-text"; ta.rows = Math.max(1, Math.min(4, c.text.split("\n").length)); ta.value = c.text; ta.spellcheck = false;
    ta.setAttribute("aria-label", "Text of cue " + (i + 1));
    ta.oninput = () => { subCues[i].text = ta.value; syncSubTextFromCues(); };
    const del = document.createElement("button"); del.type = "button"; del.className = "sub-del"; del.append(icon("x")); del.setAttribute("aria-label", "Delete cue " + (i + 1)); del.title = "Delete cue";
    del.onclick = () => { subCues.splice(i, 1); syncSubTextFromCues(); renderSubTable(); };
    row.append(seek, times, ta, del); frag.append(row);
  });
  box.replaceChildren(frag);
  if (res.skipped && subView === "table") notice("Some blocks could not be parsed — they are kept only in Raw view; table edits would drop them");
}
function setSubView(v) {
  if (v === "table" && subView === "raw") renderSubTable();
  subView = v;
  const t = v === "table";
  if ($("lib-sub-table")) $("lib-sub-table").hidden = !t;
  $("lib-sub-text").hidden = t;
  [["lib-sub-view-table", t], ["lib-sub-view-raw", !t]].forEach(([id, on]) => { const b = $(id); if (b) { b.classList.toggle("active", on); b.setAttribute("aria-selected", on ? "true" : "false"); } });
}
if ($("lib-sub-view-table")) $("lib-sub-view-table").onclick = () => setSubView("table");
if ($("lib-sub-view-raw")) $("lib-sub-view-raw").onclick = () => setSubView("raw");
if ($("lib-video") && $("lib-video").addEventListener) $("lib-video").addEventListener("timeupdate", () => {
  if (!editingSubPath || subView !== "table" || !subCues.length) return;
  const t = $("lib-video").currentTime * 1000;
  const idx = subCues.findIndex((c) => t >= c.start && t < c.end);
  if (idx === subActiveIdx) return;
  const box = $("lib-sub-table");
  const prev = box.querySelector(".sub-row.active"); if (prev) prev.classList.remove("active");
  subActiveIdx = idx;
  if (idx < 0) return;
  const row = box.querySelector('.sub-row[data-idx="' + idx + '"]');
  if (row) { row.classList.add("active"); if ($("lib-sub-follow") && $("lib-sub-follow").checked && !box.contains(document.activeElement)) row.scrollIntoView({block: "nearest"}); }
});

async function refreshLibrary(fromPoll) {
  clearTimeout(libTimer);
  if (!token) return;
  try {
    libData = await api("/api/library");
    // A poll that returns exactly what is already on screen needs no rebuild (keeps scroll, focus and open menus).
    const sig = JSON.stringify(libData);
    if (!(fromPoll === true && sig === lastLibSig)) {
      lastLibSig = sig;
      libPollRender = fromPoll === true;
      try { renderLibrary(); } finally { libPollRender = false; }
    }
    if (
      ((libData.subtitle_task && libData.subtitle_task.status === "running")
        || (libData.enhance_task && libData.enhance_task.status === "running")
        || (libData.convert_task && libData.convert_task.status === "running")
        || (libData.export_task && libData.export_task.status === "running"))
      && activeTab === "library" && !document.hidden
    ) {
      libTimer = setTimeout(() => refreshLibrary(true), 3000);
    }
  } catch (error) { notice(error.message); }
}
function setGaugeBar(el, pct) {
  const v = Math.max(0, Math.min(100, Number(pct || 0)));
  el.style.width = v + "%";
  el.className = "g-fill" + (v >= 85 ? " hot" : v >= 60 ? " warn" : "");
}
async function refreshSystem() {
  clearTimeout(sysTimer);
  if (!token) return;
  try {
    const s = await api("/api/system");
    if ($("tasks-badge")) { const n = (s.active_tasks || []).reduce((a, t) => a + 1 + Number(t.queued || 0), 0); $("tasks-badge").textContent = String(n); $("tasks-badge").hidden = !n; }
    $("g-cpu-val").textContent = Number(s.cpu_pct || 0).toFixed(0) + "% (" + Number(s.load1 || 0).toFixed(1) + ")";
    setGaugeBar($("g-cpu-fill"), s.cpu_pct);
    const usedGb = (Number(s.mem_used || 0) / 1073741824).toFixed(1);
    const totGb = (Number(s.mem_total || 0) / 1073741824).toFixed(1);
    $("g-ram-val").textContent = totGb > 0 ? usedGb + "/" + totGb + "G" : "--";
    setGaugeBar($("g-ram-fill"), s.mem_pct);
    $("g-disk-val").textContent = fmtBytes(s.disk_free || 0) + " free" + (s.disk_warning ? " (low)" : "");
    $("g-disk-val").className = "g-disk" + (s.disk_warning ? " warn" : "");
    $("g-disk-val").title = (s.disk_warning ? ("Low disk space (" + Number(s.disk_used_pct || 0).toFixed(1) + "% used)") : "Free disk space") + diskForecastText(s);
    $("sys-gauge").hidden = false;
    const gj = $("global-jobs");
    if (gj) {
      const tasks = Array.isArray(s.active_tasks) ? s.active_tasks : [];
      if (!tasks.length || activeTab === "library") {
        gj.hidden = true; gj.replaceChildren();
      } else {
        const frag = document.createDocumentFragment();
        for (const t of tasks) {
          const box = node("div");
          const qn = t.queued ? " (+" + t.queued + " queued)" : "";
          const dt = t.detail ? " — " + t.detail : "";
          renderTaskBanner(box, t.label + dt + " (" + (t.percent || 0) + "%)" + qn, false, t.kind, t.percent, t.preview);
          frag.append(box);
        }
        gj.replaceChildren(frag);
        gj.hidden = false;
      }
    }
  } catch (_) {}
  if (token && !document.hidden) sysTimer = setTimeout(refreshSystem, 5000);
}
// ---- Watch lists ----
let watchTimer = null;
const watchEditing = new Set();
function splitWords(v) { return String(v || "").split(",").map((w) => w.trim()).filter(Boolean); }
function intOrZero(v) { const n = Number(v); return Number.isInteger(n) && n > 0 ? n : 0; }
function watchFilterChips(f) {
  const out = [];
  if (!f) return out;
  if (f.include && f.include.length) out.push("Only: " + f.include.join(", "));
  if (f.exclude && f.exclude.length) out.push("Skip: " + f.exclude.join(", "));
  if (f.min_minutes && f.max_minutes) out.push(f.min_minutes + "–" + f.max_minutes + " min");
  else if (f.min_minutes) out.push("≥ " + f.min_minutes + " min");
  else if (f.max_minutes) out.push("≤ " + f.max_minutes + " min");
  return out;
}
function watchInput(type, value, placeholder, cls) {
  const i = node("input", undefined, cls); i.type = type; i.value = value; if (placeholder) i.placeholder = placeholder;
  if (type === "number") { i.min = "0"; i.max = "600"; i.step = "1"; }
  return i;
}
function watchEditor(w) {
  const f = w.filters || {};
  const box = node("div", undefined, "watch-edit");
  const label = watchInput("text", w.label || "", "Label", "wide"); label.maxLength = 80;
  const inc = watchInput("text", (f.include || []).join(", "), "Only titles with", "wide");
  const exc = watchInput("text", (f.exclude || []).join(", "), "Skip titles with", "wide");
  const mn = watchInput("number", f.min_minutes || "", "0");
  const mx = watchInput("number", f.max_minutes || "", "0");
  const iv = node("select"); iv.setAttribute("aria-label", "Check interval");
  for (const h of [6, 12, 24]) { const o = node("option", "Every " + h + "h"); o.value = String(h); if (h === w.interval_h) o.selected = true; iv.append(o); }
  const sub = node("select"); sub.setAttribute("aria-label", "Auto subtitles");
  for (const [v, t] of [["none", "Subtitles: None"], ["th", "Subtitles: Thai"], ["ja", "Subtitles: Japanese"]]) { const o = node("option", t); o.value = v; if (v === w.subtitle_mode) o.selected = true; sub.append(o); }
  const save = node("button", "Save", "primary"); save.type = "button";
  const cancel = node("button", "Cancel"); cancel.type = "button";
  save.onclick = async () => {
    const settings = {label: label.value.trim(), interval_h: Number(iv.value), subtitle_mode: sub.value,
      filters: {include: splitWords(inc.value), exclude: splitWords(exc.value), min_minutes: intOrZero(mn.value), max_minutes: intOrZero(mx.value)}};
    save.disabled = true;
    try { notice(""); const data = await api("/api/watch/update", {id: w.id, settings}); watchEditing.delete(w.id); renderWatches(data); notice("Watch updated", true); }
    catch (e) { notice(e.message); save.disabled = false; }
  };
  cancel.onclick = () => { watchEditing.delete(w.id); loadWatches(); };
  const numLabel = (txt, input) => { const l = node("label", undefined, "watch-num"); l.append(txt + " ", input, " min"); return l; };
  const wordLabel = (txt, input) => { const l = node("label", undefined, "watch-num wide"); l.append(txt + " ", input); return l; };
  box.append(label, wordLabel("Only", inc), wordLabel("Skip", exc), numLabel("Min", mn), numLabel("Max", mx), iv, sub, save, cancel);
  return box;
}
function renderWatches(data) {
  const box = $("watch-list"); if (!box) return;
  const rows = (data && data.watches) || [];
  if ($("watch-meta")) $("watch-meta").textContent = rows.length ? rows.filter((w) => w.enabled).length + " active · " + rows.length + " total" : "Auto-queue new uploads from an actress, tag or search page";
  const frag = document.createDocumentFragment();
  if (!rows.length) frag.append(node("p", "No watches yet.", "hint"));
  for (const w of rows) {
    const row = node("div", undefined, "watch-row" + (w.enabled ? "" : " off"));
    const main = node("div", undefined, "watch-main");
    const head = node("div", undefined, "watch-head");
    head.append(node("span", w.label || w.url, "watch-label"), node("span", w.site, "lib-badge"), node("span", w.checking ? "Checking…" : (w.enabled ? "Every " + w.interval_h + "h" : "Paused"), "status " + (w.checking ? "running" : w.enabled ? "scheduled" : "cancelled")));
    const link = node("p", w.url, "watch-url");
    const meta = node("p", (w.last_check ? "Checked " + fmtTime(w.last_check) : "Not checked yet") + " · " + (w.last_status || "") + " · queued " + (w.total_queued || 0) + " total" + (w.total_filtered ? " · filtered " + w.total_filtered : "") + (w.enabled && w.next_check ? " · next " + fmtTime(w.next_check) : ""), "meta");
    main.append(head, link, meta);
    const chips = watchFilterChips(w.filters);
    if (chips.length) { const c = node("div", undefined, "watch-chips"); for (const t of chips) c.append(node("span", t, "lib-badge")); main.append(c); }
    if (watchEditing.has(w.id)) main.append(watchEditor(w));
    const acts = node("div", undefined, "actions");
    const chk = node("button", "Check now"); chk.disabled = !!w.checking; chk.onclick = () => watchAction("/api/watch/check", {id: w.id});
    const ed = node("button", watchEditing.has(w.id) ? "Close" : "Edit"); ed.onclick = () => { if (watchEditing.has(w.id)) watchEditing.delete(w.id); else watchEditing.add(w.id); renderWatches(data); };
    const tog = node("button", w.enabled ? "Pause" : "Resume"); tog.onclick = () => watchAction("/api/watch/toggle", {id: w.id, enabled: !w.enabled});
    const del = node("button", "Remove", "danger"); del.onclick = () => { if (confirm("Stop watching " + (w.label || w.url) + "?")) { watchEditing.delete(w.id); watchAction("/api/watch/remove", {id: w.id}); } };
    acts.append(chk, ed, tog, del);
    row.append(main, acts); frag.append(row);
  }
  box.replaceChildren(frag);
}
async function loadWatches() {
  clearTimeout(watchTimer);
  if (!token || !$("watch-list")) return;
  try { const data = await api("/api/watch"); if (!watchEditing.size) renderWatches(data); } catch (e) { /* keep last view */ }
  finally { if (token && !document.hidden) watchTimer = setTimeout(loadWatches, 15000); }
}
async function watchAction(path, body) {
  try { notice(""); renderWatches(await api(path, body)); if (path === "/api/watch/check") setTimeout(loadWatches, 4000); }
  catch (e) { notice(e.message); }
}
function addFormFilters() {
  const f = {include: splitWords($("watch-include") ? $("watch-include").value : ""), exclude: splitWords($("watch-exclude") ? $("watch-exclude").value : ""),
    min_minutes: intOrZero($("watch-min") ? $("watch-min").value : 0), max_minutes: intOrZero($("watch-max") ? $("watch-max").value : 0)};
  return f.include.length || f.exclude.length || f.min_minutes || f.max_minutes ? f : null;
}
if ($("watch-add")) $("watch-add").onclick = async () => {
  const url = ($("watch-url").value || "").trim();
  if (!url) { notice("Paste a listing URL to watch"); return; }
  const body = {url, interval_h: Number($("watch-interval").value) || 24, subtitle_mode: $("watch-sub").value};
  const label = ($("watch-label").value || "").trim(); if (label) body.label = label;
  const filters = addFormFilters(); if (filters) body.filters = filters;
  try {
    notice(""); renderWatches(await api("/api/watch/add", body));
    $("watch-url").value = ""; $("watch-label").value = "";
    for (const id of ["watch-include", "watch-exclude", "watch-min", "watch-max"]) if ($(id)) $(id).value = "";
    notice("Watching — first check runs now and saves a baseline", true);
    setTimeout(loadWatches, 5000);
  } catch (e) { notice(e.message); }
};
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
function closeFmPlayer() {
  const box = $("fm-player"), vid = $("fm-video");
  if (vid) {
    if (typeof vid.pause === "function") vid.pause();
    if (typeof vid.removeAttribute === "function") vid.removeAttribute("src");
    vid.replaceChildren();
    if (typeof vid.load === "function") vid.load();
  }
  if (box) box.hidden = true;
}
async function openFmPlayer(relPath) {
  try {
    notice("");
    const res = await api("/api/library/stream-ticket", {path: relPath});
    const box = $("fm-player"), vid = $("fm-video");
    if (!box || !vid) return;
    $("fm-player-title").textContent = "Playing: " + res.name;
    if (typeof vid.pause === "function") vid.pause();
    vid.replaceChildren();
    vid.src = res.video_url;
    for (const s of res.subtitles || []) {
      const tr = document.createElement("track");
      tr.kind = "subtitles"; tr.label = s.label; tr.srclang = s.lang; tr.src = s.url;
      if (s.lang.toLowerCase() === "th") tr.default = true;
      vid.append(tr);
    }
    box.hidden = false;
    box.scrollIntoView({behavior:"smooth", block:"nearest"});
    if (typeof vid.play === "function") vid.play().catch(()=>{});
  } catch (e) { notice(e.message); }
}
function downloadFmFile(relPath, filename) { return startDownload("/api/files/download-ticket", relPath, filename); }
async function openFmEditor(relPath) {
  try {
    notice("");
    const res = await api("/api/files/read", {path: relPath});
    fmEditingPath = res.path;
    $("fm-editor-title").textContent = "Editing: " + res.name + " (" + res.path + ")";
    $("fm-ed-text").value = res.content;
    $("fm-editor").hidden = false;
    $("fm-editor").scrollIntoView({behavior:"smooth", block:"nearest"});
  } catch (e) { notice(e.message); }
}
function closeFmEditor() { fmEditingPath = ""; if ($("fm-editor")) $("fm-editor").hidden = true; if ($("fm-ed-text")) $("fm-ed-text").value = ""; }
function updateFmBatchBar() {
  const bar = $("fm-batch"), cnt = $("fm-batch-count");
  if (!bar || !cnt) return;
  const n = fmSelected.size;
  bar.hidden = n === 0;
  cnt.textContent = n + " selected";
}
function renderFiles() {
  const list = $("fm-list");
  if (!list || !fmData) return;
  if ($("fm-stats")) $("fm-stats").textContent = fmData.total_entries + " item(s) · " + fmtBytes(fmData.total_size) + " in folder · " + fmtBytes(fmData.disk_free_bytes) + " free on server";
  const crumbs = $("fm-crumbs");
  if (crumbs) {
    const cFrag = document.createDocumentFragment();
    (fmData.crumbs || []).forEach((c, idx) => {
      const btn = node("button", c.name); btn.type = "button";
      btn.onclick = () => { fmSelected.clear(); loadFiles(c.path); };
      cFrag.append(btn);
      if (idx < fmData.crumbs.length - 1) cFrag.append(node("span", "›", "meta"));
    });
    crumbs.replaceChildren(cFrag);
  }
  const allEntries = fmData.entries || [];
  const validPaths = new Set(allEntries.map(e => e.path));
  for (const p of Array.from(fmSelected)) { if (!validPaths.has(p)) fmSelected.delete(p); }

  const q = ($("fm-search") ? $("fm-search").value : "").trim().toLowerCase();
  const sortBy = $("fm-sort") ? $("fm-sort").value : "name";
  const filtered = allEntries.filter(e => !q || e.name.toLowerCase().includes(q));
  filtered.sort((a, b) => {
    if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
    if (sortBy === "size") return (b.size - a.size) || a.name.localeCompare(b.name);
    if (sortBy === "mtime") return (b.mtime - a.mtime) || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  });

  const frag = document.createDocumentFragment();
  if (!filtered.length) {
    frag.append(node("p", allEntries.length ? "No items match your filter." : "This folder is empty.", "hint"));
    list.replaceChildren(frag);
    updateFmBatchBar();
    return;
  }
  const iconOf = kind => kind === "dir" ? "folder" : (kind === "video" ? "film" : (kind === "text" ? "file" : (kind === "image" ? "image" : "box")));
  for (const e of filtered) {
    const row = node("div", undefined, "fm-row");
    const left = node("div", undefined, "fm-left");
    const chk = document.createElement("input");
    chk.type = "checkbox"; chk.className = "sel-chk";
    chk.checked = fmSelected.has(e.path); chk.setAttribute("aria-label", "Select " + e.name);
    chk.onchange = () => { if (chk.checked) fmSelected.add(e.path); else fmSelected.delete(e.path); updateFmBatchBar(); };
    const info = node("div"); info.style.minWidth = "0";
    const nameBtn = node("button", undefined, "fm-name-btn"); nameBtn.append(icon(iconOf(e.kind)), node("span", e.name));
    nameBtn.type = "button";
    if (e.is_dir) nameBtn.onclick = () => { fmSelected.clear(); loadFiles(e.path); };
    else if (e.kind === "video") nameBtn.onclick = () => openFmPlayer(e.path);
    else if (e.kind === "text") nameBtn.onclick = () => openFmEditor(e.path);
    else nameBtn.onclick = () => downloadFmFile(e.path, e.name);
    info.append(nameBtn);
    const metaTxt = (e.is_dir ? (e.items + " item(s)") : fmtBytes(e.size)) + " · " + fmtTime(e.mtime);
    info.append(node("p", metaTxt, "fm-meta"));
    left.append(chk, info);

    const acts = node("div", undefined, "actions");
    if (e.is_dir) {
      const openBtn = node("button", "Open"); openBtn.type = "button";
      openBtn.onclick = () => { fmSelected.clear(); loadFiles(e.path); };
      acts.append(openBtn);
    } else {
      if (e.kind === "video") {
        const playBtn = node("button", "Play", "primary"); playBtn.type = "button";
        playBtn.onclick = () => openFmPlayer(e.path);
        acts.append(playBtn);
      } else if (e.kind === "text") {
        const edBtn = node("button", "Edit", "primary"); edBtn.type = "button";
        edBtn.onclick = () => openFmEditor(e.path);
        acts.append(edBtn);
      }
      const dlBtn = node("button", "Download"); dlBtn.type = "button";
      dlBtn.onclick = () => downloadFmFile(e.path, e.name);
      acts.append(dlBtn);
    }
    const renBtn = node("button", "Rename / Move"); renBtn.type = "button";
    renBtn.onclick = async () => {
      const newName = prompt("New name (keep same to only move):", e.name);
      if (newName === null) return;
      const newDir = prompt("Destination folder relative to Root (blank = Root):", fmPath);
      if (newDir === null) return;
      try {
        notice("");
        await api("/api/files/rename", {path: e.path, new_name: newName, dest_dir: newDir});
        if (fmEditingPath === e.path) closeFmEditor();
        notice("Updated " + e.name, true);
        await loadFiles(fmPath);
      } catch (err) { notice(err.message); }
    };
    const delBtn = node("button", "Delete", "danger"); delBtn.type = "button";
    delBtn.onclick = async () => {
      const msg = e.is_dir ? ("Delete folder \"" + e.name + "\" and EVERYTHING inside it?") : ("Delete \"" + e.name + "\" from the server?");
      if (!confirm(msg)) return;
      try {
        notice("");
        await api("/api/files/delete", {path: e.path});
        if (fmEditingPath === e.path) closeFmEditor();
        fmSelected.delete(e.path);
        await loadFiles(fmPath);
      } catch (err) { notice(err.message); }
    };
    acts.append(renBtn, delBtn);
    row.append(left, acts);
    frag.append(row);
  }
  list.replaceChildren(frag);
  updateFmBatchBar();
}
async function loadFiles(dirPath) {
  if (!token) return;
  try {
    notice("");
    const showHidden = $("fm-hidden") ? $("fm-hidden").checked : false;
    fmData = await api("/api/files/ls", {path: dirPath || "", show_hidden: showHidden});
    fmPath = fmData.path || "";
    renderFiles();
  } catch (e) { notice(e.message); }
}
if ($("fm-refresh")) $("fm-refresh").onclick = () => loadFiles(fmPath);
if ($("fm-search")) $("fm-search").oninput = renderFiles;
if ($("fm-sort")) $("fm-sort").onchange = renderFiles;
if ($("fm-hidden")) $("fm-hidden").onchange = () => loadFiles(fmPath);
if ($("fm-player-close")) $("fm-player-close").onclick = closeFmPlayer;
if ($("fm-ed-close")) $("fm-ed-close").onclick = closeFmEditor;
if ($("fm-ed-save")) $("fm-ed-save").onclick = async () => {
  if (!fmEditingPath) return;
  try {
    notice("");
    await api("/api/files/save", {path: fmEditingPath, content: $("fm-ed-text").value});
    notice("Saved " + fmEditingPath, true);
    await loadFiles(fmPath);
  } catch (e) { notice(e.message); }
};
if ($("fm-ed-dl")) $("fm-ed-dl").onclick = () => { if (fmEditingPath) downloadFmFile(fmEditingPath, fmEditingPath.split("/").pop() || "file.txt"); };
if ($("fm-mkdir")) $("fm-mkdir").onclick = async () => {
  const name = prompt("New folder name:");
  if (!name || !name.trim()) return;
  try {
    notice("");
    await api("/api/files/mkdir", {path: fmPath, name: name.trim()});
    await loadFiles(fmPath);
    notice("Created folder: " + name.trim(), true);
  } catch (e) { notice(e.message); }
};
if ($("fm-upload-btn") && $("fm-up-file")) {
  $("fm-upload-btn").onclick = () => $("fm-up-file").click();
  $("fm-up-file").onchange = () => {
    const file = $("fm-up-file").files && $("fm-up-file").files[0];
    if (!file) return;
    const wrap = $("fm-up-wrap"), prog = $("fm-up-progress"), st = $("fm-up-status"), btn = $("fm-upload-btn");
    btn.disabled = true; wrap.hidden = false; prog.value = 0; notice("");
    st.textContent = "Uploading " + file.name + " (" + fmtBytes(file.size) + ")…";
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/files/upload", true);
    xhr.setRequestHeader("Authorization", authHeader());
    xhr.setRequestHeader("X-Requested-With", "fetch");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.setRequestHeader("X-Dir", encodeURIComponent(fmPath));
    xhr.upload.onprogress = ev => { if (ev.lengthComputable) { const pct = Math.round((ev.loaded / ev.total) * 100); prog.value = pct; st.textContent = "Uploading: " + pct + "% (" + fmtBytes(ev.loaded) + " / " + fmtBytes(ev.total) + ")"; } };
    xhr.onload = () => {
      btn.disabled = false; wrap.hidden = true; $("fm-up-file").value = "";
      if (xhr.status === 401) { disconnect(); notice("Session expired. Sign in again."); return; }
      let res = {}; try { res = JSON.parse(xhr.responseText || "{}"); } catch (_) {}
      if (xhr.status >= 200 && xhr.status < 300) {
        loadFiles(fmPath);
        notice("Uploaded: " + (res.uploaded || file.name), true);
      } else { notice(res.error || "Upload failed"); }
    };
    xhr.onerror = () => { btn.disabled = false; wrap.hidden = true; $("fm-up-file").value = ""; notice("Upload network error"); };
    xhr.send(file);
  };
}
if ($("fm-b-all")) $("fm-b-all").onclick = () => { for (const e of (fmData && fmData.entries) || []) fmSelected.add(e.path); renderFiles(); };
if ($("fm-b-clear")) $("fm-b-clear").onclick = () => { fmSelected.clear(); renderFiles(); };
if ($("fm-b-move")) $("fm-b-move").onclick = async () => {
  const items = Array.from(fmSelected);
  if (!items.length) return;
  const dest = prompt("Move " + items.length + " item(s) to folder (blank = Root):", fmPath);
  if (dest === null) return;
  for (const p of items) { try { await api("/api/files/rename", {path: p, dest_dir: dest}); } catch (e) { notice(e.message); } }
  fmSelected.clear(); await loadFiles(fmPath);
};
if ($("fm-b-del")) $("fm-b-del").onclick = async () => {
  const items = Array.from(fmSelected);
  if (!items.length || !confirm("Delete " + items.length + " selected item(s) permanently?")) return;
  for (const p of items) { try { await api("/api/files/delete", {path: p}); } catch (e) { notice(e.message); } }
  fmSelected.clear(); await loadFiles(fmPath);
};
function renderHistory() {
  const list = $("hist-list");
  if (!list) return;
  const q = ($("hist-search") ? $("hist-search").value : "").trim().toLowerCase();
  const kf = $("hist-kind") ? $("hist-kind").value : "";
  const sf = $("hist-status") ? $("hist-status").value : "";
  const rows = (histData || []).filter(e => {
    if (kf && e.kind !== kf) return false;
    if (sf && e.status !== sf) return false;
    if (!q) return true;
    return ((e.name || "") + " " + (e.detail || "") + " " + (e.kind || "")).toLowerCase().includes(q);
  });
  if ($("hist-stats")) $("hist-stats").textContent = "Showing " + rows.length + " of " + (histData || []).length + " logged event(s)";
  const frag = document.createDocumentFragment();
  if (!rows.length) {
    frag.append(node("p", "No activity logged yet.", "hint"));
    list.replaceChildren(frag);
    return;
  }
  for (const e of rows) {
    const row = node("div", undefined, "hist-row");
    const main = node("div", undefined, "hist-main");
    const top = node("div", undefined, "hist-top");
    top.append(node("span", e.kind || "event", "kind-badge " + (e.kind || "")));
    top.append(node("span", e.name || "", "lib-title"));
    main.append(top);
    const metaParts = [fmtTime(e.ts)];
    if (e.size) metaParts.push(fmtBytes(e.size));
    if (e.detail) metaParts.push(e.detail);
    main.append(node("p", metaParts.filter(Boolean).join(" · "), "meta"));
    row.append(main, node("span", labels[e.status] || e.status || "", "status " + (e.status || "")));
    frag.append(row);
  }
  list.replaceChildren(frag);
}
async function refreshHistory() {
  if (!token) return;
  try {
    const res = await api("/api/history");
    histData = res.entries || [];
    renderHistory();
  } catch (e) { notice(e.message); }
}
if ($("hist-refresh")) $("hist-refresh").onclick = refreshHistory;
if ($("hist-search")) $("hist-search").oninput = renderHistory;
if ($("hist-kind")) $("hist-kind").onchange = renderHistory;
if ($("hist-status")) $("hist-status").onchange = renderHistory;
if ($("hist-clear")) $("hist-clear").onclick = async () => {
  if (!confirm("Clear all activity history logs?")) return;
  try { await api("/api/history/clear", {}); histData = []; renderHistory(); } catch (e) { notice(e.message); }
};
if ($("hist-csv")) $("hist-csv").onclick = () => {
  const esc = v => '"' + String(v || "").replace(/"/g, '""') + '"';
  const lines = ["timestamp,type,status,name,size_bytes,detail"];
  for (const e of histData || []) {
    lines.push([new Date((e.ts || 0) * 1000).toISOString(), e.kind, e.status, e.name, e.size || 0, e.detail].map(esc).join(","));
  }
  const blob = new Blob([lines.join("\n") + "\n"], {type:"text/csv;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a"); a.href = url; a.download = "uav-history.csv"; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
};
function renderPikPakBanner() {
  const b = $("pp-banner"), t = ppTask || {status:"idle"};
  if (t.status === "running") {
    const qNote = t.queued ? " (+" + t.queued + " queued)" : "";
    renderTaskBanner(b, (t.phase === "direct_gdrive" ? "PikPak → Google Drive: " : "Pulling from PikPak: ") + t.name + " — " + (t.percent || 0) + "% (" + fmtBytes(t.downloaded) + " / " + fmtBytes(t.size) + ")" + qNote, false, "pikpak");
  } else if (t.status === "completed") {
    const steps = [];
    if (t.convert_preset && t.convert_preset !== "none") steps.push("convert:" + t.convert_preset);
    if (t.enhance_preset && t.enhance_preset !== "none") steps.push("enhance:" + t.enhance_preset);
    if (t.subtitle_mode && t.subtitle_mode !== "none") steps.push("sub:" + t.subtitle_mode);
    if (t.export_dest && t.export_dest !== "none") steps.push("export:" + t.export_dest);
    renderTaskBanner(b, (t.phase === "direct_gdrive" ? "Sent to Google Drive: " : "Pulled from PikPak: ") + (t.path || t.name) + (steps.length ? " · queued [" + steps.join(" → ") + "]" : ""), false, "");
  } else if (t.status === "failed" || t.status === "cancelled") {
    renderTaskBanner(b, "PikPak pull " + t.status + " (" + (t.name || "") + "): " + (t.error || "Unknown error"), true, "");
  } else {
    renderTaskBanner(b, "", false, "");
  }
  const pb = $("pp-pipe-banner");
  const parts = [];
  if (ppConvTask && ppConvTask.status === "running") parts.push("Converting: " + ppConvTask.path + " (" + (ppConvTask.percent || 0) + "%)");
  if (ppExpTask && ppExpTask.status === "running") parts.push("Uploading (" + ppExpTask.dest + "): " + (ppExpTask.stage || ppExpTask.path) + " (" + (ppExpTask.percent || 0) + "%)");
  renderTaskBanner(pb, parts.length ? parts.join(" · ") : "", false, "");
}
function renderPikPak() {
  renderPikPakBanner();
  const crumbs = $("pp-crumbs"), cFrag = document.createDocumentFragment();
  ppPath.forEach((entry, idx) => {
    const btn = node("button", entry.name); btn.type = "button";
    btn.onclick = () => { ppPath = ppPath.slice(0, idx + 1); loadPikPakFolder(entry.id, "", false); };
    cFrag.append(btn);
    if (idx < ppPath.length - 1) cFrag.append(node("span", "›", "meta"));
  });
  crumbs.replaceChildren(cFrag);

  const validIds = new Set((ppItems || []).filter(i => i.kind !== "folder").map(i => i.id));
  for (const id of Array.from(ppSelected)) { if (!validIds.has(id)) ppSelected.delete(id); }
  const list = $("pp-list"), frag = document.createDocumentFragment();
  if (!ppItems.length) {
    frag.append(node("p", "This PikPak folder is empty.", "hint"));
    list.replaceChildren(frag);
    $("pp-more").hidden = true;
    return;
  }
  for (const item of ppItems) {
    const row = node("div", undefined, "pp-row");
    const left = node("div");
    const nameRow = node("div", undefined, "title-row");
    if (item.kind !== "folder") {
      const pchk = document.createElement("input");
      pchk.type = "checkbox"; pchk.className = "sel-chk";
      pchk.checked = ppSelected.has(item.id); pchk.setAttribute("aria-label", "Select " + item.name);
      pchk.onchange = () => { if (pchk.checked) ppSelected.add(item.id); else ppSelected.delete(item.id); updatePpBatchBar(); };
      nameRow.append(pchk);
    }
    const ppName = node("p", undefined, "pp-name"); ppName.append(icon(item.kind === "folder" ? "folder" : "film"), node("span", item.name)); nameRow.append(ppName);
    left.append(nameRow);
    const sub = item.kind === "folder" ? "Folder" : fmtBytes(item.size) + (item.mime ? " · " + item.mime : "");
    left.append(node("p", sub, "meta"));
    const right = node("div", undefined, "actions");
    if (item.kind === "folder") {
      const openBtn = node("button", "Open"); openBtn.type = "button";
      openBtn.onclick = () => { ppSelected.clear(); updatePpBatchBar(); ppPath.push({id: item.id, name: item.name}); loadPikPakFolder(item.id, "", false); };
      right.append(openBtn);
    } else {
      const pullBtn = node("button", "Pull & Run", "primary"); pullBtn.type = "button";
      pullBtn.onclick = async () => {
        try {
          notice("");
          const res = await api("/api/pikpak/pull", {
            id: item.id,
            folder: $("pp-folder").value.trim(),
            subtitle_mode: $("pp-sub").value,
            convert_preset: $("pp-convert").value,
            enhance_preset: $("pp-enhance").value,
            export_dest: $("pp-export").value,
            export_folder: $("pp-export-folder").value.trim(),
            delete_source: $("pp-del-src").checked,
            delete_after_export: $("pp-del-after") ? $("pp-del-after").checked : false,
          });
          ppTask = res.task || ppTask;
          renderPikPakBanner();
          refreshPikPakStatus();
        } catch (e) { notice(e.message); }
      };
      const driveBtn = node("button", "→ Drive"); driveBtn.type = "button";
      driveBtn.title = "Stream straight from PikPak to Google Drive (no space used on the server)";
      driveBtn.onclick = () => pikpakDirectDrive([item.id]);
      right.append(driveBtn, pullBtn);
    }
    row.append(left, right);
    frag.append(row);
  }
  list.replaceChildren(frag);
  $("pp-more").hidden = !ppNext;
  updatePpBatchBar();
}
async function loadPikPakFolder(folderId, pageToken, append) {
  try {
    notice("");
    if (!append) $("pp-list").replaceChildren(node("p", "Loading PikPak folder…", "hint"));
    const res = await api("/api/pikpak/ls", {folder: folderId || "", token: pageToken || ""});
    ppItems = append ? ppItems.concat(res.items || []) : (res.items || []);
    ppNext = res.next || "";
    renderPikPak();
  } catch (e) {
    $("pp-list").replaceChildren(node("p", e.message, "hint"));
  }
}
async function refreshPikPakStatus() {
  clearTimeout(ppTimer);
  if (!token) return;
  try {
    const res = await api("/api/pikpak/status");
    ppTask = res.task || {status:"idle"};
    ppConvTask = res.convert_task || {status:"idle"};
    ppExpTask = res.export_task || {status:"idle"};
    renderPikPakBanner();
    if (
      (ppTask.status === "running" || ppConvTask.status === "running" || ppExpTask.status === "running")
      && activeTab === "pikpak" && !document.hidden
    ) {
      ppTimer = setTimeout(refreshPikPakStatus, 2000);
    }
  } catch (_) {}
}
$("pp-refresh").onclick=()=>{ refreshPikPakStatus(); loadPikPakFolder(ppPath[ppPath.length - 1].id, "", false); };
$("pp-more").onclick=()=>{ if (ppNext) loadPikPakFolder(ppPath[ppPath.length - 1].id, ppNext, true); };
function updatePikPakSummary() {
  const el = $("pp-summary");
  if (!el) return;
  const parts = ["Pull from PikPak"];
  const valOf = id => ($(id) && $(id).value) || "none";
  const lblOf = (id, fb) => { const s = $(id); return (s && s.selectedOptions && s.selectedOptions[0] && s.selectedOptions[0].textContent) || fb; };
  const conv = valOf("pp-convert"), enh = valOf("pp-enhance"), sub = valOf("pp-sub"), exp = valOf("pp-export");
  if (conv !== "none") parts.push(lblOf("pp-convert", conv).split(" (")[0]);
  if (enh !== "none") parts.push(lblOf("pp-enhance", enh));
  if (sub !== "none") parts.push("Sub: " + sub.toUpperCase());
  if (exp === "pikpak") parts.push("Upload → PikPak");
  else if (exp === "gdrive") parts.push("Upload → Google Drive");
  else if (exp === "both") parts.push("Upload → PikPak + GDrive");
  else parts.push("Keep on server");
  el.textContent = "Pipeline: " + parts.join(" → ");
}
for (const id of ["pp-convert","pp-enhance","pp-sub","pp-export"]) {
  if ($(id)) $(id).onchange = updatePikPakSummary;
}
function applyPikPakRecipe(conv, enh, sub, exp, delSrc) {
  if ($("pp-convert")) $("pp-convert").value = conv;
  if ($("pp-enhance")) $("pp-enhance").value = enh;
  if ($("pp-sub")) $("pp-sub").value = sub;
  if ($("pp-export")) $("pp-export").value = exp;
  if ($("pp-del-src")) $("pp-del-src").checked = !!delSrc;
  updatePikPakSummary();
}
if ($("pp-rec-mp4")) $("pp-rec-mp4").onclick = () => applyPikPakRecipe("mp4_smart", "none", "none", "both", true);
if ($("pp-rec-full")) $("pp-rec-full").onclick = () => applyPikPakRecipe("mp4_smart", "upscale_cinema_1080p", "none", "both", true);
if ($("pp-rec-sub")) $("pp-rec-sub").onclick = () => applyPikPakRecipe("none", "none", "th", "none", false);
if ($("pp-rec-pull")) $("pp-rec-pull").onclick = () => applyPikPakRecipe("none", "none", "none", "none", false);
updatePikPakSummary();
$("lib-refresh").onclick=refreshLibrary;
$("lib-search").oninput=()=>{ clearTimeout(libSearchTimer); libSearchTimer=setTimeout(renderLibrary,120); };
if ($("lib-view-list")) $("lib-view-list").onclick = () => setLibView("list");
if ($("lib-view-grid")) $("lib-view-grid").onclick = () => setLibView("grid");
if ($("lib-view-grid")) setLibView(libView);
$("lib-folder").onchange=renderLibrary;
if ($("lib-status-filter")) $("lib-status-filter").onchange = renderLibrary;
if ($("lib-sort")) $("lib-sort").onchange = renderLibrary;
if ($("lib-tag-filter")) $("lib-tag-filter").onchange = renderLibrary;
function fmtClock(s) { s = Math.max(0, Math.floor(Number(s) || 0)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(x).padStart(2, "0"); }
function markText(text, q) {
  const span = node("span", undefined, "subres-text");
  const i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1;
  if (i < 0) { span.textContent = text; return span; }
  span.append(document.createTextNode(text.slice(0, i)), node("mark", text.slice(i, i + q.length)), document.createTextNode(text.slice(i + q.length)));
  return span;
}
function renderSubResults(res) {
  const box = $("lib-subresults"); if (!box) return;
  const head = node("div", undefined, "subres-head");
  const n = (res.results || []).length;
  head.append(node("span", n ? res.total_hits + " line(s) in " + n + " video(s)" + (res.truncated ? " — showing the first results" : "") : "No subtitle lines match \u201c" + res.query + "\u201d", "meta"));
  const close = node("button", "Close"); close.type = "button"; close.onclick = () => { box.hidden = true; box.replaceChildren(); };
  head.append(close);
  const frag = document.createDocumentFragment(); frag.append(head);
  for (const r of res.results || []) {
    const vbox = node("div", undefined, "subres-video");
    const t = node("p", (r.code ? r.code + " · " : "") + r.name, "subres-title"); t.title = r.path;
    vbox.append(t);
    for (const h of r.hits || []) {
      const b = node("button", undefined, "subres-hit"); b.type = "button"; b.title = "Play from " + fmtClock(h.start);
      b.append(node("span", fmtClock(h.start) + " " + String(h.lang || "").toUpperCase(), "subres-time"), markText(h.text, res.query));
      b.onclick = () => openVideoPlayer(r.path, h.start);
      vbox.append(b);
    }
    if (r.more) vbox.append(node("p", "More lines in this video — refine the search to see them.", "meta"));
    frag.append(vbox);
  }
  box.replaceChildren(frag); box.hidden = false;
}
async function runSubSearch() {
  const q = ($("lib-sub-q") ? $("lib-sub-q").value : "").trim();
  if (q.length < 2) { notice("Type at least 2 characters to search subtitles"); return; }
  const btn = $("lib-sub-go"); if (btn) btn.disabled = true;
  try { notice(""); renderSubResults(await api("/api/library/subsearch", {q, lang: $("lib-sub-lang") ? $("lib-sub-lang").value : ""})); }
  catch (e) { notice(e.message); }
  finally { if (btn) btn.disabled = false; }
}
if ($("lib-sub-go")) $("lib-sub-go").onclick = runSubSearch;
if ($("lib-sub-q")) $("lib-sub-q").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); runSubSearch(); } };
async function libTagAction(mode) {
  const inp = $("lib-b-tag"), tag = inp ? inp.value.trim() : "";
  const paths = Array.from(libSelected);
  if (!tag) { notice("Type a tag first"); return; }
  if (!paths.length) return;
  try {
    notice("");
    const res = await api("/api/library/tags", mode === "add" ? {paths, add: [tag]} : {paths, remove: [tag]});
    const byPath = (res && res.tags) || {};
    const counts = new Map();
    for (const v of (libData && libData.videos) || []) {
      if (Object.prototype.hasOwnProperty.call(byPath, v.path)) v.tags = byPath[v.path];
      for (const t of v.tags || []) counts.set(t, (counts.get(t) || 0) + 1);
    }
    if (libData) libData.all_tags = Array.from(counts, ([t, n]) => ({tag: t, count: n})).sort((a, b) => a.tag.localeCompare(b.tag));
    if (inp && mode === "add") inp.value = "";
    renderLibrary();
    notice((mode === "add" ? "Tagged " : "Removed tag from ") + paths.length + " video(s)", true);
  } catch (e) { notice(e.message); }
}
if ($("lib-b-tag-add")) $("lib-b-tag-add").onclick = () => libTagAction("add");
if ($("lib-b-tag-rm")) $("lib-b-tag-rm").onclick = () => libTagAction("remove");
if ($("lib-b-tag")) $("lib-b-tag").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); libTagAction("add"); } };
$("lib-sub-close").onclick=()=>{ if (confirmDiscardSub()) closeSubtitleEditor(); };
if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("beforeunload", e => { if (subEditorDirty) { e.preventDefault(); e.returnValue = ""; } });
if ($("lib-sub-text")) $("lib-sub-text").oninput = () => { subEditorDirty = true; };
$("lib-sub-save").onclick=async()=>{ if(!editingSubPath)return; try{ notice(""); await api("/api/library/subtitle/save",{path:editingSubPath,content:$("lib-sub-text").value}); subEditorDirty = false; notice("Saved " + editingSubPath, true); await refreshLibrary(); }catch(e){notice(e.message);} };
async function runSubTransform(payload) {
  if (!editingSubPath) return;
  try {
    notice("");
    if (subEditorDirty) {
      await api("/api/library/subtitle/save", {path: editingSubPath, content: $("lib-sub-text").value});
      subEditorDirty = false;
    }
    const res = await api("/api/library/subtitle/transform", Object.assign({path: editingSubPath, save: true}, payload));
    if (typeof res.content === "string") { $("lib-sub-text").value = res.content; if (subView === "table") renderSubTable(); }
    if (payload.action === "shift") {
      notice("Shifted " + (res.cues_shifted || 0) + " cues by " + res.offset_ms + " ms", true);
    } else {
      notice("Replaced " + (res.replacements || 0) + " occurrences in " + (res.cues_changed || 0) + " cues", true);
    }
    await refreshLibrary();
  } catch (e) { notice(e.message); }
}
if ($("lib-sub-shift-m500")) $("lib-sub-shift-m500").onclick = () => runSubTransform({action: "shift", offset_ms: -500});
if ($("lib-sub-shift-p500")) $("lib-sub-shift-p500").onclick = () => runSubTransform({action: "shift", offset_ms: 500});
if ($("lib-sub-shift-apply")) $("lib-sub-shift-apply").onclick = () => {
  const ms = parseInt($("lib-sub-shift-ms") ? $("lib-sub-shift-ms").value : "", 10);
  if (!Number.isFinite(ms) || ms === 0) { notice("Enter non-zero offset in ms (e.g. -1000 or 500)"); return; }
  runSubTransform({action: "shift", offset_ms: ms});
};
if ($("lib-sub-replace-apply")) $("lib-sub-replace-apply").onclick = () => {
  const find = $("lib-sub-find") ? $("lib-sub-find").value : "";
  const rep = $("lib-sub-replace") ? $("lib-sub-replace").value : "";
  if (!find) { notice("Enter text to find"); return; }
  runSubTransform({action: "replace", find, replace: rep, case_sensitive: false});
};
if ($("cleanup-scan")) $("cleanup-scan").onclick = async () => {
  try {
    const r = await api("/api/system/cleanup", {dry_run: true});
    if ($("cleanup-status")) $("cleanup-status").textContent = r.count ? (r.count + " temp items (" + fmtBytes(r.total_bytes || 0) + ")") : "No orphaned temp files found.";
  } catch (e) { notice(e.message); }
};
if ($("cleanup-run")) $("cleanup-run").onclick = async () => {
  if (!confirm("Delete leftover temp files, partial downloads and de-mosaic checkpoints? Resuming those jobs will start from zero.")) return;
  try {
    const r = await api("/api/system/cleanup", {dry_run: false});
    const msg = "Cleaned " + (r.removed_count || 0) + " items, freed " + fmtBytes(r.freed_bytes || 0);
    if ($("cleanup-status")) $("cleanup-status").textContent = msg;
    notice(msg, true);
    refreshSystem();
  } catch (e) { notice(e.message); }
};
$("lib-sub-download").onclick=()=>{ if(!editingSubPath)return; downloadFile(editingSubPath, editingSubPath.split("/").pop() || "subtitle.srt"); };
$("lib-sub-delete").onclick=async()=>{ if(!editingSubPath)return; if(!confirm("Delete subtitle file " + editingSubPath + "?"))return; try{ notice(""); libData=await api("/api/library/delete",{path:editingSubPath,include_sidecars:false}); closeSubtitleEditor(); renderLibrary(); }catch(e){notice(e.message);} };
$("up-btn").onclick=()=>{
  const file=$("up-file").files && $("up-file").files[0];
  if(!file){notice("Please select a video file to upload");return;}
  const btn=$("up-btn"), prog=$("up-progress"), status=$("up-status");
  btn.disabled=true; prog.hidden=false; prog.value=0; notice("");
  status.textContent="Uploading " + file.name + " (" + fmtBytes(file.size) + ")…";
  const xhr=new XMLHttpRequest();
  xhr.open("POST","/api/library/upload",true);
  xhr.setRequestHeader("Authorization",authHeader());
  xhr.setRequestHeader("X-Requested-With","fetch");
  xhr.setRequestHeader("Content-Type","application/octet-stream");
  xhr.setRequestHeader("X-Filename",encodeURIComponent(file.name));
  xhr.setRequestHeader("X-Folder",encodeURIComponent($("up-folder").value.trim()));
  xhr.setRequestHeader("X-Subtitle-Mode",$("up-sub").value);
  xhr.upload.onprogress=ev=>{ if(ev.lengthComputable){ const pct=Math.round((ev.loaded/ev.total)*100); prog.value=pct; status.textContent="Uploading: " + pct + "% (" + fmtBytes(ev.loaded) + " / " + fmtBytes(ev.total) + ")"; } };
  xhr.onload=()=>{
    btn.disabled=false; prog.hidden=true;
    if(xhr.status===401){disconnect();notice("Session expired. Sign in again.");return;}
    let res={}; try{res=JSON.parse(xhr.responseText||"{}");}catch(_){}
    if(xhr.status>=200&&xhr.status<300){
      $("up-file").value=""; status.textContent="Uploaded: " + (res.uploaded || file.name);
      if(res.library){ libData=res.library; renderLibrary(); }
      if($("up-sub").value!=="none") refreshLibrary();
    }else{ status.textContent=""; notice(res.error||"Upload failed"); }
  };
  xhr.onerror=()=>{btn.disabled=false;prog.hidden=true;status.textContent="";notice("Upload network error");};
  xhr.send(file);
};
function scheduleStartAt() {
  const w = $("start_when") ? $("start_when").value : "now";
  if (w === "now") return 0;
  if (w === "at") {
    const m = /^(\d{1,2}):(\d{2})$/.exec(($("start_time") && $("start_time").value) || "");
    if (!m) throw new Error("Pick a start time");
    const d = new Date(); d.setHours(+m[1], +m[2], 0, 0);
    if (d.getTime() <= Date.now() + 30000) d.setDate(d.getDate() + 1);
    return Math.floor(d.getTime() / 1000);
  }
  return Math.floor(Date.now() / 1000) + Number(w) * 3600;
}
if ($("start_when")) $("start_when").onchange = () => { if ($("start_time")) $("start_time").hidden = $("start_when").value !== "at"; };
$("add").onclick=async()=>{
  const urls=$("urls").value.split(/\r?\n/).map(value=>value.trim().replace(/^http:\/\/((?:www\.)?supjav\.com\/)/i,"https://$1")).filter(Boolean);
  if(!urls.length||urls.length>100){notice("Enter 1 to 100 URLs");return;}
  if(busy)return;
  const active=session;
  busy=true;
  try{
    const autoEnh=$("auto_enhance")?$("auto_enhance").value:"none";
    const autoMux=$("auto_mux")?$("auto_mux").value:"none";
    const autoExp=$("auto_export")?$("auto_export").value:"none";
    const delAfter=$("delete_after_export")?$("delete_after_export").checked:false;
    const startAt=scheduleStartAt();
    const res=await api("/api/queue",{jobs:urls.map(url=>({url,resolution:$("resolution").value,max_workers:Number($("workers").value),speed_limit_mib:Number($("limit").value),organize_by_actress:$("organize_by_actress").checked,subtitle_mode:$("subtitle_mode").value,auto_enhance:autoEnh,auto_mux:autoMux,auto_export:autoExp,delete_after_export:delAfter,start_at:startAt}))});
    if(active!==session)return;
    const added=Array.isArray(res.jobs)?res.jobs:[];
    const dups=Array.isArray(res.duplicates)?res.duplicates:[];
    if(added.length) await refresh();
    if(dups.length){
      const dupMsg=dups.map(d=>d.reason||d.url).join(" | ");
      if(added.length){
        notice("Added " + added.length + " video(s) · Skipped " + dups.length + " duplicate(s): " + dupMsg, false);
      }else{
        notice("Duplicate file — not downloaded: " + dupMsg, false);
      }
      $("urls").value=dups.map(d=>d.url).join("\n");
    }else{
      $("urls").value="";
      notice("Added " + added.length + (added.length === 1 ? " video" : " videos") + " to queue" + (startAt ? " · starts " + fmtTime(startAt) : ""), true);
    }
  }catch(error){
    if(active===session)notice(error.message);
  }finally{
    if(active===session)busy=false;
  }
};
$("clear").onclick=()=>action("/api/clear",{});
if ($("clear-failed")) $("clear-failed").onclick=()=>action("/api/clear-failed",{},"Cleared failed jobs");
$("resume").onclick=()=>{if(confirm("Have you checked disk health and free space?"))action("/api/resume",{});};
if ($("lib-player-close")) $("lib-player-close").onclick = closeVideoPlayer;
if ($("lib-upload-toggle")) $("lib-upload-toggle").onclick = () => { const el = $("upload-drawer"); if (el) el.hidden = !el.hidden; };
if ($("up-close")) $("up-close").onclick = () => { if ($("upload-drawer")) $("upload-drawer").hidden = true; };
if ($("lib-tips-toggle")) $("lib-tips-toggle").onclick = () => { const el = $("lib-tips-box"); if (el) el.hidden = !el.hidden; };
if ($("lib-tips-close")) $("lib-tips-close").onclick = () => { if ($("lib-tips-box")) $("lib-tips-box").hidden = true; };
if ($("notify-btn")) $("notify-btn").onclick = () => { activeAdminSec = "ai"; switchTab("admin"); };
for (const k of ["overview", "account", "ai", "alerts", "network"]) {
  if ($("am-" + k)) $("am-" + k).onclick = () => switchAdminSection(k);
}
if ($("admin-refresh")) $("admin-refresh").onclick = refreshAdmin;
if ($("ad-cred-save")) $("ad-cred-save").onclick = async () => {
  const cur = ($("ad-cur-pass") && $("ad-cur-pass").value) || "";
  const nu = ($("ad-new-user") && $("ad-new-user").value || "").trim();
  const np = ($("ad-new-pass") && $("ad-new-pass").value) || "";
  const np2 = ($("ad-new-pass2") && $("ad-new-pass2").value) || "";
  if (!cur) { notice("Enter your current password"); return; }
  if (np && np !== np2) { notice("New password and confirmation do not match"); return; }
  try {
    notice("");
    const body = { current_password: cur };
    if (nu) body.new_username = nu;
    if (np) body.new_password = np;
    const res = await api("/api/admin/credentials", body);
    const nextUser = res.username || nu || authUser;
    const nextPass = np || cur;
    authUser = nextUser;
    token = toBase64Utf8(nextUser + ":" + nextPass);
    saveAuth(token, nextUser);
    if ($("admin-user-pill")) $("admin-user-pill").textContent = nextUser;
    if ($("ad-cur-pass")) $("ad-cur-pass").value = "";
    if ($("ad-new-pass")) $("ad-new-pass").value = "";
    if ($("ad-new-pass2")) $("ad-new-pass2").value = "";
    notice("Admin credentials updated (" + nextUser + ")", true);
    refreshAdmin();
  } catch (e) { notice(e.message); }
};
if ($("ad-runtime-save")) $("ad-runtime-save").onclick = async () => {
  try {
    notice("");
    const body = {
      proxy_123av: ($("ad-proxy-123av") && $("ad-proxy-123av").value || "").trim(),
      proxy_supjav: ($("ad-proxy-supjav") && $("ad-proxy-supjav").value || "").trim(),
      disk_warn_gb: parseInt(($("ad-disk-gb") && $("ad-disk-gb").value) || "15", 10),
      disk_warn_pct: parseInt(($("ad-disk-pct") && $("ad-disk-pct").value) || "85", 10),
      missav_skip_dead: !!($("ad-missav-skip") && $("ad-missav-skip").checked),
    };
    await api("/api/admin/runtime", body);
    notice("Network & download rules saved", true);
    refreshSystem();
    refreshAdmin();
  } catch (e) { notice(e.message); }
};
if ($("nt-save")) $("nt-save").onclick = async () => {
  try {
    const body = {
      enabled: $("nt-enabled").checked,
      discord_url: $("nt-discord").value.trim(),
      generic_url: $("nt-generic").value.trim(),
      telegram_chat_id: $("nt-tg-chat").value.trim(),
    };
    const tok = $("nt-tg-tok").value.trim();
    if (tok) body.telegram_bot_token = tok;
    await api("/api/notify/config", body);
    $("nt-tg-tok").value = "";
    if ($("nt-status")) $("nt-status").textContent = "Saved!";
  } catch (e) { notice(e.message); }
};
if ($("nt-test")) $("nt-test").onclick = async () => {
  try {
    const res = await api("/api/notify/test", {});
    if ($("nt-status")) $("nt-status").textContent = "Test sent to: " + (res.sent || []).join(", ");
  } catch (e) { notice(e.message); }
};
if ($("lib-b-all")) $("lib-b-all").onclick = () => { for (const v of (libData && libData.videos) || []) libSelected.add(v.path); renderLibrary(); };
if ($("lib-b-clear")) $("lib-b-clear").onclick = () => { libSelected.clear(); renderLibrary(); };
// ---- Library batch runner ----
function libVideoByPath(p) { return ((libData && libData.videos) || []).find((v) => v.path === p); }
async function runLibBatch(label, items, fn, opts) {
  opts = opts || {};
  if (libBatchBusy || !items.length) return;
  libBatchBusy = true;
  const bar = $("lib-batch"), btns = bar ? bar.querySelectorAll("button,select") : [];
  btns.forEach((b) => { b.disabled = true; });
  const cnt = $("lib-batch-count");
  let ok = 0; const fails = [], failed = new Set();
  try {
    for (let i = 0; i < items.length; i++) {
      if (cnt) cnt.textContent = label + " " + (i + 1) + "/" + items.length + "…";
      try { await fn(items[i]); ok++; }
      catch (e) { failed.add(items[i]); fails.push((items[i].split("/").pop() || items[i]) + ": " + friendlyError(e.message)); }
    }
  } finally {
    libBatchBusy = false;
    btns.forEach((b) => { b.disabled = false; });
  }
  const skipped = opts.skipped || 0;
  const head = label + ": " + ok + " " + (opts.verb || "queued") + (skipped ? " · " + skipped + " skipped" : "") + (fails.length ? " · " + fails.length + " failed" : "");
  if (fails.length) notice(head + " — " + fails[0] + (fails.length > 1 ? " (+" + (fails.length - 1) + " more)" : ""));
  else notice(head, true);
  for (const p of items) if (!failed.has(p)) libSelected.delete(p);
  if (opts.after) await opts.after(); else await refreshLibrary();
  updateLibBatchBar();
}
if ($("lib-b-mp4")) $("lib-b-mp4").onclick = () => {
  const all = Array.from(libSelected);
  const items = all.filter((p) => !/\.mp4$/i.test(p));
  if (!items.length) { notice("All selected videos are already MP4", true); return; }
  runLibBatch("Convert → MP4", items, (p) => api("/api/library/convert", {path: p, preset: "mp4_smart", delete_source: false}), {skipped: all.length - items.length});
};
if ($("groq-save")) $("groq-save").onclick = async () => {
  try {
    notice("");
    const body = { model: ($("groq-model") && $("groq-model").value) || "whisper-large-v3-turbo" };
    const keyVal = ($("groq-key") && $("groq-key").value || "").trim();
    if (keyVal) body.api_key = keyVal;
    const res = await api("/api/library/subtitle/groq", body);
    if ($("groq-key")) $("groq-key").value = "";
    if (libData) libData.subtitle_capabilities = res.subtitle_capabilities;
    syncSettingsUI(res.subtitle_capabilities);
    if (libData) renderLibrary();
    notice("Groq Whisper settings saved", true);
  } catch (e) { notice(e.message); }
};
if ($("groq-clear")) $("groq-clear").onclick = async () => {
  try {
    notice("");
    const res = await api("/api/library/subtitle/groq", { api_key: "" });
    if ($("groq-key")) $("groq-key").value = "";
    if (libData) libData.subtitle_capabilities = res.subtitle_capabilities;
    syncSettingsUI(res.subtitle_capabilities);
    if (libData) renderLibrary();
    notice("Groq API key cleared", true);
  } catch (e) { notice(e.message); }
};
if ($("tx-save")) $("tx-save").onclick = async () => {
  try {
    notice("");
    const body = {
      provider: ($("tx-provider") && $("tx-provider").value) || "local",
      openai_model: ($("tx-openai-model") && $("tx-openai-model").value) || "gpt-4o-mini",
      groq_model: ($("tx-groq-model") && $("tx-groq-model").value) || "llama-3.3-70b-versatile",
    };
    const oaKey = ($("tx-openai-key") && $("tx-openai-key").value || "").trim();
    if (oaKey) body.openai_api_key = oaKey;
    const res = await api("/api/library/subtitle/translator", body);
    if ($("tx-openai-key")) $("tx-openai-key").value = "";
    if (libData) libData.subtitle_capabilities = res.subtitle_capabilities;
    syncSettingsUI(res.subtitle_capabilities);
    if (libData) renderLibrary();
    notice("Translation settings saved", true);
  } catch (e) { notice(e.message); }
};
if ($("tx-clear-openai")) $("tx-clear-openai").onclick = async () => {
  try {
    notice("");
    const res = await api("/api/library/subtitle/translator", { openai_api_key: "" });
    if ($("tx-openai-key")) $("tx-openai-key").value = "";
    if (libData) libData.subtitle_capabilities = res.subtitle_capabilities;
    syncSettingsUI(res.subtitle_capabilities);
    if (libData) renderLibrary();
    notice("OpenAI API key cleared", true);
  } catch (e) { notice(e.message); }
};
if ($("lib-b-sub")) $("lib-b-sub").onclick = () => {
  let engChoice = "auto", txChoice = "auto";
  try { engChoice = localStorage.getItem("uav_asr_engine") || "auto"; txChoice = localStorage.getItem("uav_tx_provider") || "auto"; } catch (_) {}
  const all = Array.from(libSelected);
  const items = all.filter((p) => { const v = libVideoByPath(p); return !(v && v.has_th_sub); });
  if (!items.length) { notice("All selected videos already have Thai subtitles", true); return; }
  runLibBatch("Thai Sub", items, (p) => api("/api/library/subtitle/generate", {path: p, mode: "th", asr_engine: engChoice, translator: txChoice}), {skipped: all.length - items.length});
};
if ($("lib-b-cloud")) $("lib-b-cloud").onclick = () => {
  const dest = ($("lib-b-dest") && $("lib-b-dest").value) || "gdrive";
  runLibBatch("Send to Cloud", Array.from(libSelected), (p) => api("/api/library/export", {path: p, dest, include_subtitles: true}));
};
if ($("lib-b-del")) $("lib-b-del").onclick = () => {
  const items = Array.from(libSelected);
  if (!items.length || !confirm("Delete " + items.length + " selected video(s) and their subtitles from the server?")) return;
  runLibBatch("Delete", items, async (p) => { libData = await api("/api/library/delete", {path: p, include_sidecars: true}); }, {verb: "deleted", after: async () => renderLibrary()});
};
if ($("pp-b-all")) $("pp-b-all").onclick = () => { for (const it of ppItems) { if (it.kind !== "folder") ppSelected.add(it.id); } renderPikPak(); };
if ($("pp-b-clear")) $("pp-b-clear").onclick = () => { ppSelected.clear(); renderPikPak(); };
async function pikpakDirectDrive(ids) {
  let ok = 0; const fails = [];
  for (const id of ids) {
    try {
      const res = await api("/api/pikpak/pull", {id, direct_gdrive: true, export_folder: $("pp-export-folder").value.trim()});
      ppTask = res.task || ppTask; ok++;
    } catch (e) { fails.push(friendlyError(e.message)); }
  }
  if (fails.length) notice("PikPak → Drive: " + ok + " queued · " + fails.length + " failed — " + fails[0]);
  else notice("PikPak → Drive: " + ok + " queued (streams directly, no server disk used)", true);
  renderPikPakBanner(); refreshPikPakStatus();
}
if ($("pp-b-drive")) $("pp-b-drive").onclick = async () => { const ids = Array.from(ppSelected); if (!ids.length) return; await pikpakDirectDrive(ids); ppSelected.clear(); renderPikPak(); };
if ($("pp-b-pull")) $("pp-b-pull").onclick = async () => {
  for (const id of Array.from(ppSelected)) {
    try {
      const res = await api("/api/pikpak/pull", {
        id,
        folder: $("pp-folder").value.trim(),
        subtitle_mode: $("pp-sub").value,
        convert_preset: $("pp-convert").value,
        enhance_preset: $("pp-enhance").value,
        export_dest: $("pp-export").value,
        export_folder: $("pp-export-folder").value.trim(),
        delete_source: $("pp-del-src").checked,
        delete_after_export: $("pp-del-after") ? $("pp-del-after").checked : false,
      });
      ppTask = res.task || ppTask;
    } catch (e) { notice(e.message); }
  }
  ppSelected.clear(); renderPikPak(); refreshPikPakStatus();
};
