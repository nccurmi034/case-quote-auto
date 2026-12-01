"""讀取產業與共用設定（R01）。設定檔放在 config/，換產業只換設定不改程式。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional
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
    options_pending: bool = False      # 選項不完整（待企業提供），暫不阻擋清單外的值
    source: str = ""                   # 企劃書依據


@dataclass(frozen=True, eq=False)
class Industry:
    code: str
    name: str
    followup_workdays: int
    quote_valid_days: int
    quote_remind_days: int
    mgmt_fee_rate: Optional[Decimal]   # None＝待提供，試算會被阻擋
    target_margin: Optional[Decimal]
    min_margin: Optional[Decimal]
    fields: tuple[FieldDef, ...]
    pending: tuple = ()                # 待企業提供的設定（{"項目","影響"}）
    params: dict = field(default_factory=dict)          # 參數（單價等）
    derived: tuple = ()                                 # ((代碼, 名稱, 公式), ...)
    pricing_items: tuple = ()                           # ((代碼, 名稱, 公式), ...)
    regression: tuple = ()                              # 已知算例
    raw: dict = field(default_factory=dict, compare=False, hash=False)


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
    if d["type"] in {"enum", "multi"} and not d.get("options") and not d.get("options_pending"):
        raise ValueError(f"欄位 {d['code']} 為列舉但沒有選項")
    return FieldDef(d["code"], d["label"], d["type"], bool(d.get("required")), tuple(d.get("options", ())),
                    bool(d.get("options_pending")), d.get("source", ""))


def _rate(value, name: str) -> Decimal:
    r = Decimal(str(value))
    if not (Decimal(0) <= r < Decimal(1)):
        raise ValueError(f"{name} 必須介於 0 與 1 之間：{value}")
    return r


LEAD_CODES = {"contact", "contact_email", "start_date", "budget"}


def industry_from_dict(d: dict, name: str = "設定", lead_codes: set[str] = LEAD_CODES) -> Industry:
    """檢查並建立產業設定：代碼唯一、前序依賴、型別、必填、率值範圍，最後跑已知算例回歸。"""
    from .formula import FormulaError, check_definitions

    for key in ("code", "name", "fields", "pricing", "followup_workdays", "quote_valid_days", "quote_remind_days"):
        if key not in d or d[key] in (None, ""):
            raise ValueError(f"{name} 缺少必填設定：{key}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", d["code"]):
        raise ValueError(f"{name} 產業代碼只能用小寫英文、數字、底線：{d['code']}")
    fields = tuple(_field(f) for f in d["fields"])
    codes = [f.code for f in fields]
    if len(codes) != len(set(codes)):
        raise ValueError(f"{name} 欄位代碼重複")
    for k in ("followup_workdays", "quote_valid_days", "quote_remind_days"):
        if int(d[k]) < 0:
            raise ValueError(f"{name} {k} 不可為負數")
    p = d["pricing"]
    opt = lambda k, label: None if p.get(k) in (None, "", "None", "待提供") else _rate(p[k], label)  # noqa: E731
    fee, target, minimum = opt("mgmt_fee_rate", "管理費率"), opt("target_margin", "目標毛利率"), opt("min_margin", "最低毛利率")
    if target is not None and minimum is not None and minimum > target:
        raise ValueError(f"{name} 最低毛利率不可高於目標毛利率")
    params = {k: str(v) for k, v in (d.get("params") or {}).items()}
    for k, v in params.items():
        try:
            Decimal(v)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{name} 參數 {k} 不是數字：{v}") from exc
    derived = tuple((x["code"], x["label"], x["formula"]) for x in d.get("derived", []))
    items = tuple((x["code"], x["label"], x["formula"]) for x in d.get("pricing_items", []))
    known = set(codes) | set(lead_codes) | set(params)
    if len(known) != len(codes) + len(set(lead_codes)) + len(params):
        raise ValueError(f"{name} 參數代碼與欄位代碼重複")
    try:
        check_definitions([(c, f) for c, _, f in derived + items], known)
    except FormulaError as exc:
        raise ValueError(f"{name} 公式檢查失敗：{exc}") from exc
    ind = Industry(
        code=d["code"], name=d["name"],
        followup_workdays=int(d["followup_workdays"]),
        quote_valid_days=int(d["quote_valid_days"]),
        quote_remind_days=int(d["quote_remind_days"]),
        mgmt_fee_rate=fee,
        target_margin=target, min_margin=minimum, fields=fields,
        pending=tuple(d.get("pending", [])),
        params=params, derived=derived, pricing_items=items,
        regression=tuple(d.get("regression", [])), raw=d,
    )
    from .costing import run_regression
    failures = run_regression(ind)
    if failures:
        raise ValueError(f"{name} 算例回歸未通過：" + "；".join(failures))
    return ind


def load_industry(path: Path) -> Industry:
    return industry_from_dict(json.loads(path.read_text(encoding="utf-8")), path.name)


def pending_items(cfg: "Config") -> list[dict]:
    """列出所有待企業提供的設定，供介面提示與提問文件使用。"""
    out = []
    for t in cfg.tenants:
        if not t.get("staff"):
            out.append({"範圍": t["name"], "項目": "人員名單（姓名、角色：業務／業務主管／總經理、信箱）",
                        "影響": "未設定前無法核准報價、寄送副本與週報"})
    for ind in cfg.industries.values():
        for item in ind.pending:
            if isinstance(item, dict):
                out.append({"範圍": ind.name, "項目": item.get("項目", ""), "影響": item.get("影響", "")})
            else:
                out.append({"範圍": ind.name, "項目": str(item), "影響": ""})
    return out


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
    for p in sorted((config_dir / "industries").glob("*.json")):  # history/ 子資料夾不讀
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
