"use strict";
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
// One menu holds the destination and "delete local", so a delete without an export cannot be chosen.
const WATCH_EXPORTS = [["none", "Export: None"], ["gdrive", "Export: Google Drive"], ["gdrive+delete", "Export: Google Drive, delete local"], ["pikpak", "Export: PikPak"], ["pikpak+delete", "Export: PikPak, delete local"], ["both", "Export: Both Clouds"], ["both+delete", "Export: Both Clouds, delete local"]];
function watchExportValue(w) { const dest = w.auto_export || "none"; return dest !== "none" && w.delete_after_export ? dest + "+delete" : dest; }
function watchExportSettings(value) { const [dest, del] = String(value || "none").split("+"); return {auto_export: dest, delete_after_export: del === "delete"}; }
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
  const exp = node("select"); exp.setAttribute("aria-label", "Cloud export");
  for (const [v, t] of WATCH_EXPORTS) { const o = node("option", t); o.value = v; if (v === watchExportValue(w)) o.selected = true; exp.append(o); }
  const folder = node("button", undefined, "drive-pick"); folder.type = "button";
  driveFolderButton(folder, exp, folder, w.export_folder);
  const save = node("button", "Save", "primary"); save.type = "button";
  const cancel = node("button", "Cancel"); cancel.type = "button";
  save.onclick = async () => {
    const settings = {label: label.value.trim(), interval_h: Number(iv.value), subtitle_mode: sub.value, ...watchExportSettings(exp.value), export_folder: folder.dataset.folder,
      filters: {include: splitWords(inc.value), exclude: splitWords(exc.value), min_minutes: intOrZero(mn.value), max_minutes: intOrZero(mx.value)}};
    save.disabled = true;
    try { notice(""); const data = await api("/api/watch/update", {id: w.id, settings}); watchEditing.delete(w.id); renderWatches(data); notice("Watch updated", true); }
    catch (e) { notice(e.message); save.disabled = false; }
  };
  cancel.onclick = () => { watchEditing.delete(w.id); loadWatches(); };
  const numLabel = (txt, input) => { const l = node("label", undefined, "watch-num"); l.append(txt + " ", input, " min"); return l; };
  const wordLabel = (txt, input) => { const l = node("label", undefined, "watch-num wide"); l.append(txt + " ", input); return l; };
  box.append(label, wordLabel("Only", inc), wordLabel("Skip", exc), numLabel("Min", mn), numLabel("Max", mx), iv, sub, exp, folder, save, cancel);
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
    const meta = node("p", (w.last_check ? "Checked " + fmtTime(w.last_check) : "Not checked yet") + " · " + (w.last_status || "") + " · queued " + (w.total_queued || 0) + " total" + (w.total_filtered ? " · filtered " + w.total_filtered : "") + (w.enabled && w.last_check && w.next_check ? " · next " + fmtTime(w.next_check) : ""), "meta");
    main.append(head, link, meta);
    const chips = watchFilterChips(w.filters);
    if (w.auto_export && w.auto_export !== "none") chips.push((WATCH_EXPORTS.find(([v]) => v === watchExportValue(w)) || ["", "Export: " + w.auto_export])[1] + (w.export_folder ? " · " + driveFolderName(w.export_folder) : ""));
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
if ($("watch-folder") && $("watch-export")) driveFolderButton($("watch-folder"), $("watch-export"), $("watch-folder"), "");
if ($("watch-toggle")) $("watch-toggle").onclick = () => {
  const box = $("watch-new"); if (!box) return;
  box.hidden = !box.hidden;
  $("watch-toggle").setAttribute("aria-expanded", String(!box.hidden));
  if (!box.hidden) $("watch-url").focus();
};
if ($("watch-add")) $("watch-add").onclick = async () => {
  const url = ($("watch-url").value || "").trim();
  if (!url) { notice("Paste a listing URL to watch"); return; }
  const body = {url, interval_h: Number($("watch-interval").value) || 24, subtitle_mode: $("watch-sub").value, ...watchExportSettings($("watch-export") ? $("watch-export").value : "none"), export_folder: $("watch-folder") ? $("watch-folder").dataset.folder || "" : ""};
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
