# UAV Downloader — Development Memory & Changelog

*Last updated: 2026-12-21 — prod runs `e5319bf` (pushed to `fork/master`): disk-floor hold, error mapping + redacting logger, reliable alerts, `scripts/verify.sh`, three web UI passes. Service boots in ~17 s (502 until then).*

## Current Deployment Status
- **Production VPS (`https://uav.teerapol-k.com`):** All features below are deployed, verified (`uav-downloader.service` `active`, HTTP 200), with `faster-whisper` (`large-v3-turbo`) and Lada `lada_mosaic_restoration_model_generic_v1.2_full.pth` installed.
- **Local Dev (`http://127.0.0.1:8765`):** Running latest code with `./download` and `./state`.
- **Tests:** `scripts/verify.sh` = syntax + `node --check` + web/UI-contract tests, **290 passed** (2026-12-22); full repository `pytest` **1,825 passed, 6 skipped, 0 failed** (2026-12-22). `test_chinese_reuses_existing_english_without_whisper` used to fail because it read the machine's real translation provider (`openai-compatible` → `uses_api=True`); it now pins a local profile, so `verify.sh --full` exits 0.

---

## Chronological Feature & Fix Log

### 1. AI Video Upscale, Converter & Cloud Pipeline
- Added `src/uav_downloader/web/converter.py` (`ConvertRunner`, `CloudExportRunner`) for Smart MP4 remux/transcode (`MKV/AVI/WMV/MOV/FLV → MP4 H.264+AAC`) and Google Drive (`rclone`) / PikPak cloud export with optional `delete_source` and `delete_after_export`.
- Expanded `VIDEO_EXTENSIONS` in `src/uav_downloader/web/library.py`.
- Chained full `PikPak Pull → Convert → Enhance → AI Subtitle → Cloud Export` workflow in `src/uav_downloader/web/pikpak.py`.
- Added in-browser HTTP `Range` (`206`) video streaming `/api/stream/<ticket>` with WebVTT subtitle conversion (`srt_to_vtt`).
- Added live VPS CPU/RAM/Disk metrics (`src/uav_downloader/web/metrics.py`).

### 2. Core Productivity & Operations Features
- **Webhook Notifications (`src/uav_downloader/web/notify.py`):** Discord, Telegram, generic HTTPS; blocks localhost/private IPs/redirects (`_NoRedirectHandler`), writes `notify.json` with `chmod 600`, redacts `telegram_bot_token` from error messages.
- **Activity History (`src/uav_downloader/web/history.py`):** Persistent bounded JSONL log (`GET /api/history`, `POST /api/history/clear`, History tab + CSV export).
- **Task Persistence (`src/uav_downloader/web/task_store.py`):** Auto-resumes interrupted subtitle jobs across server restarts.
- **Cancel Support:** Added clean subprocess termination + wait across `convert`, `subtitle`, `enhance`, `export`, and `pikpak` runners.
- **Batch Actions:** Multi-select in Library (Convert, Thai Sub, Cloud Export with destination picker, Delete) and PikPak.
- **Root-Jailed File Manager (`src/uav_downloader/web/filemanager.py`):** Browse, mkdir, rename/move, delete (unlinks symlinks directly), text editor (≤4 MiB), video player, upload/download.
- **Queue Reliability (`src/uav_downloader/web/queue.py`):**
  - `Clear finished` keeps `failed` and `interrupted` jobs (`CLEARABLE = {'completed', 'cancelled'}`).
  - Exponential-backoff Auto-Retry (`2m → 5m → 15m → 30m → 1h`, max 5 attempts, `UAV_AUTO_RETRY_DELAYS`, `Stop auto-retry` button).
  - 1-year browser token persistence (`AUTH_TTL_MS = 365 * 24 * 60 * 60 * 1000`).

### 3. AI Subtitles — Accuracy, Speed & Cloud APIs
- **Local ASR (`src/uav_downloader/subtitles/engine.py`):**
  - Installed `faster-whisper` + `large-v3-turbo` on VPS (`int8`, `beam_size=5`, `condition_on_previous_text=False`, `repetition_penalty=1.15`, `no_repeat_ngram_size=3`, Silero VAD, Japanese hallucination filter `is_whisper_hallucination()`, consecutive repeat cap ≤2).
  - Fixed `parse_srt()` to skip empty 2-line blocks emitted by `openai-whisper` CLI.
  - Persists `.ja.srt` checkpoint right after ASR so translation retries never repeat Whisper.
