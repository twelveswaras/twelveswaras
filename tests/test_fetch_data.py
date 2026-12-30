"""Resumable, idempotent downloads and one-time extraction (tools/fetch_data).

    python tests/test_fetch_data.py

A local HTTP server that honours Range requests stands in for the remote host; it can cut a reply short to
simulate a dropped connection.
"""
from __future__ import annotations

import http.server
import io
import sys
import tarfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from tools import fetch_data as fd

BODY = bytes(range(256)) * 4000            # ~1 MB


class _Handler(http.server.BaseHTTPRequestHandler):
    cut_after = None                       # bytes to send before dropping the connection, once
    requests: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        type(self).requests.append(rng)
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        if start >= len(BODY):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(BODY)}")
            self.end_headers()
            return
        part = BODY[start:]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{len(BODY) - 1}/{len(BODY)}")
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        if type(self).cut_after is not None:
            n, type(self).cut_after = type(self).cut_after, None
            self.wfile.write(part[:n])
            self.wfile.flush()
            self.connection.shutdown(2)
            return
        self.wfile.write(part)


@pytest.fixture
def server():
    _Handler.cut_after, _Handler.requests = None, []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/file.bin"
    srv.shutdown()


def test_a_download_finishes_with_the_right_bytes(server, tmp_path):
    out = fd.download(server, tmp_path / "f.bin", size=len(BODY), log=lambda *_: None)
    assert out.read_bytes() == BODY and not (tmp_path / "f.bin.part").exists()


def test_a_dropped_connection_resumes_where_it_stopped(server, tmp_path):
    _Handler.cut_after = 300_000
    out = fd.download(server, tmp_path / "f.bin", size=len(BODY), retry_delay=0, log=lambda *_: None)
    assert out.read_bytes() == BODY
    assert any(r and r.startswith("bytes=300000") for r in _Handler.requests)


def test_a_partial_file_from_an_earlier_run_is_continued(server, tmp_path):
    (tmp_path / "f.bin.part").write_bytes(BODY[:123_456])
    fd.download(server, tmp_path / "f.bin", size=len(BODY), log=lambda *_: None)
    assert (tmp_path / "f.bin").read_bytes() == BODY
    assert _Handler.requests == ["bytes=123456-"]


def test_a_finished_file_is_not_fetched_again(server, tmp_path):
    fd.download(server, tmp_path / "f.bin", size=len(BODY), log=lambda *_: None)
    _Handler.requests.clear()
    fd.download(server, tmp_path / "f.bin", size=len(BODY), log=lambda *_: None)
    assert _Handler.requests == []


def test_a_wrong_size_is_refused(server, tmp_path):
    with pytest.raises(ValueError):
        fd.download(server, tmp_path / "f.bin", size=len(BODY) + 1, log=lambda *_: None)


def _tgz(path: Path, members: dict) -> Path:
    with tarfile.open(path, "w:gz") as t:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return path


def test_extraction_happens_once_and_refuses_paths_outside_the_folder(tmp_path):
    arc = _tgz(tmp_path / "a.tgz", {"data/x.txt": b"hello"})
    dest = tmp_path / "out"
    assert fd.extract(arc, dest, log=lambda *_: None) is True
    assert (dest / "data/x.txt").read_bytes() == b"hello"
    assert fd.extract(arc, dest, log=lambda *_: None) is False          # already done: no work
    bad = _tgz(tmp_path / "b.tgz", {"../escape.txt": b"no"})
    with pytest.raises(Exception):
        fd.extract(bad, tmp_path / "out2", log=lambda *_: None)
    assert not (tmp_path / "escape.txt").exists()


def test_an_unpacked_source_is_not_fetched_again_after_its_archive_is_deleted(server, tmp_path, monkeypatch):
    arc = _tgz(tmp_path / "src.tgz", {"x.txt": b"hello"})
    monkeypatch.setattr(sys.modules[__name__], "BODY", arc.read_bytes())
    monkeypatch.setattr(fd, "AUGMENT", tmp_path / "augment")
    monkeypatch.setitem(fd.SOURCES, "musan", {"url": server, "size": len(BODY), "file": "a.tgz", "into": "musan",
                                              "licence": "test"})
    fd.main(["get", "musan"])
    assert (tmp_path / "augment/musan/x.txt").read_bytes() == b"hello"
    (tmp_path / "augment/downloads/a.tgz").unlink()
    _Handler.requests.clear()
    fd.main(["get", "musan"])
    assert _Handler.requests == [] and not (tmp_path / "augment/downloads/a.tgz").exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
