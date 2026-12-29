"""The Add form remembers its settings and shows the ones hidden in the closed panel."""
import json
import shutil
import subprocess

import pytest

from uav_downloader.web import ui

HARNESS = r"""
const vm = require('node:vm'), assert = require('node:assert/strict');
const {source, saved, broken} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const SELECTS = {resolution: ['highest', '1080', '720'], subtitle_mode: ['none', 'th'], auto_enhance: ['none', 'demosaic_hq'],
  auto_mux: ['none', 'softsub'], auto_export: ['none', 'gdrive', 'pikpak', 'both']};
const els = new Map(), store = new Map(saved === null ? [] : [['uav_download_form', saved]]);
const make = () => ({value: '', children: [], checkValidity: () => true, dataset: {}, append() {}, addEventListener() {}, setAttribute() {}, querySelectorAll: () => [], replaceChildren(...n) { this.children = n; }});
for (const [id, values] of Object.entries(SELECTS)) {
  let i = 0; const el = make();
  el.options = values.map(v => ({textContent: 'label ' + v}));
  Object.defineProperty(el, 'value', {get: () => i < 0 ? '' : values[i], set: v => { i = values.indexOf(v); }});
  Object.defineProperty(el, 'selectedIndex', {get: () => i});
  els.set(id, el);
}
for (const id of ['organize_by_actress', 'delete_after_export']) els.set(id, {...make(), type: 'checkbox', checked: id[0] === 'o'});
for (const [id, v, min, max] of [['workers', '4', 1, 16], ['limit', '0', 0, 1024]]) {
  const el = make(); el.value = v; el.checkValidity = () => el.value >= min && el.value <= max; els.set(id, el);
}
const document = {body: make(), activeElement: null, documentElement: {}, querySelectorAll: () => [], createElement: make,
  createDocumentFragment: make, getElementById(id) { if (!els.has(id)) els.set(id, make()); return els.get(id); }};
const fail = () => { throw new Error('blocked'); };
const ctx = {document, console, setTimeout: () => 0, clearTimeout() {}, confirm: () => false, fetch: () => Promise.reject(new Error('offline')),
  localStorage: broken ? {getItem: fail, setItem: fail, removeItem: fail}
    : {getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k)}};
vm.createContext(ctx); vm.runInContext(source, ctx);
const read = () => ({values: Object.fromEntries([...Object.keys(SELECTS), 'workers', 'limit'].map(k => [k, els.get(k).value])),
  del: els.get('delete_after_export').checked, organize: els.get('organize_by_actress').checked,
  hidden: els.get('pipeline-note').hidden, folder: document.getElementById('export_folder').textContent, folderHidden: document.getElementById('export_folder_wrap').hidden,
  chips: els.get('pipeline-note').children.slice(1).map(c => c.textContent)});
const first = read();
els.get('auto_export').value = 'gdrive'; els.get('auto_export').onchange();
els.get('delete_after_export').checked = true; els.get('delete_after_export').onchange();
els.get('workers').value = '99'; els.get('workers').onchange();
// Press Add with each choice; "asked" is the question, "sent" whether the job went to the server.
const add = async (sub, mux, exp, answer) => {
  let asked = null, sent = false;
  ctx.confirm = text => { asked = text; return answer; };
  ctx.fetch = (_, o) => { sent = true; if (o && o.body) report.body = JSON.parse(o.body); return Promise.reject(new Error('offline')); };
  els.get('workers').value = '4'; document.getElementById('urls').value = 'https://jable.tv/videos/abc-123/';
  els.get('subtitle_mode').value = sub; els.get('auto_mux').value = mux; els.get('auto_export').value = exp;
  await els.get('add').onclick();
  return {asked, sent};
};
const report = {first, after: read(), stored: store.get('uav_download_form') || null};
(async () => {
  report.add = {refused: await add('none', 'softsub', 'gdrive', false), accepted: await add('none', 'softsub', 'none', true),
    with_subtitles: await add('th', 'softsub', 'gdrive', false), no_mux: await add('none', 'none', 'gdrive', false)};
  console.log(JSON.stringify(report));
})();
"""


def _run(saved=None, broken=False):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    raw = saved if saved is None or isinstance(saved, str) else json.dumps(saved)
    done = subprocess.run([node, '-e', HARNESS], input=json.dumps({'source': ui.JS, 'saved': raw, 'broken': broken}),
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_first_visit_keeps_the_defaults_and_shows_no_note():
    first = _run()['first']
    assert first['values'] == {'resolution': 'highest', 'subtitle_mode': 'none', 'auto_enhance': 'none', 'auto_mux': 'none',
                               'auto_export': 'none', 'workers': '4', 'limit': '0'}
    assert first['hidden'] is True and first['organize'] is True and first['del'] is False


def test_a_change_is_saved_and_restored_on_the_next_visit():
    out = _run()
    assert out['after']['chips'] == ['Export: label gdrive', 'Delete local copy after export']
    assert 'workers' not in json.loads(out['stored'])  # 99 is out of range
    again = _run(out['stored'])['first']
    assert again['values']['auto_export'] == 'gdrive' and again['del'] is True and again['values']['workers'] == '4'
    assert again['hidden'] is False


def test_hidden_speed_limit_is_shown_and_delete_needs_an_export():
    first = _run({'limit': '2.5', 'delete_after_export': True})['first']
    assert first['chips'] == ['Limit: 2.5 MiB/s']


@pytest.mark.parametrize('saved', ['not json', '[]', '3', {'auto_export': 'dropbox', 'workers': '99', 'delete_after_export': 'yes'}])
def test_unusable_saved_settings_fall_back_to_the_defaults(saved):
    first = _run(saved)['first']
    assert first['values']['auto_export'] == 'none' and first['values']['workers'] == '4' and first['del'] is False


def test_the_drive_folder_is_kept_shown_and_sent_with_the_job():
    out = _run({'auto_export': 'gdrive', 'export_folder': '{1AbCdEfGhIjK}/Movies//New'})
    assert out['first']['folder'] == 'Movies/New' and out['first']['folderHidden'] is False
    assert out['first']['chips'] == ['Export: label gdrive: Movies/New']
    assert json.loads(out['stored'])['export_folder'] == '{1AbCdEfGhIjK}/Movies//New'
    assert out['body']['jobs'][0]['export_folder'] == '{1AbCdEfGhIjK}/Movies//New'


def test_the_drive_folder_is_left_out_when_drive_is_not_chosen():
    first = _run({'auto_export': 'pikpak', 'export_folder': '/Movies'})['first']
    assert first['folderHidden'] is True and first['chips'] == ['Export: label pikpak']
    assert _run()['first']['folder'] == 'Default folder'


def test_blocked_browser_storage_does_not_break_the_form():
    assert _run(broken=True)['after']['chips'][0] == 'Export: label gdrive'


def test_a_mux_without_subtitles_asks_before_adding():
    add = _run()['add']
    assert add['refused']['sent'] is False and 'will not be sent to the cloud' in add['refused']['asked']
    assert add['accepted']['sent'] is True and 'cloud' not in add['accepted']['asked']
    for case in ('with_subtitles', 'no_mux'):
        assert add[case] == {'asked': None, 'sent': True}
