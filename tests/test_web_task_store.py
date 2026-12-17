import json

from uav_downloader.web.task_store import TaskStore


def test_roundtrip_and_pop(tmp_path):
    s = TaskStore(tmp_path)
    s.set_jobs('subtitle', [{'path': 'a.mp4'}, {'path': 'ข.mp4'}])
    s.set_jobs('convert', [{'path': 'c.mkv'}])
    s2 = TaskStore(tmp_path)                                # reload from disk
    assert s2.snapshot() == {'subtitle': [{'path': 'a.mp4'}, {'path': 'ข.mp4'}], 'convert': [{'path': 'c.mkv'}]}
    assert 'ข.mp4' in (tmp_path / 'tasks.json').read_text(encoding='utf-8')
    assert s2.pop_all('subtitle') == [{'path': 'a.mp4'}, {'path': 'ข.mp4'}]
    assert s2.pop_all('subtitle') == []
    assert TaskStore(tmp_path).snapshot() == {'convert': [{'path': 'c.mkv'}]}
    s2.set_jobs('convert', [])                              # empty list removes the kind
    assert json.loads((tmp_path / 'tasks.json').read_text()) == {}
    assert not (tmp_path / 'tasks.tmp').exists()


def test_snapshot_is_a_copy(tmp_path):
    s = TaskStore(tmp_path)
    s.set_jobs('x', [{'a': 1}])
    s.snapshot()['x'].append({'b': 2})
    assert s.snapshot() == {'x': [{'a': 1}]}


def test_bad_file_ignored(tmp_path):
    (tmp_path / 'tasks.json').write_text('{oops')
    assert TaskStore(tmp_path).snapshot() == {}
    (tmp_path / 'tasks.json').write_text(json.dumps({'ok': [{'a': 1}, 'junk', 3], 'bad': 'str', '1': []}))
    assert TaskStore(tmp_path).snapshot() == {'ok': [{'a': 1}], '1': []}
    (tmp_path / 'tasks.json').write_text('[1, 2]')
    assert TaskStore(tmp_path).snapshot() == {}


def test_save_error_is_swallowed(tmp_path):
    blocker = tmp_path / 'file'
    blocker.write_text('x')
    s = TaskStore(blocker)                                  # state dir is a file: writes fail
    s.set_jobs('k', [{'a': 1}])
    assert s.snapshot() == {'k': [{'a': 1}]}
    assert s.pop_all('k') == [{'a': 1}]
