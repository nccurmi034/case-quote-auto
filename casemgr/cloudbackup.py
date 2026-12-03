"""雲端主機硬碟重啟會清空：把資料庫快照存到「私人」GitHub repo，開機時自動還原。

設定（環境變數或 Streamlit Secrets，缺任何一項就整個停用，不影響本機使用）：
  BACKUP_GITHUB_TOKEN   細粒度存取權杖，只給那個私人 repo 的 Contents 讀寫
  BACKUP_GITHUB_REPO    例如 felix/case-quote-data（必須是私人 repo，資料庫含客戶資料）
  BACKUP_GITHUB_BRANCH  選填，預設 main
  BACKUP_GITHUB_PATH    選填，預設 casemgr.db.gz

行為：
  - 開機時資料庫不存在或是空的 → 從 repo 還原最近一份快照（先做完整性檢查才採用）。
  - 資料庫有變動 → 背景執行緒上傳快照；最短間隔 MIN_INTERVAL 秒，沒變動不上傳。
  - 只備份資料庫；設定檔在程式碼 repo 裡，不需要備份。
"""
from __future__ import annotations

import base64
import gzip
import json
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

MIN_INTERVAL = 20        # 兩次上傳至少間隔幾秒
API = "https://api.github.com"
_lock = threading.Lock()
_timer: Optional[threading.Timer] = None
_state = {"last_mtime": None, "last_try": 0.0, "last_ok": None, "last_error": None, "restored": None}


def settings(get: Callable[[str], Optional[str]]) -> Optional[dict]:
    """從 get(key) 讀設定；缺權杖或 repo 就回 None（停用）。"""
    token, repo = get("BACKUP_GITHUB_TOKEN"), get("BACKUP_GITHUB_REPO")
    if not token or not repo or "/" not in str(repo):
        return None
    return {"token": str(token), "repo": str(repo).strip(), "branch": get("BACKUP_GITHUB_BRANCH") or "main",
            "path": get("BACKUP_GITHUB_PATH") or "casemgr.db.gz"}


def status() -> dict:
    return dict(_state)


def _request(method: str, url: str, token: str, body: Optional[dict] = None, raw: bool = False):
    headers = {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28",
               "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
               "User-Agent": "casemgr-backup"}
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = resp.read()
    return payload if raw else json.loads(payload or b"{}")


def _contents_url(cfg: dict) -> str:
    return f"{API}/repos/{cfg['repo']}/contents/{cfg['path']}"


def _is_private(cfg: dict) -> bool:
    info = _request("GET", f"{API}/repos/{cfg['repo']}", cfg["token"])
    return bool(info.get("private"))


def fetch_snapshot(cfg: dict) -> Optional[bytes]:
    """下載最近一份快照（已解壓的 SQLite 檔內容）。repo 裡還沒有快照回 None。"""
    try:
        blob = _request("GET", f"{_contents_url(cfg)}?ref={cfg['branch']}", cfg["token"], raw=True)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return gzip.decompress(blob)


def _integrity_ok(content: bytes) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "check.db"
        p.write_bytes(content)
        con = sqlite3.connect(str(p))
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        except sqlite3.DatabaseError:
            return False
        finally:
            con.close()


def restore_if_empty(db_path: str | Path, cfg: Optional[dict]) -> str:
    """資料庫不存在或是空檔時，從備份還原。回傳說明文字（也寫進 status）。"""
    db_path = Path(db_path)
    if cfg is None:
        return "未設定雲端備份"
    if db_path.exists() and db_path.stat().st_size > 0:
        return "本機已有資料庫，不還原"
    try:
        if not _is_private(cfg):
            raise RuntimeError("備份 repo 不是私人 repo，已拒絕使用（資料庫含客戶資料）")
        content = fetch_snapshot(cfg)
        if content is None:
            msg = "備份 repo 還沒有快照，從空資料庫開始"
        elif not _integrity_ok(content):
            raise RuntimeError("備份檔的資料庫完整性檢查失敗，未還原")
        else:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            db_path.write_bytes(content)
            msg = "已從雲端備份還原資料庫"
    except Exception as exc:  # 備份壞掉不能讓系統開不了機
        _state["last_error"] = f"還原失敗：{exc}"
        return _state["last_error"]
    _state["restored"] = msg
    return msg


def _snapshot_bytes(db_path: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "snap.db"
        src, dst = sqlite3.connect(str(db_path)), sqlite3.connect(str(snap))
        try:
            with dst:
                src.backup(dst)
        finally:
            src.close()
            dst.close()
        return gzip.compress(snap.read_bytes(), compresslevel=6)


def snapshot(db_path: str | Path, cfg: dict) -> None:
    """立刻上傳一份快照（同步）。失敗會丟例外。"""
    db_path = Path(db_path)
    blob = _snapshot_bytes(db_path)
    url = _contents_url(cfg)
    for attempt in range(2):                      # sha 過期（別處剛更新）時重試一次
        sha = None
        try:
            sha = _request("GET", f"{url}?ref={cfg['branch']}", cfg["token"]).get("sha")
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
        body = {"message": f"snapshot {time.strftime('%Y-%m-%d %H:%M:%S')}",
                "content": base64.b64encode(blob).decode(), "branch": cfg["branch"]}
        if sha:
            body["sha"] = sha
        try:
            _request("PUT", url, cfg["token"], body)
            return
        except urllib.error.HTTPError as exc:
            if exc.code in (409, 422) and attempt == 0:
                continue
            raise


def _worker(db_path: Path, cfg: dict, mtime: float) -> None:
    try:
        snapshot(db_path, cfg)
        _state.update(last_mtime=mtime, last_ok=time.strftime("%Y-%m-%d %H:%M:%S"), last_error=None)
    except Exception as exc:
        _state["last_error"] = f"備份失敗：{exc}"
    finally:
        _lock.release()


def maybe_snapshot(db_path: str | Path, cfg: Optional[dict], background: bool = True) -> bool:
    """資料庫有變動才上傳。距上次嘗試不到 MIN_INTERVAL 秒時，排一個延遲上傳，
    避免「最後一次操作之後沒有新請求」而漏備份。回傳是否立刻啟動上傳。"""
    global _timer
    if cfg is None:
        return False
    db_path = Path(db_path)
    if not db_path.exists():
        return False
    mtime = db_path.stat().st_mtime
    if mtime == _state["last_mtime"]:
        return False
    wait = MIN_INTERVAL - (time.time() - _state["last_try"])
    if wait > 0:
        if background and (_timer is None or not _timer.is_alive()):
            _timer = threading.Timer(wait + 1, maybe_snapshot, args=(db_path, cfg, True))
            _timer.daemon = True
            _timer.start()
        return False
    if not _lock.acquire(blocking=False):          # 上一份還在傳
        return False
    _state["last_try"] = time.time()
    if background:
        threading.Thread(target=_worker, args=(db_path, cfg, mtime), daemon=True).start()
    else:
        _worker(db_path, cfg, mtime)
    return True
