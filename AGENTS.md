# UAV Downloader — Project Memory & Agent Guidelines

This workspace is **UAV Downloader Web** (Apache-2.0, Python 3.12), customized for full-lifecycle video downloading, conversion, AI subtitles, de-mosaic/upscale, interactive watermark removal, and cloud backup (PikPak & Google Drive).

For the full chronological development log and module inventory, see [docs/MEMORY.md](docs/MEMORY.md).

## 1. Environments & Deployment

- **Workspace:** `/Users/teerapolkittikanjanaruk/Antigravity/uvadownloader` (venv: `.venv/bin/python`)
- **Local Dev Server:** `http://127.0.0.1:8765`
  ```bash
  UAV_WEB_TOKEN=uav-local-dev-token-1234567890abcdef1234 UAV_WEB_HOST=127.0.0.1 UAV_WEB_PORT=8765 DOWNLOAD_DIR=./download UAV_WEB_STATE_DIR=./state .venv/bin/python -m uav_downloader.web
  ```
- **Production VPS:** `https://uav.teerapol-k.com` (`217.216.111.91`, SSH `root@217.216.111.91` via `~/.ssh/id_ed25519`)
  - App dir: `/home/deploy/uav-downloader/app`
  - Venv: `/home/deploy/uav-downloader/.venv` (`faster-whisper` installed; `.env` sets `UAV_WHISPER_MODEL=large-v3-turbo`)
  - Lada weights dir: `/home/deploy/lada/model_weights/` (includes `v4_accurate.pt`, `v4_fast.pt`, `generic_v1.2.pth`, and **`generic_v1.2_full.pth`** 275 MB SHA-256 verified)
  - Service: `uav-downloader.service` (`User=deploy`, binds `127.0.0.1:8365` behind Nginx)
  - Full deploy commands: see [docs/DEPLOY.md](docs/DEPLOY.md)

## 2. Hard Rules & Security Invariants

1. **NEVER print production secrets** (admin password, `UAV_WEB_TOKEN` from `/home/deploy/uav-downloader/.env`, user Groq/OpenAI/Telegram keys) in chat or commit them to git.
2. **ALWAYS check VPS for active jobs before deploying/restarting `uav-downloader.service`:** check BOTH subprocesses (`lada|ffmpeg|ffprobe|whisper|rclone|pikpak`) AND `GET /api/system` (`active_tasks`) + `GET /api/queue` using `-H "Host: uav.teerapol-k.com"` (because `faster-whisper` runs in-process inside `uav_downloader.web`). Auth is **HTTP Basic** (`state/auth.json` exists on prod, so the legacy Bearer `UAV_WEB_TOKEN` is retired and returns 401). The admin password is only stored hashed, so the user types it locally; it is piped over SSH stdin and never echoed:
   ```bash
   read -rs "UAV_PW?Admin password: "; echo; printf '%s' "$UAV_PW" | ssh -i ~/.ssh/id_ed25519 root@217.216.111.91 'P=$(cat); pgrep -af "lada|ffmpeg|ffprobe|whisper|rclone|pikpak" | grep -v pgrep | grep -vE "/convertor/|/hifi/"; for e in system queue; do curl -s -u "admin:$P" -H "Host: uav.teerapol-k.com" http://127.0.0.1:8365/api/$e | python3 -c "import sys,json;d=json.load(sys.stdin);print(\"AUTH FAILED:\",d[\"error\"]) if \"error\" in d else print(\"active_tasks\",d[\"active_tasks\"]) if \"active_tasks\" in d else print(\"busy jobs\",[j.get(\"status\") for j in d.get(\"jobs\",[]) if j.get(\"status\") in (\"running\",\"queued\")])"; done'; unset UAV_PW
   ```
   (zsh syntax; in bash use `read -rsp "Admin password: " UAV_PW`.) Forgot the password → set `UAV_WEB_PASSWORD` + `UAV_WEB_RESET_AUTH=1` in `.env`, restart once, then remove `UAV_WEB_RESET_AUTH`.
3. **Strict Web UI & CSP Invariants (`src/uav_downloader/web/ui.py`):**
   - `Content-Security-Policy` enforces `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'` — **NEVER use inline `style="..."` attributes in HTML** (CSP silently blocks them!), **NEVER use `data:` or `blob:` URLs for `<img>`**, and **NEVER use `innerHTML` or `eval(`**.
   - **NEVER add `?` or `#` query strings** to `/app.css` or any `/js/*.js` (`server.py` rejects `?`/`#` in paths; they send `Cache-Control: no-cache` + `ETag`, so a new deploy shows at once).
   - **The UI script is 13 classic scripts in `src/uav_downloader/web/static/js/`** (`core system tasks admin queue player library subtitles watch files history pikpak session`) sharing one global scope. Load order lives in `ui.JS_ORDER` and must match the `<script defer>` tags in `index.html` (`core` first, `session` last because it auto-connects on load). Load-time statements may only reference functions declared in the same or an earlier module; `ui.JS` is all modules joined, which is what the contract tests and DOM harness inspect.
   - Preserve `AUTH_TTL_MS = 365 * 24 * 60 * 60 * 1000` (1-year browser token persistence), English-only UI (no language switcher), no footer, **Spectrum 2** look (spec: `~/Claude/ad-design-system/SPECTRUM-WEB-DESIGN.md`): only `--swc-*` tokens for colour, one blue (accent) button per view, selected = dark grey, dark mode follows the system.
   - `/app.css` is served as `static/tokens.css` + `static/app.css`. `tokens.css` is generated: after using a new `--swc-*` token run `python3 scripts/build_ui_tokens.py`, never edit it by hand. Fonts are self-hosted at `/fonts/*.woff2` (`ui.FONT_FILES`).
   - Guard all optional DOM IDs with `if ($("..."))` and keep queue DOM rendering (`render()`, `#jobs`, `.job`, `details`, `summary`) compatible with `tests/web_ui_dom_harness.cjs`.
