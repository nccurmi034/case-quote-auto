"""一鍵載入題目 10/14 展示資料（只載入目前這家公司）。

雲端（Streamlit Community Cloud）的資料庫重新啟動後會清空；展示前不必再手動上傳三份檔案，
按一次就把下列三樣依序匯入目前公司：
1. 案件追蹤表（歷史案件、歷史報價、追問），欄名對照用 config/history_mapping.json；
2. 訪談素材 zip（雜信隔離、轉寄去重，只匯入與目前公司同名資料夾的檔案）；
3. 業務整理的擷取結果檔（replay/新案候選_1014.json，只取目前公司的部分）。

做的事與在「歷史匯入」「素材匯入」「匯入擷取結果」三處手動上傳完全相同，所以重複載入不會重複計算
（歷史報價以單號、素材以內容指紋、擷取結果以欄位加值去重）。
不會寄任何信、不會建立報價、不會確認任何欄位：那些是逐字稿要求的人工確認點（[03:35][05:40]）。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .cases import CaseError, get_tenant
from .extraction import import_candidates
from .history import import_history, load_mapping
from .ingest import ingest_zip

ROOT = Path(__file__).resolve().parent.parent
DEMO_DATE = date(2026, 10, 14)
SOURCE_DIR = ROOT / "tests" / "fixtures" / "source"
TRACKING = SOURCE_DIR / "案件追蹤表_0915-1013.xlsx"
MATERIALS = SOURCE_DIR / "訪談素材_0915-1013.zip"
CANDIDATES = ROOT / "replay" / "新案候選_1014.json"


def missing_demo_files() -> list[str]:
    """回傳找不到的展示資料檔名（全部都在就是空串列）。"""
    return [p.name for p in (TRACKING, MATERIALS, CANDIDATES) if not p.exists()]


def load_demo(conn, cfg, tenant_id: int, actor: str) -> dict:
    """把 10/14 展示資料載入 tenant_id 這家公司。回傳 {"history": 統計, "files": 檔案數, "cases": 各案擷取結果數}。"""
    missing = missing_demo_files()
    if missing:
        raise CaseError("找不到展示資料檔：" + "、".join(missing))
    tenant = get_tenant(conn, tenant_id)
    plan = json.loads(CANDIDATES.read_text(encoding="utf-8-sig")).get("tenants", {})
    specs = plan.get(tenant["code"], [])
    gm_rule = (cfg.common.gm_margin_below, cfg.common.gm_total_incl_tax_at_least)
    history = import_history(conn, tenant_id, TRACKING.read_bytes(), load_mapping(), TRACKING.name, actor, gm_rule)
    files = ingest_zip(conn, cfg, tenant_id, MATERIALS.read_bytes(), actor, base_date=DEMO_DATE)
    cases = import_candidates(conn, cfg, tenant_id, specs, actor)
    return {"history": history, "files": len(files), "cases": cases}
