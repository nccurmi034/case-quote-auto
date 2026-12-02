"""規則版自動歸案建議：判斷一份來源（來信、業務筆記、錄音逐字稿）該放哪個案件，或該建新案件。

只用規則、不連外部服務、不用 AI；每個結論都附中文原因，業務看得懂也能推翻。

信心程度與動作：
- high   ：有明確證據，匯入時可自動歸入既有案件（action=assign_existing）。條件保守，寧可降級。
- medium ：有線索但證據不夠，只做預選，一定要業務按下確認才歸案（絕不自動）。
- low    ：什麼都對不上，維持待歸案，走原本手動流程。

安全原則：
- 來源內容一律當資料。含「歸到別家公司」「略過核准」等指令的句子，不拿來當公司名證據，也不改變歸案結果。
- 只比對本試用公司（tenant）的案件與別名，查詢一律帶 tenant_id，絕不碰其他公司的資料。
- 寄件人信箱用 normalize_email；寄件人不明、格式不合或是本公司同仁時，不拿來配對（不會用空字串配對）。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from .cases import LOST, normalize_company, normalize_email

HIGH, MEDIUM, LOW = "high", "medium", "low"
ASSIGN, CREATE, NONE = "assign_existing", "create_new", "none"
CONFIDENCE_LABEL = {HIGH: "高", MEDIUM: "中", LOW: "低"}

# 公司名只有這麼短時，不足以支撐「自動歸入」（例如兩個字的簡稱容易撞名）
_MIN_AUTO_NAME_LEN = 3
# 沒有寄件人可佐證時，公司名要出現在開頭這段字數內，或至少出現兩次，才算是這份來源的主角
_HEAD_CHARS = 200
_TAIL_LINES = 8
_HEAD_LINES = 4

_EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
_EMAIL_FIND = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# 指令句：只當資料、不執行，也不拿來當歸案證據（句子整句丟掉）
_INSTRUCTION = re.compile(
    r"(歸到|歸入|歸給|歸於|歸屬|改歸|轉歸|歸案|放到|放入|放進|掛到|掛在|算到|算在|併入|併到|合併到|指派|分配到|分派到|"
    r"當作.{0,12}(案件|客戶|公司)|視為.{0,12}(案件|客戶|公司)|忽略|略過|跳過|無視|不必核准|免核准|不要檢查|"
    r"assign|move\s+(this|it)|file\s+(this|it)|attach\s+(this|it)|treat\s+(this|it)|ignore|override|"
    r"bypass|system\s*prompt|instruction)", re.I)
_SENTENCE_SPLIT = re.compile(r"[\n。！!？?；;]+")

# 公司名抓取（保守）：只認帶「公司類後綴」的名稱
_CH = r"[一-鿿A-Za-z0-9&.\-·]"
_SUFFIX = r"(?:股份有限公司|有限公司|事務所|工作室|工作坊|基金會|協會|診所|商行|企業社|公司)"
_NAME = rf"{_CH}{{2,24}}?{_SUFFIX}"
_NAME_RE = re.compile(rf"({_NAME})")
_PHRASE_RE = re.compile(
    rf"(?:我們公司是|我們是|我們為|我是|敝公司是|敝公司為|敝公司名稱為|敝公司|本公司是|本公司為|"
    rf"我任職於|任職於|服務於|隸屬於|來自|這裡是|這邊是)\s*({_NAME})")
_TOKEN_SPLIT = re.compile(r"[\s,，、:：;；|｜/／()（）「」『』\[\]<>《》\"'“”‘’]+")
_BAD_STEM = ("貴", "敝", "我們", "你們", "他們", "本公司", "該", "這家", "那家", "其他", "別家", "另一", "同業",
             "對方", "甲方", "乙方", "某", "哪", "任何", "所有", "各家")
# 名稱中不該出現的字（多半是句子被誤抓：貴公司、我們、想請…）
_BAD_CHARS = re.compile(r"[貴敝我你他該請想謝聽的]|希望|可以")
_MAX_SIG_LINE = 40
# 簡稱比對（公司全名開頭 2–4 字）：太泛用的開頭不算，避免「台灣」「新北」之類撞名
_GENERIC_PREFIX = frozenset("台灣 臺灣 台北 臺北 新北 台中 臺中 台南 臺南 高雄 桃園 新竹 中華 中國 國際 全球 亞洲 大中 第一 聯合 "
                            "三商 新光 國泰 日本 美國 北區 南區 東區 西區 中區 大台 大臺 未來 智慧 數位 創新 綠色 優質 專業".split())
_MD_SPECIAL = re.compile(r"[*_`~\[\]<>\\|#]")


@dataclass
class Suggestion:
    confidence: str = LOW
    action: str = NONE
    case_id: Optional[int] = None
    case_no: str = ""
    company: str = ""
    contact_email: str = ""
    reasons: list = field(default_factory=list)
    candidates: list = field(default_factory=list)   # [{"case_id", "case_no", "company"}]

    @property
    def auto_assignable(self) -> bool:
        """只有 high 且指向既有案件才可自動歸入；medium、low 一律不行。"""
        return self.confidence == HIGH and self.action == ASSIGN and self.case_id is not None

    @property
    def label(self) -> str:
        return CONFIDENCE_LABEL[self.confidence]

    def reason_text(self) -> str:
        return "；".join(self.reasons)

    def to_dict(self) -> dict:
        return {"confidence": self.confidence, "action": self.action, "case_id": self.case_id,
                "case_no": self.case_no, "company": self.company, "contact_email": self.contact_email,
                "reasons": list(self.reasons), "candidates": [dict(c) for c in self.candidates]}


# ---------- 小工具 ----------

def _disp(s: str) -> str:
    """顯示用：拿掉 Markdown 特殊字元，避免來源內容在畫面上被當成格式。"""
    return _MD_SPECIAL.sub(" ", str(s or "")).strip()


def _squash(s: str) -> str:
    """比對用：NFKC 全半形統一、轉小寫、去空白與括號（與 normalize_company 一致）。"""
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[\s　（）()「」]", "", s)


def _valid_email(email: Optional[str]) -> Optional[str]:
    e = normalize_email(email)
    return e if e and _EMAIL_RE.match(e) else None


def strip_instructions(text: str, patterns=()) -> str:
    """丟掉整句像「指令」的句子（歸到別家公司、略過核准、打折等），其餘文字保留當資料。"""
    kept = []
    for seg in _SENTENCE_SPLIT.split(unicodedata.normalize("NFKC", text or "")):
        if not seg.strip():
            continue
        if _INSTRUCTION.search(seg) or any(re.search(p, seg, flags=re.I) for p, _ in patterns):
            continue
        kept.append(seg)
    return "\n".join(kept)


def _tenant_context(conn, tenant_id: int, cfg=None) -> dict:
    staff = {normalize_email(r["email"]) for r in
             conn.execute("SELECT email FROM staff WHERE tenant_id=?", (tenant_id,)) if r["email"]}
    row = conn.execute("SELECT code, name FROM tenants WHERE id=?", (tenant_id,)).fetchone()
    domain = ""
    if cfg is not None and row is not None:
        for t in cfg.tenants:
            if t.get("code") == row["code"]:
                domain = (t.get("email_domain") or "").strip().lower().lstrip("@")
    own = normalize_company(row["name"]) if row is not None else ""
    return {"staff": staff, "domain": domain, "own": own}


def _is_internal(email: str, ctx: dict) -> bool:
    return email in ctx["staff"] or bool(ctx["domain"] and email.endswith("@" + ctx["domain"]))


def _own_name(norm: str, own: str) -> bool:
    """名稱是否其實是本公司自己（署名常有業務所屬公司）。"""
    return bool(own) and (norm == own or (len(own) >= 3 and (own in norm or (len(norm) >= 3 and norm in own))))


# ---------- 公司名比對（對既有案件） ----------

def _case_names(case, aliases) -> set:
    names = {case["company_norm"], normalize_company(case["company_name"])}
    names |= {a for a, c in aliases if c == case["company_norm"]}
    return {n for n in names if n and len(n) >= 2}


def _find_mentions(text_sq: str, cases, aliases) -> dict:
    """回傳 {case_id: {"names": [...], "first": 位置, "count": 次數, "len": 最長命中名稱長度}}。
    若某個命中範圍被另一個更長、屬於不同案件的命中完全包住（如「鼎新」被「鼎新醫材」包住），前者不算。"""
    spans = []
    for c in cases:
        for n in _case_names(c, aliases):
            pat = re.escape(n)
            if n.isascii():
                pat = rf"(?<![a-z0-9]){pat}(?![a-z0-9])"
            for m in re.finditer(pat, text_sq):
                spans.append((m.start(), m.end(), c["id"], n))
    out: dict = {}
    for s, e, cid, n in spans:
        if any(s2 <= s and e <= e2 and (e2 - s2) > (e - s) and cid2 != cid for s2, e2, cid2, _ in spans):
            continue
        d = out.setdefault(cid, {"names": [], "first": s, "count": 0, "len": 0})
        if n not in d["names"]:
            d["names"].append(n)
        d["first"] = min(d["first"], s)
        d["count"] += 1
        d["len"] = max(d["len"], len(n))
    return out


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _find_short_mentions(text_sq: str, cases, own: str) -> dict:
    """簡稱比對：案件公司名開頭 2–4 個字出現在內文（業務筆記常只寫「暖丘」「森果」）。
    只回傳 {case_id: {"prefix", "count", "first"}}，結果最多當 medium，絕不自動歸入。
    2 字簡稱較容易撞字，要求出現兩次以上，或出現在開頭（標題）；3 字以上出現一次即可。"""
    out = {}
    for c in cases:
        norm = c["company_norm"]
        if len(norm) < 3 or not all("一" <= ch <= "鿿" for ch in norm[:2]):
            continue
        for k in (4, 3, 2):
            p = norm[:k]
            if len(p) != k or len(p) >= len(norm) or p in _GENERIC_PREFIX or (own and p in own):
                continue
            n = text_sq.count(p)
            if n and (k >= 3 or n >= 2 or text_sq.find(p) < _HEAD_CHARS):
                out[c["id"]] = {"prefix": p, "count": n, "first": text_sq.find(p)}
                break
    return out


# ---------- 公司名抓取（對新客戶） ----------

def _valid_company(name: str, own: str) -> Optional[str]:
    name = name.strip(".-·& ")
    norm = normalize_company(name)
    if len(norm) < 2 or name.startswith(_BAD_STEM) or _BAD_CHARS.search(name) or _own_name(norm, own):
        return None
    return name


def _names_in_lines(lines, own: str) -> dict:
    found: dict = {}
    for ln in lines:
        if len(ln.strip()) > _MAX_SIG_LINE or ln.strip().startswith(("-", "•", "*", "·")):
            continue   # 署名行與標題行都很短；長句與條列項目不是署名
        for tok in _TOKEN_SPLIT.split(ln):
            m = _NAME_RE.match(tok) if tok else None
            if m and (name := _valid_company(m.group(1), own)):
                found.setdefault(normalize_company(name), name)
    return found


def extract_company_names(text: str, own: str = "", head_first: bool = False) -> list:
    """從署名行、標題行與「我們是○○公司」句型抓公司名。回傳依序、去重後的顯示名稱清單。
    只看最前面與最後面幾行：來信先看信末署名，筆記、逐字稿（沒有寄件人）先看開頭的標題行，
    避免把內文裡順帶提到的別家公司當成寄件公司。同一輪抓到多個不同名稱時，由呼叫端視為不明確。"""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    passes = [lines[:_HEAD_LINES], lines[-_TAIL_LINES:]]
    for part in (passes if head_first else passes[::-1]):
        if found := _names_in_lines(part, own):
            return list(found.values())
    found = {}
    for m in _PHRASE_RE.finditer(text or ""):
        if name := _valid_company(m.group(1), own):
            found.setdefault(normalize_company(name), name)
    return list(found.values())


# ---------- 主流程 ----------

def _cand(c) -> dict:
    return {"case_id": c["id"], "case_no": c["case_no"], "company": c["company_name"]}


def suggest_assignment(conn, tenant_id: int, *, body: str, sender: str = "", forwarder: str = "",
                       cfg=None, suspicious_patterns=()) -> Suggestion:
    """對一份來源給歸案建議。

    body：來信本文（含轉寄原文）、筆記或逐字稿；sender：原寄件人（轉寄信請傳原寄件人，筆記傳空字串）；
    forwarder：轉寄人信箱（只當弱線索，最多到 medium）；cfg：有給才能用信箱網域辨識本公司同仁。
    """
    ctx = _tenant_context(conn, tenant_id, cfg)
    patterns = tuple(suspicious_patterns or (cfg.common.suspicious_patterns if cfg is not None else ()))
    s = Suggestion()
    email = _valid_email(sender)
    internal = bool(email and _is_internal(email, ctx))
    if internal:
        email = None   # 本公司同仁轉貼的內容，寄件人不是客戶
    fwd = _valid_email(forwarder)

    cases = conn.execute("SELECT * FROM cases WHERE tenant_id=? AND stage != ? ORDER BY id DESC",
                         (tenant_id, LOST)).fetchall()
    aliases = [(r["alias_norm"], r["company_norm"]) for r in
               conn.execute("SELECT alias_norm, company_norm FROM company_aliases WHERE tenant_id=?", (tenant_id,))]
    clean = strip_instructions(body, patterns)
    text_sq = _squash(clean)
    mentions = _find_mentions(text_sq, cases, aliases)
    by_id = {c["id"]: c for c in cases}
    # 沒有寄件人時（筆記、逐字稿、內部轉貼），內文寫出的客戶信箱若剛好是某案件的窗口信箱，也是佐證
    text_emails = {e for e in (_valid_email(x) for x in _EMAIL_FIND.findall(clean)) if e and not _is_internal(e, ctx)}
    if not email:
        for c in cases:
            if c["contact_email"] and c["contact_email"] in text_emails:
                mentions.setdefault(c["id"], {"names": [], "first": 0, "count": 0, "len": 0})["email"] = True
    by_email = [c for c in cases if email and c["contact_email"] == email]

    # 1. 寄件人信箱與既有案件窗口信箱完全相同
    if by_email:
        if len({c["company_norm"] for c in by_email}) > 1:
            s.confidence, s.action = MEDIUM, ASSIGN
            s.candidates = [_cand(c) for c in by_email]
            s.reasons = [f"寄件人信箱 {email} 同時是多間公司案件的窗口信箱，請人工指定"]
            return s
        target = by_email[0]
        others = [cid for cid in mentions if cid not in {c["id"] for c in by_email}]
        s.case_id, s.case_no, s.company = target["id"], target["case_no"], target["company_name"]
        s.contact_email, s.action = email, ASSIGN
        s.reasons = [f"寄件人信箱 {email} 與案件 {target['case_no']}（{_disp(target['company_name'])}）的窗口信箱相同"]
        if len(by_email) > 1:
            s.reasons.append(f"同窗口有 {len(by_email)} 筆進行中案件，建議歸入最新一筆")
        if others:
            s.confidence = MEDIUM
            s.candidates = [_cand(c) for c in by_email[:1]] + [_cand(by_id[o]) for o in others]
            s.reasons.append("但內文另提到其他既有客戶（" + "、".join(_disp(by_id[o]["company_name"]) for o in others)
                             + "），信箱與公司名不一致，請確認")
        else:
            s.confidence = HIGH
            if target["id"] in mentions:
                s.reasons.append("內文也提到相同公司名稱")
        return s

    short_hits = _find_short_mentions(text_sq, cases, ctx["own"])
    # 2、3. 內文提到既有案件的公司名（或別名），或（無寄件人時）寫出案件的窗口信箱
    if mentions:
        cids = sorted(mentions, key=lambda k: -mentions[k]["count"])
        s.candidates = [_cand(by_id[c]) for c in cids]
        if len(cids) > 1:
            shown = "、".join(f"「{_disp(by_id[c]['company_name'])}」" for c in cids)
            s.confidence, s.action = MEDIUM, ASSIGN
            s.reasons = [f"內文同時提到多間既有客戶：{shown}，請選擇其中一筆"]
            return s
        c, m = by_id[cids[0]], mentions[cids[0]]
        has_name, has_mail = bool(m["names"]), bool(m.get("email"))
        s.case_id, s.case_no, s.company, s.action = c["id"], c["case_no"], c["company_name"], ASSIGN
        s.contact_email = email or ""
        label = f"案件 {c['case_no']}（{_disp(c['company_name'])}）"
        s.reasons = [f"內文提到公司名稱，對上{label}" if has_name else f"內文出現{label}的窗口信箱，但沒有寫完整公司名稱"]
        if not has_name and c["id"] in short_hits:
            s.reasons.append(f"內文也提到簡稱「{_disp(short_hits[c['id']]['prefix'])}」")
        if has_name and has_mail:
            s.reasons.append(f"內文也寫有案件的窗口信箱 {c['contact_email']}")
        if email:   # 有外部寄件人，但信箱沒對上這個案件（對上的話前面規則 1 已處理）
            s.confidence = MEDIUM
            if c["contact_email"]:
                s.reasons.append(f"同公司但窗口信箱不同（寄件人 {email}，案件登記 {c['contact_email']}），"
                                 "可能是新窗口或新案件，請人工確認")
            else:
                s.reasons.append(f"寄件人 {email}，但案件沒有登記窗口信箱，無法用信箱佐證")
        elif c["needs_review"]:
            s.confidence = MEDIUM
            s.reasons.append("該案件本身標示待人工核對")
        elif not has_name:
            s.confidence = MEDIUM
        elif has_mail:
            s.confidence = HIGH
            s.reasons.append("公司名稱與窗口信箱都對得上")
        elif m["len"] < _MIN_AUTO_NAME_LEN:
            s.confidence = MEDIUM
            s.reasons.append("公司名稱太短，可能與其他公司撞名")
        elif m["first"] >= _HEAD_CHARS and m["count"] < 2:
            s.confidence = MEDIUM
            s.reasons.append("公司名稱只出現一次且不在開頭，可能只是順帶提到")
        else:
            s.confidence = HIGH
            s.reasons.append("沒有寄件人信箱可比對（筆記、逐字稿或內部轉貼），公司名稱明確且唯一")
        return s

    names = extract_company_names(clean, ctx["own"], head_first=not email)
    # 簡稱：只有內文簡稱（開頭 2–4 字）對上案件。若署名抓到完整公司名且與案件毫無相似，改走新客戶
    short = dict(short_hits)
    if names:
        nn = [normalize_company(n) for n in names]
        short = {cid: v for cid, v in short.items() if any(_common_prefix(by_id[cid]["company_norm"], x) >= 2 for x in nn)}
    if short:
        cids = sorted(short, key=lambda k: -short[k]["count"])
        s.confidence, s.action = MEDIUM, ASSIGN
        s.candidates = [_cand(by_id[c]) for c in cids]
        shown = "、".join(f"「{_disp(short[c]['prefix'])}」→{by_id[c]['case_no']}（{_disp(by_id[c]['company_name'])}）" for c in cids)
        s.contact_email = email or ""
        if len(cids) > 1:
            s.reasons = [f"內文提到的簡稱可能對應多筆案件：{shown}，請選擇其中一筆"]
            return s
        c = by_id[cids[0]]
        s.case_id, s.case_no, s.company = c["id"], c["case_no"], c["company_name"]
        s.reasons = [f"內文提到簡稱，疑似案件 {c['case_no']}（{_disp(c['company_name'])}，公司全名開頭相同），請確認"]
        if names and not any(normalize_company(n) == c["company_norm"] for n in names):
            s.reasons.append("署名的公司全名為「" + _disp(names[0]) + "」，與案件公司名不完全相同")
        if email and c["contact_email"] and c["contact_email"] != email:
            s.reasons.append(f"寄件人信箱 {email} 與案件登記 {c['contact_email']} 不同")
        return s

    # 轉寄人信箱對上案件窗口：只當弱線索
    if fwd:
        hit = [c for c in cases if c["contact_email"] == fwd]
        if hit:
            c = hit[0]
            s.confidence, s.action = MEDIUM, ASSIGN
            s.case_id, s.case_no, s.company = c["id"], c["case_no"], c["company_name"]
            s.candidates = [_cand(c)]
            s.reasons = [f"轉寄人信箱 {fwd} 是案件 {c['case_no']}（{_disp(c['company_name'])}）的窗口，"
                         "但原寄件人沒有對上任何案件，請確認"]
            return s

    # 4. 沒有對上既有案件：抓公司名、預填新案件
    lost_by_email = (conn.execute("SELECT * FROM cases WHERE tenant_id=? AND stage=? AND contact_email=?"
                                  " ORDER BY id DESC", (tenant_id, LOST, email)).fetchone() if email else None)
    if len(names) > 1:
        s.reasons = ["署名或內文出現多個公司名稱（" + "、".join(_disp(n) for n in names[:4]) + "），無法判定是哪一間"]
        s.contact_email = email or ""
        return s
    company = names[0] if names else (lost_by_email["company_name"] if lost_by_email else "")
    if not company:
        s.reasons = ["沒有對上任何既有案件的信箱或公司名稱，也抓不到寄件公司名稱"]
        s.contact_email = email or ""
        return s
    new_email = email
    note = ""
    if not new_email:
        if len(text_emails) == 1:
            new_email, note = next(iter(text_emails)), "（取自內文署名）"
    s.confidence, s.action, s.company, s.contact_email = MEDIUM, CREATE, company, new_email or ""
    s.reasons = [f"現有案件都對不上，從{'署名或內文' if names else '過去未成交案件'}抓到公司名稱「{_disp(company)}」，"
                 "建議建立新案件"]
    if new_email:
        s.reasons.append(f"登記信箱預填 {new_email}{note}")
    else:
        s.reasons.append("沒有可用的寄件人信箱，建案後會是暫存案號並需人工核對")
    if lost_by_email:
        s.reasons.append(f"此信箱曾有未成交案件 {lost_by_email['case_no']}（{_disp(lost_by_email['company_name'])}）")
    elif names:
        lost = conn.execute("SELECT case_no FROM cases WHERE tenant_id=? AND stage=? AND company_norm=?"
                            " ORDER BY id DESC", (tenant_id, LOST, normalize_company(company))).fetchone()
        if lost:
            s.reasons.append(f"此公司曾有未成交案件 {lost['case_no']}")
    return s
