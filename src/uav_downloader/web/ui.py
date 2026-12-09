"""Dependency-free responsive UI. User content is always rendered as text."""

FAVICON_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#4f8bff"/><stop offset="100%" stop-color="#6a5cff"/></linearGradient></defs>
<rect width="64" height="64" rx="16" fill="url(#g)"/>
<path d="M32 15v22m0 0-9-9m9 9 9-9" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M17 44v3a4 4 0 0 0 4 4h22a4 4 0 0 0 4-4v-3" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round"/>
</svg>'''

HTML = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>UAV Downloader Web</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><link rel="stylesheet" href="/app.css"><script src="/app.js" defer></script></head>
<body><main><div class="app-window"><header><div class="brand"><span class="mac-dots" aria-hidden="true"><i></i><i></i><i></i></span><img class="brand-icon" src="/favicon.svg" alt="" width="32" height="32"><div><h1>UAV Downloader</h1>
<p id="brand-sub">Media Queue &amp; Studio</p></div></div>
<nav id="nav-tabs" class="tabs" aria-label="Workspace tabs" hidden>
<button id="tab-downloads" class="tab active icon-btn" type="button"><span>Downloads</span><span id="dl-badge" class="nav-badge" hidden>0</span></button>
<button id="tab-library" class="tab icon-btn" type="button"><span>Library</span></button>
<button id="tab-pikpak" class="tab icon-btn" type="button"><span>PikPak</span></button>
<button id="tab-files" class="tab icon-btn" type="button"><span>Files</span></button>
<button id="tab-history" class="tab icon-btn" type="button"><span>History</span></button>
</nav>
<div class="header-right">
<div id="sys-gauge" class="sys-gauge" hidden aria-live="polite">
<span class="g-pill">CPU <b id="g-cpu-val">--%</b></span><div id="g-cpu-fill" hidden></div>
<span class="g-pill">RAM <b id="g-ram-val">--</b></span><div id="g-ram-fill" hidden></div>
<span class="g-disk" id="g-disk-val">-- free</span>
</div>
<button id="notify-btn" class="icon-btn" type="button" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.08a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg><span>Settings</span></button>
<button id="disconnect" class="icon-btn" type="button" hidden title="Disconnect"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg></button>
</div></header>
<section id="notify-panel" hidden>
<div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M4.9 4.9l2.1 2.1m10 10 2.1 2.1M2 12h3m14 0h3M4.9 19.1 7 17m10-10 2.1-2.1"/></svg><span>Settings — AI Keys &amp; Notifications</span></h2><button id="notify-close" type="button">Done</button></div>
<p class="meta settings-sub">Configure API keys once for all tabs. Keys are stored on the server with chmod 600 and never shown in plain text.</p>
<div class="settings-grid">
<div class="settings-card">
<div class="sc-head"><strong>1. Groq API (Whisper + LLM)</strong><span id="groq-status" class="meta">Not configured</span></div>
<label><span>Groq API Key (gsk_…)</span><input id="groq-key" type="password" autocomplete="off" placeholder="gsk_... (leave blank to keep)"></label>
<label><span>Groq Whisper Model</span><select id="groq-model"><option value="whisper-large-v3-turbo">whisper-large-v3-turbo ($0.04/hr)</option><option value="whisper-large-v3">whisper-large-v3 ($0.111/hr)</option></select></label>
<div class="actions"><button id="groq-save" class="primary" type="button">Save Groq</button><button id="groq-clear" type="button">Clear Key</button></div>
</div>
<div class="settings-card">
<div class="sc-head"><strong>2. AI Subtitle Translator</strong><span id="tx-status" class="meta">Local</span></div>
<label><span>Default Translator</span><select id="tx-provider"><option value="local">Local Translator (Free)</option><option value="openai">OpenAI GPT-4o-mini (~$0.03/film)</option><option value="groq">Groq LLM (reuses Groq key)</option></select></label>
<label><span>OpenAI API Key (sk-…, optional)</span><input id="tx-openai-key" type="password" autocomplete="off" placeholder="sk-... (leave blank to keep)"></label>
<div class="sc-pair">
<label><span>OpenAI Model</span><select id="tx-openai-model"><option value="gpt-4o-mini">gpt-4o-mini</option><option value="gpt-4.1-mini">gpt-4.1-mini</option><option value="gpt-4o">gpt-4o</option></select></label>
<label><span>Groq LLM Model</span><select id="tx-groq-model"><option value="llama-3.3-70b-versatile">llama-3.3-70b-versatile</option><option value="qwen/qwen3-32b">qwen/qwen3-32b</option><option value="llama-3.1-8b-instant">llama-3.1-8b-instant</option></select></label>
</div>
<div class="actions"><button id="tx-save" class="primary" type="button">Save Translator</button><button id="tx-clear-openai" type="button">Clear OpenAI Key</button></div>
</div>
<div class="settings-card">
<div class="sc-head"><strong>3. Webhook Alerts</strong><label class="toggle toggle-inline"><input id="nt-enabled" type="checkbox"><span>Enabled</span></label></div>
<label><span>Discord Webhook URL</span><input id="nt-discord" type="url" placeholder="https://discord.com/api/webhooks/..."></label>
<label><span>Generic HTTPS Webhook (optional)</span><input id="nt-generic" type="url" placeholder="https://example.com/hook"></label>
<div class="sc-pair">
<label><span>Telegram Bot Token</span><input id="nt-tg-tok" type="password" autocomplete="off" placeholder="123456:ABC..."></label>
<label><span>Telegram Chat ID</span><input id="nt-tg-chat" type="text" placeholder="-1001234567890"></label>
</div>
<div class="actions"><button id="nt-save" class="primary" type="button">Save Alerts</button><button id="nt-test" type="button">Send Test</button><span id="nt-status" class="meta"></span></div>
</div>
</div>
<div class="cleanup-bar">
<div><strong>Storage &amp; Temp Cleanup</strong> <span id="cleanup-status" class="meta">Scan for orphaned de-mosaic checkpoints and .part files.</span></div>
<div class="actions"><button id="cleanup-scan" type="button">Scan Temp Files</button><button id="cleanup-run" class="danger" type="button">Clean Temp Files</button></div>
</div>
</section>
<section id="auth"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 1 1 8 0v4"/></svg><span>Connect to your queue</span></h2>
<p>Enter your access token. It stays saved in this browser for 365 days (1 year); click Disconnect anytime to clear it.</p>
<label for="token">Access token</label><div class="row"><input id="token" type="password" autocomplete="off" spellcheck="false"><button id="connect" class="primary icon-btn"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg><span>Connect</span></button></div></section>
<div id="app-shell" class="app-body" hidden>
<div id="global-jobs" class="global-jobs" hidden aria-live="polite"></div>
<div id="workspace">
<section class="add-card"><div class="section-head head-tight"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12m0 0-5-5m5 5 5-5M5 19h14"/></svg><span>Add Downloads</span></h2><span class="meta">Paste 1–100 video URLs (one per line)</span></div>
<textarea id="urls" rows="3" placeholder="https://jable.tv/videos/…"></textarea>
<div class="add-bar">
<div class="add-opts">
<select id="resolution" title="Video quality"><option value="highest">Quality: Highest</option><option value="1080">Quality: 1080p</option><option value="720">Quality: 720p</option><option value="480">Quality: 480p</option><option value="360">Quality: 360p</option><option value="lowest">Quality: Lowest</option></select>
<select id="subtitle_mode" title="Auto AI Subtitles"><option value="none">Subtitles: None</option><option value="th">Subtitles: Thai (.th.srt)</option><option value="ja">Subtitles: Japanese (.ja.srt)</option><option value="en">Subtitles: English (.en.srt)</option><option value="zh">Subtitles: Chinese (.zh-TW.srt)</option></select>
<label class="toggle toggle-inline"><input id="organize_by_actress" type="checkbox" checked><span>Organize by actress</span></label>
</div>
<button id="add" class="primary icon-btn" type="button"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg><span>Add to Queue</span></button>
</div>
<details class="adv-toggle adv-after-bar"><summary>Advanced options &amp; Auto-Pipeline (workers, speed limit, enhance, cloud)</summary>
<div class="settings settings-tight"><label><span>Segment workers</span><input id="workers" type="number" min="1" max="16" value="4"></label>
<label><span>Limit MiB/s (0 unlimited)</span><input id="limit" type="number" min="0" max="1024" step="0.1" value="0"></label>
<label><span>Auto Enhance</span><select id="auto_enhance"><option value="none">None</option><option value="demosaic_hq">De-mosaic HQ</option><option value="demosaic_ultra">De-mosaic Ultra</option><option value="demosaic_fast">De-mosaic Fast</option><option value="upscale_cinema_1080p">Upscale Cinema 1080p</option><option value="upscale_anime_2x">Upscale Anime 2x</option></select></label>
<label><span>Auto Mux Sub</span><select id="auto_mux"><option value="none">None</option><option value="softsub">Softsub MP4</option><option value="hardsub">Hardsub MP4</option></select></label>
<label><span>Auto Cloud Export</span><select id="auto_export"><option value="none">None</option><option value="gdrive">Google Drive</option><option value="pikpak">PikPak</option><option value="both">Both Clouds</option></select></label>
<label class="toggle toggle-inline"><input id="delete_after_export" type="checkbox"><span>Auto-clean local after cloud</span></label></div></details>
</section>
<section><div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h10"/></svg><span>Download Queue</span></h2><button id="clear" class="icon-btn" type="button"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg><span>Clear finished</span></button></div>
<div id="halted" hidden><p>Storage error: queue halted. Check disk health and free space before continuing.</p><button id="resume">Disk checked — resume queue</button></div>
<div id="jobs"></div></section>
</div>
<div id="library-view" hidden>
<div class="lib-toolbar">
<div class="lib-filters lib-filters-inline"><input id="lib-search" type="search" placeholder="Search video, code, or actress…"><select id="lib-folder"><option value="">All folders</option></select><select id="lib-status-filter"><option value="">All statuses</option><option value="th">Has Thai Sub</option><option value="noth">No Thai Sub</option><option value="enhanced">Enhanced / Clean</option></select><select id="lib-sort"><option value="newest">Newest</option><option value="largest">Largest</option><option value="name">Name A–Z</option></select></div>
<div class="actions">
<button id="lib-upload-toggle" type="button">+ Upload</button>
<button id="lib-tips-toggle" type="button">Tips</button>
<button id="lib-refresh" type="button">Refresh</button>
</div>
</div>
<p id="lib-stats" class="meta lib-stats-line">Loading library…</p>
<section id="upload-drawer" hidden>
<div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m0 0-5 5m5-5 5 5M5 20h14"/></svg><span>Upload Local Video</span></h2><button id="up-close" type="button">Close</button></div>
<div class="upload-grid">
<label><span>Video file (.mp4, .mkv, .avi, .webm, .mov, .wmv, .flv)</span><input id="up-file" type="file" accept=".mp4,.mkv,.avi,.webm,.mov,.ts,.wmv,.flv,.m4v,.mpg,.mpeg,video/*"></label>
<label><span>Actress / Folder (optional)</span><input id="up-folder" type="text" placeholder="e.g. Yua Mikami"></label>
<label><span>AI Subtitles</span><select id="up-sub"><option value="th">Thai (.th.srt)</option><option value="ja">Japanese (.ja.srt)</option><option value="en">English (.en.srt)</option><option value="zh">Traditional Chinese (.zh-TW.srt)</option><option value="none">None (upload only)</option></select></label>
</div>
<div class="actions"><button id="up-btn" class="primary icon-btn" type="button"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m0 0-5 5m5-5 5 5"/></svg><span>Upload &amp; Generate</span></button><span id="up-status" class="meta"></span></div>
<progress id="up-progress" value="0" max="100" hidden></progress>
</section>
<section id="lib-tips-box" class="tips-card" hidden>
<div class="section-head head-tight"><h3>Recommended Presets &amp; Workflow</h3><button id="lib-tips-close" type="button">Close</button></div>
<ul class="tips-list">
<li><strong>Fast &amp; Natural Thai Subtitles:</strong> Open <strong>Settings</strong> to add your Groq + OpenAI keys, then click <strong>✨ Studio → AI Subtitles → Fast &amp; Best Thai</strong> (~3 min for a 2.5h video).</li>
<li><strong>Best overall realism (no mosaic):</strong> <code>AI Upscale: Cinema 1080p (+Face)</code>. Choose <code>Cinema 4K (+Face)</code> for 4K displays.</li>
<li><strong>Best mosaic removal:</strong> <code>De-mosaic: Ultra Stable</code> (Lada <code>v1.2_full</code> + clip 300). Enter <strong>Segments</strong> (e.g. <code>12:00-25:00</code>) or use <strong>Preview 10s</strong> with <strong>Before/After split</strong> first.</li>
<li><strong>Convert MKV/AVI to MP4:</strong> Use <code>Smart MP4</code> for lossless fast remux or H.264+AAC transcoding.</li>
</ul>
</section>
<div id="lib-conv-banner" class="sub-banner" hidden></div>
<div id="lib-sub-banner" class="sub-banner" hidden></div>
<div id="lib-enh-banner" class="sub-banner" hidden></div>
<div id="lib-exp-banner" class="sub-banner" hidden></div>
<div id="lib-player" class="player-box" hidden>
<div class="section-head"><h3 id="lib-player-title">Video Player</h3><button id="lib-player-close" type="button">Close Player</button></div>
<video id="lib-video" controls playsinline preload="metadata"></video>
</div>
<div id="lib-editor" class="sub-editor" hidden>
<div class="section-head"><h3 id="lib-editor-title">Subtitle Editor</h3><div class="actions"><button id="lib-sub-save" class="primary" type="button">Save .srt</button><button id="lib-sub-download" type="button">Download .srt</button><button id="lib-sub-delete" class="danger" type="button">Delete .srt</button><button id="lib-sub-close" type="button">Close</button></div></div>
<div class="sub-tools">
<div class="sub-tool-group"><span class="meta">Shift:</span><button id="lib-sub-shift-m500" type="button">-0.5s</button><button id="lib-sub-shift-p500" type="button">+0.5s</button><input id="lib-sub-shift-ms" class="sub-ms-input" type="number" step="100" placeholder="ms"><button id="lib-sub-shift-apply" type="button">Apply</button></div>
<div class="sub-tool-group"><input id="lib-sub-find" class="sub-find-input" type="text" placeholder="Find text…"><input id="lib-sub-replace" class="sub-find-input" type="text" placeholder="Replace with…"><button id="lib-sub-replace-apply" type="button">Replace All</button></div>
</div>
<textarea id="lib-sub-text" rows="14" spellcheck="false"></textarea>
</div>
<div id="lib-batch" class="batch-bar" hidden>
<span id="lib-batch-count" class="batch-count">0 selected</span>
<button id="lib-b-all" type="button">Select all</button>
<button id="lib-b-clear" type="button">Clear</button>
<button id="lib-b-mp4" class="primary" type="button">Convert → MP4</button>
<button id="lib-b-sub" type="button">Thai Sub</button>
<select id="lib-b-dest" class="batch-select"><option value="gdrive">Google Drive</option><option value="pikpak">PikPak</option><option value="both">Both Clouds</option></select>
<button id="lib-b-cloud" type="button">Send to Cloud</button>
<button id="lib-b-del" class="danger" type="button">Delete Selected</button>
</div>
<div id="lib-list"></div>
</div>
<div id="files-view" hidden>
<section>
<div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5a2 2 0 0 1 2-2h5l2 2h5a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z"/><path d="M8 11h8M8 15h5"/></svg><span>File Manager</span></h2>
<div class="actions"><button id="fm-mkdir" type="button">New Folder</button><button id="fm-upload-btn" class="primary" type="button">Upload File</button><input id="fm-up-file" type="file" hidden><button id="fm-refresh" type="button">Refresh</button></div></div>
<p id="fm-stats" class="meta">Loading files…</p>
<div id="fm-up-wrap" hidden><p id="fm-up-status" class="meta"></p><progress id="fm-up-progress" value="0" max="100"></progress></div>
<nav id="fm-crumbs" class="crumbs" aria-label="Folder path"></nav>
<div class="fm-filters">
<input id="fm-search" type="search" placeholder="Filter files and folders in this directory…">
<select id="fm-sort"><option value="name">Sort: Name (A→Z)</option><option value="size">Sort: Largest first</option><option value="mtime">Sort: Newest first</option></select>
<label class="toggle toggle-inline"><input id="fm-hidden" type="checkbox"><span>Show hidden</span></label>
</div>
<div id="fm-player" class="player-box" hidden>
<div class="section-head"><h3 id="fm-player-title">Video Player</h3><button id="fm-player-close" type="button">Close Player</button></div>
<video id="fm-video" controls playsinline preload="metadata"></video>
</div>
<div id="fm-editor" class="sub-editor" hidden>
<div class="section-head"><h3 id="fm-editor-title">File Editor</h3><div class="actions"><button id="fm-ed-save" class="primary" type="button">Save</button><button id="fm-ed-dl" type="button">Download</button><button id="fm-ed-close" type="button">Close</button></div></div>
<textarea id="fm-ed-text" rows="16" spellcheck="false"></textarea>
</div>
<div id="fm-batch" class="batch-bar" hidden>
<span id="fm-batch-count" class="batch-count">0 selected</span>
<button id="fm-b-all" type="button">Select all</button>
<button id="fm-b-clear" type="button">Clear</button>
<button id="fm-b-move" class="primary" type="button">Move Selected</button>
<button id="fm-b-del" class="danger" type="button">Delete Selected</button>
</div>
<div id="fm-list"></div>
</section>
</div>
<div id="pikpak-view" hidden>
<section>
<div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 18a4 4 0 0 1-.8-7.9A5.5 5.5 0 0 1 17 8.5 3.5 3.5 0 0 1 17.5 15.5H16M12 11v9m0 0-3-3m3 3 3-3"/></svg><span>PikPak Cloud Browser</span></h2>
<button id="pp-refresh" class="icon-btn" type="button"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.6-6.4M21 3v6h-6"/></svg><span>Refresh</span></button></div>
<div id="pp-banner" class="sub-banner" hidden></div>
<div id="pp-pipe-banner" class="sub-banner" hidden></div>
<div class="recipe-bar" aria-label="Quick workflow presets">
<span class="recipe-lbl">Quick workflow:</span>
<button id="pp-rec-mp4" class="recipe-btn" type="button">MKV/AVI → MP4 + Cloud</button>
<button id="pp-rec-full" class="recipe-btn" type="button">MP4 → Cinema 1080p + Cloud</button>
<button id="pp-rec-sub" class="recipe-btn" type="button">Pull + Thai Sub</button>
<button id="pp-rec-pull" class="recipe-btn" type="button">Pull Only</button>
</div>
<div class="pp-steps">
<div class="pp-step"><div class="pp-step-title"><span class="step-num">1</span>Save &amp; Convert</div>
<label><span>Actress / Folder (optional)</span><input id="pp-folder" type="text" placeholder="e.g. Yua Mikami"></label>
<label><span>Convert format</span><select id="pp-convert"><option value="none">None (keep original)</option><option value="mp4_smart">Smart MP4 (auto remux / H.264)</option><option value="mp4_h264">MP4 H.264 (CRF 20, universal)</option><option value="mp4_h264_1080p">MP4 H.264 1080p</option><option value="mp4_hevc">MP4 HEVC / H.265 (smaller)</option><option value="mp4_remux">MP4 Remux Copy (fastest)</option></select></label>
<label class="toggle toggle-step"><input id="pp-del-src" type="checkbox"><span>Delete original MKV/AVI after MP4 convert</span></label>
</div>
<div class="pp-step"><div class="pp-step-title"><span class="step-num">2</span>AI Enhance &amp; Subtitles</div>
<label><span>Upscale / De-mosaic</span><select id="pp-enhance"><option value="none">None (upscale later)</option><option value="upscale_cinema_1080p">AI Upscale: Cinema 1080p (+Face)</option><option value="upscale_cinema_4k">AI Upscale: Cinema 4K (+Face)</option><option value="upscale_face_2x">AI Upscale 2x + Face Restore</option><option value="upscale_general_2x">AI Upscale 2x (General)</option><option value="upscale_anime_2x">AI Upscale 2x (Fast)</option><option value="upscale_general_4x">AI Upscale 4x (General)</option><option value="demosaic_hq">De-mosaic: Realistic HQ</option><option value="demosaic_ultra">De-mosaic: Ultra Stable (Clip 300)</option><option value="demosaic_fast">De-mosaic: Fast</option><option value="demosaic_upscale2x">De-mosaic HQ + Upscale 2x (+Face)</option></select></label>
<label><span>AI Subtitles</span><select id="pp-sub"><option value="none">None</option><option value="th">Thai (.th.srt)</option><option value="ja">Japanese (.ja.srt)</option><option value="en">English (.en.srt)</option><option value="zh">Traditional Chinese (.zh-TW.srt)</option></select></label>
</div>
<div class="pp-step"><div class="pp-step-title"><span class="step-num">3</span>Cloud Backup</div>
<label><span>Export result to cloud</span><select id="pp-export"><option value="none">Keep on server only</option><option value="pikpak">PikPak (/converted)</option><option value="gdrive">Google Drive (gdrive:converted)</option><option value="both">Both PikPak + Google Drive</option></select></label>
<label><span>Cloud folder (optional)</span><input id="pp-export-folder" type="text" placeholder="converted"></label>
<label class="toggle toggle-step"><input id="pp-del-after" type="checkbox"><span>Auto-delete local file after cloud upload</span></label>
</div>
</div>
<div id="pp-summary" class="pipe-summary">Pipeline: Pull from PikPak → Keep on server</div>
<nav id="pp-crumbs" class="crumbs" aria-label="PikPak path"></nav>
<div id="pp-batch" class="batch-bar" hidden>
<span id="pp-batch-count" class="batch-count">0 selected</span>
<button id="pp-b-all" type="button">Select all files</button>
<button id="pp-b-clear" type="button">Clear</button>
<button id="pp-b-pull" class="primary" type="button">Pull &amp; Run Selected</button>
</div>
<div id="pp-list"></div>
<div class="actions mt-12"><button id="pp-more" type="button" hidden>Load more</button></div>
</section>
</div>
<div id="history-view" hidden>
<section>
<div class="section-head"><h2 class="title-ico"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg><span>Download &amp; Activity Log</span></h2>
<div class="actions"><button id="hist-refresh" type="button">Refresh</button><button id="hist-csv" type="button">Export CSV</button><button id="hist-clear" class="danger" type="button">Clear Log</button></div></div>
<p id="hist-stats" class="meta">Loading history…</p>
<div class="hist-filters">
<input id="hist-search" type="search" placeholder="Search filename, URL, or detail…">
<select id="hist-kind"><option value="">All types</option><option value="download">Web Download</option><option value="pikpak">PikPak Pull</option><option value="upload">Browser Upload</option><option value="convert">Convert MP4</option><option value="subtitle">AI Subtitle</option><option value="enhance">AI Enhance</option><option value="export">Cloud Export</option><option value="cleanup">Temp Cleanup</option></select>
<select id="hist-status"><option value="">All statuses</option><option value="completed">Completed</option><option value="failed">Failed</option><option value="cancelled">Cancelled</option></select>
</div>
<div id="hist-list"></div>
</section>
</div>
</div>
</div>
<p id="notice" role="status" aria-live="polite"></p>
</main></body></html>'''

