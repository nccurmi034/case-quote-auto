"""一鍵載入 10/14 展示資料：三家都能載入、只載入目前公司、重複載入不重複計算、不寄信不建報價。"""
import pytest

from casemgr import cases as C
from casemgr.config import load_config
from casemgr.db import connect
from casemgr.demo_data import load_demo, missing_demo_files

CFG = load_config()
NEW_CASES = {"LY": {"森果生活", "暖丘寵物", "晨熙旅行社", "宏霖保經"},
             "NX": {"青禾基金會", "沐光科技", "拓岳建設", "北岸大學校友總會"},
             "MQ": {"拾穗文創", "白日咖啡", "恆青聯合會計師事務所", "北辰牙醫診所"}}


@pytest.fixture()
def conn():
    c = connect(":memory:")
    C.seed_tenants(c, CFG)
    return c


def _tid(conn, code):
    return conn.execute("SELECT id FROM tenants WHERE code=?", (code,)).fetchone()["id"]


def _names(conn, tid):
    return {r["company_name"] for r in conn.execute("SELECT company_name FROM cases WHERE tenant_id=?", (tid,))}


def test_demo_files_present():
    assert missing_demo_files() == []


@pytest.mark.parametrize("code", ["LY", "NX", "MQ"])
def test_load_demo_each_tenant(conn, code):
    tid = _tid(conn, code)
    res = load_demo(conn, CFG, tid, "測試")
    assert {c["company"] for c in res["cases"]} == NEW_CASES[code] or \
        NEW_CASES[code] <= {c["company"] for c in res["cases"]}
    assert NEW_CASES[code] <= _names(conn, tid)
    assert res["history"]["rows"] > 0 and res["files"] > 0


def test_load_demo_only_current_tenant(conn):
    ly, nx = _tid(conn, "LY"), _tid(conn, "NX")
    load_demo(conn, CFG, ly, "測試")
    assert _names(conn, nx) == set()                      # 別家公司沒有任何資料
    assert not (_names(conn, ly) & (NEW_CASES["NX"] | NEW_CASES["MQ"]))
    refs = [r["ref"] for r in conn.execute("SELECT ref FROM sources WHERE tenant_id=?", (ly,))]
    assert refs and not any("霓汐" in (r or "") or "木七" in (r or "") for r in refs)


def test_load_demo_twice_is_idempotent(conn):
    tid = _tid(conn, "LY")
    load_demo(conn, CFG, tid, "測試")
    def snapshot():
        # 重複來源只留一筆「重複」標記、不計入；所以來源只數第一次出現的
        out = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
               for t in ("cases", "candidates", "history_quotes", "requirements")}
        out["sources"] = conn.execute("SELECT COUNT(*) AS n FROM sources WHERE duplicate_of IS NULL").fetchone()["n"]
        return out
    counts = snapshot()
    assert counts["history_quotes"] > 0
    load_demo(conn, CFG, tid, "測試")
    assert snapshot() == counts


def test_history_reimport_reuses_closed_case(conn):
    """回歸：追蹤表重複匯入時，已「未成交結案」的歷史案件不可被建成第二筆案件。"""
    tid = _tid(conn, "LY")
    load_demo(conn, CFG, tid, "測試")
    rows = conn.execute("SELECT case_no FROM cases WHERE tenant_id=? AND company_name='安和診所集團'", (tid,)).fetchall()
    assert [r["case_no"] for r in rows] == ["LY-2609-004"]
    load_demo(conn, CFG, tid, "測試")
    rows = conn.execute("SELECT case_no FROM cases WHERE tenant_id=? AND company_name='安和診所集團'", (tid,)).fetchall()
    assert [r["case_no"] for r in rows] == ["LY-2609-004"]


def test_load_demo_does_not_confirm_or_quote_or_mail(conn):
    tid = _tid(conn, "NX")
    load_demo(conn, CFG, tid, "測試")
    new_ids = [r["id"] for r in conn.execute(
        "SELECT id FROM cases WHERE tenant_id=? AND company_name IN ('青禾基金會','沐光科技','拓岳建設')", (tid,))]
    assert len(new_ids) == 3
    for cid in new_ids:
        assert conn.execute("SELECT COUNT(*) AS n FROM requirements WHERE case_id=?", (cid,)).fetchone()["n"] == 0
        assert conn.execute("SELECT COUNT(*) AS n FROM quotes WHERE case_id=?", (cid,)).fetchone()["n"] == 0
        assert C.get_case(conn, tid, cid)["stage"] == "可行性評估"


