"""Execute the real UI JS: polling must preserve local reading/focus state."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from uav_downloader.web.queue import QueueManager
from uav_downloader.web.ui import JS


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is required for the offline JS DOM harness')
@pytest.mark.parametrize('scenario', [
    'logs', 'button-focus', 'summary-focus', 'outside-focus', 'reorder', 'changed-action',
    'unchanged-snapshot', 'reset-snapshot', 'session-races',
])
def test_actual_queue_render_preserves_reader_state_without_mutation(scenario):
    _run_harness(scenario)


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is required for the offline JS DOM harness')
def test_the_subtitle_step_is_shown_while_subtitles_are_made(tmp_path):
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    try:
        job = {'logs': []}
        q._progress(job, 40, 100, 0, 'subtitle')  # what the server really sends to the page
    finally:
        q.close()
    _run_harness('subtitle-step', unit=job['unit'])


def _run_harness(scenario, **extra):
    harness = Path(__file__).with_name('web_ui_dom_harness.cjs')
    result = subprocess.run(
        [shutil.which('node'), str(harness)],
        input=json.dumps({'source': JS, 'scenario': scenario, **extra}),
        text=True, encoding='utf-8', capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'PASS ' + scenario
