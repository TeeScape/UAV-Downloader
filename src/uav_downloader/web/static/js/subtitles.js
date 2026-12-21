"use strict";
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
$("lib-sub-download").onclick=()=>{ if(!editingSubPath)return; downloadFile(editingSubPath, editingSubPath.split("/").pop() || "subtitle.srt"); };
$("lib-sub-delete").onclick=async()=>{ if(!editingSubPath)return; if(!confirm("Delete subtitle file " + editingSubPath + "?"))return; try{ notice(""); libData=await api("/api/library/delete",{path:editingSubPath,include_sidecars:false}); closeSubtitleEditor(); renderLibrary(); }catch(e){notice(e.message);} };