def _view(conn, tid, company, code):
    cid = conn.execute("SELECT id FROM cases WHERE tenant_id=? AND company_name=?", (tid, company)).fetchone()["id"]
    return next(v for v in C.field_views(conn, CFG, tid, cid) if v.field.code == code), cid


def test_unusable_date_or_number_counts_as_missing(conn):
    """素材只有「農曆年前」這種算不出來的說法，日期欄位算待補；選項對不上（展示間）仍交業務判斷，不退給客戶。"""
    tid = _tid(conn, "MQ")
    load_demo(conn, CFG, tid, "測試")
    v, cid = _view(conn, tid, "恆青聯合會計師事務所", "target_finish_date")
    assert v.status == "缺漏" and "農曆年前" in v.note
    assert C.lead_status(conn, CFG, tid, cid)[0] == "待補資料"
    assert {m["label"] for m in C.missing_items(conn, CFG, tid, cid) if m["status"] == "待補"} == {"期望完工日"}
    v2, cid2 = _view(conn, tid, "拾穗文創", "site_type")
    assert v2.status == "建議值" and v2.suggested == "展示間"
    assert C.lead_status(conn, CFG, tid, cid2)[0] == "線索"


def test_mail_settings_read_getter(monkeypatch):
    from casemgr.mailer import MailSettings
    for k in ("MAIL_MODE", "MAIL_TEST_TO", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    s = MailSettings.from_env({"MAIL_MODE": "test", "MAIL_TEST_TO": "a@b.c", "SMTP_HOST": "h", "SMTP_SSL": "1"}.get)
    assert (s.mode, s.test_to, s.host, s.use_ssl) == ("test", "a@b.c", "h", True)
    assert MailSettings.from_env().mode == "dryrun"


def test_mail_settings_reject_non_ascii(monkeypatch):
    import pytest
    from casemgr.mailer import MailSettings
    from casemgr.cases import CaseError
    for k in ("MAIL_MODE", "SMTP_USER"):
        monkeypatch.delenv(k, raising=False)
    g = {"MAIL_MODE": "test", "MAIL_TEST_TO": "a@b.c", "SMTP_HOST": "h", "MAIL_FROM": "a@b.c",
         "SMTP_USER": "<你的 Gmail>", "SMTP_PASSWORD": "abcd efgh ijkl mnop"}
    s = MailSettings.from_env(g.get)
    assert s.password == "abcdefghijklmnop"
    with pytest.raises(CaseError, match="SMTP_USER"):
        s.check()


def test_mail_addresses_strip_brackets():
    from casemgr.mailer import MailSettings
    g = {"MAIL_TEST_TO": "<a@gmail.com>", "SMTP_USER": " <b@gmail.com> ", "MAIL_FROM": '"<c@gmail.com>"'}
    s = MailSettings.from_env(g.get)
    assert (s.test_to, s.user, s.sender) == ("a@gmail.com", "b@gmail.com", "c@gmail.com")


def test_resend_delivery_payload(monkeypatch):
    import json as _json
    import urllib.error
    from email.message import EmailMessage
    from casemgr import mailer as M
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"{}"

    def fake(req, timeout=0):
        seen["url"], seen["body"], seen["auth"] = req.full_url, _json.loads(req.data), req.headers["Authorization"]
        return R()
    monkeypatch.setattr(M.urllib.request, "urlopen", fake)
    s = M.MailSettings(mode="test", sender="onboarding@resend.dev", test_to="a@b.c", resend_key="re_x")
    s.check()
    msg = EmailMessage(); msg["Subject"] = "[測試] 主旨"; msg.set_content("內文")
    msg.add_attachment(b"abc", maintype="application", subtype="octet-stream", filename="報價單.docx")
    M._deliver(s, msg, ["a@b.c"], "k")
    assert seen["url"] == "https://api.resend.com/emails" and seen["auth"] == "Bearer re_x"
    assert seen["body"]["to"] == ["a@b.c"] and seen["body"]["subject"] == "[測試] 主旨"
    assert seen["body"]["attachments"][0]["filename"] == "報價單.docx"

    def deny(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 403, "x", {}, __import__("io").BytesIO(b"nope"))
    monkeypatch.setattr(M.urllib.request, "urlopen", deny)
    import pytest
    with pytest.raises(RuntimeError, match="403"):
        M._deliver(s, msg, ["a@b.c"], "k")
