"""匯入業務整理的擷取結果檔（JSON）。

新案欄位由業務從來信、錄音逐字稿、筆記中擷取（每個值附原句），系統負責：
歸案、依來源優先排序、標出衝突與約數、列出缺漏與補件信、試算草稿。
擷取結果仍須業務在「需求確認與補件」逐欄確認後才能試算（逐字稿 [03:35]）。

檔案格式（同 replay/新案候選_1014.json）：
{"tenants": {"<試用公司代碼>": [
  {"company": 客戶公司, "email": 登記信箱或 null, "first_contact": "YYYY-MM-DD", "owner": 負責業務,
   "review_note": 需人工核對的原因（可省略）,
   "sources": [{"file": 素材檔名, "candidates": [{"field": 欄位代碼, "value": 值, "quote": 原句, "approximate": true/false}]}]}
]}}
來源檔要先在「素材匯入」匯入；擷取結果的日期用該來源的發言或來信日期。
"""
from __future__ import annotations

from datetime import date

from . import cases as C
from .ingest import assign_source


def import_candidates(conn, cfg, tenant_id: int, specs: list[dict], actor: str) -> list[dict]:
    """依擷取結果檔建立或歸入案件、把來源歸案、寫入擷取結果。回傳每案 {case_id, case_no, company, candidates}。"""
    tenant = C.get_tenant(conn, tenant_id)
    fields = {f.code for f in cfg.all_fields(tenant["industry"])}
    staff = {r["name"] for r in conn.execute("SELECT name FROM staff WHERE tenant_id=? AND active=1", (tenant_id,))}
    out = []
    for spec in specs:
        unknown = {c["field"] for s in spec["sources"] for c in s["candidates"]} - fields
        if unknown:
            raise C.CaseError(f"{spec['company']}：設定檔沒有這些欄位代碼：{'、'.join(sorted(unknown))}")
        owner = spec.get("owner") or None
        if owner and owner not in staff:
            raise C.CaseError(f"{spec['company']}：負責業務「{owner}」不在人員名單")
        m = C.find_or_create_case(conn, tenant_id, spec["company"], spec.get("email"),
                                  date.fromisoformat(spec["first_contact"]), actor)
        cid = m.case_id
        note = spec.get("review_note")
        conn.execute("UPDATE cases SET owner=COALESCE(?, owner), needs_review=?, review_note=COALESCE(?, review_note)"
                     " WHERE id=?", (owner, int(bool(note) or m.needs_review), note, cid))
        conn.commit()
        n = 0
        for src in spec["sources"]:
            row = conn.execute("SELECT id, case_id, received_on FROM sources WHERE tenant_id=? AND ref LIKE ?"
                               " AND duplicate_of IS NULL ORDER BY id LIMIT 1",
                               (tenant_id, "%" + src["file"])).fetchone()
            if row is None:
                raise C.CaseError(f"找不到素材 {src['file']}，請先在「素材匯入」匯入")
            if row["case_id"] != cid:
                assign_source(conn, tenant_id, row["id"], actor, case_id=cid)
            said = date.fromisoformat(row["received_on"])
            have = {(r["field"], r["value"]) for r in conn.execute(
                "SELECT field, value FROM candidates WHERE case_id=? AND source_id=?", (cid, row["id"]))}
            import json
            for cand in src["candidates"]:
                if (cand["field"], json.dumps(cand["value"], ensure_ascii=False)) in have:
                    continue  # 重複匯入同一檔不重複加
                C.add_candidate(conn, tenant_id, cid, row["id"], cand["field"], cand["value"], said,
                                cand.get("quote", ""), bool(cand.get("approximate")))
                n += 1
        C.log_event(conn, tenant_id, cid, "匯入擷取結果", actor, candidates=n)
        conn.commit()
        case = C.get_case(conn, tenant_id, cid)
        out.append({"case_id": cid, "case_no": case["case_no"], "company": case["company_name"], "candidates": n})
    return out


def save_reply(conn, cfg, tenant_id: int, case_id: int, text: str, received_on: date, items: list[dict],
               actor: str) -> dict:
    """把業務貼上的客戶回信存成「客戶來信」來源，並把業務勾選採用的欄位值寫成擷取結果。

    items：[{"field", "value", "quote", "approximate"}]，值已由業務看過、必要時改過。
    回信全文一定留存（可疑來信也照 detect_suspicious 標記），所以信裡的指令不會被執行。
    擷取結果仍須在「需求確認與補件」逐欄確認才算數。"""
    text = (text or "").strip()
    if not text:
        raise C.CaseError("請先貼上客戶回信")
    case = C.get_case(conn, tenant_id, case_id)
    fields = {f.code for f in cfg.all_fields(C.get_tenant(conn, tenant_id)["industry"])}
    bad = {i["field"] for i in items} - fields
    if bad:
        raise C.CaseError(f"設定檔沒有這些欄位代碼：{'、'.join(sorted(bad))}")
    sid, dup = C.register_source(conn, tenant_id, case_id, "客戶來信", received_on, text,
                                 ref=f"貼上回信 {received_on.isoformat()}", sender=case["contact_email"] or "",
                                 sent_at=received_on.isoformat(), suspicious_patterns=cfg.common.suspicious_patterns)
    if dup:
        return {"source_id": sid, "added": 0, "duplicate": True, "suspicious": None}
    for it in items:
        C.add_candidate(conn, tenant_id, case_id, sid, it["field"], it["value"], received_on,
                        it.get("quote", ""), bool(it.get("approximate")))
    C.log_event(conn, tenant_id, case_id, "貼上客戶回信", actor, source=sid, candidates=len(items))
    conn.commit()
    sus = conn.execute("SELECT suspicious_reason FROM sources WHERE id=?", (sid,)).fetchone()[0]
    return {"source_id": sid, "added": len(items), "duplicate": False, "suspicious": sus}