- **Groq Whisper Cloud ASR (`subtitles/engine.py`, `web/library.py`, `web/server.py`):**
  - `_run_groq_whisper()` splits audio into 15-min mono 64kbps MP3 chunks (~7.2 MB each, safely under 25 MB limit), calls `https://api.groq.com/openai/v1/audio/transcriptions` (`verbose_json`), offsets timestamps, filters hallucinations, retries transient `429`/`5xx` with cancel-aware `_sleep_with_cancel()`.
  - `GroqSettingsStore` persists key & model (`whisper-large-v3-turbo` / `whisper-large-v3`) in `state/groq_settings.json` (`chmod 600`, masked in responses).
- **AI Translation Providers (`subtitles/llm.py`, `subtitles/settings.py`, `web/library.py`):**
  - Added `'groq'` (`https://api.groq.com/openai/v1/chat/completions`, `llama-3.3-70b-versatile`, `qwen/qwen3-32b`, `llama-3.1-8b-instant`) and OpenAI (`gpt-4o-mini`, `gpt-4.1-mini`, `gpt-4o`) with spoken-Thai prompt tuning and live `JA → TH` 2-line preview + ETA.
  - `TranslationLlmStore` (`state/translation_llm.json`, `chmod 600`); Groq LLM automatically reuses the saved Groq API key.
  - Endpoints: `POST /api/library/subtitle/groq`, `POST /api/library/subtitle/translator`, and `asr_engine` + `translator` params on `POST /api/library/subtitle/generate`.

### 4. De-mosaic Studio & Interactive Watermark Removal (`web/enhance.py`, `web/server.py`, `web/ui.py`)
- **De-mosaic Studio (Lada):**
  - Added `demosaic_ultra` preset (`v4-accurate`, `--max-clip-length 300`, CRF 17, `--mp4-fast-start`, `--temporary-directory`).
  - Installed `lada_mosaic_restoration_model_generic_v1.2_full.pth` (275 MB, SHA-256 `8c52ccb5cbbf60aee0168467b2f787c8ea1c2e4f41a64d679a90b37cdc1dad3c`) on VPS `/home/deploy/lada/model_weights/`.
  - Added **Multi-Segment De-mosaic** (`segments` e.g. `12:00-25:00, 48:00-1:05:00`), **Deinterlace (`bwdif`) + 60→30fps (`fps=30`)** pre-processing, **Chunked Checkpoint / Resume** (`chunk_minutes` 5m/10m in hidden `.<stem>.dm_ckpt_<hash>/`), **Before/After split** (`hstack`), **Start/Duration**, **Grain (`TEXTURE_LEVELS`)**, and `--detect-face-mosaics`.
- **Interactive Drag-Select Watermark / Text Removal:**
  - `POST /api/library/frame` + `GET /api/frame/<ticket>` extracts JPEG preview frames (same-origin `'self'`, zero temp files on disk).
  - `remove_watermark` preset in `enhance.py` supports 1–8 normalized boxes with safe pixel clamping and 3 modes: `delogo` (smart inpaint), `blur` (`gblur` with dynamic box-safe sigma), and `solid` (`drawbox`), with `_run_ffmpeg_progress()` (daemon stderr drainer preventing 64 KB pipe deadlocks) and Preview 10s + Before/After split.

### 5. New Site Adapter: 123AV (`src/uav_downloader/sites/av123.py`)
- Supports `https://123av.com/.../v/<slug>` and `www.123av.com` (all language/dm prefixes).
- Extracts episode list from `player(JSON.parse('...'))` (handles escaped quotes `\'`), resolves embed `/stream?id=...` to HLS `.m3u8` with proper `Referer`/`Origin`, extracts title/cover/actresses strictly from `.watch__info` (no sidebar leakage), guards against SSRF (`_is_safe_public_https_url`), and raises `MirrorsBlockedError` on `403`/`429`/`503`.
- Registered in `sites/__init__.py` (`FEATURED_SITE_CLASSES`) and allowlisted in `web/queue.py`.
- Fixed `sites/base.py::_create_dest_folder()` to use `getattr(self, '_actresses', None)` (resolving `SiteSupJav` / `download_image` `AttributeError`).

