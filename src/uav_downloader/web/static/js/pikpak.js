"use strict";
function renderPikPakBanner() {
  const b = $("pp-banner"), t = ppTask || {status:"idle"};
  if (t.status === "running") {
    const qNote = t.queued ? " (+" + t.queued + " queued)" : "";
    if (t.phase === "folder") renderTaskBanner(b, "Reading PikPak folder: " + t.name + " — " + (t.found || 0) + " files found" + qNote, false, "pikpak");
    else renderTaskBanner(b, (t.phase === "direct_gdrive" ? "PikPak → Google Drive: " : "Pulling from PikPak: ") + t.name + " — " + (t.percent || 0) + "% (" + fmtBytes(t.downloaded) + " / " + fmtBytes(t.size) + ")" + qNote, false, "pikpak");
  } else if (t.status === "completed") {
    const steps = [];
    if (t.convert_preset && t.convert_preset !== "none") steps.push("convert:" + t.convert_preset);
    if (t.enhance_preset && t.enhance_preset !== "none") steps.push("enhance:" + t.enhance_preset);
    if (t.subtitle_mode && t.subtitle_mode !== "none") steps.push("sub:" + t.subtitle_mode);
    if (t.phase !== "direct_gdrive" && t.export_dest && t.export_dest !== "none") steps.push("export:" + t.export_dest);
    if (t.phase === "folder") renderTaskBanner(b, "PikPak folder read: " + t.name + (t.already ? " · " + t.already + " files already on Google Drive" : ""), false, "");
    else renderTaskBanner(b, (t.phase === "direct_gdrive" ? (t.already ? "Already on Google Drive: " : "Sent to Google Drive: ") : "Pulled from PikPak: ") + (t.path || t.name) + (steps.length ? " · queued [" + steps.join(" → ") + "]" : ""), false, "");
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
const PHOTO_RE = /\.(jpe?g|jfif|png|webp|gif|bmp|avif|heic|heif|tiff?)$/i;
// Picture sets reuse names like 001.jpg, so pictures keep the PikPak folder they came from.
function ppHere() { return ppPath.slice(1).map(p => p.name.replace(/\//g, "_")).join("/"); }
function ppIsPhoto(id) { const item = ppItems.find(i => i.id === id); return !!item && PHOTO_RE.test(item.name); }
function ppPhotoFolder(id) { return ppIsPhoto(id) ? $("pp-folder").value.trim() || ppHere() : ""; }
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
    const ppName = node("p", undefined, "pp-name"); ppName.append(icon(item.kind === "folder" ? "folder" : (PHOTO_RE.test(item.name) ? "image" : "film")), node("span", item.name)); nameRow.append(ppName);
    left.append(nameRow);
    const sub = item.kind === "folder" ? "Folder" : fmtBytes(item.size) + (item.mime ? " · " + item.mime : "");
    left.append(node("p", sub, "meta"));
    const right = node("div", undefined, "actions");
    if (item.kind === "folder") {
      const openBtn = node("button", "Open"); openBtn.type = "button";
      openBtn.onclick = () => { ppSelected.clear(); updatePpBatchBar(); ppPath.push({id: item.id, name: item.name}); loadPikPakFolder(item.id, "", false); };
      const sendBtn = node("button", "→ Drive"); sendBtn.type = "button";
      sendBtn.title = "Send every video and image in this folder, subfolders included, to Google Drive";
      sendBtn.onclick = () => pikpakFolderDrive(item); guardBusy(sendBtn);
      right.append(sendBtn, openBtn);
    } else {
      const pullBtn = node("button", "Pull & Run", "primary"); pullBtn.type = "button";
      pullBtn.onclick = async () => {
        try {
          notice("");
          const res = await api("/api/pikpak/pull", {
            id: item.id,
            folder: ppPhotoFolder(item.id) || $("pp-folder").value.trim(),
            subtitle_mode: $("pp-sub").value,
            convert_preset: $("pp-convert").value,
            enhance_preset: $("pp-enhance").value,
            export_dest: $("pp-export").value,
            export_folder: ppExportFolder(),
            delete_source: $("pp-del-src").checked,
            delete_after_export: $("pp-del-after") ? $("pp-del-after").checked : false,
          });
          ppTask = res.task || ppTask;
          renderPikPakBanner();
          refreshPikPakStatus();
        } catch (e) { notice(e.message); }
      };
      const driveBtn = node("button", "→ Drive"); driveBtn.type = "button";
      driveBtn.title = "Choose a Google Drive folder and stream straight there (no space used on the server)";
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
if ($("pp-b-all")) $("pp-b-all").onclick = () => { for (const it of ppItems) { if (it.kind !== "folder") ppSelected.add(it.id); } renderPikPak(); };
if ($("pp-b-clear")) $("pp-b-clear").onclick = () => { ppSelected.clear(); renderPikPak(); };
// Google Drive folder picker. Resolves to {folder, sub, path, shown}, or null when it is closed without choosing.
// Nothing is created on Drive here: a new folder appears when the first file arrives.
// A path is a list of {name, id}; id is "" for a folder that is new or was typed by hand.
const DRIVE_LAST = "uav_drive_folder";
const drivePath = text => text.split("/").filter(p => p.trim()).map(name => ({name, id: ""}));
// What the server is sent: the ID of the deepest known folder goes in front, because Drive allows
// two folders with one name (see drive_target.py).
function driveTarget(path) {
  let at = path.length - 1;
  while (at >= 0 && !path[at].id) at--;
  const names = path.map(p => p.name);
  if (at < 0) return "/" + names.join("/");
  const below = names.slice(at + 1);
  return "{" + path[at].id + "}/" + names.slice(0, at + 1).join("/") + (below.length ? "//" + below.join("/") : "");
}
function chooseDriveFolder({title, what, okText, start, sub, subOn}) { // start: a path, or null for the server's default folder
  const dlg = $("drive-dialog"), find = $("drive-find"), okBtn = $("drive-ok"), subBox = $("drive-sub");
  const seen = new Map(); // target -> answer, for this opening only
  let path = null, view = null, failed = "", want = 0, note = "";
  function draw() {
    const crumbs = document.createDocumentFragment();
    ["My Drive"].concat((path || []).map(p => p.name)).forEach((name, i) => {
      if (i) crumbs.append(node("span", "›", "meta"));
      const btn = node("button", name); btn.type = "button"; btn.onclick = () => open((path || []).slice(0, i)); crumbs.append(btn);
    });
    $("drive-crumbs").replaceChildren(crumbs);
    okBtn.disabled = !path || !!failed;
    const full = (path || []).map(p => p.name).concat(subBox.checked && sub ? sub.split("/") : []);
    $("drive-dest").textContent = path ? "Destination: " + ["My Drive"].concat(full).join(" / ") : "Loading…";
    const list = $("drive-list"), rows = document.createDocumentFragment();
    const row = (text, to, extra) => {
      const btn = iconBtn("folder", text, "drive-row"); btn.type = "button"; btn.onclick = () => open(to);
      if (extra) btn.append(node("span", extra, "meta"));
      rows.append(btn);
    };
    if (note) rows.append(node("p", note, "hint"));
    if (failed) {
      const retry = node("button", "Try again"); retry.type = "button"; retry.onclick = () => open(path);
      rows.append(node("p", failed, "hint"), retry);
    } else if (!view) rows.append(node("p", "Loading folders…", "hint"));
    else {
      const typed = find.value.trim(), name = typed.replace(/\//g, "_"), low = name.toLowerCase();
      const hits = view.folders.filter(f => f.name.toLowerCase().includes(low));
      const twin = f => view.folders.some(o => o !== f && o.name === f.name);
      for (const f of hits) row(f.name, path.concat({name: f.name, id: f.id}), twin(f) && f.modified ? "changed " + f.modified : "");
      if (name && name !== "." && name !== ".." && !view.folders.some(f => f.name.toLowerCase() === low)) row("New folder “" + name + "”", path.concat({name, id: ""}));
      if (!hits.length && !name) rows.append(node("p", view.exists ? "No folders in here." : "New folder. It is created when the first file is sent.", "hint"));
    }
    list.replaceChildren(rows);
  }
  async function open(to) {
    const mine = ++want;
    path = to; view = to && seen.get(driveTarget(to)) || null; failed = note = ""; find.value = "";
    draw(); $("drive-list").scrollTop = 0;
    if (view) return;
    try {
      const res = await api("/api/gdrive/folders", to ? {path: driveTarget(to)} : {});
      if (mine !== want) return;
      if (!to) path = res.parts.map(name => ({name, id: ""}));
      seen.set(driveTarget(path), res); view = res;
    } catch (e) { if (mine !== want) return; failed = friendlyError(e.message); }
    draw();
  }
  // A remembered folder may be gone or in the bin, where Drive still answers for its ID and files
  // would vanish: look for it in the folder above first.
  async function reopen(to) {
    const last = to[to.length - 1];
    await open(to.slice(0, -1));
    if (!view || !path || path.length !== to.length - 1 || find.value) return;
    const hit = view.folders.find(f => last.id ? f.id === last.id : f.name === last.name);
    if (hit) open(path.concat({name: hit.name, id: hit.id}));
    else if (last.id) { note = "“" + last.name + "”, used last time, is no longer here."; draw(); }
    else open(to);
  }
  $("drive-title").textContent = title; $("drive-what").textContent = what; okBtn.textContent = okText;
  $("drive-sub-row").hidden = !sub; $("drive-sub-label").textContent = "Keep in a subfolder: " + (sub || ""); subBox.checked = !!sub && !!subOn;
  subBox.onchange = draw; find.oninput = draw;
  find.onkeydown = event => { if (event.key !== "Enter") return; event.preventDefault(); const first = $("drive-list").querySelector(".drive-row"); if (find.value.trim() && first) first.click(); };
  return new Promise(resolve => {
    let picked = null;
    okBtn.onclick = () => { picked = {folder: driveTarget(path), path, shown: path.map(p => p.name).join("/") || "/", sub: subBox.checked && sub ? sub : ""}; dlg.close(); };
    $("drive-cancel").onclick = () => dlg.close();
    dlg.onclose = () => { want++; resolve(picked); };
    dlg.showModal();
    if (window.matchMedia && matchMedia("(pointer:coarse)").matches) $("drive-cancel").focus(); // no keyboard over the list on phones
    if (start && start.length) reopen(start); else open(start || null);
  });
}
async function pickDriveTarget(what, sub, subOn, start) {
  let last = null;
  try {
    const raw = localStorage.getItem(DRIVE_LAST) || "";
    if (raw.startsWith("/")) last = drivePath(raw); // saved before IDs were kept
    else if (raw) last = JSON.parse(raw).filter(p => typeof p.name === "string" && typeof p.id === "string");
  } catch (_) {}
  const to = await chooseDriveFolder({title: "Send to Google Drive", okText: "Send here", what, start: start || last, sub, subOn});
  if (to) { try { localStorage.setItem(DRIVE_LAST, JSON.stringify(to.path)); } catch (_) {} }
  return to;
}
// The "Cloud folder" box shows names; the picked folder counts as long as the text is unchanged.
let ppPicked = null;
function ppExportPath() {
  const text = $("pp-export-folder").value.trim();
  return !text ? null : ppPicked && ppPicked.shown === text ? ppPicked.path : drivePath(text);
}
function ppExportFolder() {
  const text = $("pp-export-folder").value.trim();
  return ppPicked && ppPicked.shown === text ? ppPicked.folder : text;
}
async function pikpakFolderDrive(item) {
  const to = await pickDriveTarget("Every video and image in “" + item.name + "”, subfolders included", item.name.replace(/\//g, "_"), true, ppExportPath());
  if (!to) return;
  try {
    const res = await api("/api/pikpak/send-folder", {id: item.id, folder: to.sub, export_folder: to.folder});
    ppTask = res.task || ppTask;
    notice("PikPak → Drive: folder queued. You can close this page.", true);
  } catch (e) { notice(e.message); }
  renderPikPakBanner(); refreshPikPakStatus();
}
async function pikpakDirectDrive(ids) {
  const first = ppItems.find(i => i.id === ids[0]);
  const to = await pickDriveTarget(ids.length === 1 && first ? first.name : ids.length + " files", ppHere(), ids.some(ppIsPhoto), ppExportPath());
  if (!to) return false;
  let ok = 0; const fails = [];
  for (const id of ids) {
    if (ids.length > 1 && $("pp-batch-count")) $("pp-batch-count").textContent = "Queueing " + (ok + fails.length + 1) + "/" + ids.length + "…";
    try {
      const res = await api("/api/pikpak/pull", {id, folder: to.sub, direct_gdrive: true, export_folder: to.folder});
      ppTask = res.task || ppTask; ok++;
    } catch (e) { fails.push(friendlyError(e.message)); }
  }
  if (fails.length) notice("PikPak → Drive: " + ok + " queued · " + fails.length + " failed — " + fails[0]);
  else notice("PikPak → Drive: " + ok + " queued (streams directly, no server disk used)", true);
  renderPikPakBanner(); refreshPikPakStatus();
  return true;
}
if ($("pp-browse")) $("pp-browse").onclick = async () => {
  const to = await chooseDriveFolder({title: "Choose a Google Drive folder", okText: "Use this folder", what: "For Pull & Run with export to Google Drive", start: ppExportPath()});
  if (to) { ppPicked = to; $("pp-export-folder").value = to.shown; }
};
if ($("pp-b-drive")) $("pp-b-drive").onclick = async () => { const ids = Array.from(ppSelected); if (!ids.length) return; if (!await pikpakDirectDrive(ids)) return; ppSelected.clear(); renderPikPak(); };
if ($("pp-b-drive")) guardBusy($("pp-b-drive"));
if ($("pp-b-pull")) $("pp-b-pull").onclick = async () => {
  for (const id of Array.from(ppSelected)) {
    try {
      const res = await api("/api/pikpak/pull", {
        id,
        folder: ppPhotoFolder(id) || $("pp-folder").value.trim(),
        subtitle_mode: $("pp-sub").value,
        convert_preset: $("pp-convert").value,
        enhance_preset: $("pp-enhance").value,
        export_dest: $("pp-export").value,
        export_folder: ppExportFolder(),
        delete_source: $("pp-del-src").checked,
        delete_after_export: $("pp-del-after") ? $("pp-del-after").checked : false,
      });
      ppTask = res.task || ppTask;
    } catch (e) { notice(e.message); }
  }
  ppSelected.clear(); renderPikPak(); refreshPikPakStatus();
};
