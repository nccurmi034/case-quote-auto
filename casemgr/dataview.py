"""資料檢視：把目前公司的後端資料整理成幾張表，可在畫面瀏覽、下載成 Excel（再匯入 Google Sheets）。

只讀、只看登入者所屬公司（每張表都帶 tenant_id 條件）。報價版本含成本與毛利，屬公司內部資料，
所以這個頁面只給登入的員工看，不是給客戶的文件。
"""
from __future__ import annotations

import io
import json
from typing import Any

import pandas as pd


def _j(text: Any, default: Any = None) -> Any:
    try:
        return json.loads(text) if text not in (None, "") else default
    except (TypeError, ValueError):
        return text


def _plain(v: Any) -> str:
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (list, tuple)):
        return "、".join(_plain(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else str(v)


def _field_label(x: Any, labels: dict) -> str:
    """追問紀錄裡缺漏欄位可能是代碼字串，也可能是 {code, label, ...}。"""
    if isinstance(x, dict):
        return str(x.get("label") or labels.get(x.get("code"), x.get("code", "")))
    return labels.get(x, str(x))


TABLE_COLUMNS = {
    "案件總表": ["案號", "客戶", "登記信箱", "負責業務", "階段", "人工核對", "首次接觸日", "建立時間"],
    "需求確認值": ["案號", "欄位", "確認值", "確認人", "採用理由", "版次", "確認時間"],
    "擷取結果與原句": ["案號", "欄位", "擷取值", "原句", "發言日", "約數", "來源類型", "來源檔"],
    "報價版本（內部）": ["案號", "版次", "報價日", "狀態", "成本（內部）", "管理費（內部）", "未稅建議", "未稅底價（內部）",
                 "採用未稅", "含稅總價", "毛利率（內部）", "所需核准", "建立者", "建立時間"],
    "核准紀錄": ["報價", "角色", "核准人", "決定", "意見", "時間"],
    "寄送紀錄": ["案號", "類型", "版本", "收件", "副本", "實際投遞", "主旨", "狀態", "錯誤", "操作者", "時間"],
    "追問紀錄": ["案號", "補件信寄出日", "回覆期限", "缺漏欄位", "已回覆日"],
    "歷史報價": ["案號", "報價單號", "報價日", "報價日依據", "寄出日", "核准欄原值", "有核准紀錄", "未稅", "含稅", "異常", "處理日"],
    "異動紀錄": ["時間", "案號", "事件", "操作者", "內容"],
}


def tenant_tables(conn, cfg, tenant_id: int) -> dict[str, pd.DataFrame]:
    tenant = conn.execute("SELECT * FROM tenants WHERE id=?", (tenant_id,)).fetchone()
    labels = {f.code: f.label for f in cfg.all_fields(tenant["industry"])}
    case_no = {r["id"]: r["case_no"] for r in conn.execute("SELECT id, case_no FROM cases WHERE tenant_id=?", (tenant_id,))}
    q = lambda sql, *a: [dict(r) for r in conn.execute(sql, a)]   # noqa: E731

    cases = pd.DataFrame([{
        "案號": r["case_no"], "客戶": r["company_name"], "登記信箱": r["contact_email"] or "", "負責業務": r["owner"] or "",
        "階段": r["stage"], "人工核對": r["review_note"] or ("待核對" if r["needs_review"] else ""),
        "首次接觸日": r["first_contact_on"] or "", "建立時間": r["created_at"],
    } for r in q("SELECT * FROM cases WHERE tenant_id=? ORDER BY id", tenant_id)])

    latest: dict[tuple[int, str], dict] = {}
    for r in q("SELECT r.* FROM requirements r JOIN cases c ON c.id=r.case_id WHERE c.tenant_id=? ORDER BY r.version, r.id", tenant_id):
        latest[(r["case_id"], r["field"])] = r
    req = pd.DataFrame([{
        "案號": case_no.get(cid, ""), "欄位": labels.get(f, f), "確認值": _plain(_j(r["value"])), "確認人": r["confirmed_by"],
        "採用理由": r["reason"] or "", "版次": r["version"], "確認時間": r["confirmed_at"],
    } for (cid, f), r in sorted(latest.items(), key=lambda kv: (case_no.get(kv[0][0], ""), kv[0][1]))])

    cand = pd.DataFrame([{
        "案號": case_no.get(r["case_id"], ""), "欄位": labels.get(r["field"], r["field"]), "擷取值": _plain(_j(r["value"])),
        "原句": r["quote"] or "", "發言日": r["said_on"], "約數": "是" if r["approximate"] else "",
        "來源類型": r["kind"], "來源檔": r["ref"] or "",
    } for r in q("SELECT c.*, s.kind, s.ref FROM candidates c JOIN sources s ON s.id=c.source_id"
                 " JOIN cases k ON k.id=c.case_id WHERE k.tenant_id=? ORDER BY c.case_id, c.id", tenant_id)])

    quotes_raw = q("SELECT q.* FROM quotes q JOIN cases c ON c.id=q.case_id WHERE c.tenant_id=? ORDER BY q.case_id, q.version", tenant_id)
    quote_no = {r["id"]: f"{case_no.get(r['case_id'], '')} v{r['version']}" for r in quotes_raw}
    quotes = pd.DataFrame([{
        "案號": case_no.get(r["case_id"], ""), "版次": r["version"], "報價日": r["quote_date"], "狀態": r["status"],
        "成本（內部）": r["cost"], "管理費（內部）": r["mgmt_fee"], "未稅建議": r["suggested_ex_tax"],
        "未稅底價（內部）": r["floor_ex_tax"], "採用未稅": r["price_ex_tax"], "含稅總價": r["total_incl_tax"],
        "毛利率（內部）": r["margin"], "所需核准": _plain(_j(r["required_roles"], [])),
        "建立者": r["created_by"], "建立時間": r["created_at"],
    } for r in quotes_raw])

    appr = pd.DataFrame([{
        "報價": quote_no.get(r["quote_id"], r["quote_id"]), "角色": r["role"], "核准人": r["approver"],
        "決定": r["decision"], "意見": r["note"] or "", "時間": r["at"],
    } for r in q("SELECT a.* FROM approvals a JOIN quotes q ON q.id=a.quote_id JOIN cases c ON c.id=q.case_id"
                 " WHERE c.tenant_id=? ORDER BY a.id", tenant_id)])

    outbox = pd.DataFrame([{
        "案號": case_no.get(r["case_id"], "（週報）"), "類型": r["send_type"], "版本": r["doc_version"], "收件": r["to_addr"],
        "副本": r["cc_addr"] or "", "實際投遞": r["delivered_to"] or "", "主旨": r["subject"], "狀態": r["status"],
        "錯誤": r["error"] or "", "操作者": r["actor"], "時間": r["at"],
    } for r in q("SELECT * FROM outbox WHERE tenant_id=? ORDER BY id", tenant_id)])

    follow = pd.DataFrame([{
        "案號": case_no.get(r["case_id"], ""), "補件信寄出日": r["sent_on"], "回覆期限": r["due_on"],
        "缺漏欄位": _plain([_field_label(x, labels) for x in (_j(r["missing_fields"], []) or [])]), "已回覆日": r["resolved_on"] or "",
    } for r in q("SELECT f.* FROM followups f JOIN cases c ON c.id=f.case_id WHERE c.tenant_id=? ORDER BY f.id", tenant_id)])

    hist = pd.DataFrame([{
        "案號": case_no.get(r["case_id"], ""), "報價單號": r["quote_no"] or "", "報價日": r["quote_date"] or "",
        "報價日依據": r["quote_date_basis"] or "", "寄出日": r["sent_on"] or "", "核准欄原值": r["approval"] or "",
        "有核准紀錄": "是" if r["approved"] else "否", "未稅": r["price_ex_tax"], "含稅": r["price_incl_tax"],
        "異常": r["anomaly"] or "", "處理日": r["fixed_on"] or "",
    } for r in q("SELECT * FROM history_quotes WHERE tenant_id=? ORDER BY id", tenant_id)])

    events = pd.DataFrame([{
        "時間": r["at"], "案號": case_no.get(r["case_id"], ""), "事件": r["kind"], "操作者": r["actor"],
        "內容": _plain(_j(r["detail"], "")),
    } for r in q("SELECT * FROM events WHERE tenant_id=? ORDER BY id DESC LIMIT 2000", tenant_id)])

    out = {"案件總表": cases, "需求確認值": req, "擷取結果與原句": cand, "報價版本（內部）": quotes, "核准紀錄": appr,
           "寄送紀錄": outbox, "追問紀錄": follow, "歷史報價": hist, "異動紀錄": events}
    # 沒有資料的表也要保留欄位名稱（否則匯出與試算表同步時整張表只剩空白標題）
    return {n: (df if len(df.columns) else pd.DataFrame(columns=TABLE_COLUMNS[n])) for n, df in out.items()}


def to_excel(tables: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in tables.items():
            df = df if len(df.columns) else pd.DataFrame({"（沒有資料）": []})
            df.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            ws.freeze_panes = "A2"
            for i, col in enumerate(df.columns, 1):
                width = max([len(str(col))] + [len(str(v)) for v in df[col].head(200)]) if len(df) else len(str(col))
                ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(8, width * 1.6 + 2), 60)
    return buf.getvalue()
