"""需求欄位的顯示與輸入轉換：讓業務在一張表裡直接改值，不必輸入 JSON。"""
from __future__ import annotations

import re
from typing import Any

from .config import FieldDef


def fmt_value(f: FieldDef, v: Any) -> str:
    """把欄位值轉成人看得懂的文字。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, list):
        return "、".join(str(x) for x in v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def parse_value(f: FieldDef, text: Any) -> Any:
    """把表格裡的文字轉回欄位型別；空白回 None。無法轉換時丟 ValueError。"""
    if text is None:
        return None
    s = str(text).strip()
    if not s or s.lower() in ("nan", "none"):
        return None
    if f.type == "bool":
        if s in ("是", "true", "True", "TRUE", "1", "Y", "y"):
            return True
        if s in ("否", "false", "False", "FALSE", "0", "N", "n"):
            return False
        raise ValueError(f"「{f.label}」請填「是」或「否」")
    if f.type == "number":
        try:
            n = float(s.replace(",", ""))
        except ValueError as exc:
            raise ValueError(f"「{f.label}」要填數字") from exc
        return int(n) if n.is_integer() else n
    if f.type == "multi":
        return [p for p in re.split(r"[、,，;；/]+", s) if p.strip()]
    return s


def options_hint(f: FieldDef) -> str:
    """表格最後一欄的提示：可填選項、單位、格式。"""
    parts = []
    if f.options:
        parts.append("選項：" + "、".join(f.options))
    if f.type == "bool":
        parts.append("填：是／否")
    if f.type == "date":
        parts.append("格式：YYYY-MM-DD")
    if f.type == "multi":
        parts.append("多個用「、」分隔")
    if f.unit:
        parts.append(f"單位：{f.unit}")
    return "；".join(parts)


def auto_reason(changed: bool, source_hint: str = "") -> str:
    """沒有另外填理由時，自動記錄採用依據。"""
    return "業務手動輸入／修正" if changed else ("採用系統建議值" + (f"（{source_hint}）" if source_hint else ""))
