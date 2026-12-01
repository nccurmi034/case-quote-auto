"""PIN 登入（移植自 #2 的 casemgr/auth.py）。"""
import pytest

from casemgr import auth as A
from casemgr import cases as C
from casemgr.config import load_config
from casemgr.db import connect

FIX = __import__("pathlib").Path(__file__).resolve().parent / "fixtures" / "config"  # 測試專用設定
CFG = load_config(FIX)


@pytest.fixture
def conn():
    c = connect(":memory:")
    C.seed_tenants(c, CFG)
    return c


def tid(conn, code):
    return conn.execute("SELECT id FROM tenants WHERE code=?", (code,)).fetchone()["id"]


def test_pin_hash_roundtrip():
    h = A.hash_pin("2468", iterations=1000)
    assert "2468" not in h and A.verify_pin("2468", h)
    assert not A.verify_pin("2469", h) and not A.verify_pin("2468", None) and not A.verify_pin("2468", "garbage")


def test_authenticate(conn):
    t = tid(conn, "nixi")
    assert A.authenticate(conn, t, "主管B", "1234") is None        # 尚未設定 PIN
    with pytest.raises(C.CaseError):
        A.set_pin(conn, t, "主管B", "12")                           # 太短
    with pytest.raises(C.CaseError):
        A.set_pin(conn, t, "不存在", "1234")
    A.set_pin(conn, t, "主管B", "1234")
    u = A.authenticate(conn, t, "主管B", "1234")
    assert u["name"] == "主管B" and u["role"] == "業務主管"
    assert A.authenticate(conn, t, "主管B", "0000") is None
    assert A.authenticate(conn, tid(conn, "muqi"), "主管B", "1234") is None   # 他公司登入不到
    conn.execute("UPDATE staff SET active=0 WHERE name='主管B'")
    assert A.authenticate(conn, t, "主管B", "1234") is None                   # 離職不能登入
    kinds = [r["kind"] for r in conn.execute("SELECT kind FROM events")]
    assert "登入成功" in kinds and "登入失敗" in kinds
    assert all("1234" not in (r["detail"] or "") for r in conn.execute("SELECT detail FROM events"))
