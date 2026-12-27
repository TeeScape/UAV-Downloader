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
function disconnect() { session++; readSeq++; lastView=null; libData=null; histData=[]; fmPath=""; fmData=null; fmEditingPath=""; editingSubPath=""; wmDragging=false; libSelected.clear(); ppSelected.clear(); fmSelected.clear(); openStudios.clear(); studioTabs.clear(); wmState.clear(); ppPath=[{id:"",name:"PikPak"}]; ppItems=[]; ppNext=""; busy=false; token=""; clearToken(); $("token").value=""; clearTimeout(timer); clearTimeout(libTimer); clearTimeout(ppTimer); clearTimeout(sysTimer); clearTimeout(watchTimer); watchTimer=null; watchEditing.clear(); if($("watch-list"))$("watch-list").replaceChildren(); $("connect").disabled=false; $("app-shell").hidden=true; if($("nav-tabs"))$("nav-tabs").hidden=true; $("disconnect").hidden=true; if($("notify-btn"))$("notify-btn").hidden=true; if($("admin-user-pill"))$("admin-user-pill").hidden=true; if($("admin-view"))$("admin-view").hidden=true; if($("global-jobs")){$("global-jobs").hidden=true;$("global-jobs").replaceChildren();} $("sys-gauge").hidden=true; $("auth").hidden=false; $("jobs").replaceChildren(); $("lib-list").replaceChildren(); if($("lib-studio"))showStudioPanel(null); $("pp-list").replaceChildren(); if($("fm-list"))$("fm-list").replaceChildren(); if($("fm-editor"))$("fm-editor").hidden=true; if($("hist-list"))$("hist-list").replaceChildren(); $("lib-editor").hidden=true; if($("drive-dialog")&&$("drive-dialog").open)$("drive-dialog").close(); closeVideoPlayer(); closeFmPlayer(); }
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
  cloud: ["M7 19a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 9.500a4.800 4.800 0 0 1-.5 9.500z"],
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
