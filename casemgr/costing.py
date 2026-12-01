"""依已確認需求與產業設定算出計價項目（每項四捨五入到元），再交給 pricing 試算。"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping

from .formula import FormulaError, evaluate
from .pricing import PricingError, calculate_quote, to_yuan


def compute_items(ind, values: Mapping[str, Any]) -> tuple[dict, list[tuple[str, str, Decimal]]]:
    """回傳（衍生值, 計價項目）。未確認的欄位視為空值，公式用到空值即阻擋試算。"""
    env: dict[str, Any] = {f.code: None for f in ind.fields}
    env.update({k: None for k in ("contact", "contact_email", "start_date", "budget")})
    env.update({k: Decimal(v) for k, v in ind.params.items()})
    env.update({k: v for k, v in values.items() if v is not None})
    derived = {}
    try:
        for code, _label, formula in ind.derived:
            derived[code] = env[code] = evaluate(formula, env)
        items = []
        for code, label, formula in ind.pricing_items:
            v = evaluate(formula, env)
            if isinstance(v, bool) or not isinstance(v, Decimal):
                raise FormulaError(f"計價項目 {label} 的結果不是金額：{v}")
            items.append((code, label, to_yuan(v)))
    except FormulaError as exc:
        raise PricingError(f"依設定計算失敗：{exc}") from exc
    return derived, items


def run_regression(ind) -> list[str]:
    """設定生效前以已知算例回歸。expected 可含 cost、mgmt_fee、suggested_ex_tax、floor_ex_tax、total_incl_tax、items。"""
    failures = []
    for case in ind.regression:
        name = case.get("name", "未命名算例")
        try:
            _, items = compute_items(ind, case.get("inputs", {}))
            q = calculate_quote(items, ind.mgmt_fee_rate, ind.target_margin, ind.min_margin)
        except PricingError as exc:
            failures.append(f"{name}：{exc}")
            continue
        exp = case.get("expected", {})
        got = {"cost": q.cost, "mgmt_fee": q.mgmt_fee, "suggested_ex_tax": q.suggested_ex_tax,
               "floor_ex_tax": q.floor_ex_tax, "total_incl_tax": q.total_incl_tax}
        for k, v in exp.items():
            if k == "items":
                gi = {c: a for c, _, a in items}
                for ic, iv in v.items():
                    if gi.get(ic) != Decimal(str(iv)):
                        failures.append(f"{name}：項目 {ic} 應為 {iv}，算出 {gi.get(ic)}")
            elif got.get(k) != Decimal(str(v)):
                failures.append(f"{name}：{k} 應為 {v}，算出 {got.get(k)}")
    return failures


def confirmed_values(conn, cfg, tenant_id: int, case_id: int) -> dict:
    from .cases import field_views
    return {v.field.code: v.confirmed for v in field_views(conn, cfg, tenant_id, case_id) if v.status == "已確認"}


def case_items(conn, cfg, tenant_id: int, case_id: int):
    """依案件已確認的需求與該公司產業設定算出計價項目。"""
    from .cases import get_tenant
    ind = cfg.industries[get_tenant(conn, tenant_id)["industry"]]
    if not ind.pricing_items:
        raise PricingError(f"{ind.name} 設定沒有計價項目公式")
    return compute_items(ind, confirmed_values(conn, cfg, tenant_id, case_id))
