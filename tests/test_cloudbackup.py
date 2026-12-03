"""雲端備份：還原、上傳、停用、私人 repo 檢查（以假的 GitHub API 取代網路）。"""
import base64
import gzip
import sqlite3
import urllib.error

import pytest

from casemgr import cloudbackup as cb


def _make_db(path, rows=("a",)):
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE t (v TEXT)")
    con.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    con.commit(); con.close()


class FakeGitHub:
    def __init__(self, private=True):
        self.private, self.blob, self.puts = private, None, []

    def __call__(self, method, url, token, body=None, raw=False):
        assert token == "tok"
        if method == "GET" and "/contents/" in url:
            if self.blob is None:
                raise urllib.error.HTTPError(url, 404, "nf", {}, None)
            return self.blob if raw else {"sha": "s1"}
        if method == "GET":
            return {"private": self.private}
        if method == "PUT":
            self.puts.append(body)
            self.blob = base64.b64decode(body["content"])
            return {}
        raise AssertionError(method)


@pytest.fixture(autouse=True)
def reset_state():
    cb._state.update(last_mtime=None, last_try=0.0, last_ok=None, last_error=None, restored=None)
    yield


def test_settings_need_token_and_repo():
    assert cb.settings(lambda k: None) is None
    assert cb.settings({"BACKUP_GITHUB_TOKEN": "t"}.get) is None
    assert cb.settings({"BACKUP_GITHUB_TOKEN": "t", "BACKUP_GITHUB_REPO": "noslash"}.get) is None
    cfg = cb.settings({"BACKUP_GITHUB_TOKEN": "t", "BACKUP_GITHUB_REPO": "a/b"}.get)
    assert cfg["branch"] == "main" and cfg["path"] == "casemgr.db.gz"


def test_snapshot_then_restore_roundtrip(tmp_path, monkeypatch):
    gh = FakeGitHub(); monkeypatch.setattr(cb, "_request", gh)
    cfg = {"token": "tok", "repo": "a/b", "branch": "main", "path": "casemgr.db.gz"}
    src = tmp_path / "src.db"; _make_db(src, ("x", "y"))
    cb.snapshot(src, cfg)
    assert len(gh.puts) == 1 and gh.puts[0]["branch"] == "main"
    fresh = tmp_path / "new" / "casemgr.db"
    assert "已從雲端備份還原" in cb.restore_if_empty(fresh, cfg)
    assert [r[0] for r in sqlite3.connect(str(fresh)).execute("SELECT v FROM t ORDER BY v")] == ["x", "y"]


def test_restore_skips_when_local_db_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "_request", FakeGitHub())
    db = tmp_path / "c.db"; _make_db(db)
    assert "不還原" in cb.restore_if_empty(db, {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"})


def test_restore_refuses_public_repo(tmp_path, monkeypatch):
    gh = FakeGitHub(private=False); gh.blob = gzip.compress(b"x"); monkeypatch.setattr(cb, "_request", gh)
    out = cb.restore_if_empty(tmp_path / "c.db", {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"})
    assert "不是私人" in out and not (tmp_path / "c.db").exists()


def test_restore_rejects_corrupt_snapshot(tmp_path, monkeypatch):
    gh = FakeGitHub(); gh.blob = gzip.compress(b"not a sqlite file at all" * 50); monkeypatch.setattr(cb, "_request", gh)
    out = cb.restore_if_empty(tmp_path / "c.db", {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"})
    assert "失敗" in out and not (tmp_path / "c.db").exists()


def test_restore_empty_repo_starts_blank(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "_request", FakeGitHub())
    out = cb.restore_if_empty(tmp_path / "c.db", {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"})
    assert "還沒有快照" in out


def test_maybe_snapshot_only_when_changed_and_disabled_without_cfg(tmp_path, monkeypatch):
    gh = FakeGitHub(); monkeypatch.setattr(cb, "_request", gh)
    cfg = {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"}
    db = tmp_path / "c.db"; _make_db(db)
    assert cb.maybe_snapshot(db, None) is False
    assert cb.maybe_snapshot(db, cfg, background=False) is True
    assert cb.status()["last_ok"] and cb.status()["last_error"] is None
    assert cb.maybe_snapshot(db, cfg, background=False) is False      # 沒變動不重傳
    assert len(gh.puts) == 1


def test_backup_failure_is_reported_not_raised(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise urllib.error.HTTPError("u", 401, "bad token", {}, None)
    monkeypatch.setattr(cb, "_request", boom)
    db = tmp_path / "c.db"; _make_db(db)
    cb.maybe_snapshot(db, {"token": "tok", "repo": "a/b", "branch": "main", "path": "p"}, background=False)
    assert "備份失敗" in cb.status()["last_error"]
