"use strict";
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