CSS = ''':root{color-scheme:light;--app-bg:#f2f2f7;--toolbar-bg:rgba(255,255,255,0.78);--bg-primary:#ffffff;--bg-secondary:#f5f5f7;--bg-hover:rgba(0,0,0,0.045);--label:#1d1d1f;--label-2:rgba(29,29,31,0.62);--border:rgba(0,0,0,0.09);--sep:rgba(0,0,0,0.07);--blue:#007aff;--blue-hover:#0066d6;--blue-tint:rgba(0,122,255,0.10);--blue-ring:rgba(0,122,255,0.28);--green-text:#1c8c32;--green-tint:rgba(40,205,65,0.14);--orange-text:#b86200;--orange-tint:rgba(255,149,0,0.15);--red-text:#d70015;--red-tint:rgba(255,59,48,0.12);--seg-bg:rgba(118,118,128,0.12);--seg-active:#ffffff;--btn-bg:linear-gradient(180deg,#ffffff 0%,#f7f7f9 100%);--btn-shadow:0 0.5px 1px rgba(0,0,0,0.10),inset 0 0.5px 0 rgba(255,255,255,0.8);--pri-bg:linear-gradient(180deg,#1a8cff 0%,#007aff 100%);--panel-shadow:0 0.5px 1px rgba(0,0,0,0.06),0 4px 18px rgba(0,0,0,0.04);--font:-apple-system,BlinkMacSystemFont,'SF Pro Text','SF Pro Display',system-ui,sans-serif;--font-mono:ui-monospace,'SF Mono',Menlo,monospace}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--app-bg:#1c1c1e;--toolbar-bg:rgba(38,38,40,0.78);--bg-primary:#28282b;--bg-secondary:#323236;--bg-hover:rgba(255,255,255,0.07);--label:rgba(255,255,255,0.92);--label-2:rgba(235,235,245,0.60);--border:rgba(255,255,255,0.11);--sep:rgba(255,255,255,0.08);--blue:#0a84ff;--blue-hover:#409cff;--blue-tint:rgba(10,132,255,0.18);--blue-ring:rgba(10,132,255,0.34);--green-text:#30d158;--green-tint:rgba(48,209,88,0.18);--orange-text:#ff9f0a;--orange-tint:rgba(255,159,10,0.20);--red-text:#ff453a;--red-tint:rgba(255,69,58,0.20);--seg-bg:rgba(118,118,128,0.24);--seg-active:#3d3d42;--btn-bg:linear-gradient(180deg,#3a3a3f 0%,#323236 100%);--btn-shadow:0 0.5px 1px rgba(0,0,0,0.35),inset 0 0.5px 0 rgba(255,255,255,0.09);--pri-bg:linear-gradient(180deg,#2090ff 0%,#0a84ff 100%);--panel-shadow:0 1px 2px rgba(0,0,0,0.28),inset 0 0.5px 0 rgba(255,255,255,0.07)}}
*{box-sizing:border-box}body{margin:0;background:var(--app-bg);color:var(--label);font:14px/1.45 var(--font);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
main{max-width:1240px;margin:auto;padding:clamp(10px,1.8vw,22px)}
.app-window{background:var(--app-bg);border:1px solid var(--border);border-radius:16px;box-shadow:0 8px 32px rgba(0,0,0,0.08);overflow:hidden}
.app-body{padding:18px}
header,.section-head,.row{display:flex;align-items:center;justify-content:space-between;gap:10px}
header{position:sticky;top:0;z-index:30;padding:10px 14px;background:var(--toolbar-bg);-webkit-backdrop-filter:saturate(180%) blur(20px);backdrop-filter:saturate(180%) blur(20px);border-bottom:1px solid var(--border);flex-wrap:wrap}
#notify-panel{margin:0;border:0;border-bottom:1px solid var(--border);border-radius:0;box-shadow:none;background:var(--bg-secondary);padding:16px 18px}
#auth{max-width:500px;margin:32px auto}
.nav-badge{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--blue);color:#fff;font-size:11px;font-weight:700;margin-left:2px}
.add-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:12px}
.add-opts{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.add-opts select{width:auto;margin:0;padding:6px 10px;font-size:12.5px;min-height:36px}
.section-head.head-tight{margin-bottom:10px}
.meta.settings-sub{margin:0 0 14px}
.settings.settings-tight{margin:8px 0 4px}
.toggle.toggle-inline{margin:0;font-size:12.5px}
.toggle.toggle-step{margin:6px 0 0;font-size:12px}
details.adv-toggle.adv-after-bar{margin:14px 0 0}
.lib-toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.lib-filters.lib-filters-inline{margin:0;flex:1;min-width:220px}
.meta.lib-stats-line{margin:0 0 12px}
select.batch-select{width:auto;margin:0;padding:5px 9px;font-size:12px;min-height:30px}
.actions.mt-12{margin-top:12px}
input.dm-seg-input{width:100%;min-width:0}
.g-pill{font-family:var(--font-mono);font-size:11.5px;color:var(--label-2);white-space:nowrap}
.g-pill b{color:var(--label);font-weight:650}
.mac-dots{display:inline-flex;align-items:center;gap:7px;margin-right:4px;flex:none}
.mac-dots i{width:12px;height:12px;border-radius:50%;display:block;box-shadow:inset 0 0 0 0.5px rgba(0,0,0,0.16)}
.mac-dots i:nth-child(1){background:#ff5f57}.mac-dots i:nth-child(2){background:#febc2e}.mac-dots i:nth-child(3){background:#28c840}
h1{font-size:16px;font-weight:700;line-height:1.2;letter-spacing:-0.3px;margin:0}
h2{font-size:16px;font-weight:700;letter-spacing:-0.2px;margin:0}h3{font-size:14px;font-weight:650;margin:0}p{line-height:1.55}
header p{margin:1px 0 0;font-size:12px;color:var(--label-2)}
section{background:var(--bg-primary);border:1px solid var(--border);border-radius:12px;padding:20px;margin-bottom:16px;box-shadow:var(--panel-shadow);min-width:0}
input,select,textarea{font:inherit;font-size:13px;padding:8px 10px;border:1px solid var(--border);border-radius:7px;background:var(--bg-secondary);color:var(--label);width:100%;margin-top:6px;transition:border-color .15s ease,box-shadow .15s ease}
textarea{resize:vertical;min-height:96px}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--blue);box-shadow:0 0 0 3px var(--blue-ring)}
button{font:inherit;font-size:13px;font-weight:590;border:1px solid var(--border);border-radius:7px;background:var(--btn-bg);color:var(--label);padding:7px 13px;cursor:pointer;white-space:nowrap;box-shadow:var(--btn-shadow);transition:filter .12s ease,background .15s ease,transform .08s ease}
button:hover{filter:brightness(0.97)}button:active{transform:scale(0.985)}button:disabled{opacity:.5;cursor:wait}
.primary{background:var(--pri-bg);color:#fff;border-color:rgba(0,0,0,0.08);box-shadow:0 1px 2px rgba(0,122,255,0.28),inset 0 0.5px 0 rgba(255,255,255,0.25)}.primary:hover{filter:brightness(1.04)}
.danger{border-color:transparent;color:var(--red-text);background:var(--red-tint);box-shadow:none}.danger:hover{filter:brightness(0.94)}
.row input{margin:0;min-width:0}
.section-head{flex-wrap:wrap;margin-bottom:14px}
.tabs{display:inline-flex;gap:2px;margin:0;flex-wrap:wrap;background:var(--seg-bg);border:0.5px solid var(--border);border-radius:10px;padding:3px}
.tab{background:transparent;border-color:transparent;box-shadow:none;color:var(--label-2);padding:5px 10px;border-radius:7px;font-size:12.5px;font-weight:600}
.tab:hover{background:var(--bg-hover);color:var(--label);filter:none}
.tab.active{background:var(--seg-active);border-color:var(--border);color:var(--label);font-weight:650;box-shadow:0 1px 3px rgba(0,0,0,0.12),0 0.5px 1px rgba(0,0,0,0.06)}
.tab.active .ico{color:var(--blue)}
.tab.active:hover{background:var(--seg-active);color:var(--label);filter:none}
#workspace{display:flex;flex-direction:column;gap:14px}
#workspace section{margin:0}
.settings{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin:14px 0}
.settings>label{display:flex;flex-direction:column;min-width:0;font-size:12px;color:var(--label-2)}.settings>label>span{flex:1}
.hint,footer,.meta,details{font-size:12px;color:var(--label-2)}
.job,.lib-card{border-top:1px solid var(--sep);padding:14px 0}.job:first-child,.lib-card:first-child{border:0}
.job-url,.lib-title{overflow-wrap:anywhere;font-size:13.5px;font-weight:600;margin:0;min-width:0}
.job-head{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.status{font-size:11px;font-weight:600;padding:3px 8px;border-radius:999px;background:var(--bg-secondary);color:var(--label-2);flex:none}
.status.completed{background:var(--green-tint);color:var(--green-text)}.status.failed,.status.interrupted{background:var(--orange-tint);color:var(--orange-text)}
progress{width:100%;height:6px;accent-color:var(--blue);display:block;margin:10px 0 6px;border-radius:999px}
.actions{display:flex;gap:7px;flex-wrap:wrap;align-items:center}
.actions button{padding:5px 10px;font-size:12px;min-height:30px}
.actions select{width:auto;margin:0;padding:5px 9px;font-size:12px;min-height:30px}
details{margin:10px 0}summary{display:list-item;cursor:pointer;padding:7px 0;min-height:32px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px var(--font-mono)}
#halted{background:var(--orange-tint);color:var(--orange-text);border-radius:10px;padding:14px;margin-bottom:14px}
#notice{position:fixed;right:18px;bottom:18px;max-width:400px;background:var(--toolbar-bg);-webkit-backdrop-filter:saturate(180%) blur(20px);backdrop-filter:saturate(180%) blur(20px);border:1px solid var(--red-tint);color:var(--red-text);padding:10px 15px;border-radius:12px;box-shadow:0 10px 30px rgba(0,0,0,0.16);font-size:13px;font-weight:600;z-index:50;margin:0}
#notice.ok{border-color:var(--green-tint);color:var(--green-text)}
#notice:empty{display:none}
#jobs>.hint:only-child,#lib-list>.hint:only-child{padding:24px 16px;border:1px dashed var(--border);border-radius:10px;background:var(--bg-secondary);text-align:center}
button:focus-visible,summary:focus-visible{outline:none;box-shadow:0 0 0 3px var(--blue-ring)}
.brand{display:flex;align-items:center;gap:11px}
.brand-icon{width:34px;height:34px;border-radius:9px;box-shadow:0 2px 8px var(--blue-ring);flex:none}
.icon-btn,.title-ico{display:inline-flex;align-items:center;gap:6px}
.ico{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round;flex:none}
.title-ico .ico{width:18px;height:18px;color:var(--blue)}
.toggle{display:inline-flex;align-items:center;gap:8px;margin:0 0 14px;cursor:pointer;font-size:13px;color:var(--label)}
.toggle input{width:16px;height:16px;margin:0;accent-color:var(--blue)}
.actress-tag{display:inline-block;font-size:11px;background:var(--blue-tint);color:var(--blue);padding:2px 8px;border-radius:999px;margin:5px 5px 0 0;font-weight:600}
.lib-filters{display:grid;grid-template-columns:2fr 1fr;gap:10px;margin:10px 0 14px}
.lib-filters input,.lib-filters select{margin:0}
.sub-pills{display:flex;gap:7px;flex-wrap:wrap;margin:8px 0}
.sub-pill{font-size:11.5px;padding:4px 9px;border-radius:999px;background:var(--blue-tint);border:1px solid var(--blue-ring);color:var(--blue);box-shadow:none}
.sub-pill:hover{opacity:.85}
.sub-editor{background:var(--bg-secondary);border:1px solid var(--border);border-radius:10px;padding:14px;margin-bottom:16px}
.sub-editor textarea{font-family:var(--font-mono);font-size:12.5px;line-height:1.5;min-height:220px;background:var(--bg-primary)}
.sub-banner{display:flex;flex-direction:column;gap:8px;background:var(--blue-tint);border:1px solid var(--blue-ring);color:var(--blue);border-radius:10px;padding:10px 13px;margin:8px 0;font-size:12.5px;font-weight:600}
.sub-banner.error{background:var(--red-tint);border-color:var(--red-tint);color:var(--red-text)}
.b-top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;width:100%}
.b-bar{width:100%;height:5px;border-radius:999px;background:rgba(0,122,255,0.16);overflow:hidden}
.b-fill{height:100%;background:var(--blue);border-radius:999px;transition:width .35s ease}
.b-preview{display:flex;flex-direction:column;gap:4px;background:var(--bg-primary);border:1px solid var(--border);border-radius:8px;padding:7px 10px;font-size:12px;font-weight:500;color:var(--label)}
.b-prev-line{display:flex;gap:6px;flex-wrap:wrap;line-height:1.4}
.b-prev-src{color:var(--label-2)}
.b-prev-dst{color:var(--label);font-weight:600}
.global-jobs{display:flex;flex-direction:column;gap:6px;margin:0 0 14px}
.global-jobs .sub-banner{margin:0}
.sub-banner button{padding:4px 10px;font-size:11px;min-height:26px}
.player-box{background:#0b0c10;border:1px solid var(--border);border-radius:12px;padding:12px;margin-bottom:16px;color:#fff;box-shadow:0 8px 28px rgba(0,0,0,0.22)}
.player-box h3{color:#fff;font-size:13px;overflow-wrap:anywhere}
.player-box video{width:100%;max-height:70vh;border-radius:8px;background:#000;display:block}
.batch-bar{display:flex;align-items:center;gap:7px;flex-wrap:wrap;background:var(--blue-tint);border:1px solid var(--blue-ring);border-radius:10px;padding:8px 11px;margin:0 0 12px}
.batch-bar button{padding:5px 10px;font-size:12px;min-height:30px}
.batch-count{font-size:12px;font-weight:700;color:var(--blue);margin-right:4px}
.sel-chk{width:16px;height:16px;margin:0 8px 0 0;accent-color:var(--blue);flex:none;cursor:pointer}
.title-row{display:flex;align-items:center;min-width:0}
.hist-filters{display:grid;grid-template-columns:2fr 1fr 1fr;gap:10px;margin:10px 0 12px}
.hist-filters input,.hist-filters select{margin:0}
.hist-row{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;border-top:1px solid var(--sep);padding:10px 0}
.hist-row:first-child{border:0}
.hist-main{min-width:0;flex:1}
.hist-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:2px}
.kind-badge{font-size:10px;font-family:var(--font-mono);text-transform:uppercase;font-weight:750;padding:2px 7px;border-radius:5px;background:var(--blue-tint);color:var(--blue)}
.kind-badge.pikpak{background:var(--orange-tint);color:var(--orange-text)}
.kind-badge.export,.kind-badge.convert{background:var(--green-tint);color:var(--green-text)}
.fm-filters{display:grid;grid-template-columns:2fr 1fr auto;gap:10px;align-items:center;margin:10px 0 12px}
.fm-filters input[type="search"],.fm-filters select{margin:0}
.fm-row{display:flex;align-items:center;justify-content:space-between;gap:12px;border-top:1px solid var(--sep);padding:9px 6px;border-radius:8px;transition:background .12s ease}
.fm-row:first-child{border:0}
.fm-row:hover{background:var(--blue-tint)}
.fm-left{display:flex;align-items:center;gap:6px;min-width:0;flex:1}
.fm-name-btn{background:transparent;border:0;box-shadow:none;padding:2px 4px;font-weight:600;font-size:13.5px;color:var(--label);text-align:left;overflow-wrap:anywhere;white-space:normal;cursor:pointer}
.fm-name-btn:hover{background:transparent;color:var(--blue);filter:none}
.fm-meta{font-size:11.5px;color:var(--label-2);margin:1px 0 0 4px}
@media(max-width:760px){.mac-dots{display:none}.hist-filters,.fm-filters{grid-template-columns:1fr}.hist-row,.fm-row{flex-direction:column;align-items:flex-start}}
.tips-box{background:var(--bg-secondary);border:1px solid var(--border);border-radius:10px;padding:4px 14px;margin:10px 0 14px;font-size:13px;color:var(--label)}
.tips-box summary{font-size:13px;padding:8px 0;color:var(--blue)}
.tips-list{margin:4px 0 12px;padding-left:18px;line-height:1.65;color:var(--label-2)}
.tips-list li{margin:4px 0}
.tips-list strong{color:var(--label)}
.tips-box code{font-family:var(--font-mono);font-size:12px;background:var(--bg-primary);border:1px solid var(--border);padding:1px 5px;border-radius:5px;color:var(--label)}
.tips-inline{background:var(--bg-secondary);border:1px solid var(--border);border-radius:9px;padding:10px 13px;margin:0 0 14px;font-size:13px;color:var(--label-2)}
.tips-inline strong{color:var(--label)}
.upload-grid{display:grid;grid-template-columns:2fr 1.2fr 1.2fr;gap:14px;margin-bottom:14px}
.upload-grid input,.upload-grid select,.pp-grid input,.pp-grid select{margin-top:6px}
.panel-drawer{background:var(--bg-primary);border:1px solid var(--border);border-radius:14px;margin-bottom:20px;box-shadow:var(--panel-shadow);overflow:hidden}
.drawer-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:15px 22px;cursor:pointer;list-style:none;font-size:15px;font-weight:700;color:var(--label)}
.drawer-head::-webkit-details-marker{display:none}
.drawer-head:hover{background:var(--bg-hover)}
.drawer-body{padding:0 22px 20px;border-top:1px solid var(--sep);padding-top:16px}
.adv-toggle{margin:0 0 14px;background:var(--bg-secondary);border:1px solid var(--border);border-radius:9px;padding:2px 12px}
.adv-toggle summary{font-size:12px;font-weight:600;color:var(--label-2);padding:7px 0;min-height:32px}
.recipe-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 14px}
.recipe-lbl{font-size:12px;font-weight:700;color:var(--label-2);margin-right:2px}
.recipe-btn{padding:6px 12px;font-size:12px;border-radius:999px;background:var(--bg-secondary);border:1px solid var(--border);color:var(--label)}
.recipe-btn:hover{border-color:var(--blue);color:var(--blue);background:var(--blue-tint)}
.pp-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-bottom:12px}
.pp-step{background:var(--bg-secondary);border:1px solid var(--border);border-radius:11px;padding:14px;display:flex;flex-direction:column;gap:10px}
.pp-step label{font-size:12px;color:var(--label-2);display:flex;flex-direction:column}
.pp-step input,.pp-step select{margin-top:5px;padding:9px 10px;font-size:13px;background:var(--bg-primary)}
.pp-step-title{display:flex;align-items:center;gap:8px;font-size:13px;font-weight:700;color:var(--label);margin-bottom:2px}
.step-num{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:999px;background:var(--blue);color:#fff;font-size:11px;font-weight:800;flex:none}
.pipe-summary{background:var(--blue-tint);border:1px solid var(--blue-ring);color:var(--blue);border-radius:9px;padding:9px 13px;margin:0 0 14px;font-size:12px;font-weight:650}
.quick-bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}
.quick-bar button{padding:7px 12px;font-size:12px;min-height:34px}
.tool-drawer{margin:10px 0 0;background:var(--bg-secondary);border:1px solid var(--border);border-radius:10px;padding:0 12px}
.tool-drawer>summary{font-size:12px;font-weight:650;color:var(--blue);padding:9px 0;min-height:34px}
.tool-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:4px 0 12px}
.tool-box{background:var(--bg-primary);border:1px solid var(--border);border-radius:9px;padding:10px 12px;display:flex;flex-direction:column;gap:8px}
.tool-lbl{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;color:var(--label-2)}
.tool-ctrl{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.tool-ctrl select{flex:1;min-width:140px;margin:0;padding:6px 9px;font-size:12px;min-height:34px}
.tool-ctrl button{padding:6px 11px;font-size:12px;min-height:34px}
.settings-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.settings-card{background:var(--bg-secondary);border:1px solid var(--border);border-radius:12px;padding:13px;display:flex;flex-direction:column;gap:9px}
.settings-card label{display:flex;flex-direction:column;gap:4px;font-size:11.5px;color:var(--label-2);min-width:0}
.settings-card label.toggle,.pp-step label.toggle{display:inline-flex;flex-direction:row;align-items:center;gap:7px;font-size:12px;color:var(--label)}
.settings-card input,.settings-card select{margin:0;padding:7px 9px;font-size:12px;min-height:32px;background:var(--bg-primary);max-width:100%}
.settings-card select{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;height:32px}
.sc-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12.5px}
.sc-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.lib-card{border:1px solid var(--border);border-radius:13px;padding:13px 15px;margin-bottom:10px;background:var(--bg-primary);transition:border-color .15s ease,box-shadow .15s ease}
.lib-card:first-child{border:1px solid var(--border)}
.lib-card.studio-open{border-color:var(--blue);box-shadow:0 0 0 1px var(--blue-ring)}
.lib-row-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.lib-row-info{min-width:240px;flex:1}
.lib-row-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap;flex:none}
.lib-row-actions button{padding:6px 11px;font-size:12px;min-height:32px}
.studio-btn.open{background:var(--blue);border-color:var(--blue);color:#fff}
.studio-panel{margin-top:12px;padding-top:12px;border-top:1px solid var(--sep);display:flex;flex-direction:column;gap:12px}
.studio-tabs{display:inline-flex;gap:3px;flex-wrap:wrap;background:var(--seg-bg);border:0.5px solid var(--border);border-radius:9px;padding:3px;align-self:flex-start}
.studio-tab{background:transparent;border:1px solid transparent;box-shadow:none;color:var(--label-2);padding:5px 11px;border-radius:6px;font-size:12px;font-weight:600;min-height:28px}
.studio-tab:hover{background:var(--bg-hover);color:var(--label);filter:none}
.studio-tab.active{background:var(--seg-active);border-color:var(--border);color:var(--label);box-shadow:0 1px 2px rgba(0,0,0,0.1)}
.recipe-cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}
.recipe-card{text-align:left;padding:10px 12px;border-radius:10px;background:var(--bg-secondary);border:1px solid var(--border);display:flex;flex-direction:column;gap:3px;cursor:pointer;box-shadow:none;min-height:0}
.recipe-card:hover{border-color:var(--blue);filter:none}
.recipe-card.active{background:var(--blue-tint);border-color:var(--blue);box-shadow:0 0 0 1px var(--blue-ring)}
.rc-top{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:12.5px;font-weight:700;color:var(--label)}
.rc-price{font-family:var(--font-mono);font-size:11px;color:var(--green-text)}
.rc-desc{font-size:11.5px;color:var(--label-2);line-height:1.35}
.studio-footer{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.studio-adv{margin:0;background:var(--bg-secondary);border:1px solid var(--border);border-radius:9px;padding:2px 11px}
.studio-adv summary{font-size:12px;font-weight:600;color:var(--label-2);padding:6px 0;min-height:28px}
.studio-pane{display:flex;flex-direction:column;gap:10px}
.studio-grid-2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.studio-grid-2 label{display:flex;flex-direction:column;gap:4px;font-size:11.5px;color:var(--label-2)}
.studio-grid-2 input,.studio-grid-2 select{margin:0;padding:7px 9px;font-size:12px;min-height:34px;background:var(--bg-secondary)}
.wm-seek{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.wm-range{flex:1;min-width:140px;margin:0;padding:0;accent-color:var(--blue);cursor:pointer;border:0;background:transparent}
.wm-time{width:86px;margin:0;padding:5px 8px;font-size:12px;font-family:var(--font-mono);min-height:30px;background:var(--bg-secondary)}
.wm-stage{position:relative;border:1px solid var(--border);border-radius:10px;background:#0b0c10;overflow:hidden;display:flex;align-items:center;justify-content:center;min-height:180px}
.wm-canvas{display:block;max-width:100%;max-height:460px;width:auto;height:auto;cursor:crosshair;touch-action:none}
.wm-chips{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.wm-chip{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:999px;background:var(--red-tint);color:var(--red-text);font-size:11.5px;font-weight:650;font-family:var(--font-mono)}
.wm-chip-del{background:transparent;border:0;box-shadow:none;padding:0 2px;color:inherit;font-weight:700;cursor:pointer;min-height:0;font-size:13px;line-height:1}
.wm-chip-del:hover{opacity:.7;filter:none}
@media(max-width:860px){.settings-grid,.recipe-cards,.studio-grid-2{grid-template-columns:1fr}}
.dm-opts{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 0;font-size:11.5px;color:var(--label-2)}
.dm-opts input[type="text"],.dm-opts input[type="number"]{width:74px;margin:0;padding:4px 7px;font-size:11.5px;min-height:28px}
.dm-opts select{width:auto;min-width:0;margin:0;padding:4px 7px;font-size:11.5px;min-height:28px}
.dm-opts .toggle{margin:0;font-size:11.5px;gap:5px}
.ext-badge{font-size:11px;font-family:var(--font-mono);text-transform:uppercase;background:var(--orange-tint);color:var(--orange-text);padding:2px 7px;border-radius:5px;font-weight:700;margin-left:6px}
.ext-badge.mp4{background:var(--green-tint);color:var(--green-text)}
.crumbs{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:6px 0 14px;font-size:13px}
.crumbs button{padding:5px 10px;font-size:12px}
.pp-row{display:flex;align-items:center;justify-content:space-between;gap:12px;border-top:1px solid var(--sep);padding:12px 0}
.pp-row:first-child{border:0}
.pp-name{font-weight:600;font-size:14px;overflow-wrap:anywhere;min-width:0}
.header-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.sys-gauge{display:flex;align-items:center;gap:8px;background:var(--bg-secondary);border:1px solid var(--border);border-radius:9px;padding:4px 9px;font-size:11.5px}
.g-item{display:flex;flex-direction:column;gap:4px;min-width:86px}
.g-lbl{display:flex;justify-content:space-between;gap:6px;color:var(--label-2);font-size:11px}
.g-lbl b{color:var(--label);font-family:var(--font-mono);font-weight:650}
.g-bar{height:5px;border-radius:999px;background:var(--bg-secondary);overflow:hidden}
.g-fill{height:100%;width:0%;background:var(--blue);border-radius:999px;transition:width .35s ease,background .35s ease}
.g-fill.warn{background:#ff8a1f}.g-fill.hot{background:#f0473c}
.g-disk{color:var(--label-2);font-size:11px;font-family:var(--font-mono);white-space:nowrap;border-left:1px solid var(--sep);padding-left:10px}
.g-disk.warn{color:var(--red-text);font-weight:700}
.cleanup-bar{margin-top:12px;padding:12px 14px;background:var(--bg-primary);border:1px solid var(--border);border-radius:10px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.sub-tools{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:10px 0 4px;padding:8px 10px;background:var(--bg-primary);border:1px solid var(--border);border-radius:8px}
.sub-tool-group{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sub-tool-group input,.sub-tool-group button{margin:0;min-height:30px;padding:4px 8px;font-size:12px}
input.sub-ms-input{width:84px}
input.sub-find-input{width:140px}
.sub-mux-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-top:8px;border-top:1px dashed var(--sep)}
.lib-badge{display:inline-block;padding:1px 6px;margin-left:5px;border-radius:999px;font-size:10.5px;font-weight:600;background:var(--blue-tint);color:var(--blue);vertical-align:middle}
input.trim-input{width:96px;margin:0;padding:5px 8px;font-size:12px;min-height:30px}
@media(max-width:860px){.upload-grid,.pp-steps,.tool-grid{grid-template-columns:1fr}.pp-row{flex-direction:column;align-items:flex-start}.header-right{width:100%;justify-content:space-between}}
[hidden]{display:none!important}
@media(min-width:960px){#workspace{max-width:100%}}
@media(max-width:640px){header{align-items:flex-start;margin-bottom:18px;flex-wrap:wrap}section{padding:18px}.settings,.lib-filters{grid-template-columns:1fr}.job-head{flex-direction:column;align-items:flex-start;gap:6px}.actions button,header button,summary{min-height:42px}button{white-space:normal}input,select,textarea{font-size:16px}}
'''

