"""資料檢視：九張表、只看自己公司、Excel 可開。"""
import io
import sqlite3

import pandas as pd

from casemgr import dataview as dv
from casemgr.cases import seed_tenants
from casemgr.config import load_config
from casemgr.db import connect


def test_tables_scoped_and_excel_roundtrip(tmp_path):
    cfg = load_config()
    conn = connect(str(tmp_path / "c.db"))
    seed_tenants(conn, cfg)
    t1, t2 = [r["id"] for r in conn.execute("SELECT id FROM tenants ORDER BY id LIMIT 2")]
    conn.execute("INSERT INTO cases(tenant_id, case_no, company_name, company_norm, stage) VALUES (?,?,?,?,?)",
                 (t1, "A-1", "甲公司", "甲", "可行性評估"))
    conn.execute("INSERT INTO cases(tenant_id, case_no, company_name, company_norm, stage) VALUES (?,?,?,?,?)",
                 (t2, "B-1", "乙公司", "乙", "可行性評估"))
    conn.commit()
    tables = dv.tenant_tables(conn, cfg, t1)
    assert list(tables["案件總表"]["案號"]) == ["A-1"]          # 不會看到別家的案件
    assert len(tables) == 9
    data = dv.to_excel(tables)
    book = pd.read_excel(io.BytesIO(data), sheet_name=None)
    assert "案件總表" in book and list(book["案件總表"]["客戶"]) == ["甲公司"]
    assert list(book["核准紀錄"].columns) == dv.TABLE_COLUMNS["核准紀錄"] and book["核准紀錄"].empty   # 空表也有分頁與欄位名稱


def test_tables_with_shipped_demo_data(tmp_path):
    """用題目的展示資料跑一次：追問紀錄的缺漏欄位格式不同也不能壞。"""
    from casemgr.demo_data import load_demo
    cfg = load_config()
    conn = connect(str(tmp_path / "d.db"))
    seed_tenants(conn, cfg)
    tid = conn.execute("SELECT id FROM tenants WHERE code='MQ'").fetchone()["id"]
    load_demo(conn, cfg, tid, "測試")
    tables = dv.tenant_tables(conn, cfg, tid)
    assert len(tables["案件總表"]) == 9 and len(tables["擷取結果與原句"]) > 0
    assert len(tables["追問紀錄"]) == 2 and tables["追問紀錄"]["缺漏欄位"].str.len().min() > 0
    assert dv.to_excel(tables)