4. **Secret files in `state/`** (`groq_settings.json`, `translation_llm.json`, `notify.json`) must always be written atomically with `chmod 600` on POSIX and masked in API responses.
5. **Communication:** Respond concisely in **Thai** with clickable `file://` links; escape literal `$` as `\$` in prose.

## 3. Verification Commands

Run before every deploy:
```bash
scripts/verify.sh          # Python syntax, node --check on the served JS, web + UI contract tests
scripts/verify.sh --full   # then the whole suite
```
`tests/test_web_ui_contract.py` enforces the CSP/DOM rules in section 2.3 and that every `/api/...` path in `js/*.js` has a server route and that `index.html` loads the modules in `JS_ORDER`.
Full repository suite (as of 2026-12-22): **1,825 passed**, 6 skipped, 0 failures (`verify.sh --full` exits 0). `scripts/verify.sh` alone runs **290** tests.

## 4. Key Architecture Summary

- **Site Adapters (`src/uav_downloader/sites/`):** `jabletv.py`, `missav.py`, `av123.py` (`123av.com` with `/stream?id=...` extraction & SSRF guard), `supjav.py`, `hanime1.py`, `huangguo.py`, `xhamster.py` (asks as an older Edge to get H.264/TS; Chrome is given AV1 in fMP4, which `base.py` cannot join). Registered in `sites/__init__.py` (`FEATURED_SITE_CLASSES`) and allowlisted in `web/queue.py`.
- **Download Queue (`web/queue.py`):** Exponential-backoff Auto-Retry on failed downloads (`2m → 5m → 15m → 30m → 1h`, max 5, `UAV_AUTO_RETRY_DELAYS`), `Clear finished` preserves `failed`/`interrupted` jobs.
- **AI Subtitles (`subtitles/engine.py`, `llm.py`, `web/library.py`):**
  - ASR engines: local `faster-whisper` (`large-v3-turbo`, `int8`, Silero VAD, JA hallucination filter) + **Groq Whisper API** (`whisper-large-v3-turbo` / `whisper-large-v3`, auto 15-min MP3 chunking, live ETA).
  - Translators: local + **OpenAI (`gpt-4o-mini` / `gpt-4.1-mini` / `gpt-4o`)** + **Groq LLM (`llama-3.3-70b-versatile` / `qwen/qwen3-32b`)** with live JA→TH preview & `.ja.srt` checkpointing + restart auto-resume via `TaskStore`.
- **De-mosaic, AI Upscale & Watermark Removal (`web/enhance.py`, `web/server.py`):**
  - **De-mosaic Studio (Lada):** `demosaic_ultra` (clip 300, CRF 17, auto-picks `v1.2_full.pth`), Multi-Segment (`segments`), Deinterlace (`bwdif`) + `60→30fps`, Chunked Checkpoint/Resume (`.<stem>.dm_ckpt_<hash>/`), Before/After split, Preview 10s.
  - **AI Upscale:** Real-ESRGAN + GFPGAN Cinema 1080p/4K presets via Convertor OpenVINO runtime.
  - **Interactive Watermark / Text Removal (`remove_watermark`):** `POST /api/library/frame` + `GET /api/frame/<ticket>` → drag 1–8 zones on pixel-accurate `<canvas>` → FFmpeg `delogo` (smart inpaint) / `gblur` (dynamic sigma) / `drawbox` (solid cover), with live progress & Preview 10s.
- **Converter, PikPak & Cloud Export (`web/converter.py`, `web/pikpak.py`):** Full `PikPak → Smart MP4 Convert → Enhance → AI Subtitle → Google Drive / PikPak Export` pipeline + auto-clean local after export.
- **Android app (`android/`):** WebView app for the live site; build and signing in [docs/ANDROID.md](docs/ANDROID.md). Renaming an id it uses breaks it (`tests/test_android_app.py`).
- **File Manager, Streaming, Alerts, History (`web/filemanager.py`, `notify.py`, `history.py`, `metrics.py`):** Root-jailed File Manager, HTTP `Range` video player with WebVTT subtitles, CPU/RAM/Disk gauge, Discord/Telegram/HTTPS webhooks (no-redirect SSRF guard, token redaction), bounded JSONL History log + CSV export.
- **UI (`web/ui.py`):** Spectrum 2 frame with a left side navigation (a swipeable row on phones), CPU/RAM/Disk gauges in the header, **Settings** (opens Admin), Library list/grid with one 5-tab **Studio** panel beside the list (`#lib-studio`: Subtitles with 3 Smart Recipes, Enhance, Convert, Cloud, Watermark; full screen on phones), and Add-to-Queue toast notifications.