JS = r'''"use strict";
let token = "", timer = null, libTimer = null, ppTimer = null, sysTimer = null, activeTab = "downloads", busy = false;
let lastView = null, session = 0, readSeq = 0, libData = null, editingSubPath = "", subEditorDirty = false, histData = [], wmDragging = false;
let fmPath = "", fmData = null, fmEditingPath = "";
let ppPath = [{id:"", name:"PikPak"}], ppItems = [], ppNext = "", ppTask = {status:"idle"}, ppConvTask = {status:"idle"}, ppExpTask = {status:"idle"};
const libSelected = new Set(), ppSelected = new Set(), fmSelected = new Set(), openStudios = new Set(), studioTabs = new Map(), wmState = new Map();
const AUTH_KEY = "uav_web_auth_v1", AUTH_TTL_MS = 365 * 24 * 60 * 60 * 1000;
function saveToken(value) { try { localStorage.setItem(AUTH_KEY, JSON.stringify({ token: value, expiresAt: Date.now() + AUTH_TTL_MS })); } catch (_) {} }
function clearToken() { try { localStorage.removeItem(AUTH_KEY); } catch (_) {} }
function loadToken() { try { const raw = JSON.parse(localStorage.getItem(AUTH_KEY) || "null"); if (raw && typeof raw.token === "string" && raw.token && Number(raw.expiresAt) > Date.now()) return raw.token; clearToken(); } catch (_) { clearToken(); } return ""; }
const $ = id => document.getElementById(id);
const labels = {pending:"Pending",running:"Running",cancelling:"Cancelling",completed:"Completed",failed:"Failed",cancelled:"Cancelled",interrupted:"Interrupted — retry"};
let noticeTimer = null;
function notice(message, isOk) { clearTimeout(noticeTimer); const el = $("notice"); el.textContent = message; el.className = isOk ? "ok" : ""; if (message && isOk) noticeTimer = setTimeout(() => { el.textContent = ""; el.className = ""; }, 4000); }
function fmtBytes(n) { const v = Number(n || 0); if (v >= 1073741824) return (v / 1073741824).toFixed(2) + " GB"; if (v >= 1048576) return (v / 1048576).toFixed(1) + " MB"; if (v >= 1024) return (v / 1024).toFixed(1) + " KB"; return v + " B"; }
function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : ""; }
function fmtSecShort(sec) { const s = Math.max(0, Math.floor(Number(sec || 0))); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60; const pad = n => String(n).padStart(2, "0"); return h ? h + ":" + pad(m) + ":" + pad(r) : pad(m) + ":" + pad(r); }
function disconnect() { session++; readSeq++; lastView=null; libData=null; histData=[]; fmPath=""; fmData=null; fmEditingPath=""; editingSubPath=""; wmDragging=false; libSelected.clear(); ppSelected.clear(); fmSelected.clear(); openStudios.clear(); studioTabs.clear(); wmState.clear(); ppPath=[{id:"",name:"PikPak"}]; ppItems=[]; ppNext=""; busy=false; token=""; clearToken(); $("token").value=""; clearTimeout(timer); clearTimeout(libTimer); clearTimeout(ppTimer); clearTimeout(sysTimer); $("connect").disabled=false; $("app-shell").hidden=true; if($("nav-tabs"))$("nav-tabs").hidden=true; $("disconnect").hidden=true; if($("notify-btn"))$("notify-btn").hidden=true; if($("notify-panel"))$("notify-panel").hidden=true; if($("global-jobs")){$("global-jobs").hidden=true;$("global-jobs").replaceChildren();} $("sys-gauge").hidden=true; $("auth").hidden=false; $("jobs").replaceChildren(); $("lib-list").replaceChildren(); $("pp-list").replaceChildren(); if($("fm-list"))$("fm-list").replaceChildren(); if($("fm-editor"))$("fm-editor").hidden=true; if($("hist-list"))$("hist-list").replaceChildren(); $("lib-editor").hidden=true; closeVideoPlayer(); closeFmPlayer(); }
async function api(path, body) {
  const requestSession=session;
  const response = await fetch(path, {method:body === undefined ? "GET" : "POST", cache:"no-store", credentials:"omit", headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"}, body:body === undefined ? undefined : JSON.stringify(body)});
  if (response.status === 401) { if(session===requestSession){disconnect();notice("Token is invalid or expired");} throw new Error("Unauthorized"); }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}
async function downloadFile(relPath, filename) {
  try {
    notice("Preparing download: " + filename + "…");
    const response = await fetch("/api/library/download", {method:"POST", cache:"no-store", credentials:"omit", headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"}, body:JSON.stringify({path:relPath})});
    if (response.status === 401) { disconnect(); notice("Token is invalid or expired"); return; }
    if (!response.ok) { const err = await response.json().catch(()=>({})); throw new Error(err.error || "Download failed"); }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(()=>URL.revokeObjectURL(url), 10000);
    notice("");
  } catch (error) { notice(error.message); }
}
function node(tag, text, className) {const element=document.createElement(tag); if(text !== undefined)element.textContent=text;if(className)element.className=className;return element;}
function switchTab(tab) {
  activeTab = tab;
  $("tab-downloads").classList.toggle("active", tab === "downloads");
  $("tab-library").classList.toggle("active", tab === "library");
  if ($("tab-files")) $("tab-files").classList.toggle("active", tab === "files");
  $("tab-pikpak").classList.toggle("active", tab === "pikpak");
  if ($("tab-history")) $("tab-history").classList.toggle("active", tab === "history");
  $("workspace").hidden = tab !== "downloads";
  $("library-view").hidden = tab !== "library";
  if ($("files-view")) $("files-view").hidden = tab !== "files";
  $("pikpak-view").hidden = tab !== "pikpak";
  if ($("history-view")) $("history-view").hidden = tab !== "history";
  if (tab === "library" && token) { if ($("global-jobs")) $("global-jobs").hidden = true; refreshLibrary(); }
  else if (token) refreshSystem();
  if (tab === "files" && token) loadFiles(fmPath);
  if (tab === "pikpak" && token) { refreshPikPakStatus(); loadPikPakFolder(ppPath[ppPath.length - 1].id, "", false); }
  if (tab === "history" && token) refreshHistory();
}
function render(data) {
  const view=JSON.stringify(data);
  if(view===lastView)return;
  if($("dl-badge")){const n=(data.jobs||[]).filter(j=>j.status==="running"||j.status==="pending"||j.status==="cancelling").length;$("dl-badge").textContent=String(n);$("dl-badge").hidden=!n;}
  $("halted").hidden=!data.halted;
  const container=$("jobs"), fragment=document.createDocumentFragment();
  const openLogs=new Set(), active=document.activeElement;
  let focusedJob=null, focusedControl=null;
  for(const card of container.querySelectorAll(".job")) {
    if(card.querySelector("details").open)openLogs.add(card.dataset.jobId);
    if(card.contains(active)) {focusedJob=card.dataset.jobId;focusedControl=active.dataset.control;}
  }
  if(!data.jobs.length) fragment.append(node("p","Your queue is empty. Add a video URL to begin.","hint"));
  for(const job of data.jobs) {
    const card=node("article",undefined,"job"), head=node("div",undefined,"job-head");
    card.dataset.jobId=job.id;
    const title=node("p",job.url,"job-url"), label=labels[job.status]||job.status;
    head.append(title,node("span",label,"status "+job.status));card.append(head);
    if(Array.isArray(job.actresses)&&job.actresses.length){const tags=node("div");for(const a of job.actresses)tags.append(node("span",a,"actress-tag"));card.append(tags);}
    const progress=node("progress");progress.setAttribute("aria-label","Download progress");progress.max=job.total||1;if(job.total)progress.value=Math.min(job.done,job.total);else if(job.status!=="running")progress.value=job.status==="completed"?1:0;card.append(progress);
    const count=job.total ? Math.floor(job.done)+" / "+Math.floor(job.total)+" "+job.unit : "Waiting for source/progress";
    const retryNote = (job.status === "failed" && job.next_retry_at > 0) ? (" · Auto-retry #" + (job.retry_count || 1) + "/" + (job.max_retries || 5) + " at " + fmtTime(job.next_retry_at)) : "";
    card.append(node("p",count+" · "+(job.speed_bps/1048576).toFixed(2)+" MiB/s · "+job.resolution+retryNote,"meta"));
    const actions=node("div",undefined,"actions");
    if(["pending","running"].includes(job.status)) {const button=node("button","Cancel");button.dataset.control="cancel";button.onclick=()=>action("/api/cancel",{id:job.id});actions.append(button);}
    if(["failed","cancelled","interrupted","completed"].includes(job.status)) {const button=node("button","Retry");button.dataset.control="retry";button.onclick=()=>action("/api/retry",{id:job.id});actions.append(button);}
    if(job.status==="failed" && job.next_retry_at > 0) {const stopBtn=node("button","Stop auto-retry");stopBtn.dataset.control="stop-retry";stopBtn.onclick=()=>action("/api/cancel",{id:job.id});actions.append(stopBtn);}
    card.append(actions);
    const details=node("details"), summary=node("summary","Event log");
    details.open=openLogs.has(job.id);summary.dataset.control="log";
    details.append(summary,node("pre",job.logs.join("\n")));card.append(details);fragment.append(card);
  }
  container.replaceChildren(fragment);
  lastView=view;
  if(focusedJob) {
    const card=Array.from(container.querySelectorAll(".job")).find(item=>item.dataset.jobId===focusedJob);
    if(card) {
      const target=Array.from(card.querySelectorAll("[data-control]")).find(item=>item.dataset.control===focusedControl);
      (target||card.querySelector("summary")).focus({preventScroll:true});
    }
  }
}
function renderTaskBanner(el, text, isErr, cancelKind, pct, preview) {
  if (!el) return;
  if (!text) { el.hidden = true; el.replaceChildren(); return; }
  el.hidden = false;
  el.className = isErr ? "sub-banner error" : "sub-banner";
  const top = node("div", undefined, "b-top");
  top.append(node("span", text));
  if (cancelKind) {
    const btn = node("button", "Cancel", "danger");
    btn.type = "button";
    btn.onclick = async () => {
      try {
        await api("/api/library/cancel", {kind: cancelKind});
        refreshSystem();
        if (cancelKind === "pikpak") refreshPikPakStatus();
        else refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    top.append(btn);
  }
  const parts = [top];
  if (pct !== undefined && pct !== null && !isErr) {
    const bar = node("div", undefined, "b-bar");
    const fill = node("div", undefined, "b-fill");
    fill.style.width = Math.max(0, Math.min(100, Number(pct || 0))) + "%";
    bar.append(fill);
    parts.push(bar);
  }
  if (Array.isArray(preview) && preview.length) {
    const pbox = node("div", undefined, "b-preview");
    for (const pair of preview) {
      const ln = node("div", undefined, "b-prev-line");
      ln.append(node("span", pair.src || "", "b-prev-src"), node("span", "→", "meta"), node("span", pair.dst || "", "b-prev-dst"));
      pbox.append(ln);
    }
    parts.push(pbox);
  }
  el.replaceChildren(...parts);
}
function updateLibBatchBar() {
  const bar = $("lib-batch"), cnt = $("lib-batch-count");
  if (!bar || !cnt) return;
  const n = libSelected.size;
  bar.hidden = n === 0;
  cnt.textContent = n + " selected";
}
function updatePpBatchBar() {
  const bar = $("pp-batch"), cnt = $("pp-batch-count");
  if (!bar || !cnt) return;
  const n = ppSelected.size;
  bar.hidden = n === 0;
  cnt.textContent = n + " selected";
}
function closeVideoPlayer() {
  const box = $("lib-player"), vid = $("lib-video");
  if (vid) {
    if (typeof vid.pause === "function") vid.pause();
    if (typeof vid.removeAttribute === "function") vid.removeAttribute("src");
    vid.replaceChildren();
    if (typeof vid.load === "function") vid.load();
  }
  if (box) box.hidden = true;
}
async function openVideoPlayer(relPath) {
  try {
    notice("");
    const res = await api("/api/library/stream-ticket", {path: relPath});
    const box = $("lib-player"), vid = $("lib-video");
    if (!box || !vid) return;
    $("lib-player-title").textContent = "Playing: " + res.name;
    vid.pause();
    vid.replaceChildren();
    vid.src = res.video_url;
    for (const s of res.subtitles || []) {
      const tr = document.createElement("track");
      tr.kind = "subtitles";
      tr.label = s.label;
      tr.srclang = s.lang;
      tr.src = s.url;
      if (s.lang.toLowerCase() === "th") tr.default = true;
      vid.append(tr);
    }
    box.hidden = false;
    box.scrollIntoView({behavior:"smooth", block:"nearest"});
    vid.play().catch(()=>{});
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
    const cl = xtask.deleted_local ? " · local cleaned" : "";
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

  const q = $("lib-search").value.trim().toLowerCase();
  const folderFilter = folderSel.value;
  const stFilter = $("lib-status-filter") ? $("lib-status-filter").value : "";
  const sortBy = $("lib-sort") ? $("lib-sort").value : "newest";
  const filtered = (libData.videos || []).filter(v => {
    if (folderFilter && v.folder !== folderFilter) return false;
    if (stFilter === "th" && !v.has_th_sub) return false;
    if (stFilter === "noth" && v.has_th_sub) return false;
    if (stFilter === "enhanced" && !v.is_enhanced) return false;
    if (!q) return true;
    const hay = (v.name + " " + v.folder + " " + (v.actresses || []).join(" ")).toLowerCase();
    return hay.includes(q);
  });
  if (sortBy === "largest") filtered.sort((a, b) => (b.size || 0) - (a.size || 0));
  else if (sortBy === "name") filtered.sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
  const validPaths = new Set((libData.videos || []).map(v => v.path));
  for (const p of Array.from(libSelected)) { if (!validPaths.has(p)) libSelected.delete(p); }
  const list = $("lib-list"), frag = document.createDocumentFragment();
  if (wmDragging) { updateLibBatchBar(); return; }
  if (!filtered.length) {
    frag.append(node("p", libData.total_videos ? "No videos match your filter." : "No downloaded videos on the server yet.", "hint"));
    list.replaceChildren(frag);
    return;
  }
  for (const v of filtered) {
    const isOpen = openStudios.has(v.path);
    const card = node("article", undefined, "lib-card" + (isOpen ? " studio-open" : ""));
    card.dataset.videoPath = v.path;
    const topRow = node("div", undefined, "lib-row-top");
    const infoCol = node("div", undefined, "lib-row-info");
    const titleRow = node("div", undefined, "title-row");
    const chk = document.createElement("input");
    chk.type = "checkbox"; chk.className = "sel-chk";
    chk.checked = libSelected.has(v.path);
    chk.onchange = () => { if (chk.checked) libSelected.add(v.path); else libSelected.delete(v.path); updateLibBatchBar(); };
    const titleWrap = node("p", v.name, "lib-title");
    const ext = (v.name.split(".").pop() || "").toLowerCase();
    if (ext) titleWrap.append(node("span", ext, "ext-badge" + (ext === "mp4" ? " mp4" : "")));
    for (const bg of (v.badges || [])) {
      titleWrap.append(node("span", bg, "lib-badge"));
    }
    titleRow.append(chk, titleWrap);
    infoCol.append(titleRow);
    const meta = fmtBytes(v.size) + " · " + (v.folder ? v.folder : "Root") + " · " + fmtTime(v.mtime);
    infoCol.append(node("p", meta, "meta"));
    if (v.actresses && v.actresses.length) {
      const tags = node("div");
      for (const a of v.actresses) tags.append(node("span", a, "actress-tag"));
      infoCol.append(tags);
    }
    const pills = node("div", undefined, "sub-pills");
    if (v.subtitles && v.subtitles.length) {
      for (const s of v.subtitles) {
        const pill = node("button", s.lang.toUpperCase() + " (" + fmtBytes(s.size) + ")", "sub-pill");
        pill.type = "button";
        pill.title = "View or edit " + s.name;
        pill.onclick = () => openSubtitleEditor(s.path, s.name);
        pills.append(pill);
      }
    } else {
      pills.append(node("span", "No subtitles yet", "meta"));
    }
    infoCol.append(pills);

    const subSel = node("select");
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
    const txSel = node("select");
    txSel.title = "Subtitle Translator (JA → TH)";
    for (const [val, txt] of [["auto","Translator: Saved Default"],["local","Translator: Local"],["openai","Translator: GPT-4o-mini"],["groq","Translator: Groq LLM"]]) {
      const opt = node("option", txt); opt.value = val; txSel.append(opt);
    }
    try {
      const savedTx = localStorage.getItem("uav_tx_provider");
      txSel.value = ["auto","local","openai","groq"].includes(savedTx) ? savedTx : "auto";
    } catch (_) { txSel.value = "auto"; }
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
    const enhSel = node("select");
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
    const dmTex = node("select");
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
    const dmChunk = node("select");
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
    const convSel = node("select");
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
    const expSel = node("select");
    for (const [val, txt] of [
      ["pikpak","PikPak (/converted)"],
      ["gdrive","Google Drive (gdrive:)"],
      ["both","Both PikPak + GDrive"]
    ]) {
      const opt = node("option", txt); opt.value = val; expSel.append(opt);
    }
    const expBtn = node("button", xtask.status === "running" ? "Queue Upload" : "Upload");
    expBtn.type = "button";
    expBtn.title = "Uploads video + matching .srt subtitles";
    const expCleanLbl = node("label", undefined, "toggle toggle-inline");
    const expCleanChk = document.createElement("input"); expCleanChk.type = "checkbox";
    expCleanLbl.append(expCleanChk, node("span", "Auto-clean"));
    expBtn.onclick = async () => {
      try {
        notice("");
        await api("/api/library/export", {path: v.path, dest: expSel.value, include_subtitles: true, delete_after_export: expCleanChk.checked});
        await refreshLibrary();
      } catch (e) { notice(e.message); }
    };

    const rowActions = node("div", undefined, "lib-row-actions");
    const playBtn = node("button", "▶ Play");
    playBtn.type = "button";
    playBtn.onclick = () => openVideoPlayer(v.path);
    const studioBtn = node("button", isOpen ? "✨ Studio ▾" : "✨ Studio", "studio-btn" + (isOpen ? " open" : " primary"));
    studioBtn.type = "button";
    studioBtn.onclick = () => {
      if (openStudios.has(v.path)) openStudios.delete(v.path);
      else openStudios.add(v.path);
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
      rowActions.append(qConv);
    }
    dlBtn.textContent = "Download";
    moveBtn.textContent = "Move";
    rowActions.append(dlBtn, moveBtn, delBtn);
    topRow.append(infoCol, rowActions);
    card.append(topRow);

    if (isOpen) {
      const activeTool = studioTabs.get(v.path) || "sub";
      const studio = node("div", undefined, "studio-panel");
      const tabBar = node("div", undefined, "studio-tabs");
      const paneSub = node("div", undefined, "studio-pane");
      const paneEnh = node("div", undefined, "studio-pane");
      const paneConv = node("div", undefined, "studio-pane");
      const paneCloud = node("div", undefined, "studio-pane");
      const paneWm = node("div", undefined, "studio-pane");
      const panes = { sub: paneSub, enhance: paneEnh, convert: paneConv, cloud: paneCloud, watermark: paneWm };
      const tabDefs = [
        ["sub", "1. AI Subtitles"],
        ["enhance", "2. De-mosaic & Upscale"],
        ["convert", "3. Convert MP4"],
        ["cloud", "4. Cloud Backup"],
        ["watermark", "5. Remove Watermark"],
      ];
      let triggerWmLoad = () => {};
      const tabButtons = {};
      const setStudioTab = key => {
        studioTabs.set(v.path, key);
        for (const [k] of tabDefs) {
          tabButtons[k].className = "studio-tab" + (k === key ? " active" : "");
          panes[k].hidden = k !== key;
        }
        if (key === "watermark") triggerWmLoad(false);
      };
      for (const [k, label] of tabDefs) {
        const tb = node("button", label, "studio-tab" + (k === activeTool ? " active" : ""));
        tb.type = "button";
        tb.onclick = () => setStudioTab(k);
        tabButtons[k] = tb;
        tabBar.append(tb);
        panes[k].hidden = k !== activeTool;
      }
      studio.append(tabBar);

      // Tab 1: Smart Subtitle Recipes + Collapsible Custom
      const recipeDefs = [
        { id: "best", title: "⚡ Fast & Best Thai", price: "~$0.13", desc: "Groq Whisper + GPT-4o-mini · ~3 min, natural Thai", asr: "groq", tx: "openai" },
        { id: "groq", title: "🚀 1-Key Groq All-in", price: "~$0.15", desc: "Groq Whisper + Groq LLM · 1 key, no 18+ filter", asr: "groq", tx: "groq" },
        { id: "local", title: "🖥 Free Local VPS", price: "Free", desc: "faster-whisper + Local · 100% private on server", asr: "local", tx: "local" },
      ];
      const recipeGrid = node("div", undefined, "recipe-cards");
      const recipeBtns = [];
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
        rtop.append(node("span", rdef.title), node("span", rdef.price, "rc-price"));
        rb.append(rtop, node("div", rdef.desc, "rc-desc"));
        rb.onclick = () => {
          asrSel.value = rdef.asr;
          txSel.value = rdef.tx;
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
        const muxSubSel = node("select");
        for (const s of v.subtitles) {
          const opt = node("option", (s.lang || "srt").toUpperCase() + " — " + s.name);
          opt.value = s.path;
          muxSubSel.append(opt);
        }
        const muxModeSel = node("select");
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
      enhLbl1.append(node("span", "1. Preset / Quality"), enhSel);
      const enhLbl2 = node("label");
      enhLbl2.append(node("span", "2. Segments (optional — leave blank for full video)"), dmSeg);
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

      const renderWmChips = () => {
        wmChips.replaceChildren();
        if (!wst.boxes.length) {
          wmChips.append(node("span", "No zones selected yet — drag on the video frame above (up to 8 zones).", "meta"));
          return;
        }
        wst.boxes.forEach((b, idx) => {
          const chip = node("span", undefined, "wm-chip");
          const txt = "Zone #" + (idx + 1) + " (" + Math.round(b.x * 100) + "%," + Math.round(b.y * 100) + "% · " + Math.round(b.w * 100) + "%×" + Math.round(b.h * 100) + "%)";
          chip.append(node("span", txt));
          const xBtn = node("button", "×", "wm-chip-del");
          xBtn.type = "button"; xBtn.title = "Remove zone #" + (idx + 1);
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
        wmChips.append(undoBtn, clrBtn);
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

      const wmModeSel = node("select");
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
      if (activeTool === "watermark") triggerWmLoad(false);

      studio.append(paneSub, paneEnh, paneConv, paneCloud, paneWm);
      card.append(studio);
    }
    frag.append(card);
  }
  list.replaceChildren(frag);
  updateLibBatchBar();
}
async function openSubtitleEditor(relPath, name) {
  try {
    notice("");
    const res = await api("/api/library/subtitle/read", {path: relPath});
    editingSubPath = res.path;
    subEditorDirty = false;
    $("lib-editor-title").textContent = "Editing: " + name + " (" + res.path + ")";
    $("lib-sub-text").value = res.content;
    $("lib-editor").hidden = false;
    $("lib-editor").scrollIntoView({behavior:"smooth", block:"nearest"});
  } catch (e) { notice(e.message); }
}
function closeSubtitleEditor() { editingSubPath = ""; subEditorDirty = false; $("lib-editor").hidden = true; $("lib-sub-text").value = ""; }
async function refreshLibrary() {
  clearTimeout(libTimer);
  if (!token) return;
  try {
    libData = await api("/api/library");
    renderLibrary();
    if (
      ((libData.subtitle_task && libData.subtitle_task.status === "running")
        || (libData.enhance_task && libData.enhance_task.status === "running")
        || (libData.convert_task && libData.convert_task.status === "running")
        || (libData.export_task && libData.export_task.status === "running"))
      && activeTab === "library"
    ) {
      libTimer = setTimeout(refreshLibrary, 3000);
    }
  } catch (error) { notice(error.message); }
}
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
    $("g-cpu-val").textContent = Number(s.cpu_pct || 0).toFixed(0) + "% (" + Number(s.load1 || 0).toFixed(1) + ")";
    setGaugeBar($("g-cpu-fill"), s.cpu_pct);
    const usedGb = (Number(s.mem_used || 0) / 1073741824).toFixed(1);
    const totGb = (Number(s.mem_total || 0) / 1073741824).toFixed(1);
    $("g-ram-val").textContent = totGb > 0 ? usedGb + "/" + totGb + "G" : "--";
    setGaugeBar($("g-ram-fill"), s.mem_pct);
    $("g-disk-val").textContent = fmtBytes(s.disk_free || 0) + " free" + (s.disk_warning ? " ⚠" : "");
    $("g-disk-val").className = "g-disk" + (s.disk_warning ? " warn" : "");
    $("g-disk-val").title = s.disk_warning ? ("Low disk space (" + Number(s.disk_used_pct || 0).toFixed(1) + "% used)") : "Free disk space";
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
  if (token) sysTimer = setTimeout(refreshSystem, 5000);
}
async function refresh() { clearTimeout(timer);if(!token)return;const id=++readSeq;try{const data=await api("/api/queue");if(id===readSeq)render(data);}catch(error){if(id===readSeq)notice(error.message);}finally{if(token&&id===readSeq)timer=setTimeout(refresh,2000);}}
async function action(path,body,okMessage) {if(busy)return false;const active=session;busy=true;try{await api(path,body);if(active===session){await refresh();notice(okMessage || "", !!okMessage);return true;}return false;}catch(error){if(active===session)notice(error.message);return false;}finally{if(active===session)busy=false;}}
async function connectWithToken(candidate, silent) { if($("connect").disabled)return; const active=++session; $("connect").disabled=true; token=String(candidate||"").trim(); $("token").value=""; try{ const data=await api("/api/queue"); if(active!==session)return; saveToken(token); $("auth").hidden=true; $("app-shell").hidden=false; if($("nav-tabs"))$("nav-tabs").hidden=false; $("workspace").hidden=activeTab!=="downloads"; $("disconnect").hidden=false; if($("notify-btn"))$("notify-btn").hidden=false; notice(""); render(data); timer=setTimeout(refresh,2000); sysTimer=setTimeout(refreshSystem,200); }catch(error){ if(active===session){ disconnect(); if(!silent)notice(error.message); } }finally{ if(active===session)$("connect").disabled=false; } }
$("connect").onclick=()=>connectWithToken($("token").value, false);
{ const saved = loadToken(); if (saved) connectWithToken(saved, true); }
$("token").onkeydown=event=>{if(event.key==="Enter")$("connect").click();};
$("disconnect").onclick=disconnect;
$("tab-downloads").onclick=()=>switchTab("downloads");
$("tab-library").onclick=()=>switchTab("library");
if ($("tab-files")) $("tab-files").onclick=()=>switchTab("files");
$("tab-pikpak").onclick=()=>switchTab("pikpak");
if ($("tab-history")) $("tab-history").onclick=()=>switchTab("history");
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
async function downloadFmFile(relPath, filename) {
  try {
    notice("Preparing download: " + filename + "…", true);
    const response = await fetch("/api/files/download", {method:"POST", cache:"no-store", credentials:"omit", headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"}, body:JSON.stringify({path:relPath})});
    if (response.status === 401) { disconnect(); notice("Token is invalid or expired"); return; }
    if (!response.ok) { const err = await response.json().catch(()=>({})); throw new Error(err.error || "Download failed"); }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(()=>URL.revokeObjectURL(url), 10000);
    notice("");
  } catch (e) { notice(e.message); }
}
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
  const iconOf = kind => kind === "dir" ? "📁" : (kind === "video" ? "🎬" : (kind === "text" ? "📄" : (kind === "image" ? "🖼" : "📦")));
  for (const e of filtered) {
    const row = node("div", undefined, "fm-row");
    const left = node("div", undefined, "fm-left");
    const chk = document.createElement("input");
    chk.type = "checkbox"; chk.className = "sel-chk";
    chk.checked = fmSelected.has(e.path);
    chk.onchange = () => { if (chk.checked) fmSelected.add(e.path); else fmSelected.delete(e.path); updateFmBatchBar(); };
    const info = node("div"); info.style.minWidth = "0";
    const nameBtn = node("button", iconOf(e.kind) + " " + e.name, "fm-name-btn");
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
    xhr.setRequestHeader("Authorization", "Bearer " + token);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.setRequestHeader("X-Dir", encodeURIComponent(fmPath));
    xhr.upload.onprogress = ev => { if (ev.lengthComputable) { const pct = Math.round((ev.loaded / ev.total) * 100); prog.value = pct; st.textContent = "Uploading: " + pct + "% (" + fmtBytes(ev.loaded) + " / " + fmtBytes(ev.total) + ")"; } };
    xhr.onload = () => {
      btn.disabled = false; wrap.hidden = true; $("fm-up-file").value = "";
      if (xhr.status === 401) { disconnect(); notice("Token is invalid or expired"); return; }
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
function renderPikPakBanner() {
  const b = $("pp-banner"), t = ppTask || {status:"idle"};
  if (t.status === "running") {
    const qNote = t.queued ? " (+" + t.queued + " queued)" : "";
    renderTaskBanner(b, "Pulling from PikPak: " + t.name + " — " + (t.percent || 0) + "% (" + fmtBytes(t.downloaded) + " / " + fmtBytes(t.size) + ")" + qNote, false, "pikpak");
  } else if (t.status === "completed") {
    const steps = [];
    if (t.convert_preset && t.convert_preset !== "none") steps.push("convert:" + t.convert_preset);
    if (t.enhance_preset && t.enhance_preset !== "none") steps.push("enhance:" + t.enhance_preset);
    if (t.subtitle_mode && t.subtitle_mode !== "none") steps.push("sub:" + t.subtitle_mode);
    if (t.export_dest && t.export_dest !== "none") steps.push("export:" + t.export_dest);
    renderTaskBanner(b, "Pulled from PikPak: " + (t.path || t.name) + (steps.length ? " · queued [" + steps.join(" → ") + "]" : ""), false, "");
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
      pchk.checked = ppSelected.has(item.id);
      pchk.onchange = () => { if (pchk.checked) ppSelected.add(item.id); else ppSelected.delete(item.id); updatePpBatchBar(); };
      nameRow.append(pchk);
    }
    nameRow.append(node("p", (item.kind === "folder" ? "📁 " : "🎬 ") + item.name, "pp-name"));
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
      right.append(pullBtn);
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
      && activeTab === "pikpak"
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
$("lib-refresh").onclick=refreshLibrary;
$("lib-search").oninput=renderLibrary;
$("lib-folder").onchange=renderLibrary;
if ($("lib-status-filter")) $("lib-status-filter").onchange = renderLibrary;
if ($("lib-sort")) $("lib-sort").onchange = renderLibrary;
$("lib-sub-close").onclick=closeSubtitleEditor;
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
    if (typeof res.content === "string") $("lib-sub-text").value = res.content;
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
if ($("cleanup-scan")) $("cleanup-scan").onclick = async () => {
  try {
    const r = await api("/api/system/cleanup", {dry_run: true});
    if ($("cleanup-status")) $("cleanup-status").textContent = r.count ? (r.count + " temp items (" + fmtBytes(r.total_bytes || 0) + ")") : "No orphaned temp files found.";
  } catch (e) { notice(e.message); }
};
if ($("cleanup-run")) $("cleanup-run").onclick = async () => {
  try {
    const r = await api("/api/system/cleanup", {dry_run: false});
    const msg = "Cleaned " + (r.removed_count || 0) + " items, freed " + fmtBytes(r.freed_bytes || 0);
    if ($("cleanup-status")) $("cleanup-status").textContent = msg;
    notice(msg, true);
    refreshSystem();
  } catch (e) { notice(e.message); }
};
$("lib-sub-download").onclick=()=>{ if(!editingSubPath)return; downloadFile(editingSubPath, editingSubPath.split("/").pop() || "subtitle.srt"); };
$("lib-sub-delete").onclick=async()=>{ if(!editingSubPath)return; if(!confirm("Delete subtitle file " + editingSubPath + "?"))return; try{ notice(""); libData=await api("/api/library/delete",{path:editingSubPath,include_sidecars:false}); closeSubtitleEditor(); renderLibrary(); }catch(e){notice(e.message);} };
$("up-btn").onclick=()=>{
  const file=$("up-file").files && $("up-file").files[0];
  if(!file){notice("Please select a video file to upload");return;}
  const btn=$("up-btn"), prog=$("up-progress"), status=$("up-status");
  btn.disabled=true; prog.hidden=false; prog.value=0; notice("");
  status.textContent="Uploading " + file.name + " (" + fmtBytes(file.size) + ")…";
  const xhr=new XMLHttpRequest();
  xhr.open("POST","/api/library/upload",true);
  xhr.setRequestHeader("Authorization","Bearer "+token);
  xhr.setRequestHeader("Content-Type","application/octet-stream");
  xhr.setRequestHeader("X-Filename",encodeURIComponent(file.name));
  xhr.setRequestHeader("X-Folder",encodeURIComponent($("up-folder").value.trim()));
  xhr.setRequestHeader("X-Subtitle-Mode",$("up-sub").value);
  xhr.upload.onprogress=ev=>{ if(ev.lengthComputable){ const pct=Math.round((ev.loaded/ev.total)*100); prog.value=pct; status.textContent="Uploading: " + pct + "% (" + fmtBytes(ev.loaded) + " / " + fmtBytes(ev.total) + ")"; } };
  xhr.onload=()=>{
    btn.disabled=false; prog.hidden=true;
    if(xhr.status===401){disconnect();notice("Token is invalid or expired");return;}
    let res={}; try{res=JSON.parse(xhr.responseText||"{}");}catch(_){}
    if(xhr.status>=200&&xhr.status<300){
      $("up-file").value=""; status.textContent="Uploaded: " + (res.uploaded || file.name);
      if(res.library){ libData=res.library; renderLibrary(); }
      if($("up-sub").value!=="none") refreshLibrary();
    }else{ status.textContent=""; notice(res.error||"Upload failed"); }
  };
  xhr.onerror=()=>{btn.disabled=false;prog.hidden=true;status.textContent="";notice("Upload network error");};
  xhr.send(file);
};
$("add").onclick=async()=>{const urls=$("urls").value.split(/\r?\n/).map(value=>value.trim()).filter(Boolean);if(!urls.length||urls.length>100){notice("Enter 1 to 100 URLs");return;}const autoEnh=$("auto_enhance")?$("auto_enhance").value:"none";const autoMux=$("auto_mux")?$("auto_mux").value:"none";const autoExp=$("auto_export")?$("auto_export").value:"none";const delAfter=$("delete_after_export")?$("delete_after_export").checked:false;const ok=await action("/api/queue",{jobs:urls.map(url=>({url,resolution:$("resolution").value,max_workers:Number($("workers").value),speed_limit_mib:Number($("limit").value),organize_by_actress:$("organize_by_actress").checked,subtitle_mode:$("subtitle_mode").value,auto_enhance:autoEnh,auto_mux:autoMux,auto_export:autoExp,delete_after_export:delAfter}))},"Added " + urls.length + (urls.length === 1 ? " video" : " videos") + " to queue");if(ok)$("urls").value="";};
$("clear").onclick=()=>action("/api/clear",{});
$("resume").onclick=()=>{if(confirm("Have you checked disk health and free space?"))action("/api/resume",{});};
if ($("lib-player-close")) $("lib-player-close").onclick = closeVideoPlayer;
if ($("lib-upload-toggle")) $("lib-upload-toggle").onclick = () => { const el = $("upload-drawer"); if (el) el.hidden = !el.hidden; };
if ($("up-close")) $("up-close").onclick = () => { if ($("upload-drawer")) $("upload-drawer").hidden = true; };
if ($("lib-tips-toggle")) $("lib-tips-toggle").onclick = () => { const el = $("lib-tips-box"); if (el) el.hidden = !el.hidden; };
if ($("lib-tips-close")) $("lib-tips-close").onclick = () => { if ($("lib-tips-box")) $("lib-tips-box").hidden = true; };
if ($("notify-btn")) $("notify-btn").onclick = async () => {
  const p = $("notify-panel"); if (!p) return;
  if (!p.hidden) { p.hidden = true; return; }
  try {
    const reqs = [api("/api/notify/config")];
    if (!libData) reqs.push(api("/api/library").catch(() => null));
    const [cfg, lib] = await Promise.all(reqs);
    if (lib) libData = lib;
    syncSettingsUI(libData && libData.subtitle_capabilities);
    if ($("nt-enabled")) $("nt-enabled").checked = !!cfg.enabled;
    if ($("nt-discord")) $("nt-discord").value = cfg.discord_url || "";
    if ($("nt-generic")) $("nt-generic").value = cfg.generic_url || "";
    if ($("nt-tg-chat")) $("nt-tg-chat").value = cfg.telegram_chat_id || "";
    if ($("nt-tg-tok")) $("nt-tg-tok").value = "";
    if ($("nt-status")) $("nt-status").textContent = cfg.telegram_configured ? "Telegram token saved." : "";
    p.hidden = false;
  } catch (e) { notice(e.message); }
};
if ($("notify-close")) $("notify-close").onclick = () => { if ($("notify-panel")) $("notify-panel").hidden = true; };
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
if ($("lib-b-all")) $("lib-b-all").onclick = () => { for (const v of (libData && libData.videos) || []) libSelected.add(v.path); renderLibrary(); };
if ($("lib-b-clear")) $("lib-b-clear").onclick = () => { libSelected.clear(); renderLibrary(); };
if ($("lib-b-mp4")) $("lib-b-mp4").onclick = async () => {
  for (const p of Array.from(libSelected)) { try { await api("/api/library/convert", {path: p, preset: "mp4_smart", delete_source: false}); } catch (e) { notice(e.message); } }
  libSelected.clear(); await refreshLibrary();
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
if ($("lib-b-sub")) $("lib-b-sub").onclick = async () => {
  let engChoice = "auto", txChoice = "auto";
  try { engChoice = localStorage.getItem("uav_asr_engine") || "auto"; txChoice = localStorage.getItem("uav_tx_provider") || "auto"; } catch (_) {}
  for (const p of Array.from(libSelected)) { try { await api("/api/library/subtitle/generate", {path: p, mode: "th", asr_engine: engChoice, translator: txChoice}); } catch (e) { notice(e.message); } }
  libSelected.clear(); await refreshLibrary();
};
if ($("lib-b-cloud")) $("lib-b-cloud").onclick = async () => {
  const dest = ($("lib-b-dest") && $("lib-b-dest").value) || "gdrive";
  for (const p of Array.from(libSelected)) { try { await api("/api/library/export", {path: p, dest, include_subtitles: true}); } catch (e) { notice(e.message); } }
  libSelected.clear(); await refreshLibrary();
};
if ($("lib-b-del")) $("lib-b-del").onclick = async () => {
  const items = Array.from(libSelected);
  if (!items.length || !confirm("Delete " + items.length + " selected video(s) and their subtitles from the server?")) return;
  for (const p of items) { try { libData = await api("/api/library/delete", {path: p, include_sidecars: true}); } catch (e) { notice(e.message); } }
  libSelected.clear(); renderLibrary();
};
if ($("pp-b-all")) $("pp-b-all").onclick = () => { for (const it of ppItems) { if (it.kind !== "folder") ppSelected.add(it.id); } renderPikPak(); };
if ($("pp-b-clear")) $("pp-b-clear").onclick = () => { ppSelected.clear(); renderPikPak(); };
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
'''
