"""把後端資料同步到 Google 試算表（推送式）。

做法：資料庫有變動時，把九張表（三家公司合併，第一欄為「公司」）整份 POST 到
試算表端的 Apps Script 網路應用程式（Web App）；它收到後清空並重寫對應分頁。
試算表只是檢視用的副本，在試算表上手動改的內容下次同步會被覆蓋。

設定（Streamlit Secrets）：SHEETS_WEBHOOK_URL、SHEETS_WEBHOOK_TOKEN；沒設定就完全不動作。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

MIN_INTERVAL = 15
_ALLOWED_HOSTS = ("script.google.com", "script.googleusercontent.com")
_state: dict[str, Any] = {"last_mtime": None, "last_try": 0.0, "last_ok": None, "last_error": None, "rows": None}
_lock = threading.Lock()
_timer: Optional[threading.Timer] = None


def settings(get: Callable[[str], Optional[str]]) -> Optional[dict]:
    url, token = get("SHEETS_WEBHOOK_URL"), get("SHEETS_WEBHOOK_TOKEN")
    if not url or not token:
        return None
    parsed = urlparse(str(url).strip())
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS:
        return None            # 只送到 Google Apps Script，避免資料被導去別處
    return {"url": str(url).strip(), "token": str(token)}


DEFAULT_VIEW_URL = "https://docs.google.com/spreadsheets/d/1rtP5EbhGLhmzKpqX8IOFAuW0OAYUTMMJbsnu_ujhw74/edit"


def view_url(get: Callable[[str], Optional[str]]) -> Optional[str]:
    """管理後台「開啟試算表」按鈕的網址；可用 SHEETS_VIEW_URL 覆寫，只接受 Google 試算表網址。"""
    url = str(get("SHEETS_VIEW_URL") or DEFAULT_VIEW_URL).strip()
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname == "docs.google.com" and parsed.path.startswith("/spreadsheets/"):
        return url
    return None


def status() -> dict:
    return dict(_state)


def _cell(v: Any) -> Any:
    if v is None or (isinstance(v, float) and v != v):
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return v
    return str(v)


def build_tables(conn: sqlite3.Connection, cfg) -> dict[str, dict]:
    """全部公司合併後的九張表：{表名: {columns, rows}}。"""
    from .dataview import tenant_tables
    merged: dict[str, dict] = {}
    for t in cfg.tenants:
        row = conn.execute("SELECT id FROM tenants WHERE code=?", (t["code"],)).fetchone()
        if row is None:
            continue
        for name, df in tenant_tables(conn, cfg, row["id"]).items():
            entry = merged.setdefault(name, {"columns": ["公司"] + [str(c) for c in df.columns], "rows": []})
            if len(df.columns) == 0 or df.empty:
                continue
            entry["columns"] = ["公司"] + [str(c) for c in df.columns]
            entry["rows"] += [[t["name"]] + [_cell(v) for v in rec] for rec in df.itertuples(index=False, name=None)]
    return merged


def push(cfg: dict, tables: dict[str, dict]) -> int:
    """POST 到 Apps Script，回傳寫入的資料列數。失敗丟例外。"""
    body = json.dumps({"token": cfg["token"], "tables": tables}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(cfg["url"], data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        out = json.loads(resp.read() or b"{}")
    if not out.get("ok"):
        raise RuntimeError(out.get("error") or "試算表端回應失敗")
    return int(out.get("rows", 0))


def _worker(cfg: dict, build: Callable[[], dict], mtime: float) -> None:
    try:
        n = push(cfg, build())
        _state.update(last_mtime=mtime, last_ok=time.strftime("%Y-%m-%d %H:%M:%S"), last_error=None, rows=n)
    except Exception as exc:  # 試算表壞掉不能影響系統
        _state["last_error"] = f"同步失敗：{exc}"
    finally:
        _lock.release()


def maybe_push(db_path: str | Path, cfg: Optional[dict], build: Callable[[], dict], background: bool = True) -> bool:
    """資料庫有變動才推送；太頻繁時排一個延遲推送，避免最後一次操作漏同步。"""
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
            _timer = threading.Timer(wait + 1, maybe_push, args=(db_path, cfg, build, True))
            _timer.daemon = True
            _timer.start()
        return False
    if not _lock.acquire(blocking=False):
        return False
    _state["last_try"] = time.time()
    if background:
        threading.Thread(target=_worker, args=(cfg, build, mtime), daemon=True).start()
    else:
        _worker(cfg, build, mtime)
    return True
