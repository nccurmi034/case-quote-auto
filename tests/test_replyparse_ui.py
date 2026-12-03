"""需求確認頁的「貼上客戶回信」流程（Streamlit AppTest，暫存資料庫與測試設定）。"""
import sys
from datetime import date
from pathlib import Path

import pytest

st = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autoassign_ui import PW, _login, app  # noqa: F401  (重用同一組暫存資料庫與登入流程)

REPO = Path(__file__).resolve().parent.parent


def _open_requirements(at):
    next(b for b in at.button if b.key == "nav_需求確認與補件").click().run()


def test_paste_reply_extract_and_add_as_suggested_values(app):  # noqa: F811
    conn, t = app
    cid = conn.execute("SELECT id FROM cases WHERE tenant_id=? AND company_name LIKE '暖丘%'", (t,)).fetchone()["id"]
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=60)
    at.run()
    _login(at)
    _open_requirements(at)
    assert not at.exception
    assert any(e.label.startswith("客戶回信了？") for e in at.expander)
    next(x for x in at.text_area if x.label == "客戶回信全文").input("預算：80萬\n合約月數：12個月\n").run()
    next(b for b in at.button if b.label == "比對欄位").click().run()
    assert not at.exception
    next(b for b in at.button if b.label == "加入待確認").click().run()
    assert not at.exception, at.exception
    rows = conn.execute("SELECT field, value, quote FROM candidates WHERE case_id=? ORDER BY field", (cid,)).fetchall()
    got = {r["field"]: (r["value"], r["quote"]) for r in rows}
    assert got["budget"][0] == "800000" and "預算" in got["budget"][1]
    assert got["contract_months"][0] == "12"
    src = conn.execute("SELECT kind FROM sources WHERE case_id=? AND ref LIKE '貼上回信%'", (cid,)).fetchone()
    assert src["kind"] == "客戶來信"
    # 寫入的是候選值，還沒確認
    assert conn.execute("SELECT COUNT(*) FROM requirements WHERE case_id=? AND field='budget'", (cid,)).fetchone()[0] == 0


def test_paste_reply_with_nothing_found_shows_hint(app):  # noqa: F811
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=60)
    at.run()
    _login(at)
    _open_requirements(at)
    next(x for x in at.text_area if x.label == "客戶回信全文").input("收到，我們內部討論後再回覆。").run()
    next(b for b in at.button if b.label == "比對欄位").click().run()
    assert not at.exception
    assert any("沒有比對到任何欄位" in i.value for i in at.info)
