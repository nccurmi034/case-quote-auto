"""題目交付回放：12 筆新案、補件信、週報都能用正式設定與題目素材產出。"""
import importlib.util
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("replay_1014", ROOT / "scripts" / "replay_1014.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_replay_outputs(tmp_path, monkeypatch):
    monkeypatch.setenv("MAIL_MODE", "dryrun")
    monkeypatch.setenv("MAIL_OUTBOX_DIR", str(tmp_path / "outbox"))
    mod = _load()
    out = tmp_path / "out"
    s = mod.build(out, mod.SRC / "訪談素材_0915-1013.zip", mod.SRC / "案件追蹤表_0915-1013.xlsx",
                  ROOT / "replay" / "新案候選_1014.json")
    cases = {c["company"]: c for t in s["tenants"].values() for c in t["cases"]}
    assert len(cases) == 12
    assert all(not t["unassigned"] for t in s["tenants"].values())
    # 森果條件與試算說明一致的含稅總價
    assert cases["森果生活"]["draft"].endswith("19,420,632")
    # 必填缺漏照實列出，不自行補值
    assert cases["暖丘寵物"]["need"] == ["含外撥"]
    assert cases["北辰牙醫診所"]["need"] == ["預計啟動日", "預算（未稅）"]
    assert cases["恆青聯合會計師事務所"]["draft"].startswith("無法試算")
    # 約數也要請客戶確認；沒有信箱的不寄
    letters = {no for t in s["tenants"].values() for no, st, _ in t["letters"]}
    assert len(letters) == 9
    assert not any(no.startswith("TMP") for no in letters)
    assert len(list((tmp_path / "outbox").glob("*補件*.eml"))) == 9
    assert len(list((out / "週報").glob("*.html"))) == 3
    wb = load_workbook(out / "新案整理結果_1014.xlsx")
    assert wb.sheetnames[0] == "總覽" and wb["總覽"].max_row == 13
    # 不替人確認：沒有任何欄位被標成已確認，也沒有報價
    import sqlite3
    conn = sqlite3.connect(out / "replay.db")
    assert conn.execute("SELECT COUNT(*) FROM quotes q JOIN cases c ON c.id=q.case_id "
                        "WHERE c.case_no LIKE '%-2610-%'").fetchone()[0] == 0
