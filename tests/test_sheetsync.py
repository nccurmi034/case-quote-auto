"""Google 試算表同步：設定檢查、資料整理、推送與節流。"""
import json
from datetime import date
import time

import pytest

from casemgr import cases as C
from casemgr import sheetsync as S
from casemgr.config import load_config
from casemgr.db import connect
from pathlib import Path

CFG = load_config(Path(__file__).resolve().parent / "fixtures" / "config")
URL = "https://script.google.com/macros/s/AKfake/exec"


def test_settings_requires_both_and_google_host():
    assert S.settings({"SHEETS_WEBHOOK_URL": URL, "SHEETS_WEBHOOK_TOKEN": "t"}.get) == {"url": URL, "token": "t"}
    assert S.settings({"SHEETS_WEBHOOK_URL": URL}.get) is None
    assert S.settings({"SHEETS_WEBHOOK_URL": "https://evil.example.com/x", "SHEETS_WEBHOOK_TOKEN": "t"}.get) is None
    assert S.settings({"SHEETS_WEBHOOK_URL": "http://script.google.com/x", "SHEETS_WEBHOOK_TOKEN": "t"}.get) is None


def test_build_tables_merges_companies_with_company_column():
    conn = connect(":memory:")
    C.seed_tenants(conn, CFG)
    for t in CFG.tenants[:2]:
        tid = conn.execute("SELECT id FROM tenants WHERE code=?", (t["code"],)).fetchone()["id"]
        C.find_or_create_case(conn, tid, "測試客戶" + t["code"], f"a@{t['code'].lower()}.example.com", date(2026, 10, 14), t["staff"][0]["name"])
    tables = S.build_tables(conn, CFG)
    cases = tables["案件總表"]
    assert cases["columns"][0] == "公司" and len(cases["rows"]) == 2
    assert {r[0] for r in cases["rows"]} == {t["name"] for t in CFG.tenants[:2]}
    assert "寄送紀錄" in tables and tables["寄送紀錄"]["rows"] == []
    json.dumps(tables, ensure_ascii=False)        # 必須能序列化


def test_push_posts_token_and_tables(monkeypatch):
    seen = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": true, "rows": 3}'

    def fake_open(req, timeout=0):
        seen["body"] = json.loads(req.data.decode()); seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(S.urllib.request, "urlopen", fake_open)
    assert S.push({"url": URL, "token": "tok"}, {"案件總表": {"columns": ["公司"], "rows": []}}) == 3
    assert seen["body"]["token"] == "tok" and "案件總表" in seen["body"]["tables"]


def test_push_error_response_raises(monkeypatch):
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return '{"ok": false, "error": "token 不正確"}'.encode()
    monkeypatch.setattr(S.urllib.request, "urlopen", lambda req, timeout=0: Resp())
    with pytest.raises(RuntimeError, match="token"):
        S.push({"url": URL, "token": "bad"}, {})


def test_maybe_push_only_when_db_changed_and_records_status(tmp_path, monkeypatch):
    db = tmp_path / "x.db"
    db.write_bytes(b"1")
    S._state.update(last_mtime=None, last_try=0.0, last_ok=None, last_error=None, rows=None)
    monkeypatch.setattr(S, "push", lambda cfg, tables: 5)
    cfg = {"url": URL, "token": "t"}
    assert S.maybe_push(db, cfg, lambda: {}, background=False) is True
    assert S.status()["rows"] == 5 and S.status()["last_ok"]
    assert S.maybe_push(db, cfg, lambda: {}, background=False) is False        # 沒有新變動
    assert S.maybe_push(db, None, lambda: {}, background=False) is False       # 未設定


def test_view_url_only_accepts_google_sheets():
    assert S.view_url(lambda k: None).startswith("https://docs.google.com/spreadsheets/")
    assert S.view_url(lambda k: "https://evil.example.com/spreadsheets/x" if k == "SHEETS_VIEW_URL" else None) is None


def test_empty_tables_keep_headers(tmp_path):
    cfg = load_config()
    conn = connect(str(tmp_path / "e.db"))
    from casemgr.cases import seed_tenants
    seed_tenants(conn, cfg)
    tables = S.build_tables(conn, cfg)
    assert tables["核准紀錄"]["columns"][:3] == ["公司", "報價", "角色"]
    assert tables["核准紀錄"]["rows"] == []
