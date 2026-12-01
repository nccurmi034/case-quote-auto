"""帳號註冊、開通、登入、鎖定與雲端帳號設定。"""
import sqlite3
from pathlib import Path

import pytest

from casemgr import auth as A
from casemgr import cases as C
from casemgr.config import load_config
from casemgr.db import connect

FIX = Path(__file__).resolve().parent / "fixtures" / "config"  # 測試專用設定
CFG = load_config(FIX)
PW = "correct-horse-9"


@pytest.fixture(autouse=True)
def fast_hash(monkeypatch):
    monkeypatch.setattr(A, "_ITER", 1000)   # 測試用較少次數，正式值另有測試


@pytest.fixture
def conn():
    c = connect(":memory:")
    C.seed_tenants(c, CFG)
    return c


def tid(conn, code):
    return conn.execute("SELECT id FROM tenants WHERE code=?", (code,)).fetchone()["id"]


def apply(conn, name="主管B", username="boss.b", password=PW, tenant="nixi"):
    A.register(conn, tid(conn, tenant), name, username, password)
    return next(a for a in A.list_accounts(conn) if a["username"] == username.strip().lower())


def opened(conn, **kw):
    account = apply(conn, **kw)
    A.approve_account(conn, account["staff_id"], account["username"])
    return account


def failing(conn, username, password):
    with pytest.raises(C.CaseError) as e:
        A.authenticate(conn, username, password)
    return str(e.value)


def test_production_iteration_count():
    assert A.__dict__["_ALGO"] == "pbkdf2_sha256"
    import importlib.util
    spec = importlib.util.find_spec("casemgr.auth")
    assert "_ITER = 600_000" in Path(spec.origin).read_text(encoding="utf-8")


def test_password_hash_roundtrip():
    h = A.hash_password(PW)
    assert PW not in h and A.verify_password(PW, h)
    assert not A.verify_password("wrong-password", h)
    assert not A.verify_password(PW, None) and not A.verify_password(PW, "garbage")
    assert not A.verify_password("x" * (A.MAX_PASSWORD_LEN + 1), h)


def test_register_waits_for_approval(conn):
    account = apply(conn, username="  Boss.B ")
    assert account["status"] == A.PENDING and account["username"] == "boss.b" and account["role"] == "業務主管"
    assert failing(conn, "boss.b", PW) == A.NOT_APPROVED
    assert failing(conn, "boss.b", "wrong-password") == A.BAD_LOGIN      # 密碼錯時不透露申請狀態
    A.approve_account(conn, account["staff_id"], "boss.b")
    user = A.authenticate(conn, "BOSS.B", PW)
    assert user["name"] == "主管B" and user["role"] == "業務主管" and user["tenant_id"] == tid(conn, "nixi")
    assert A.current_user(conn, user)["name"] == "主管B"


@pytest.mark.parametrize("username,password", [
    ("ab", PW), ("有中文", PW), ("has space", PW), ("a" * 33, PW), ("#admin", PW),
    ("boss", "short7c"), ("boss", " " * 10), ("longusername", "LongUserName"), ("boss", "x" * 129),
])
def test_register_rejects_bad_input(conn, username, password):
    with pytest.raises(C.CaseError):
        A.register(conn, tid(conn, "nixi"), "主管B", username, password)
    assert A.list_accounts(conn) == []


def test_register_only_listed_active_staff_once(conn):
    t = tid(conn, "nixi")
    with pytest.raises(C.CaseError, match="名單"):
        A.register(conn, t, "路人甲", "stranger", PW)
    with pytest.raises(C.CaseError, match="名單"):
        A.register(conn, tid(conn, "muqi"), "主管B", "crossco", PW)      # 別家公司的姓名
    apply(conn)
    with pytest.raises(C.CaseError, match="已有帳號"):
        A.register(conn, t, "主管B", "second", PW)                       # 不能蓋掉別人的申請
    with pytest.raises(C.CaseError, match="已被使用"):
        A.register(conn, t, "業務B", "BOSS.B", PW)                       # 帳號不分大小寫、全系統唯一
    conn.execute("UPDATE staff SET active=0 WHERE name='業務B'")
    with pytest.raises(C.CaseError, match="名單"):
        A.register(conn, t, "業務B", "sales.b", PW)


def test_approval_checks_the_request_seen_on_screen(conn):
    account = apply(conn)
    A.remove_account(conn, account["staff_id"])
    apply(conn, username="someone.else")                                 # 同一人名下換成另一筆申請
    with pytest.raises(C.CaseError, match="重新整理"):
        A.approve_account(conn, account["staff_id"], "boss.b")
    assert A.list_accounts(conn, A.ACTIVE) == []


