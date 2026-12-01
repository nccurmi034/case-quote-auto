"""客戶報價單（DOCX）。對外欄位採白名單：成本、管理費、毛利率、底價絕不寫入客戶文件。"""
from __future__ import annotations

import io
import json

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from .cases import get_case, get_tenant
from .config import Config
from .quotes import get_quote, quote_valid_until

# 客戶文件只能使用以下欄位
CUSTOMER_FIELDS = ("company", "quote_no", "quote_date", "valid_until", "services", "included", "excluded",
                   "price_ex_tax", "tax", "total_incl_tax", "vendor")


def customer_quote_data(conn, cfg: Config, tenant_id: int, quote_id: int) -> dict:
    q = get_quote(conn, tenant_id, quote_id)
    case = get_case(conn, tenant_id, q["case_id"])
    tenant = get_tenant(conn, tenant_id)
    data = {
        "vendor": tenant["name"],
        "company": case["company_name"],
        "quote_no": q["quote_no"] or f"v{q['version']}",
        "quote_date": q["quote_date"],
        "valid_until": quote_valid_until(cfg, tenant["industry"], q).isoformat(),
        "services": [i["label"] for i in json.loads(q["items"]) if i["label"] and i["amount"] > 0],
        "included": json.loads(q["included"] or "[]"),
        "excluded": json.loads(q["excluded"] or "[]"),
        "price_ex_tax": q["price_ex_tax"],
        "tax": q["total_incl_tax"] - q["price_ex_tax"],
        "total_incl_tax": q["total_incl_tax"],
    }
    assert set(data) <= set(CUSTOMER_FIELDS), "客戶文件出現白名單以外的欄位"
    return data


def build_quote_docx(data: dict) -> bytes:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.size = Pt(11)
    style.font.name = "Microsoft JhengHei"
    h = doc.add_heading(f"{data['vendor']}　報價單", level=1)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER

    meta = doc.add_table(rows=0, cols=2)
    meta.style = "Table Grid"
    for k, v in (("客戶", data["company"]), ("報價單號", data["quote_no"]), ("報價日期", data["quote_date"]),
                 ("報價有效至", f"{data['valid_until']}（含當日）")):
        r = meta.add_row().cells
        r[0].text, r[1].text = k, str(v)

    doc.add_heading("服務項目", level=2)
    for s in data["services"] or ["（詳見包含範圍）"]:
        doc.add_paragraph(s, style="List Bullet")
    doc.add_heading("報價包含", level=2)
    for s in data["included"] or ["依上列服務項目"]:
        doc.add_paragraph(s, style="List Bullet")
    doc.add_heading("報價不包含", level=2)
    for s in data["excluded"] or ["上列以外之項目"]:
        doc.add_paragraph(s, style="List Bullet")

    doc.add_heading("金額（新台幣）", level=2)
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in (("未稅金額", data["price_ex_tax"]), ("營業稅 5%", data["tax"]), ("含稅總價", data["total_incl_tax"])):
        r = t.add_row().cells
        r[0].text = k
        r[1].text = f"{v:,} 元"
        r[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph()
    doc.add_paragraph("本報價依雙方已確認之需求內容計算，需求或範圍變更時將重新報價。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