### 6. macOS UX/UI Redesign (`src/uav_downloader/web/ui.py`)
- Wrapped app in a macOS Sonoma/Sequoia `.app-window` with sticky frosted 1-row titlebar (`Brand | Centered Segmented Tabs + live Downloads badge | Compact CPU/RAM/Disk pill | ⚙ Settings | Disconnect`).
- Unified **⚙ Settings** 3-card drawer (Groq API, AI Subtitle Translator, Webhook Alerts).
- Replaced 4-box wall of inputs per Library card with clean Finder rows (`▶ Play`, `✨ Studio`, `Download`, `Move`, `Delete`) + focused 5-tab **Action Studio** (`1. AI Subtitles` with 3 Smart Recipe cards, `2. De-mosaic & Upscale`, `3. Convert MP4`, `4. Cloud Backup`, `5. Remove Watermark` with pixel-accurate drag-select `<canvas>` + image cache + drag-safe polling pause).
- Removed all 14 HTML inline `style="..."` attributes so CSP `style-src 'self'` applies 100% of layout/spacing cleanly (verified visually in live browser across all tabs at 586px, 1280px, 1440px with 0 CSP errors and 0 overlaps).
- Added green toast notification + auto-clear `#urls` when clicking **Add to Queue**.

---

## Shipped 2026-12-15
- **Subtitle cue table editor** (Table / Raw toggle, click-to-seek, follow video, per-cue time/text edit, delete cue).
- **Library batch actions** polish: shared `runLibBatch` runner with progress, result summary, skip no-op items (already MP4 / already has TH sub), failed items stay selected.
- **Scheduled downloads:** `start_at` on jobs (UI: Now / +1h / +3h / +6h / At time), `Scheduled` badge, `POST /api/start-now`, persisted across restart (max 7 days ahead).
- Queue restart now restores all auto-pipeline settings (`subtitle_mode`, `auto_*`, `organize_by_actress`, `delete_after_export`), not just url/quality/workers/limit.
- **Watch Lists** (`web/watch.py`, `state/watch.json`): poll Jable/MissAV/SupJav/Hanime1 listing pages every 6/12/24h via each site's `*Browser.fetch_page`; first check = baseline only; new uploads → `queue.add_checked` (max 20/check, dup-skip, organize_by_actress); history kind `watch` + webhook notify. Each watch can also export its videos (`auto_export`, `delete_after_export`; one menu in the UI, default none). Videos the queue refuses or that exceed the 20 limit are not marked as seen, so the next check queues them (2026-12-26). API `GET /api/watch`, `POST /api/watch/{add,update,remove,toggle,check}`.
- **AI Subtitle Self-Test** (`web/healthcheck.py`, `state/health.json`): daily (first run 15 min after boot) ffmpeg→`_extract_audio`→`_load_wav_for_whisper`→faster-whisper on a 3s clip + Groq `/models` key check; skips while subtitle/heavy job runs; webhook alert on first failure + on recovery; Admin › Overview card with Run now. `UAV_HEALTHCHECK=0` disables. Fix for PyAV 19 `metadata_errors` TypeError: pass decoded float32 array to `model.transcribe`.
- **Rapidgator Premium** (`web/rapidgator.py`, `state/rapidgator.json` chmod 600): API v2 `user/login` → token (cached, re-login on 401) → `file/info` + `file/download`; `rapidgator.net|rg.to/file/<32hex>` accepted by `validate_job`, dispatched first in `run_download`; saves to `Rapidgator/<name>` via `.part` + HTTP Range resume; auto-subtitle for video exts. Admin › Network card (login/password typed by the user, masked). Free/CAPTCHA mode intentionally unsupported.
- Git: `origin` = upstream `Alos21750/UAV-Downloader` (read-only); push to `fork` = `TeeScape/UAV-Downloader`.

## Shipped 2026-12-16
- **Self-test** (`web/healthcheck.py`): + Google Drive (`rclone about`, fails at ≥95% full), PikPak login, Rapidgator premium login, Lada weights, State backup age.
- **Disk forecast** (`web/disk_forecast.py`, `state/disk_history.json`): 30-min samples, 24 h least-squares growth → webhook "Disk filling up fast" when full < `UAV_DISK_FORECAST_HOURS` (24); also runs threshold alert without a browser open. `/api/system` + `disk_growth_per_day`, `disk_full_in_hours`. `UAV_DISK_FORECAST=0` disables.
- **State backup** (`web/state_backup.py`): daily allowlisted tar.gz (no auth/API keys/webhook tokens; proxy fields blanked) → `gdrive:uav-state-backup/`, prune > 14 d. Admin card + `GET /api/backup/state`, `POST /api/backup/state/run`. `UAV_STATE_BACKUP=0` disables.
- **Tasks tab** (`web/tasks.py` `TaskBoard`): one view over subtitle/convert/enhance/export/PikPak queues; Top/Up/Down/Remove by object id, Clear queue, Stop all. `GET /api/tasks`, `POST /api/tasks/action`. No pause yet. Deployed 23:41 (`a9a202e`).
- **Library grid**: `code` (`video_code()`), cover next to video (copies fall back to original), `GET /api/cover/<12h key>/<hmac id>` for `<img>`; List/Grid toggle (localStorage), compact code search (`atid188`).

