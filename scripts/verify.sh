#!/usr/bin/env bash
# Pre-deploy checks for UAV Downloader Web. Exit code 0 only when everything passes.
#
#   scripts/verify.sh          syntax + JS check + web/UI contract tests (fast, ~30 s)
#   scripts/verify.sh --full   the above, then the whole test suite
set -euo pipefail

cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
FULL=0
case "${1:-}" in
  --full) FULL=1 ;;
  '') ;;
  *) echo "usage: scripts/verify.sh [--full]" >&2; exit 2 ;;
esac

[ -x "$PY" ] || { echo "verify: $PY not found (create the venv or set PY=...)" >&2; exit 2; }
command -v node >/dev/null || { echo "verify: node is required for the JS syntax check" >&2; exit 2; }

step() { printf '\n== %s\n' "$*"; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

step "Python syntax (src/uav_downloader/web)"
"$PY" -m compileall -q src/uav_downloader/web

step "Served JavaScript parses (node --check, each module and the joined bundle)"
"$PY" - "$TMP" <<'PYEOF'
import sys
from pathlib import Path
from uav_downloader.web import ui
tmp = Path(sys.argv[1])
for path, text in ui.JS_FILES.items():
    (tmp / Path(path).name).write_text(text, encoding='utf-8')
(tmp / 'bundle.js').write_text(ui.JS, encoding='utf-8')
PYEOF
for f in "$TMP"/*.js; do node --check "$f"; done

step "Web, UI contract, 123av and Thai subtitle tests"
"$PY" -m pytest -q -p no:cacheprovider \
  tests/test_web_*.py tests/test_site_123av.py tests/test_subtitles_thai.py

if [ "$FULL" = 1 ]; then
  step "Full test suite"
  "$PY" -m pytest -q -p no:cacheprovider
fi

printf '\nverify: OK\n'
