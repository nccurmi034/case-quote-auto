"""讀取產業與共用設定（R01）。設定檔放在 config/，換產業只換設定不改程式。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


@dataclass(frozen=True)
class FieldDef:
    code: str
    label: str
    type: str
    required: bool
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Industry:
    code: str
    name: str
    followup_workdays: int
    quote_valid_days: int
    quote_remind_days: int
    mgmt_fee_rate: Decimal
    target_margin: Decimal
    min_margin: Decimal
    fields: tuple[FieldDef, ...]


@dataclass(frozen=True)
class CommonConfig:
    tax_rate: Decimal
    holidays: frozenset[date]
    gm_margin_below: Decimal
    gm_total_incl_tax_at_least: Decimal
    lead_fields: tuple[FieldDef, ...]
    suspicious_patterns: tuple[tuple[str, str], ...] = ()


@dataclass
class Config:
    common: CommonConfig
    industries: dict[str, Industry] = field(default_factory=dict)
    tenants: list[dict] = field(default_factory=list)

    def all_fields(self, industry_code: str) -> tuple[FieldDef, ...]:
        return self.common.lead_fields + self.industries[industry_code].fields


VALID_TYPES = {"text", "email", "date", "number", "bool", "enum", "multi"}


def _field(d: dict) -> FieldDef:
    if d["type"] not in VALID_TYPES:
        raise ValueError(f"欄位 {d['code']} 型別不合法：{d['type']}")
    if d["type"] in {"enum", "multi"} and not d.get("options"):
        raise ValueError(f"欄位 {d['code']} 為列舉但沒有選項")
    return FieldDef(d["code"], d["label"], d["type"], bool(d.get("required")), tuple(d.get("options", ())))


def _rate(value: str, name: str) -> Decimal:
    r = Decimal(value)
    if not (Decimal(0) <= r < Decimal(1)):
        raise ValueError(f"{name} 必須介於 0 與 1 之間：{value}")
    return r


def load_industry(path: Path) -> Industry:
    d = json.loads(path.read_text(encoding="utf-8"))
    fields = tuple(_field(f) for f in d["fields"])
    codes = [f.code for f in fields]
    if len(codes) != len(set(codes)):
        raise ValueError(f"{path.name} 欄位代碼重複")
    p = d["pricing"]
    target, minimum = _rate(p["target_margin"], "目標毛利率"), _rate(p["min_margin"], "最低毛利率")
    if minimum > target:
        raise ValueError(f"{path.name} 最低毛利率不可高於目標毛利率")
    return Industry(
        code=d["code"], name=d["name"],
        followup_workdays=int(d["followup_workdays"]),
        quote_valid_days=int(d["quote_valid_days"]),
        quote_remind_days=int(d["quote_remind_days"]),
        mgmt_fee_rate=_rate(p["mgmt_fee_rate"], "管理費率"),
        target_margin=target, min_margin=minimum, fields=fields,
    )


def load_config(config_dir: Path = CONFIG_DIR) -> Config:
    c = json.loads((config_dir / "common.json").read_text(encoding="utf-8"))
    common = CommonConfig(
        tax_rate=_rate(c["tax_rate"], "稅率"),
        holidays=frozenset(date.fromisoformat(h) for h in c["holidays"]),
        gm_margin_below=Decimal(c["approval"]["gm_margin_below"]),
        gm_total_incl_tax_at_least=Decimal(c["approval"]["gm_total_incl_tax_at_least"]),
        lead_fields=tuple(_field(f) for f in c["lead_fields"]),
        suspicious_patterns=tuple((p["pattern"], p["reason"]) for p in c.get("suspicious_patterns", [])),
    )
    cfg = Config(common=common)
    for p in sorted((config_dir / "industries").glob("*.json")):
        ind = load_industry(p)
        clash = {f.code for f in ind.fields} & {f.code for f in common.lead_fields}
        if clash:
            raise ValueError(f"{p.name} 欄位與共用欄位重複：{clash}")
        cfg.industries[ind.code] = ind
    cfg.tenants = json.loads((config_dir / "tenants.json").read_text(encoding="utf-8"))["tenants"]
    for t in cfg.tenants:
        if t["industry"] not in cfg.industries:
            raise ValueError(f"試用公司 {t['name']} 的產業 {t['industry']} 沒有設定檔")
    return cfg