def test_cannot_approve_departed_staff(conn):
    account = apply(conn)
    conn.execute("UPDATE staff SET active=0 WHERE id=?", (account["staff_id"],))
    with pytest.raises(C.CaseError, match="名單"):
        A.approve_account(conn, account["staff_id"], "boss.b")


def test_session_ends_when_account_removed_or_staff_leaves(conn):
    account = opened(conn)
    user = A.authenticate(conn, "boss.b", PW)
    conn.execute("UPDATE staff SET active=0 WHERE id=?", (account["staff_id"],))
    assert A.current_user(conn, user) is None
    assert failing(conn, "boss.b", PW) == A.BAD_LOGIN
    conn.execute("UPDATE staff SET active=1 WHERE id=?", (account["staff_id"],))
    A.remove_account(conn, account["staff_id"])
    assert A.current_user(conn, user) is None
    opened(conn)                                                         # 重新註冊同帳號同密碼
    assert A.current_user(conn, user) is None                            # 舊的登入仍然無效


def test_session_role_follows_staff_list(conn):
    account = opened(conn)
    user = A.authenticate(conn, "boss.b", PW)
    conn.execute("UPDATE staff SET role='業務' WHERE id=?", (account["staff_id"],))
    assert A.current_user(conn, user)["role"] == "業務"
    assert A.current_user(conn, None) is None


def test_staff_sync_keeps_accounts(conn):
    opened(conn)
    C.seed_tenants(conn, CFG)
    assert A.authenticate(conn, "boss.b", PW)["name"] == "主管B"


@pytest.mark.parametrize("username", ["boss.b", "no.such.user"])
def test_lockout_after_repeated_failures(conn, username):
    opened(conn)
    for _ in range(A.MAX_FAILS - 1):
        assert failing(conn, username, "wrong-password") == A.BAD_LOGIN
    assert failing(conn, username, "wrong-password") == A.LOCKED_OUT
    assert failing(conn, username, PW) == A.LOCKED_OUT                   # 鎖定期間正確密碼也不放行
    conn.execute("UPDATE login_attempts SET at=datetime('now','-1 hour')")
    if username == "boss.b":
        assert A.authenticate(conn, username, PW)["name"] == "主管B"
    else:
        assert failing(conn, username, PW) == A.BAD_LOGIN


def test_success_resets_failure_count(conn):
    opened(conn)
    for _ in range(2):
        for _ in range(A.MAX_FAILS - 1):
            failing(conn, "boss.b", "wrong-password")
        assert A.authenticate(conn, "boss.b", PW)


def test_events_never_contain_password(conn):
    opened(conn)
    A.authenticate(conn, "boss.b", PW)
    failing(conn, "boss.b", "wrong-password")
    rows = conn.execute("SELECT kind, detail FROM events").fetchall()
    assert {"申請帳號", "開通帳號", "登入成功", "登入失敗"} <= {r["kind"] for r in rows}
    assert all(PW not in (r["detail"] or "") and "pbkdf2" not in (r["detail"] or "") for r in rows)
    assert PW not in str([tuple(r) for r in conn.execute("SELECT * FROM staff")])


def test_admin_password_and_lockout(conn):
    h = A.hash_password("admin-secret-1")
    assert A.verify_admin(conn, "admin-secret-1", h)
    assert not A.verify_admin(conn, "admin-secret-1", None)
    conn.execute("DELETE FROM login_attempts")
    for _ in range(A.MAX_FAILS):
        assert not A.verify_admin(conn, "nope-nope-nope", h)
    with pytest.raises(C.CaseError):
        A.verify_admin(conn, "admin-secret-1", h)


def test_accounts_from_secrets(conn):
    h = A.hash_password(PW)
    n = A.apply_account_hashes(conn, {
        "nixi.主管B": {"username": "Boss.B", "password_hash": h},
        "nixi.業務B": {"username": "sales.b", "password_hash": PW},      # 明碼不接受
        "nixi.總經理B": {"username": "boss.b", "password_hash": h},      # 帳號重複，略過
        "nixi.路人": {"username": "stranger", "password_hash": h},
        "壞格式": "x",
    })
    assert n == 1
    assert A.authenticate(conn, "boss.b", PW)["role"] == "業務主管"
    assert [a["username"] for a in A.list_accounts(conn)] == ["boss.b"]


def test_old_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE staff (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL, name TEXT NOT NULL,"
                " role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, pin_hash TEXT, UNIQUE (tenant_id, name))")
    old.commit(); old.close()
    for _ in range(2):                                                    # 重複開啟不出錯
        c = connect(path)
        cols = {r[1] for r in c.execute("PRAGMA table_info(staff)")}
        assert {"username", "password_hash", "account_status", "account_requested_at"} <= cols
        c.close()
