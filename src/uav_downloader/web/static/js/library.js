"use strict";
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
  more.onclick = () => { $("lib-search").value = v.code || v.stem || v.name; openStudios.clear(); openStudios.add(v.path); setLibView("list"); };
  acts.append(play, more);
  body.append(acts);
  tile.append(media, body);
  return tile;
}
// The Action Studio sits beside the list (full screen on phones), one video at a time.
function showStudioPanel(video, content) {
  const panel = $("lib-studio"); if (!panel) return;
  panel.hidden = !video;
  if ($("lib-cols")) $("lib-cols").className = "lib-cols" + (video ? " with-studio" : "");
  if (!video) { panel.replaceChildren(); return; }
  const head = node("div", undefined, "section-head"), title = node("div", undefined, "studio-title");
  title.append(node("h2", "Studio"), node("p", video.name, "meta"));
  const close = node("button", undefined, "quiet icon-only"); close.type = "button";
  close.setAttribute("aria-label", "Close Studio"); close.append(icon("x"));
  close.onclick = closeStudio;
  head.append(title, close);
  panel.replaceChildren(head, content);
}
function closeStudio() {
  const path = Array.from(openStudios)[0];
  openStudios.clear(); renderLibrary(); showStudioPanel(null);
  const card = Array.from(document.querySelectorAll(".lib-card")).find(c => c.dataset.videoPath === path);
  const btn = card && card.querySelector(".studio-btn"); if (btn) btn.focus();
}
if (document.addEventListener) document.addEventListener("keydown", event => {
  if (event.key === "Escape" && activeTab === "library" && openStudios.size && !event.defaultPrevented && $("lib-studio") && $("lib-studio").contains(event.target) && !/^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName)) closeStudio();
});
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
    const cl = xtask.deleted_local ? " · local cleaned" : xtask.kept_in_use ? " · local kept (another task uses it)" : "";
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
  if (wmDragging) { updateLibBatchBar(); return; }
  for (const p of Array.from(openStudios)) if (!validPaths.has(p)) openStudios.delete(p);
  // A progress poll must not rebuild an open Studio: that resets its
  // presets, typed segments/trim times and open sections. The list still updates.
  const keepStudio = libPollRender && openStudios.size > 0;
  let studioVideo = null, studioBody = null;
  if (!filtered.length) {
    frag.append(node("p", libData.total_videos ? "No videos match your filter." : "No downloaded videos on the server yet.", "hint"));
    list.className = "lib-list";
    list.replaceChildren(frag);
    if (!keepStudio) showStudioPanel(null);
    updateLibBatchBar();
    return;
  }
  if (libView === "grid") {
    list.className = "lib-grid";
    showStudioPanel(null);
    for (const v of ordered) frag.append(libTile(v));
    list.replaceChildren(frag);
    updateLibBatchBar();
    return;
  }
  list.className = "lib-list";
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
    titleWrap.title = v.name;
    const pills = node("div", undefined, "sub-pills");
    for (const a of v.actresses || []) pills.append(node("span", a, "actress-tag"));
    if (ext) pills.append(node("span", ext, "ext-badge" + (ext === "mp4" ? " mp4" : "")));
    if (v.variant_of) pills.append(node("span", "Copy", "lib-badge"));
    for (const bg of (v.badges || [])) {
      pills.append(node("span", bg, "lib-badge"));
    }
    for (const t of (v.tags || [])) pills.append(libTagChip(t));
    titleRow.append(titleWrap);
    infoCol.append(titleRow);
    const meta = fmtBytes(v.size) + " · " + (v.folder ? v.folder : "Root") + " · " + fmtTime(v.mtime);
    infoCol.append(node("p", meta, "meta"));
    if (v.subtitles && v.subtitles.length) {
      for (const s of v.subtitles) {
        const pill = node("button", s.lang.toUpperCase() + " (" + fmtBytes(s.size) + ")", "sub-pill");
        pill.type = "button";
        pill.title = "View or edit " + s.name;
        pill.onclick = () => openSubtitleEditor(s.path, s.name);
        pills.append(pill);
      }
    } else {
      pills.append(node("span", "No subtitles", "lib-badge none"));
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
    // No translator saved but a Groq key is: "Saved Default" would be local, which cannot write Thai.
    const defaultTx = subCaps.groq_configured && (subCaps.translator_provider || "local") === "local" && asrSel.value === "groq" ? "groq" : "auto";
    const txSel = node("select");
    txSel.title = "Subtitle Translator (JA → TH)";
    for (const [val, txt] of [["auto","Translator: Saved Default"],["local","Translator: Local (no Thai)"],["openai","Translator: GPT-4o-mini"],["groq","Translator: Groq LLM"]]) {
      const opt = node("option", txt); opt.value = val; txSel.append(opt);
    }
    try {
      const savedTx = localStorage.getItem("uav_tx_provider");
      txSel.value = ["auto","local","openai","groq"].includes(savedTx) ? savedTx : defaultTx;
    } catch (_) { txSel.value = defaultTx; }
    if (txSel.value === "local") subSel.value = "ja"; // each re-render rebuilds this row with Thai selected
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
    const expBtn = node("button", xtask.status === "running" ? "Queue Upload" : "Upload", "primary");
    expBtn.type = "button";
    expBtn.title = "Uploads video + matching .srt subtitles";
    const expCleanLbl = node("label", undefined, "toggle toggle-inline");
    const expCleanChk = document.createElement("input"); expCleanChk.type = "checkbox";
    expCleanLbl.append(expCleanChk, node("span", "Auto-clean"));
    expBtn.onclick = async () => {
      try {
        notice("");
        const to = expSel.value === "pikpak" ? {} : await pickLibraryDrive([v.path]);
        if (!to) return;
        await api("/api/library/export", {...to, path: v.path, dest: expSel.value, include_subtitles: true, delete_after_export: expCleanChk.checked});
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };

    const rowActions = node("div", undefined, "lib-row-actions");
    const playBtn = iconBtn("play", "Play");
    playBtn.type = "button";
    playBtn.onclick = () => openVideoPlayer(v.path);
    const studioBtn = iconBtn("sparkles", "Studio", "studio-btn" + (isOpen ? " open" : ""));
    studioBtn.setAttribute("aria-expanded", String(isOpen));
    studioBtn.type = "button";
    studioBtn.onclick = () => {
      if (openStudios.has(v.path)) openStudios.delete(v.path);
      else { openStudios.clear(); openStudios.add(v.path); }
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
        const to = await pickLibraryDrive([v.path]);
        if (!to) return;
        await api("/api/library/export", {...to, path: v.path, dest: "gdrive", include_subtitles: true});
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
    const thumb = node("div", undefined, "lib-thumb");
    if (v.cover_url) {
      const img = document.createElement("img");
      img.loading = "lazy"; img.decoding = "async"; img.alt = ""; img.src = v.cover_url;
      img.onerror = () => img.replaceWith(icon("film"));
      thumb.append(img);
    } else thumb.append(icon("film"));
    topRow.append(chk, thumb, infoCol, rowActions);
    for (const b of [genBtn, moveBtn, delBtn, enhBtn, prevBtn, convBtn, expBtn]) guardBusy(b);
    card.append(topRow);

    if (isOpen && !keepStudio) {
      const activeTool = studioTabs.get(v.path) || "sub";
      const studio = node("div", undefined, "studio-panel");
      const tabBar = node("div", undefined, "studio-tabs"); tabBar.setAttribute("role", "tablist"); tabBar.setAttribute("aria-label", "Studio tools");
      const paneSub = node("div", undefined, "studio-pane");
      const paneEnh = node("div", undefined, "studio-pane");
      const paneConv = node("div", undefined, "studio-pane");
      const paneCloud = node("div", undefined, "studio-pane");
      const paneWm = node("div", undefined, "studio-pane");
      const panes = { sub: paneSub, enhance: paneEnh, convert: paneConv, cloud: paneCloud, watermark: paneWm };
      const tabDefs = [
        ["sub", "Subtitles"],
        ["enhance", "Enhance"],
        ["convert", "Convert"],
        ["cloud", "Cloud"],
        ["watermark", "Watermark"],
      ];
      let triggerWmLoad = () => {};
      const tabButtons = {};
      const setStudioTab = key => {
        studioTabs.set(v.path, key);
        for (const [k] of tabDefs) {
          tabButtons[k].className = "studio-tab" + (k === key ? " active" : "");
          tabButtons[k].setAttribute("aria-selected", String(k === key));
          tabButtons[k].tabIndex = k === key ? 0 : -1;
          panes[k].hidden = k !== key;
        }
        if (key === "watermark") triggerWmLoad(false);
      };
      for (const [k, label] of tabDefs) {
        const tb = node("button", label, "studio-tab" + (k === activeTool ? " active" : ""));
        tb.type = "button";
        tb.setAttribute("role", "tab"); tb.setAttribute("aria-selected", String(k === activeTool)); tb.tabIndex = k === activeTool ? 0 : -1;
        panes[k].setAttribute("role", "tabpanel"); panes[k].setAttribute("aria-label", label);
        tb.onclick = () => setStudioTab(k);
        tb.onkeydown = ev => {
          const at = tabDefs.findIndex(d => d[0] === k), n = tabDefs.length;
          const to = {ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: n - 1}[ev.key];
          if (to === undefined) return;
          ev.preventDefault();
          const next = tabDefs[(to + n) % n][0]; setStudioTab(next); tabButtons[next].focus();
        };
        tabButtons[k] = tb;
        tabBar.append(tb);
        panes[k].hidden = k !== activeTool;
      }
      studio.append(tabBar);

      // Tab 1: Smart Subtitle Recipes + Collapsible Custom
      const recipeDefs = [
        { id: "best", icon: "zap", title: "Fast & Best Thai", price: "~$0.13", desc: "Groq Whisper + GPT-4o-mini · ~3 min, natural Thai", asr: "groq", tx: "openai" },
        { id: "groq", icon: "rocket", title: "1-Key Groq All-in", price: "~$0.15", desc: "Groq Whisper + Groq LLM · 1 key, no 18+ filter", asr: "groq", tx: "groq" },
        { id: "local", icon: "server", title: "Free Local VPS", price: "Free", desc: "faster-whisper + Local · private, Japanese/English/Chinese only", asr: "local", tx: "local" },
      ];
      const recipeGrid = node("div", undefined, "recipe-cards");
      const recipeBtns = [];
      let leftThai = txSel.value === "local"; // the local recipe moved the language off Thai; put it back later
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
          if (rdef.tx === "local" && subSel.value === "th") { subSel.value = "ja"; leftThai = true; }
          else if (rdef.tx !== "local" && leftThai) { if (subSel.value === "ja") subSel.value = "th"; leftThai = false; }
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
      enhLbl1.append(node("span", "Preset"), enhSel);
      const enhLbl2 = node("label");
      enhLbl2.append(node("span", "Segments (blank for the whole video)"), dmSeg);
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

      studio.append(paneSub, paneEnh, paneConv, paneCloud, paneWm);
      studioVideo = v; studioBody = studio;
      if (activeTool === "watermark") triggerWmLoad(false);
    }
    frag.append(card);
  }
  list.replaceChildren(frag);
  if (!keepStudio) showStudioPanel(studioVideo, studioBody);
  updateLibBatchBar();
}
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
$("lib-refresh").onclick=refreshLibrary;
$("lib-search").oninput=()=>{ clearTimeout(libSearchTimer); libSearchTimer=setTimeout(renderLibrary,120); };
if ($("lib-view-list")) $("lib-view-list").onclick = () => setLibView("list");
if ($("lib-view-grid")) $("lib-view-grid").onclick = () => setLibView("grid");
if ($("lib-view-grid")) setLibView(libView);
$("lib-folder").onchange=renderLibrary;
if ($("lib-status-filter")) $("lib-status-filter").onchange = renderLibrary;
if ($("lib-sort")) $("lib-sort").onchange = renderLibrary;
if ($("lib-tag-filter")) $("lib-tag-filter").onchange = renderLibrary;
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
if ($("lib-upload-toggle")) $("lib-upload-toggle").onclick = () => { const el = $("upload-drawer"); if (el) el.hidden = !el.hidden; };
if ($("up-close")) $("up-close").onclick = () => { if ($("upload-drawer")) $("upload-drawer").hidden = true; };
if ($("lib-tips-toggle")) $("lib-tips-toggle").onclick = () => { const el = $("lib-tips-box"); if (el) el.hidden = !el.hidden; };
if ($("lib-tips-close")) $("lib-tips-close").onclick = () => { if ($("lib-tips-box")) $("lib-tips-box").hidden = true; };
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
if ($("lib-b-sub")) $("lib-b-sub").onclick = () => {
  let engChoice = "auto", txChoice = "auto";
  try { engChoice = localStorage.getItem("uav_asr_engine") || "auto"; txChoice = localStorage.getItem("uav_tx_provider") || "auto"; } catch (_) {}
  const all = Array.from(libSelected);
  const items = all.filter((p) => { const v = libVideoByPath(p); return !(v && v.has_th_sub); });
  if (!items.length) { notice("All selected videos already have Thai subtitles", true); return; }
  runLibBatch("Thai Sub", items, (p) => api("/api/library/subtitle/generate", {path: p, mode: "th", asr_engine: engChoice, translator: txChoice}), {skipped: all.length - items.length});
};
// The Drive folder for library videos, as fields of an export request; null when the picker is closed.
async function pickLibraryDrive(paths) {
  const dirs = new Set(paths.map((p) => p.split("/").slice(0, -1).join("/"))), one = dirs.size === 1;
  const what = (paths.length === 1 ? paths[0].split("/").pop() : paths.length + " videos") + ", with subtitles" + (one ? "" : ". Each keeps its own subfolder");
  const to = await pickDriveTarget(what, one ? Array.from(dirs)[0] : "", true);
  return to && {remote_folder: to.folder, flat: one && !to.sub};
}
if ($("lib-b-cloud")) $("lib-b-cloud").onclick = async () => {
  const dest = ($("lib-b-dest") && $("lib-b-dest").value) || "gdrive";
  const items = Array.from(libSelected), box = $("lib-b-clean"), clean = !!(box && box.checked);
  if (!items.length || libBatchBusy) return;
  const to = dest === "pikpak" ? {} : await pickLibraryDrive(items);
  if (!to) return;
  if (clean) {
    const bytes = items.reduce((sum, p) => sum + ((libVideoByPath(p) || {}).size || 0), 0);
    if (!confirm("Upload " + items.length + " video(s) (" + fmtBytes(bytes) + "), then delete each one and its subtitles from the server once its upload succeeds?")) return;
    box.checked = false;
  }
  runLibBatch("Send to Cloud", items, (p) => api("/api/library/export", {...to, path: p, dest, include_subtitles: true, delete_after_export: clean}));
};
if ($("lib-b-del")) $("lib-b-del").onclick = () => {
  const items = Array.from(libSelected);
  if (!items.length || !confirm("Delete " + items.length + " selected video(s) and their subtitles from the server?")) return;
  runLibBatch("Delete", items, async (p) => { libData = await api("/api/library/delete", {path: p, include_sidecars: true}); }, {verb: "deleted", after: async () => renderLibrary()});
};
