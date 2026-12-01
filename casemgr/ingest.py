"""素材批次匯入：EML 來信與文字檔（逐字稿、業務筆記）。

- 電子報、自動回覆（含休假回覆）隔離，不建案。
- 轉寄信取出原寄件人、原發送時間與原文計算指紋，同一封信被反覆轉寄只計一次。
- 依寄件人信箱對到既有案件；對不到的放在「待歸案」，由業務指定或建立案件。
- 文字檔的來源類型與日期從檔名與內容讀（筆記_<業務>_MMDD.txt、錄音_MMDD_HHMM.txt、「錄音日期：」），
  相對日期要以發言日推算，不能用匯入當天（逐字稿 [02:08]）。
- 可直接上傳題目的素材 zip；只匯入資料夾名稱與目前試用公司相同的檔案。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from typing import Optional

from .cases import CaseError, find_or_create_case, get_case, log_event, normalize_email, register_source
from .config import Config

_AUTO_SUBJECT = re.compile(r"自動回覆|自动回复|休假|不在辦公室|out of (the )?office|automatic reply|auto(-| )?reply", re.I)
_FWD_MARK = re.compile(r"-{2,}\s*(Forwarded message|原始郵件|轉寄郵件|轉寄的郵件|Original Message)\s*-{2,}", re.I)
_HDR = re.compile(r"^\s*(From|寄件者|寄件人|Date|Sent|日期|傳送時間|Subject|主旨|To|收件者)\s*[:：]\s*(.*)$", re.I)


def _norm_date(raw: str) -> str:
    raw = (raw or "").strip()
    try:
        return parsedate_to_datetime(raw).strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError, IndexError):
        pass
    m = re.search(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?.*?(\d{1,2}):(\d{2})", raw)
    if m:
        y, mo, d, h, mi = map(int, m.groups())
        if re.search(r"下午|PM", raw, re.I) and h < 12:
            h += 12
        return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}"
    return raw


def _addr(raw: str) -> str:
    pairs = getaddresses([raw or ""])
    return normalize_email(pairs[0][1]) if pairs and pairs[0][1] else normalize_email(raw) or ""


def _split_forward(body: str) -> Optional[dict]:
    """找出最內層的轉寄原信：回傳原寄件人、原發送時間與原文。"""
    parts = _FWD_MARK.split(body)
    if len(parts) < 3:
        return None
    inner = parts[-1]
    lines = inner.strip("\n").splitlines()
    hdr, i = {}, 0
    while i < len(lines) and (lines[i].strip() == "" or _HDR.match(lines[i])):
        m = _HDR.match(lines[i])
        if m:
            key = m.group(1).lower()
            key = {"寄件者": "from", "寄件人": "from", "日期": "date", "sent": "date", "傳送時間": "date"}.get(key, key)
            hdr[key] = m.group(2)
        i += 1
    if "from" not in hdr:
        return None
    return {"sender": _addr(hdr["from"]), "sent_at": _norm_date(hdr.get("date", "")),
            "body": "\n".join(lines[i:]).strip()}


def parse_eml(content: bytes) -> dict:
    msg = BytesParser(policy=policy.default).parsebytes(content)
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part else ""
    if body_part is not None and body_part.get_content_type() == "text/html":
        body = re.sub(r"<[^>]+>", " ", body)
    subject = str(msg.get("Subject", ""))
    noise = None
    if msg.get("List-Unsubscribe") or str(msg.get("Precedence", "")).lower() in ("bulk", "list"):
        noise = "電子報"
    elif str(msg.get("Auto-Submitted", "no")).lower() != "no" or msg.get("X-Autoreply") or _AUTO_SUBJECT.search(subject):
        noise = "自動回覆"
    try:
        sent = parsedate_to_datetime(str(msg.get("Date")))
    except (TypeError, ValueError):
        sent = None
    out = {"sender": _addr(str(msg.get("From", ""))), "subject": subject,
           "sent_at": sent.strftime("%Y-%m-%dT%H:%M") if sent else "",
           "received_on": sent.date() if sent else None, "body": body.strip(), "noise": noise,
           "message_id": str(msg.get("Message-ID", "")).strip(), "forwarded": None}
    fwd = _split_forward(out["body"])
    if fwd:
        out["forwarded"] = fwd
    return out


_REC_DATE = re.compile(r"錄音日期\s*[:：]\s*(\d{4})-(\d{1,2})-(\d{1,2})")


def text_meta(filename: str, text: str, base: date) -> tuple[Optional[str], Optional[date]]:
    """從文字檔檔名與內容判斷來源類型與日期。年份取不晚於基準日的那一年。"""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    kind = "錄音逐字稿" if name.startswith("錄音") else ("業務筆記" if name.startswith("筆記") else None)
    m = _REC_DATE.search(text or "")
    if m:
        return kind or "錄音逐字稿", date(*map(int, m.groups()))
    mm = re.search(r"_(\d{2})(\d{2})(?:_\d{4})?\.(txt|md)$", name)
    if not mm:
        return kind, None
    mo, d = int(mm.group(1)), int(mm.group(2))
    try:
        dt = date(base.year, mo, d)
    except ValueError:
        return kind, None
    return kind, dt if dt <= base else date(base.year - 1, mo, d)


def _case_by_email(conn, tenant_id: int, email: str):
    if not email:
        return None
    return conn.execute("SELECT * FROM cases WHERE tenant_id=? AND contact_email=? AND stage != '未成交'"
                        " ORDER BY id DESC LIMIT 1", (tenant_id, email)).fetchone()


def ingest_file(conn, cfg: Config, tenant_id: int, filename: str, content: bytes, actor: str,
                text_kind: Optional[str] = None, text_date: Optional[date] = None,
                base_date: Optional[date] = None) -> dict:
    """匯入一個檔案，回傳 {"檔案", "結果", "案件", "來源ID"}。"""
    res = {"檔案": filename, "結果": "", "案件": "", "來源ID": None}
    if filename.lower().endswith(".eml"):
        m = parse_eml(content)
        if m["noise"]:
            res["結果"] = f"已隔離（{m['noise']}），不建案"
            log_event(conn, tenant_id, None, "隔離雜信", actor, file=filename, reason=m["noise"], subject=m["subject"])
            conn.commit()
            return res
        orig = m["forwarded"] or {"sender": m["sender"], "sent_at": m["sent_at"], "body": m["body"]}
        case = _case_by_email(conn, tenant_id, orig["sender"]) or _case_by_email(conn, tenant_id, m["sender"])
        sid, dup = register_source(conn, tenant_id, case["id"] if case else None, "客戶來信",
                                   m["received_on"] or text_date or base_date or date.today(), m["body"], ref=filename,
                                   sender=orig["sender"], sent_at=orig["sent_at"], body_for_fingerprint=orig["body"],
                                   suspicious_patterns=cfg.common.suspicious_patterns)
        res["來源ID"] = sid
        if dup:
            res["結果"] = "重複轉寄，已保存紀錄但只計一次"
        else:
            res["結果"] = "已歸入既有案件" if case else f"待歸案（寄件人 {orig['sender'] or '不明'}）"
        res["案件"] = case["case_no"] if case else ""
        return res
    if filename.lower().endswith((".txt", ".md")):
        text = content.decode("utf-8-sig", errors="replace")
        kind, said_on = text_meta(filename, text, base_date or date.today())
        kind = text_kind or kind or "業務筆記"
        said_on = text_date or said_on
        if said_on is None:
            res["結果"] = "無法從檔名或內容判斷日期，請在畫面指定日期後再匯入"
            return res
        sid, dup = register_source(conn, tenant_id, None, kind, said_on, text, ref=filename)
        res.update({"來源ID": sid, "結果": ("重複檔案，只計一次" if dup else "待歸案") + f"（{kind}，{said_on}）"})
        return res
    res["結果"] = "不支援的檔案格式（請用 .eml、.txt）"
    return res


def ingest_zip(conn, cfg: Config, tenant_id: int, content: bytes, actor: str,
               base_date: Optional[date] = None) -> list[dict]:
    """匯入題目素材 zip。資料夾以試用公司命名時，只匯入目前公司的檔案。"""
    import io
    import zipfile
    from .cases import get_tenant

    tenant = get_tenant(conn, tenant_id)
    others = {t["name"] for t in cfg.tenants} - {tenant["name"]}
    out = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        for info in z.infolist():
            name = info.filename
            if not info.flag_bits & 0x800:
                try:
                    name = name.encode("cp437").decode("utf-8")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            parts = [p for p in name.split("/") if p]
            if info.is_dir() or not parts or parts[-1].startswith((".", "__")) or "__MACOSX" in parts:
                continue
            if any(p in others for p in parts[:-1]):
                continue
            if not parts[-1].lower().endswith((".eml", ".txt", ".md")):
                continue
            out.append(ingest_file(conn, cfg, tenant_id, "/".join(parts), z.read(info), actor, base_date=base_date))
    return out


def unassigned_sources(conn, tenant_id: int) -> list:
    return conn.execute("SELECT * FROM sources WHERE tenant_id=? AND case_id IS NULL AND duplicate_of IS NULL"
                        " ORDER BY received_on", (tenant_id,)).fetchall()


def assign_source(conn, tenant_id: int, source_id: int, actor: str, case_id: Optional[int] = None,
                  company: str = "", contact_email: str = "") -> int:
    """把待歸案來源指定到既有案件，或以公司＋登記信箱建立／歸入案件。回傳案件 ID。"""
    src = conn.execute("SELECT * FROM sources WHERE id=? AND tenant_id=?", (source_id, tenant_id)).fetchone()
    if src is None:
        raise CaseError("找不到來源")
    if case_id is not None:
        get_case(conn, tenant_id, case_id)
    else:
        if not company.strip():
            raise CaseError("請選擇既有案件或填寫客戶公司")
        case_id = find_or_create_case(conn, tenant_id, company, contact_email or None,
                                      date.fromisoformat(src["received_on"]), actor).case_id
    conn.execute("UPDATE sources SET case_id=? WHERE id=?", (case_id, source_id))
    conn.execute("UPDATE sources SET case_id=? WHERE duplicate_of=?", (case_id, source_id))
    log_event(conn, tenant_id, case_id, "來源歸案", actor, source_id=source_id, ref=src["ref"])
    conn.commit()
    return case_id
