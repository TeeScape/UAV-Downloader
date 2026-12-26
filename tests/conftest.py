"""Test bootstrap for the repository's src layout."""

from pathlib import Path
import sys


SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import os

# Keep queue tests independent of the free space on the machine running them; the disk
# floor itself is covered with an injected free_space() in test_web_queue_disk_floor.py.
os.environ.setdefault("UAV_DISK_FLOOR_GB", "0")
# Test servers must never list a real Google Drive in the background.
os.environ.setdefault("UAV_CLOUD_INDEX", "0")
