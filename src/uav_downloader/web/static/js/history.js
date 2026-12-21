"use strict";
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
