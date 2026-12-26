"use strict";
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
    if ($("g-disk-fill")) { setGaugeBar($("g-disk-fill"), s.disk_used_pct); $("g-disk-fill").className = "g-fill" + (s.disk_warning ? " hot" : ""); }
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
