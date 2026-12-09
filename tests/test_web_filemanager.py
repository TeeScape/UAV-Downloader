import http.client
import json
import os
import threading
from urllib.parse import urlsplit

import pytest

from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"


def _req(base, path, body=None, **headers):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        hdrs = {"Host": parsed.netloc, **headers}
        if body is None:
            conn.request("GET", path, headers=hdrs)
        else:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs["Content-Length"] = str(len(raw))
            conn.request("POST", path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


@pytest.fixture
def fm_web(tmp_path):
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", dl, tmp_path
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_filemanager_full_crud_and_upload_download(fm_web):
    base, dl, _root = fm_web
    auth = {"Authorization": "Bearer " + TOKEN}

    # Unauthenticated rejected
    assert _req(base, "/api/files/ls", {"path": ""})[0] == 401

    # Create nested folder
    st, _, raw = _req(base, "/api/files/mkdir", {"path": "", "name": "ActressA"}, **auth)
    assert st == 201
    assert (dl / "ActressA").is_dir()

    # Upload text file into ActressA via /api/files/upload
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        content = b"hello file manager\nline 2\n"
        conn.request(
            "POST",
            "/api/files/upload",
            body=content,
            headers={
                "Host": parsed.netloc,
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(content)),
                "X-Filename": "notes.txt",
                "X-Dir": "ActressA",
            },
        )
        resp = conn.getresponse()
        assert resp.status == 201
        up = json.loads(resp.read())
        assert up["uploaded"] == "ActressA/notes.txt"
    finally:
        conn.close()

    # Hidden dot-file visibility toggle
    (dl / "ActressA" / ".secret").write_text("hidden", encoding="utf-8")
    st, _, raw = _req(base, "/api/files/ls", {"path": "ActressA", "show_hidden": False}, **auth)
    assert st == 200
    ls_data = json.loads(raw)
    assert [e["name"] for e in ls_data["entries"]] == ["notes.txt"]
    assert ls_data["crumbs"] == [{"name": "Root", "path": ""}, {"name": "ActressA", "path": "ActressA"}]

    st, _, raw = _req(base, "/api/files/ls", {"path": "ActressA", "show_hidden": True}, **auth)
    assert {e["name"] for e in json.loads(raw)["entries"]} == {"notes.txt", ".secret"}

    # Read & Save text file
    st, _, raw = _req(base, "/api/files/read", {"path": "ActressA/notes.txt"}, **auth)
    assert st == 200
    assert "hello file manager" in json.loads(raw)["content"]

    st, _, _ = _req(base, "/api/files/save", {"path": "ActressA/notes.txt", "content": "updated text\n"}, **auth)
    assert st == 200

    # Download file
    st, hdrs, body = _req(base, "/api/files/download", {"path": "ActressA/notes.txt"}, **auth)
    assert st == 200
    assert body == b"updated text\n"
    assert "attachment" in hdrs.get("Content-Disposition", "")

    # Rename & move to Root
    st, _, raw = _req(
        base,
        "/api/files/rename",
        {"path": "ActressA/notes.txt", "new_name": "renamed.txt", "dest_dir": ""},
        **auth,
    )
    assert st == 200
    assert json.loads(raw)["moved"]["path"] == "renamed.txt"
    assert (dl / "renamed.txt").is_file()

    # Recursive delete folder & file
    assert _req(base, "/api/files/delete", {"path": "ActressA"}, **auth)[0] == 200
    assert not (dl / "ActressA").exists()
    assert _req(base, "/api/files/delete", {"path": "renamed.txt"}, **auth)[0] == 200
    assert not (dl / "renamed.txt").exists()


def test_filemanager_blocks_traversal_symlink_escape_and_root_delete(fm_web):
    base, dl, tmp_root = fm_web
    auth = {"Authorization": "Bearer " + TOKEN}

    outside = tmp_root / "outside.txt"
    outside.write_text("top-secret", encoding="utf-8")
    link = dl / "escape.txt"
    os.symlink(outside, link)

    # Path traversal rejected
    assert _req(base, "/api/files/ls", {"path": "../state"}, **auth)[0] == 400
    assert _req(base, "/api/files/read", {"path": "../outside.txt"}, **auth)[0] == 400
    assert _req(base, "/api/files/delete", {"path": ""}, **auth)[0] == 400
    assert _req(base, "/api/files/delete", {"path": "/"}, **auth)[0] == 400

    # Symlink escaping root is hidden in ls and rejected on read/download/delete
    st, _, raw = _req(base, "/api/files/ls", {"path": ""}, **auth)
    assert st == 200
    assert all(e["name"] != "escape.txt" for e in json.loads(raw)["entries"])
    assert _req(base, "/api/files/read", {"path": "escape.txt"}, **auth)[0] == 400
    assert _req(base, "/api/files/download", {"path": "escape.txt"}, **auth)[0] == 400
    assert _req(base, "/api/files/delete", {"path": "escape.txt"}, **auth)[0] == 400
    assert outside.is_file()

    # Moving a folder into itself is rejected
    (dl / "dirA").mkdir()
    (dl / "dirA" / "sub").mkdir()
    assert _req(base, "/api/files/rename", {"path": "dirA", "dest_dir": "dirA/sub"}, **auth)[0] == 400