## Disk cleanup (resolved 2026-12-17)
- Was: prod `/` 94% (273/290 GB), `downloads/Actress ranking DEC 2026/` 104 GB, queue halted.
- Moved that folder to `gdrive:converted/Actress ranking DEC 2026` with `rclone move` (transient unit `uav-drive-move`, `--min-age 10m`, excludes `uav-*/**` `*.part` `.*`; no `--delete-empty-src-dirs` so the downloader keeps using it). Run 1: 178.8 GiB, run 2: 27.0 GiB, 0 errors. Logs `/home/deploy/uav-downloader/drive-move-1.log` + `drive-move.log`.
- Now: `/` **67% used (194/290 GB, 97 GB free)**; folder has 176 MB left (480 small/temp files). Queue kept downloading during the move.

## Shipped 2026-12-18 → 2026-12-21
- **Router split** (`web/routes_core.py`, `routes_library.py`, `routes_admin.py`, `routes_files.py`, `routes_get.py`): POST/GET handlers moved out of `server.py` into per-area tables (`POST_ROUTES`, `GET_ROUTES`, handlers `(req, data, ctx)`). Ticket GETs (`/api/cover/`, `/api/frame/`, `/api/stream/`, `/api/dl/`) stay inline in `server.py`.
- **Disk floor** (`b04485a`): next pending job is held while free space on the download root is under `UAV_DISK_FLOOR_GB` (default 10, `0` disables); re-checks every 60 s and resumes on its own, queue is not halted. `snapshot()` reports `disk_wait`; Downloads tab shows a banner; one `disk_hold` alert per hold.
- **Error mapping + logger** (`f835974`, `web/errors.py`): `redact()` masks auth headers, URL credentials, secret query params, provider keys and webhook tokens; `map_exception()` keeps existing statuses and turns anything unexpected into JSON 500 `Internal error (ref xxxx)` (GET too). One redacting stderr handler (`UAV_LOG_LEVEL`, default INFO).
- **Reliable alerts** (`ae4565c`): webhooks retry network errors/timeouts/408/429/5xx (2 s, 10 s); delivery health shown in the Alerts card; `queue_halted` alert once per halt; `web/restarts.py` sends one `restart_loop` alert when the service starts 4 times in 10 minutes.
- **`scripts/verify.sh`** (`a09c82b`) + **`tests/test_web_ui_contract.py`**: enforces the CSP/DOM rules (no inline style, no `data:`/`blob:` images, no `innerHTML`/`eval(`, no query strings on assets, unique ids, every `/api/...` path in `app.js` has a server route, no emoji in the UI, every icon used is defined).
- **UI pass 1** (`a09c82b`): visible focus ring, one clear sign-in/expired-session message, polling pauses while the tab is hidden, Settings opens the AI section, failed jobs show the reason instead of an empty progress bar.
- **UI pass 2** (`9817f47`): downloads stream through a short-lived ticket (`POST /api/library/download-ticket`, `/api/files/download-ticket` → `GET /api/dl/<ticket>`, 6 h, regular files only; videos/subtitles for Library) so the browser no longer buffers a whole video; Library rows keep Play/Studio/→MP4 and move the rest into a "More" menu; phone layout (wrapping tabs, 44 px targets); `api()` maps non-JSON replies to "Server error (status)"; one click at a time on Studio buttons (`guardBusy`); text colours pass 4.5:1 in light and dark; `aria-label` on controls.
- **UI pass 3** (`e5319bf`): emoji → inline SVG (`icon()` / `iconBtn()` in `js/core.js`, built with `createElementNS`); Library filter row wraps; recipe cards no longer clip; Tasks view collapses idle lanes into one card; subtitle editor confirms before discarding unsaved edits (+ `beforeunload`); watermark zones have numeric X/Y/W/H fields and an "Add zone" button; Library search debounced and polls that return unchanged data skip the re-render; consistent form labels; CSS for unused classes removed.
- **Gotcha:** the web server reads `app.css` and `js/*.js` once at start-up, so restart it after editing static files when previewing locally.
- **CSS dedup** (`b9634e6`): identical badge/tab/segment rules merged in `app.css` (computed styles unchanged).
- **JS split** (2026-12-22): `static/app.js` → 13 scripts in `static/js/` (see AGENTS.md section 2.3 for the load-order rule). Checked by simulating the load of the old single file vs the new modules in a stubbed DOM (same 124 handler/listener assignments, same 131 globals, no load-time error), `verify.sh` (290 passed), and a real browser pass (login, every tab, Studio, subtitle editor).
- **Subtitle fixes** (2026-12-23, found in the prod history): (1) choosing **Groq** as translator failed every job with "Unsupported translation provider" because `_translation_api_endpoint()` in `engine.py` lacked `groq` (`llm.py` had it); a test now compares both for every provider. (2) Long Thai file names (3 bytes per character) failed with `Errno 36` after recognition: temporary files now use a fixed short prefix, the provenance file falls back to `.uav-<hash>.uav-subtitles.json`, and a name with no room even for `.ja.srt` is rejected before recognition starts. The hashed file does not follow a rename; the tracks are then treated as manual.
- **Thai translator preflight** (2026-12-23): Thai needs OpenAI/Groq, but jobs without one were accepted and failed only after recognition. `POST /api/library/subtitle/generate` now returns 400 with a hint (`require_translator()` in `web/library.py`), and the engine stops before recognition for the download/PikPak/convert pipelines (they still queue, so their export step runs). Studio: the local recipe switches Thai to Japanese, and the translator defaults to Groq when Groq is the ASR, a Groq key is saved and no translator is set.
- **Subtitle failure no longer fails the download** (2026-12-23): a download with auto subtitles that failed only at the subtitle step was marked failed, auto-retried up to 5 times and never reached auto enhance/export. It is now `completed` with a `Subtitles failed: …` line on the card, a `subtitle` history record and a webhook; `delete_after_export` is off for that run so subtitles can still be made locally. Auto mux/burn-in (and its export) is skipped, so a leftover `.ja.srt` is never burned in. Subtitle errors are no longer auto-retried; press Retry (the existing video is not downloaded again). The card line is lost on restart; History keeps it.
- **Thai refused at intake without an LLM translator** (2026-12-23): Add to Queue, Auto-watch (new watch, or changing one to Thai) and PikPak pull return 400 instead of downloading first and warning afterwards. Existing Thai watches stay editable and keep queueing (their videos complete with the warning); PikPak → Drive direct copy is unaffected.
- **Stale download caches and backup retry** (2026-12-25): Clean Temp Files ignored `.uav-hls-*` segment caches of abandoned downloads (178 MB on prod since 2026-12-07); it now removes those untouched for 3 days and leaves newer ones, including their `.part` files, because a retry resumes from them. A failed State backup is retried after 30 min and 2 h instead of 24 h later (seen in prod: one Drive timeout cost a day).
- **Batch cloud export can free local disk** (2026-12-26): the Library batch bar has "Delete local after upload" (off by default, asks with the total size, resets after each run); before, clean-up after export existed only one video at a time. Auto-clean now keeps a file that another running or queued task still names (`TaskBoard.uses`), so exporting beside a queued subtitle job no longer deletes its input. Export history rows carry the size.
- **Cloud export takes the cover and info file too** (2026-12-26): export sent only the video and subtitles, so "delete local after upload" left orphan `.jpg` / `.info.json` files behind and the cloud copy had no cover. They are now uploaded with the video and removed with it; a same-stem sibling video still keeps them all.
- **Videos already on Google Drive are flagged as duplicates** (2026-12-26): the check only saw the queue and local disk, so a film moved to Drive was downloaded again. `web/cloud_index.py` lists the export folder every 6 h into `state/cloud_index.json` and each finished export is added at once; matching is by video code, with the uncensored release counted as a separate video. The Queue tab asks "Download again?" (`allow_cloud: true` on `POST /api/queue`); watch lists skip silently. FC2-PPV codes are now recognised for local duplicates too. `UAV_CLOUD_INDEX=0` disables.
- **Add form remembers its settings (2026-12-26):** quality, subtitles, workers, speed limit and the Auto-Pipeline choices are kept per browser in `localStorage` `uav_download_form` (`queue.js`); the start time is not. The choices inside the closed panel are shown as chips under it (`#pipeline-note`). Before this the form reset on every load, so "Auto cloud export" silently went back to None. Tests: `tests/test_web_download_form.py`.
- **Background queues survive a restart** (2026-12-26): convert, enhance, PikPak pull and cloud export queues lived in memory only, so a restart silently dropped them, and a subtitle job lost its "then export" step. All five runners now share `ResumableRunner` (`web/runner_pause.py`): running + queued tasks are saved in `state/tasks.json` and resumed at startup (paused lanes stay paused, previews are not kept). Pipeline steps are `ExportStep` objects instead of closures so they can be saved. systemd kills ffmpeg/rclone together with the app, so on SIGTERM the runners are told first (`server.on_stopping`) and do not log that task as failed. A task that was running during 3 crashes (not planned restarts) is dropped with a History row. An interrupted task starts from the beginning, except chunked de-mosaic, which has its own checkpoints.
- **Download history names and sizes** (2026-12-26): finished downloads were logged as a bare URL with size 0, so nobody could see which files filled the disk (prod went 78% → 92% in a day, 24 films, 34 GiB). History now records the saved file and its size, with the source URL in the detail; failed and cancelled rows still show the URL. Older rows are not rewritten.
- **Auto enhance and Auto mux run together** (2026-12-26): the mux was silently skipped when both were chosen. Order is now enhance → mux → export (`MuxStep` in `web/runner_pause.py`, saved with the enhance queue). Failed subtitles stop the chain after the enhance, and a next step that cannot start (e.g. mux without an `.srt`) sends a `failed` alert. With "delete after upload" the enhanced file and its subtitles are removed too, once the export succeeded (`also_delete`). The Add form asks before queueing a mux while Subtitles is None.
- **Spectrum 2 redesign** (2026-12-27): replaces the macOS window look. `static/app.css` rewritten on Spectrum tokens (`static/tokens.css`, generated by `scripts/build_ui_tokens.py`), self-hosted Source Sans 3 + Noto Sans Thai at `/fonts/*.woff2`, side navigation, Downloads in two columns with step chips per job, one Studio panel beside the Library list that survives list refreshes, batch actions in a floating bar. No option was removed. Contract tests check that every token and font the CSS names exists.
- **ASR accuracy benchmark** (2026-12-25): `scripts/bench_asr.py SAMPLES_DIR` scores Japanese ASR (CER) through the app's own recognisers against `clip.ref.txt`/`clip.ref.srt`; `scripts/make_asr_samples.py OUT_DIR` builds a synthetic set (macOS `say`). First run on the VPS with `large-v3-turbo`, synthetic voice only: 6.2% overall (dialogue 0/3.1/5.5% clean/noisy/faint, repeated words 0/20/16%), nothing invented on 20 s of noise. Turning off `no_repeat_ngram_size`/`repetition_penalty` gave 9.8% vs 12.0% on 225 characters of repeated words: too small to change the setting. Real film audio is still unmeasured.
- **Not done / open:** a console 400 appears when opening the PikPak tab on a server without the PikPak CLI (`POST /api/pikpak/ls` -> "PikPak CLI is not installed on this server"); that may be the prod 400 seen earlier, not confirmed on prod. Prod UI after login not re-checked since pass 3 (needs the admin password). `renderLibrary` is still one ~860-line function.

## Backlog (planned 2026-12-16)
- **Phase 1 — Ops:** extend Self-test to rclone/Drive token, PikPak login, Rapidgator token, Lada weights, ffmpeg · disk-growth forecast alert · daily `state/` backup to Drive (skip/encrypt secret files).
- **Phase 2 — Features:** unified Tasks view (convert/enhance/subtitle/export, reorder/pause) · Library search by code/actress + cover grid + tags · Watch Lists per actress + keyword/duration filter · JA→TH glossary for names + search inside subtitles · retention: delete local after N days once backed up to Drive.
- **Phase 3 — Tech debt:** ~~split `static/app.js`~~ (done 2026-12-22, 13 modules in `static/js/`; `renderLibrary` is still one ~860-line function in `library.js`) · ~~split `server.py` router~~ (done 2026-12-18/21) · more tests for `filemanager`, `task_store`, `rapidgator`, `healthcheck`.
