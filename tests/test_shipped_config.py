"""正式設定（config/）只放企劃書有依據的值，其餘待提供。"""
from datetime import date

import pytest

from casemgr import cases as C
from casemgr.config import load_config, pending_items
from casemgr.db import connect
from casemgr.pricing import PricingError, calculate_quote
from casemgr.xlsx_config import export_industry, import_industry
from casemgr.config import industry_from_dict

CFG = load_config()


def test_loads_with_pending_items():
    items = pending_items(CFG)
    assert any("人員名單" in i["項目"] for i in items)
    assert all(not t["staff"] for t in CFG.tenants)


def test_plan_values_kept():
    assert str(CFG.common.tax_rate) == "0.05"
    assert {d.isoformat() for d in CFG.common.holidays} == {"2026-09-25", "2026-09-28", "2026-10-09", "2026-10-26"}
    days = {k: (v.followup_workdays, v.quote_valid_days, v.quote_remind_days) for k, v in CFG.industries.items()}
    assert days == {"event": (2, 7, 2), "call_center": (3, 30, 5), "renovation": (3, 14, 3)}
    assert str(CFG.industries["event"].min_margin) == "0.18"


def test_no_invented_pricing():
    for ind in CFG.industries.values():
        assert not ind.params and not ind.pricing_items and not ind.derived


def test_call_center_quote_blocked_until_rates_provided():
    ind = CFG.industries["call_center"]
    with pytest.raises(PricingError, match="空值"):
        calculate_quote([("x", "x", 1000)], ind.mgmt_fee_rate, ind.target_margin, ind.min_margin)


def test_official_examples_with_shipped_rates():
    e, r = CFG.industries["event"], CFG.industries["renovation"]
    assert calculate_quote([("a", "A", 50550)], e.mgmt_fee_rate, e.target_margin, e.min_margin).floor_ex_tax == 69044
    assert calculate_quote([("b", "B", 206430)], r.mgmt_fee_rate, r.target_margin, r.min_margin).floor_ex_tax == 267145


def test_options_pending_accepts_other_values():
    conn = connect(":memory:")
    C.seed_tenants(conn, CFG)
    tid = conn.execute("SELECT id FROM tenants WHERE code='muqi'").fetchone()["id"]
    r = C.find_or_create_case(conn, tid, "某公司", None, date(2026, 10, 1), "x")
    C.confirm_field(conn, CFG, tid, r.case_id, "site_type", "辦公室", "x")   # 清單外，選項待補齊時不阻擋


def test_xlsx_roundtrip_keeps_pending_and_none_rates():
    ind = CFG.industries["call_center"]
    d = import_industry(export_industry(ind))
    assert d["pricing"]["mgmt_fee_rate"] is None and d["pending"] == ind.raw["pending"]
    assert industry_from_dict(d).mgmt_fee_rate is None
