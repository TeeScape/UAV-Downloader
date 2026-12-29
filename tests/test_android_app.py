"""The Android app drives the page by element ids; keep both sides in step."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'android/app/src/main'
STATIC = ROOT / 'src/uav_downloader/web/static'
SCRIPTS = (APP / 'java/com/teerapolk/uavdownloader/PageScripts.kt').read_text(encoding='utf-8')


def test_ids_used_by_the_app_are_in_the_page():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    ids = set(re.findall(r"(?:getElementById|\bid)\('([a-z-]+)'\)", SCRIPTS))
    players = re.search(r"players = \[(.*?)\]", SCRIPTS).group(1)
    for player in re.findall(r"'([a-z-]+)'", players):
        ids |= {player, player + '-close'}
    assert {'urls', 'tab-downloads', 'lib-studio', 'lib-player-close', 'fm-player-close'} <= ids
    missing = [i for i in sorted(ids) if f'id="{i}"' not in html]
    assert not missing


def test_other_hooks_used_by_the_app_are_in_the_page():
    js = '\n'.join(p.read_text(encoding='utf-8') for p in (STATIC / 'js').glob('*.js'))
    assert '"Close Studio"' in js and 'Close Studio' in SCRIPTS
    assert 'row-more' in js and '.row-more[open]' in SCRIPTS
    assert 'URL.createObjectURL(' in js


def test_release_app_only_talks_https():
    gradle = (ROOT / 'android/app/build.gradle.kts').read_text(encoding='utf-8')
    default = gradle.split('buildTypes')[0]
    assert '\\"https://uav.teerapol-k.com\\"' in default
    config = (APP / 'res/xml/network_security_config.xml').read_text(encoding='utf-8')
    assert 'cleartextTrafficPermitted="false"' in config and 'cleartextTrafficPermitted="true"' not in config
    assert 'android:allowBackup="false"' in (APP / 'AndroidManifest.xml').read_text(encoding='utf-8')
