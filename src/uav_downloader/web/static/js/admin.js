"use strict";
function switchAdminSection(sec) {
  activeAdminSec = sec;
  for (const k of ["overview", "account", "ai", "alerts", "network"]) {
    if ($("am-" + k)) $("am-" + k).classList.toggle("active", k === sec);
    if ($("admin-pane-" + k)) $("admin-pane-" + k).hidden = k !== sec;
  }
}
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
