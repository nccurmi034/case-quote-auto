import pytest

from casemgr.config import FieldDef
from casemgr.fieldio import auto_reason, fmt_value, options_hint, parse_value


def fd(t, **kw):
    return FieldDef(code="x", label="欄", type=t, required=False, **kw)


def test_roundtrip_by_type():
    assert fmt_value(fd("bool"), True) == "是" and parse_value(fd("bool"), "否") is False
    assert fmt_value(fd("number"), 90.0) == "90" and parse_value(fd("number"), "1,500,000") == 1500000
    assert parse_value(fd("number"), "2.5") == 2.5
    assert fmt_value(fd("multi"), ["電話", "文字"]) == "電話、文字"
    assert parse_value(fd("multi"), "電話、文字,LINE") == ["電話", "文字", "LINE"]
    assert parse_value(fd("date"), " 2026-12-01 ") == "2026-12-01"


def test_blank_and_errors():
    assert parse_value(fd("text"), "") is None and parse_value(fd("text"), float("nan")) is None
    with pytest.raises(ValueError):
        parse_value(fd("number"), "很多")
    with pytest.raises(ValueError):
        parse_value(fd("bool"), "也許")


def test_hint_and_reason():
    assert "選項：A、B" in options_hint(fd("enum", options=("A", "B")))
    assert auto_reason(False).startswith("採用系統建議值") and auto_reason(True).startswith("業務手動")
