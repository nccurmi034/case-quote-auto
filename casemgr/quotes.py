"""報價版本：保存試算結果與所需核准角色。核准、寄送於下一步驟實作。"""
from __future__ import annotations

import json
from datetime import date

from .cases import CaseError, get_case, get_tenant, log_event
from .config import Config
from .pricing import QuoteResult, required_approvals


def save_quote_version(conn, cfg: Config, tenant_id: int, case_id: int, q: QuoteResult,
                       quote_date: date, actor: str) -> int:
    case = get_case(conn, tenant_id, case_id)
    if case["stage"] not in ("提案", "範圍確認", "議價"):
        raise CaseError("需求確認並進入提案階段後才能建立報價版本")
    get_tenant(conn, tenant_id)
    roles = required_approvals(q.margin, q.total_incl_tax,
                               cfg.common.gm_margin_below, cfg.common.gm_total_incl_tax_at_least)
    ver = conn.execute("SELECT COALESCE(MAX(version),0)+1 AS v FROM quotes WHERE case_id=?",
                       (case_id,)).fetchone()["v"]
    # 新版本產生時，舊的未寄出版本作廢，需重新送核
    conn.execute("UPDATE quotes SET status='作廢' WHERE case_id=? AND status IN ('待送核','待加簽','已核准')",
                 (case_id,))
    items = [{"code": i.code, "label": i.label, "amount": int(i.amount)} for i in q.items]
    cur = conn.execute(
        "INSERT INTO quotes (case_id, version, quote_date, cost, mgmt_fee, suggested_ex_tax, floor_ex_tax,"
        " price_ex_tax, total_incl_tax, margin, items, required_roles, created_by)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (case_id, ver, quote_date.isoformat(), int(q.cost), int(q.mgmt_fee), int(q.suggested_ex_tax),
         int(q.floor_ex_tax), int(q.price_ex_tax), int(q.total_incl_tax), str(q.margin),
         json.dumps(items, ensure_ascii=False), json.dumps(roles, ensure_ascii=False), actor),
    )
    log_event(conn, tenant_id, case_id, "建立報價版本", actor, version=ver, price_ex_tax=int(q.price_ex_tax),
              manual_price=q.manual_price, required_roles=roles)
    conn.commit()
    return cur.lastrowid
