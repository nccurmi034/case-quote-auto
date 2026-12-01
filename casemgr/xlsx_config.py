"""產業設定 XLSX 匯入／匯出。匯入時完整檢查並跑已知算例回歸，通過才寫入；舊版自動保存到 history/。"""
from __future__ import annotations

import io
import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from .config import CONFIG_DIR, Industry, industry_from_dict

BASIC_KEYS = [("code", "產業代碼（小寫英文）"), ("name", "產業名稱"), ("followup_workdays", "追問工作天數"),
              ("quote_valid_days", "報價效期天數"), ("quote_remind_days", "效期提前提醒天數"),
              ("mgmt_fee_rate", "管理費率"), ("target_margin", "目標毛利率"), ("min_margin", "最低毛利率（底價）"),
              ("_說明", "說明")]
SHEETS = {"欄位": ["code", "label", "type", "required", "options", "options_pending", "source"], "參數": ["code", "value"],
          "衍生值": ["code", "label", "formula"], "計價項目": ["code", "label", "formula"],
          "回歸算例": ["name", "inputs", "expected"], "待提供": ["項目", "影響"]}


def export_industry(ind: Industry) -> bytes:
    d = ind.raw
    wb = Workbook()
    ws = wb.active
    ws.title = "基本設定"
    ws.append(["key", "說明", "value"])
    for k, label in BASIC_KEYS:
        v = d["pricing"].get(k) if k in ("mgmt_fee_rate", "target_margin", "min_margin") else d.get(k, "")
        ws.append([k, label, "" if v is None else v])
    rows = {
        "欄位": [[f["code"], f["label"], f["type"], "是" if f.get("required") else "否", "、".join(f.get("options", [])),
                  "是" if f.get("options_pending") else "否", f.get("source", "")] for f in d["fields"]],
        "參數": [[k, v] for k, v in (d.get("params") or {}).items()],
        "衍生值": [[x["code"], x["label"], x["formula"]] for x in d.get("derived", [])],
        "計價項目": [[x["code"], x["label"], x["formula"]] for x in d.get("pricing_items", [])],
        "回歸算例": [[x.get("name", ""), json.dumps(x.get("inputs", {}), ensure_ascii=False),
                      json.dumps(x.get("expected", {}), ensure_ascii=False)] for x in d.get("regression", [])],
        "待提供": [[x.get("項目", ""), x.get("影響", "")] if isinstance(x, dict) else [str(x), ""]
                   for x in d.get("pending", [])],
    }
    for name, header in SHEETS.items():
        s = wb.create_sheet(name)
        s.append(header)
        for r in rows[name]:
            s.append(r)
    for s in wb.worksheets:
        for c in s[1]:
            c.font = Font(bold=True)
        for col in s.columns:
            s.column_dimensions[col[0].column_letter].width = 24 if col[0].column_letter != "C" else 60
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows(ws) -> list[dict]:
    it = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(it, [])]
    out = []
    for r in it:
        if r is None or all(v in (None, "") for v in r):
            continue
        out.append({h: v for h, v in zip(header, r) if h})
    return out


def import_industry(content: bytes) -> dict:
    """讀 XLSX 轉成設定 dict（尚未檢查）。"""
    wb = load_workbook(io.BytesIO(content), data_only=True)
    missing = [n for n in ["基本設定", *SHEETS] if n not in wb.sheetnames and n != "待提供"]
    if missing:
        raise ValueError("XLSX 缺少工作表：" + "、".join(missing))
    basic = {str(r["key"]).strip(): r.get("value") for r in _rows(wb["基本設定"]) if r.get("key")}
    d = {k: basic.get(k) for k in ("code", "name", "followup_workdays", "quote_valid_days", "quote_remind_days")}
    d["_說明"] = basic.get("_說明") or ""
    d["pricing"] = {k: (None if basic.get(k) in (None, "") else str(basic.get(k)))
                    for k in ("mgmt_fee_rate", "target_margin", "min_margin")}
    d["fields"] = []
    for r in _rows(wb["欄位"]):
        f = {"code": str(r["code"]).strip(), "label": str(r["label"]).strip(), "type": str(r["type"]).strip(),
             "required": str(r.get("required") or "").strip() in ("是", "Y", "y", "TRUE", "True", "1")}
        if r.get("options"):
            f["options"] = [o.strip() for o in str(r["options"]).replace(",", "、").split("、") if o.strip()]
        if str(r.get("options_pending") or "").strip() in ("是", "Y", "y", "TRUE", "True", "1"):
            f["options_pending"] = True
        if r.get("source"):
            f["source"] = str(r["source"])
        d["fields"].append(f)
    d["params"] = {str(r["code"]).strip(): str(r["value"]) for r in _rows(wb["參數"])}
    d["derived"] = [{"code": str(r["code"]).strip(), "label": str(r["label"]), "formula": str(r["formula"])}
                    for r in _rows(wb["衍生值"])]
    d["pricing_items"] = [{"code": str(r["code"]).strip(), "label": str(r["label"]), "formula": str(r["formula"])}
                          for r in _rows(wb["計價項目"])]
    d["regression"] = []
    for r in _rows(wb["回歸算例"]):
        try:
            d["regression"].append({"name": r.get("name") or "", "inputs": json.loads(r.get("inputs") or "{}"),
                                    "expected": json.loads(r.get("expected") or "{}")})
        except json.JSONDecodeError as exc:
            raise ValueError(f"回歸算例 {r.get('name')} 的 JSON 格式錯誤") from exc
    d["pending"] = [{"項目": str(r["項目"]), "影響": str(r.get("影響") or "")}
                    for r in (_rows(wb["待提供"]) if "待提供" in wb.sheetnames else []) if r.get("項目")]
    return d


def validate_and_save(d: dict, config_dir: Path = CONFIG_DIR) -> tuple[Industry, Path]:
    """檢查通過才寫入 config/industries/<code>.json；舊檔先備份到 history/。"""
    ind = industry_from_dict(d, "匯入的設定")
    target = config_dir / "industries" / f"{ind.code}.json"
    if target.exists():
        hist = config_dir / "industries" / "history"
        hist.mkdir(exist_ok=True)
        (hist / f"{ind.code}-{datetime.now():%Y%m%d-%H%M%S}.json").write_text(
            target.read_text(encoding="utf-8"), encoding="utf-8")
    target.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return ind, target
