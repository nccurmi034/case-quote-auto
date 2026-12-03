"""從客戶回信抽出欄位值（規則式，半自動回填）。

逐字稿 [08:28]：客戶回信補資料後，業務要一條一條填回需求單。這裡把回信文字比對成「建議值＋原句」，
業務在畫面上看過、勾選採用後才寫入擷取結果，再走原本的「需求確認」流程（逐字稿 [03:35]：擷取結果仍須人確認）。

原則：
- 只抽目前還沒確認的欄位；抽不到就留在待補，不猜值。
- 每個值附原句；約數（約、左右、區間）、含稅、同欄多個不同值都標出來，交給業務判斷或走衝突處理。
- 規則依欄位型別與欄位代碼的同義詞，不綁特定產業；沒有特別設定的欄位以設定檔的標籤與單位比對。
- 引用的原信（「>」開頭、「寄件者：」之後）和補件信自己的說明括號不比對。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from .config import FieldDef

# 全形轉半形（逐字對應，長度不變，原句才能用同樣的位置切出來）
_TABLE = {ord(c): d for c, d in zip("０１２３４５６７８９％＋～：（）＄", "0123456789%+~:()$")}
_QUOTE_CUT = re.compile(r"^\s*(-{2,}.*(original|原始|forwarded|轉寄)|寄件者\s*[:：]|from\s*:|發件人\s*[:：]|"
                        r"on .{3,80} wrote\s*:|於 .{3,80}寫道)", re.I)
_ECHO_PAREN = re.compile(r"\([^()]*(請擇一|／|單位|例如|客戶可接受|是否|週一至五|以每小時|YYYY)[^()]*\)")
_REVISE = re.compile(r"改成|改為|改到|改在|調整為|調整成|變更為|更正|修正|後來|最後|現在|其實|不過|但是|目前")
_APPROX = re.compile(r"(?<![合簽締預])約(?![定束])|大概|左右|上下|估計|預估|抓|差不多|多一點|不到|將近|接近")
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUM = r"(\d[\d,]*(?:\.\d+)?|[零〇一二兩三四五六七八九十百千]+)"
_RANGE = re.compile(_NUM + r"\s*[~至到\-]\s*" + _NUM)
_DATE_FULL = re.compile(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
_DATE_MD = re.compile(r"(?<![\d.])(\d{1,2})\s*(?:/|月)\s*(\d{1,2})\s*日?(?![\d:])")
_PHONE = re.compile(r"(?<![\d-])(09\d{2}[- ]?\d{3}[- ]?\d{3}|0\d{1,2}[- ]?\d{3,4}[- ]?\d{4}(?:\s*(?:#|分機)\s*\d{1,5})?)(?![\d])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NAME = re.compile(r"(?:我是|我叫|敝姓|窗口(?:是|為|改為|換成|改由)?|聯絡人(?:是|為)?|承辦(?:人)?(?:是|為)?)(?:姓名)?[:： ]*"
                   r"([一-鿿]{2,4})(?=$|[\s,，。；;、:（()]|先生|小姐|經理|協理|主任|副理|您好)")
_NAME_STOP = {"這邊", "我們", "公司", "同一", "不變", "維持", "仍是", "還是", "同上", "如上", "先生", "小姐", "請問", "麻煩",
              "這位", "那位", "同樣", "一樣", "負責", "窗口", "電話", "手機", "信箱", "姓名", "分機", "地址", "聯絡",
              "資料", "部門", "資訊"}

# 欄位代碼 → 比對設定。anchors：句中出現其中之一才抽（none＝不需關鍵字）；kind：抽取方式
SPEC: dict[str, dict] = {
    "contact_name": {"kind": "name"},
    "contact_phone": {"kind": "phone", "anchors": ["電話", "手機", "分機", "聯絡", "TEL", "Tel", "tel"]},
    "contact_email": {"kind": "email", "anchors": ["信箱", "mail", "Mail", "email", "Email", "E-mail"]},
    "start_date": {"kind": "date", "anchors": ["開始", "上線", "啟動", "動工", "開工", "舉辦", "活動日", "活動當天", "預計", "日期"],
                   "avoid": ["完工", "交屋", "完成", "結束", "撤場"]},
    "target_finish_date": {"kind": "date", "anchors": ["完工", "交屋", "完成", "驗收", "結束"]},
    "budget": {"kind": "number", "anchors": ["預算", "budget", "Budget", "費用", "上限", "不超過"],
               "units": [("萬", 10000), ("千", 1000), ("k", 1000), ("K", 1000), ("元", 1), ("塊", 1), ("圓", 1)],
               "tax": True},
    "service_hours": {"kind": "enum", "anchors": ["時段", "班別", "服務時間", "營運時間", "上班", "服務時數", "日班"],
                      "anywhere": True,
                      "alias": {"平日日班": ["平日日班", "週一至週五", "周一到周五", "週一到週五", "週一至五", "朝九晚六", "9-18", "9~18"],
                                "每日12小時": ["12小時", "十二小時"],
                                "全年24小時": ["24小時", "二十四小時", "全年無休", "24/7", "24x7"]}},
    "contract_months": {"kind": "number", "anchors": ["合約", "簽約", "約期", "期間", "月數", "年約", "為期", "合作"],
                        "units": [("個月", 1), ("月", 1), ("年", 12)], "special": "months"},
    "channel": {"kind": "enum", "anchors": ["渠道", "管道", "客服", "服務方式", "接聽", "對話", "電話和文字", "電話與文字", "電話及文字", "電話加文字",
                           "電話+文字", "文字和電話", "文字及電話"],
                "alias": {"電話+文字": ["電話+文字", "電話加文字", "電話和文字", "電話與文字", "電話及文字", "文字和電話", "文字及電話",
                                      "語音和文字", "兩種都", "都要"],
                          "文字": ["文字", "線上客服", "Line", "LINE", "line", "聊天", "訊息"],
                          "電話": ["電話", "語音"]},
                "composite_first": True},
    "outbound": {"kind": "bool", "anchors": ["外撥", "回訪", "主動撥", "撥出", "主動聯絡"]},
    "peak_calls_per_hour": {"kind": "number", "anchors": ["進線", "尖峰", "高峰", "每小時", "一小時", "小時"],
                            "units": [("通", 1), ("則", 1), ("筆", 1), ("件", 1)], "avoid": ["月"]},
    "avg_handle_min": {"kind": "number", "anchors": ["處理時間", "通話時間", "AHT", "aht", "平均"],
                       "units": [("分鐘", 1), ("分", 1), ("min", 1), ("mins", 1), ("秒", 1 / 60)], "special": "minutes"},
    "language": {"kind": "language", "anchors": ["語言", "語系", "雙語", "中英"]},
    "answer_rate_target": {"kind": "number", "anchors": ["接聽率", "接通率"], "units": [("%", 1), ("成", 10)]},
    "report_freq": {"kind": "enum", "anchors": ["報表", "報告", "週報", "月報", "日報"],
                    "alias": {"日報": ["日報", "每日", "每天"], "週報": ["週報", "周報", "每週", "每周", "每星期"],
                              "月報": ["月報", "每月"]}},
    "peak_months": {"kind": "months", "anchors": ["尖峰月", "旺季", "高峰期", "忙季", "尖峰期", "尖峰時期"]},
    "current_status": {"kind": "enum", "anchors": [], "anywhere": True,
                       "alias": {"委外": ["委外", "外包", "外部廠商", "現有廠商"],
                                 "自營": ["自營", "自己做", "自行處理", "內部客服", "自建"],
                                 "新設": ["新設", "新成立", "新設立", "從零開始", "尚未有客服", "還沒有客服"]}},
    "event_name": {"kind": "labeled_text", "anchors": ["活動名稱", "活動名", "名稱"]},
    "venue": {"kind": "labeled_text", "anchors": ["場地", "場館", "地點", "會場"]},
    "guests": {"kind": "number", "anchors": ["人數", "來賓", "賓客", "參加", "出席", "預計"],
               "units": [("人", 1), ("位", 1), ("名", 1)]},
    "outdoor": {"kind": "bool", "anchors": ["戶外", "室內"], "special": "outdoor"},
    "exec_days": {"kind": "number", "anchors": ["執行", "天數", "為期", "共"], "units": [("天", 1), ("日", 1)]},
    "extra_halfdays": {"kind": "number", "anchors": ["進場", "撤場", "布置", "佈置"],
                       "units": [("個半天", 1), ("半天", 1), ("天", 2), ("日", 2)]},
    "need_stage": {"kind": "bool", "anchors": ["舞台"]},
    "need_sound": {"kind": "bool", "anchors": ["音響"]},
    "need_light": {"kind": "bool", "anchors": ["燈光"]},
    "closing_report": {"kind": "bool", "anchors": ["結案報告", "結案"]},
    "site_type": {"kind": "enum", "anchors": [], "anywhere": True,
                  "alias": {"住宅": ["住宅", "住家", "自宅", "公寓", "透天"], "辦公室": ["辦公室"],
                            "店面": ["店面", "店鋪", "門市"]}},
    "site_address": {"kind": "address", "anchors": ["地址", "地點", "案場", "位於", "座落"]},
    "total_ping": {"kind": "number", "anchors": ["總坪", "坪數", "全部", "整體", "共", "合計", "坪"],
                   "units": [("坪", 1)], "avoid": ["拆除", "水電", "木作", "油漆"]},
    "demo_ping": {"kind": "number", "anchors": ["拆除"], "units": [("坪", 1)]},
    "elec_ping": {"kind": "number", "anchors": ["水電"], "units": [("坪", 1)]},
    "wood_ping": {"kind": "number", "anchors": ["木作"], "units": [("坪", 1)]},
    "paint_ping": {"kind": "number", "anchors": ["油漆"], "units": [("坪", 1)]},
    "material_grade": {"kind": "enum", "anchors": ["材料", "建材", "等級", "用料", "預算等級"],
                       "alias": {"標準": ["標準"], "中": ["中等", "中階", "中級", "中檔"], "高": ["高級", "高階", "高檔", "頂級"]}},
    "with_design": {"kind": "bool", "anchors": ["設計"]},
}
_NEG = ("不需要", "不用", "不要", "不含", "不包含", "不包", "沒有", "無須", "不必", "不需", "免", "否", "不會", "不是", "無")
_POS = ("需要", "要", "包含", "含", "有", "是", "需", "會", "對", "要的")


@dataclass
class Extracted:
    field: str
    label: str
    value: Any
    quote: str
    approximate: bool = False
    note: str = ""


@dataclass
class _Piece:
    orig: str        # 原句（整句，供引用）
    text: str        # 比對用（全形轉半形、去掉補件信說明括號）
    sent: int        # 所屬句編號
    start: int = 0


def _cn_to_int(s: str) -> Optional[float]:
    if not s or not all(c in "零〇一二兩三四五六七八九十百千" for c in s):
        return None
    total, cur = 0, 0
    for c in s:
        if c in _CN:
            cur = _CN[c]
        else:
            mult = {"十": 10, "百": 100, "千": 1000}[c]
            total += (cur or 1) * mult
            cur = 0
    return float(total + cur)


def _num(tok: str) -> Optional[float]:
    tok = tok.replace(",", "")
    try:
        return float(tok)
    except ValueError:
        return _cn_to_int(tok)


def _clean(text: str) -> list[str]:
    lines = []
    for ln in text.replace("\r", "").split("\n"):
        if _QUOTE_CUT.match(ln):
            break
        if ln.lstrip().startswith(">"):
            continue
        lines.append(ln)
    return lines


def _pieces(text: str) -> list[_Piece]:
    out: list[_Piece] = []
    sent = 0
    for ln in _clean(text):
        orig_line = ln.strip()
        if not orig_line:
            continue
        for m in re.finditer(r"[^。；;!！?？]+[。；;!！?？]?", orig_line):
            orig = m.group().strip()
            if not orig:
                continue
            norm = orig.translate(_TABLE)
            norm = _ECHO_PAREN.sub(lambda x: " " * len(x.group()), norm)
            pos = 0
            for part in re.split(r"(?<=[,，、])", norm):
                out.append(_Piece(orig[pos:pos + len(part)].strip(" ,，、"), part, sent, pos))
                pos += len(part)
            sent += 1
    return out


def _hit(piece: _Piece, anchors: list[str]) -> Optional[int]:
    best = None
    for a in anchors:
        i = piece.text.find(a)
        if i >= 0 and (best is None or i < best):
            best = i
    return best


def _strip_dates(s: str) -> str:
    s = _DATE_FULL.sub(lambda m: " " * len(m.group()), s)
    return _DATE_MD.sub(lambda m: " " * len(m.group()), s)


def _numbers(text: str, spec: dict, after: int) -> list[tuple[float, bool, str]]:
    """回傳 [(值, 有單位, 備註)]。有單位的優先；沒單位只收關鍵字之後的阿拉伯數字。"""
    s = _strip_dates(text)
    found: list[tuple[int, float, bool, str]] = []
    taken: list[tuple[int, int]] = []
    special = spec.get("special")
    if special == "months":
        for m in re.finditer(_NUM + r"\s*年半", s):
            n = _num(m.group(1))
            if n is not None:
                found.append((m.start(), n * 12 + 6, True, ""))
                taken.append(m.span())
        if "半年" in s:
            found.append((s.find("半年"), 6.0, True, ""))
            taken.append((s.find("半年"), s.find("半年") + 2))
    if special == "minutes":
        for m in re.finditer(_NUM + r"\s*分(?:鐘)?\s*" + _NUM + r"\s*秒", s):
            a, b = _num(m.group(1)), _num(m.group(2))
            if a is not None and b is not None:
                found.append((m.start(), round(a + b / 60, 2), True, ""))
                taken.append(m.span())
    for suffix, mult in sorted(spec.get("units", []), key=lambda u: -len(u[0])):
        for m in re.finditer(_NUM + r"\s*" + re.escape(suffix), s):
            if any(a <= m.start() < b for a, b in taken):
                continue
            n = _num(m.group(1))
            if n is None:
                continue
            tail = s[m.end():m.end() + 1]
            if suffix == "月" and tail in ("份",) or (suffix == "年" and tail in ("底", "初", "度", "代")):
                continue
            if suffix == "分" and tail == "鐘":
                continue
            note = ""
            rng = _RANGE.search(s[max(0, m.start() - 12):m.end()])
            if rng and rng.end() >= (m.end() - max(0, m.start() - 12)) - 1 and rng.group(2) and _num(rng.group(2)) == n:
                note = f"回信寫區間「{rng.group()}」，這裡取上限"
            found.append((m.start(), n * mult, True, note))
            taken.append(m.span())
    if not found:
        for m in re.finditer(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?![\w.])", s):
            if m.start() >= after:
                found.append((m.start(), float(m.group(1).replace(",", "")), False, ""))
    found.sort()
    return [(v, u, n) for _, v, u, n in found]


def _bool(text: str) -> Optional[bool]:
    t = text.replace("是否", " ")
    for w in _NEG:
        if w in t:
            return False
    for w in _POS:
        if w in t:
            return True
    return None


def _norm_date(text: str, base: date) -> Optional[tuple[date, bool]]:
    m = _DATE_FULL.search(text)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), False
        m = _DATE_MD.search(text)
        if m:
            mo, d = int(m.group(1)), int(m.group(2))
            cand = date(base.year, mo, d)
            if cand < base:
                cand = date(base.year + 1, mo, d)
            return cand, True
    except ValueError:
        return None
    return None


def _enum(text: str, f: FieldDef, spec: dict) -> list[str]:
    alias = spec.get("alias") or {o: [o] for o in f.options if len(o) >= 2}
    hits: list[str] = []
    if spec.get("composite_first"):
        for opt, words in alias.items():
            if "+" in opt and any(w in text for w in words):
                return [opt]
        if "電話" in text and "文字" in text:
            return ["電話+文字"] if "電話+文字" in f.options else []
    for opt, words in alias.items():
        if opt in f.options and any(w in text for w in words):
            hits.append(opt)
    return hits


def _clip(s: str, n: int = 120) -> str:
    return s if len(s) <= n else s[:n] + "…"


def extract_reply(text: str, fields: list[FieldDef], reply_date: date) -> list[Extracted]:
    """依欄位定義從回信文字抽出建議值。回傳順序同 fields；同一欄不同值會各回一筆（交給衝突處理）。"""
    pieces = _pieces(text)
    out: list[Extracted] = []
    for f in fields:
        spec = SPEC.get(f.code)
        if spec is None:
            core = re.sub(r"[（(].*?[）)]", "", f.label)
            spec = {"kind": {"number": "number", "date": "date", "bool": "bool", "enum": "enum"}.get(f.type, "labeled_text"),
                    "anchors": [core], "units": [(f.unit, 1)] if f.unit else []}
        out.extend(_extract_field(pieces, f, spec, reply_date))
    return out


def _extract_field(pieces: list[_Piece], f: FieldDef, spec: dict, base: date) -> list[Extracted]:
    kind, anchors = spec["kind"], spec.get("anchors", [])
    res: dict[str, Extracted] = {}

    def add(value, piece: _Piece, approx=False, note=""):
        key = str(value)
        if key not in res and len(res) < 3:
            res[key] = Extracted(f.code, f.label, value, _clip(piece.orig), approx, note)

    for i, p in enumerate(pieces):
        h = _hit(p, anchors) if anchors else 0
        nxt = pieces[i + 1] if i + 1 < len(pieces) and pieces[i + 1].sent == p.sent else None
        any_ok = spec.get("anywhere") and kind == "enum"
        if h is None and not any_ok:
            continue
        window = [p] + ([nxt] if nxt else [])
        if kind == "number":
            if any(a in p.text for a in spec.get("avoid", [])) and f.code != "peak_calls_per_hour":
                continue
            got_num = False
            for w, start in ((p, h or 0), (nxt, 0)):
                if w is None or (got_num and not _REVISE.search(w.text)):
                    continue
                if f.code == "peak_calls_per_hour" and re.search(r"\d\s*月", w.text) and not re.search(r"[通則筆件]", w.text):
                    continue
                nums = _numbers(w.text, spec, start)
                if nums:
                    unit_first = [n for n in nums if n[1]] or nums
                    v, has_unit, note = unit_first[0]
                    approx = bool(_APPROX.search(w.orig)) or bool(note)
                    if spec.get("tax") and re.search(r"含稅|稅內|含 稅", w.text):
                        approx, note = True, (note + "；" if note else "") + "客戶說的是含稅金額，需換算成未稅"
                    if not has_unit and f.code not in ("guests",) and len(nums) > 1:
                        break
                    add(int(v) if float(v).is_integer() else round(v, 2), w, approx, note)
                    got_num = True
        elif kind == "date":
            if any(a in p.text for a in spec.get("avoid", [])):
                continue
            got_date = False
            for w in window:
                if got_date and not _REVISE.search(w.text):
                    continue
                d = _norm_date(w.text, base)
                if d:
                    add(d[0].isoformat(), w, d[1], "回信沒寫年份，依來信日期推算" if d[1] else "")
                    got_date = True
        elif kind == "bool":
            for w in window:
                if spec.get("special") == "outdoor":
                    v = False if "室內" in w.text else (_bool(w.text.replace("戶外", "")) if "戶外" in w.text else None)
                    if "戶外" in w.text and v is None:
                        v = True
                else:
                    v = _bool(w.text)
                if v is not None:
                    add(v, w)
                    break
        elif kind == "enum":
            for w in window:
                for opt in _enum(w.text, f, spec):
                    add(opt, w)
                if res:
                    break
        elif kind == "phone":
            for w in window:
                m = _PHONE.search(w.text)
                if m:
                    add(re.sub(r"\s+", "", m.group(1)), w)
                    break
        elif kind == "email":
            for w in window:
                m = _EMAIL.search(w.text)
                if m:
                    add(m.group().lower(), w)
                    break
        elif kind == "name":
            for m in _NAME.finditer(p.text):
                if m.group(1) not in _NAME_STOP and not any(s in m.group(1) for s in ("窗口", "聯絡", "電話")):
                    add(m.group(1), p)
                    break
        elif kind == "language":
            langs = [x for x in ("中文", "國語", "英文", "日文", "台語", "閩南語", "客語", "粵語", "韓文", "越南語", "印尼語", "泰語")
                     if x in p.text or (nxt and x in nxt.text)]
            if "中英" in p.text and not langs:
                langs = ["中文", "英文"]
            if langs:
                add("、".join(dict.fromkeys(langs)), p)
        elif kind == "months":
            for w in window:
                ms = re.findall(r"(\d{1,2})(?:\s*[~至到\-]\s*(\d{1,2}))?\s*月", w.text)
                if ms:
                    add("、".join(f"{a}月" + (f"~{b}月" if b else "") for a, b in ms), w)
                    break
        elif kind == "address":
            m = re.search(r"(?:台北市|臺北市|新北市|桃園市|台中市|臺中市|台南市|臺南市|高雄市|基隆市|新竹市|嘉義市|[一-鿿]{2}[縣])[^，,。；;\n]{1,8}[區鄉鎮市][^，,。；;\n]{1,30}?\d+號(?:[^，,。；;\n]{0,10}[樓F])?", p.text)
            if m:
                add(m.group().strip(), p)
        elif kind == "labeled_text":
            m = re.search(r"(?:%s)\s*(?:是|為|在|:|：)\s*([^，,。；;\n]{2,30})" % "|".join(map(re.escape, anchors)), p.text)
            if m:
                add(m.group(1).strip(), p)
    # 站點：沒有關鍵字也要抓地址
    if spec["kind"] == "address" and not res:
        for p in pieces:
            m = re.search(r"(?:台北市|臺北市|新北市|桃園市|台中市|臺中市|台南市|臺南市|高雄市|基隆市|新竹市|嘉義市|[一-鿿]{2}[縣])[^，,。；;\n]{1,8}[區鄉鎮市][^，,。；;\n]{1,30}?\d+號", p.text)
            if m:
                add(m.group().strip(), p)
                break
    vals = list(res.values())
    if len(vals) > 1:  # 同一欄出現不同值（常見是客戶更正）：全部列出，寫入後由需求確認的衝突流程選一個並留理由
        for e in vals:
            e.note = ("同欄多值：回信裡這個欄位有多個值，可能是更正，請確認以哪個為準。" + e.note).strip()
    return vals
