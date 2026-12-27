"use strict";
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
const fmCanSend = e => !e.is_dir && (e.kind === "video" || e.kind === "image" || e.ext === "srt");
async function sendFmToDrive(entries) {
  let ok = 0; const fails = [], items = entries.filter(fmCanSend), skipped = entries.length - items.length;
  if (!items.length) { notice("Only videos, images and .srt subtitles can be sent to Google Drive. Open a folder to select the files in it."); return; }
  const dirs = new Set(items.map(e => e.path.split("/").slice(0, -1).join("/")));
  const to = await pickDriveTarget(items.length === 1 ? items[0].name : items.length + " files", dirs.size === 1 ? Array.from(dirs)[0] : "", true);
  if (!to) return;
  for (const e of items) {
    if (items.length > 1 && $("fm-batch-count")) $("fm-batch-count").textContent = "Queueing " + (ok + fails.length + 1) + "/" + items.length + "…";
    try { await api("/api/library/export", {path: e.path, dest: "gdrive", include_subtitles: e.kind === "video", remote_folder: to.folder, flat: dirs.size === 1 && !to.sub}); ok++; fmSelected.delete(e.path); }
    catch (err) { fails.push(e.name + ": " + friendlyError(err.message)); }
  }
  const head = "Google Drive: " + ok + " queued" + (skipped ? " · " + skipped + " skipped (folders and other file types)" : "");
  if (fails.length) notice(head + " · " + fails.length + " failed — " + fails[0]);
  else notice(head + ". Progress is in Tasks.", true);
  renderFiles();
}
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
      if (fmCanSend(e)) {
        const driveBtn = node("button", "→ Drive"); driveBtn.type = "button";
        driveBtn.title = "Send a copy to Google Drive";
        driveBtn.onclick = () => sendFmToDrive([e]);
        acts.append(guardBusy(driveBtn));
      }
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
if ($("fm-b-drive")) {
  $("fm-b-drive").onclick = () => sendFmToDrive(((fmData && fmData.entries) || []).filter(e => fmSelected.has(e.path)));
  guardBusy($("fm-b-drive"));
}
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
