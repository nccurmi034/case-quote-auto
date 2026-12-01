"""PIN 登入、不可自我核准、同時簽核保護、待我簽核清單。"""
from datetime import date
from pathlib import Path

import pytest

from casemgr import auth as A
from casemgr import cases as C
from casemgr.config import load_config
from casemgr.db import connect
from casemgr.pricing import calculate_quote
from casemgr.quotes import approve_quote, pending_for, save_quote_version

FIX = Path(__file__).resolve().parent / "fixtures" / "config"  # 測試專用設定
CFG = load_config(FIX)


@pytest.fixture
def conn():
    c = connect(":memory:")
    C.seed_tenants(c, CFG)
    return c


def T(conn, code):
    return conn.execute("SELECT id FROM tenants WHERE code=?", (code,)).fetchone()["id"]


def quote(conn, company="青禾基金會", by="業務B", manual=None):
    tid = T(conn, "nixi")
    r = C.find_or_create_case(conn, tid, company, f"a@{len(company)}{company.encode().hex()[:6]}.example",
                              date(2026, 10, 1), "x")
    C.resolve_review(conn, tid, r.case_id, "主管B", owner="業務B")
    for f, v in {"contact": "王小姐", "start_date": "2026-11-01", "budget": 75000, "event_date": "2026-11-07",
                 "attendees": 150, "venue": "台北", "service_items": ["舞台"]}.items():
        C.confirm_field(conn, CFG, tid, r.case_id, f, v, "業務B")
    C.advance_stage(conn, CFG, tid, r.case_id, "提案", "業務B")
    q = calculate_quote([("stage", "舞台搭設", 50550)], "0.12", "0.30", "0.18", manual_price_ex_tax=manual)
    return tid, save_quote_version(conn, CFG, tid, r.case_id, q, date(2026, 10, 9), by)


# ---------- PIN 登入 ----------

def test_pin_hash_roundtrip():
    h = A.hash_pin("2468", iterations=1000)
    assert "2468" not in h and A.verify_pin("2468", h)
    assert not A.verify_pin("2469", h)
    assert not A.verify_pin("2468", None) and not A.verify_pin("2468", "garbage")


def test_authenticate_and_login_enabled(conn):
    t = T(conn, "nixi")
    assert not A.login_enabled(conn, t)                      # 尚未設定任何 PIN
    assert A.authenticate(conn, t, "主管B", "1234") is None
    with pytest.raises(C.CaseError):
        A.set_pin(conn, t, "主管B", "12")                     # 太短
    with pytest.raises(C.CaseError):
        A.set_pin(conn, t, "主管B", "abcd")                   # 非數字
    with pytest.raises(C.CaseError):
        A.set_pin(conn, t, "陳總（來信自稱）", "1234")          # 不在名單
    A.set_pin(conn, t, "主管B", "1234")
    assert A.login_enabled(conn, t)
    u = A.authenticate(conn, t, "主管B", "1234")
    assert u["name"] == "主管B" and u["role"] == "業務主管" and u["tenant_id"] == t
    assert A.authenticate(conn, t, "主管B", "0000") is None
    assert A.authenticate(conn, T(conn, "muqi"), "主管B", "1234") is None   # 他公司登入不到
    kinds = [e["kind"] for e in conn.execute("SELECT kind FROM events WHERE tenant_id=?", (t,))]
    assert "登入成功" in kinds and "登入失敗" in kinds
    assert "1234" not in str([tuple(r) for r in conn.execute("SELECT * FROM staff")])


def test_inactive_staff_cannot_login(conn):
    t = T(conn, "nixi")
    A.set_pin(conn, t, "主管B", "1234")
    conn.execute("UPDATE staff SET active=0 WHERE tenant_id=? AND name='主管B'", (t,))
    assert A.authenticate(conn, t, "主管B", "1234") is None
    assert not A.login_enabled(conn, t)


def test_old_db_gets_pin_column(tmp_path):
    import sqlite3
    p = tmp_path / "old.db"
    s = sqlite3.connect(p)
    s.execute("CREATE TABLE staff (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL, name TEXT NOT NULL,"
              " role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, name))")
    s.commit(); s.close()
    c = connect(p)
    assert "pin_hash" in {r[1] for r in c.execute("PRAGMA table_info(staff)")}


# ---------- 核准補強 ----------

def test_cannot_approve_own_quote(conn):
    tid, qid = quote(conn, by="主管B")
    with pytest.raises(C.CaseError, match="自己"):
        approve_quote(conn, tid, qid, "主管B")
    assert conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def test_stale_status_does_not_double_approve(conn):
    tid, qid = quote(conn)
    approve_quote(conn, tid, qid, "主管B")
    with pytest.raises(C.CaseError):
        approve_quote(conn, tid, qid, "主管B")       # 已核准，不可再簽
    assert conn.execute("SELECT COUNT(*) FROM approvals WHERE quote_id=?", (qid,)).fetchone()[0] == 1


def test_pending_for_lists_by_role_and_excludes_own(conn):
    tid, q1 = quote(conn, company="甲公司")
    _, q2 = quote(conn, company="乙公司", manual=65000)     # 低毛利，需總經理加簽
    _, q3 = quote(conn, company="丙公司", by="主管B")       # 主管自己建立
    assert {p["id"] for p in pending_for(conn, tid, "主管B")} == {q1, q2}
    assert [p["id"] for p in pending_for(conn, tid, "總經理B")] == [q3]   # 主管自建，第一關由總經理核准
    approve_quote(conn, tid, q2, "主管B")
    assert [p["id"] for p in pending_for(conn, tid, "總經理B")] == [q2, q3]
    assert pending_for(conn, tid, "業務B") == []
    assert pending_for(conn, tid, "不存在的人") == []
    assert pending_for(conn, T(conn, "muqi"), "主管C") == []


def test_manager_created_quote_is_signed_off_by_gm_from_pending_list(conn):
    tid, qid = quote(conn, by="主管B", manual=65000)         # 主管自建且需加簽
    for _ in range(2):                                       # 兩關都應出現在總經理的待簽清單
        assert [p["id"] for p in pending_for(conn, tid, "總經理B")] == [qid]
        assert pending_for(conn, tid, "主管B") == []
        status = approve_quote(conn, tid, qid, "總經理B")
    assert status == "已核准"
    assert pending_for(conn, tid, "總經理B") == []
