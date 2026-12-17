"""Unit tests for the root-jailed file manager helpers (edge cases the HTTP tests skip)."""
import os

import pytest

from uav_downloader.web import filemanager as fm


@pytest.fixture
def root(tmp_path):
    r = tmp_path / 'dl'
    r.mkdir()
    return r


@pytest.mark.parametrize('bad', ['/etc/passwd', 'a/../../x', '..', 'a\x00b', '..\\x', 'a/./../..'])
def test_resolve_entry_rejects_escapes(root, bad):
    with pytest.raises(ValueError):
        fm.resolve_entry(root, bad, must_exist=False)


def test_resolve_entry_root_and_missing(root):
    assert fm.resolve_entry(root, '', allow_root=True) == root.resolve()
    with pytest.raises(ValueError):
        fm.resolve_entry(root, '')
    with pytest.raises(ValueError):
        fm.resolve_entry(root, './')            # normalises to the root itself
    with pytest.raises(FileNotFoundError):
        fm.resolve_entry(root, 'nope.mp4')
    (root / 'a').mkdir()
    (root / 'a' / 'b.srt').write_text('x')
    assert fm.resolve_entry(root, 'a\\b.srt') == (root / 'a' / 'b.srt').resolve()


def test_list_dir_kinds_sort_and_file_target(root):
    (root / 'Zdir').mkdir()
    (root / 'Zdir' / 'x.txt').write_text('1')
    (root / 'Zdir' / '.h').write_text('1')
    for n in ('b.mp4', 'a.srt', 'c.jpg', 'd.bin'):
        (root / n).write_bytes(b'12')
    d = fm.list_dir(root)
    assert [e['name'] for e in d['entries']] == ['Zdir', 'a.srt', 'b.mp4', 'c.jpg', 'd.bin']
    kinds = {e['name']: e['kind'] for e in d['entries']}
    assert kinds == {'Zdir': 'dir', 'a.srt': 'text', 'b.mp4': 'video', 'c.jpg': 'image', 'd.bin': 'file'}
    assert d['entries'][0]['items'] == 1 and d['total_size'] == 8
    with pytest.raises(ValueError):
        fm.list_dir(root, 'b.mp4')


def test_make_dir_validation(root):
    assert fm.make_dir(root, '', 'New')['path'] == 'New'
    with pytest.raises(ValueError):
        fm.make_dir(root, '', 'New')                       # exists
    with pytest.raises(ValueError):
        fm.make_dir(root, '', '..')
    out = fm.make_dir(root, 'New', 'a/b')                  # slash is sanitised, never nests
    assert '/' not in out['name'] and (root / 'New' / out['name']).is_dir()
    (root / 'f.txt').write_text('x')
    with pytest.raises(ValueError):
        fm.make_dir(root, 'f.txt', 'x')


def test_rename_move_rules(root):
    (root / 'a.txt').write_text('a')
    (root / 'b.txt').write_text('b')
    (root / 'd').mkdir()
    with pytest.raises(ValueError):
        fm.rename_or_move(root, 'a.txt', new_name='b.txt')  # would overwrite
    assert fm.rename_or_move(root, 'a.txt', new_name='a.txt')['path'] == 'a.txt'   # no-op
    assert fm.rename_or_move(root, 'a.txt', dest_dir='d')['path'] == 'd/a.txt'
    with pytest.raises(ValueError):
        fm.rename_or_move(root, 'b.txt', dest_dir='d/a.txt')                      # not a folder
    with pytest.raises(ValueError):
        fm.rename_or_move(root, 'd', dest_dir='d')                                 # into itself
    assert (root / 'b.txt').read_text() == 'b'


def test_delete_in_root_symlink_removes_link_only(root):
    (root / 'real').mkdir()
    (root / 'real' / 'keep.txt').write_text('k')
    os.symlink(root / 'real', root / 'link')
    fm.delete_entry(root, 'link')
    assert not (root / 'link').exists() and (root / 'real' / 'keep.txt').is_file()


def test_read_save_limits(root, monkeypatch):
    (root / 'v.mp4').write_bytes(b'0')
    (root / 's.srt').write_text('old')
    with pytest.raises(ValueError):
        fm.read_text_file(root, 'v.mp4')
    with pytest.raises(ValueError):
        fm.save_text_file(root, 'v.mp4', 'x')
    with pytest.raises(ValueError):
        fm.save_text_file(root, 's.srt', b'bytes')
    with pytest.raises(FileNotFoundError):
        fm.save_text_file(root, 'new.srt', 'x')            # save never creates files
    monkeypatch.setattr(fm, 'MAX_TEXT_BYTES', 4)
    with pytest.raises(ValueError):
        fm.save_text_file(root, 's.srt', 'too long')
    (root / 'big.txt').write_text('12345')
    with pytest.raises(ValueError):
        fm.read_text_file(root, 'big.txt')
    assert fm.save_text_file(root, 's.srt', 'ok')['size'] == 2
    assert fm.read_text_file(root, 's.srt')['content'] == 'ok'
    assert [p.name for p in root.iterdir() if p.name.startswith('.fm_')] == []
