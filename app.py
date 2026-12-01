"""業務案件管理與報價自動化：第一步驟 Streamlit 介面。執行：streamlit run app.py"""
import json
import os
from datetime import date

import pandas as pd
import streamlit as st

from casemgr import cases as C
from casemgr.config import load_config
from casemgr.db import connect
from casemgr.pricing import PricingError, budget_position, calculate_quote, required_approvals
from casemgr.quotes import save_quote_version
from casemgr.workdays import followup_status

st.set_page_config(page_title="業務案件管理", layout="wide")
CFG = load_config()


@st.cache_resource
def get_conn():
    conn = connect(os.environ.get("CASEMGR_DB", "data/casemgr.db"))
    C.seed_tenants(conn, CFG)
    return conn


conn = get_conn()

# ---------- 側邊欄：身分與試用公司 ----------
tenants = [dict(r) for r in conn.execute("SELECT * FROM tenants ORDER BY id")]
tenant = st.sidebar.selectbox("試用公司", tenants, format_func=lambda r: f"{r['name']}（{CFG.industries[r['industry']].name}）")
TID = tenant["id"]
staff = [dict(r) for r in conn.execute("SELECT name, role FROM staff WHERE tenant_id=? AND active=1", (TID,))]
me = st.sidebar.selectbox("操作人員（試辦：由人員名單選擇）", staff, format_func=lambda r: f"{r['name']}／{r['role']}")
ACTOR = me["name"] if me else "未指定"
today = st.sidebar.date_input("基準日（可回放歷史日期）", value=date.today())
page = st.sidebar.radio("功能", ["案件總覽", "新增來源", "需求確認與補件", "報價試算", "待辦與期限", "異動紀錄"])
st.sidebar.caption("第一步驟 MVP。核准、寄信與週報於下一步驟實作。")


def case_picker(key):
    rows = [dict(r) for r in conn.execute("SELECT * FROM cases WHERE tenant_id=? ORDER BY id DESC", (TID,))]
    if not rows:
        st.info("此公司尚無案件，請先到「新增來源」建立。")
        st.stop()
    return st.selectbox("案件", rows, key=key,
                        format_func=lambda r: f"{r['case_no']}　{r['company_name']}　[{r['stage']}]")


# ---------- 案件總覽 ----------
if page == "案件總覽":
    st.header("案件總覽")
    rows = conn.execute("SELECT * FROM cases WHERE tenant_id=? ORDER BY id DESC", (TID,)).fetchall()
    data = []
    for r in rows:
        miss = C.missing_items(conn, CFG, TID, r["id"])
        data.append({"案號": r["case_no"], "客戶": r["company_name"], "登記信箱": r["contact_email"] or "（無）",
                     "負責業務": r["owner"] or "", "階段": r["stage"],
                     "待補": sum(m["status"] == "待補" for m in miss),
                     "待確認": sum(m["status"] == "待確認" for m in miss),
                     "人工核對": r["review_note"] or ("" if not r["needs_review"] else "待核對")})
    st.dataframe(pd.DataFrame(data), use_container_width=True, hide_index=True)
    review = [r for r in rows if r["needs_review"]]
    if review:
        st.subheader("待人工核對歸案")
        for r in review:
            with st.expander(f"{r['case_no']} {r['company_name']}：{r['review_note']}"):
                owner = st.text_input("指定負責業務", key=f"o{r['id']}")
                note = st.text_input("核對說明", key=f"n{r['id']}")
                if st.button("完成核對", key=f"b{r['id']}"):
                    C.resolve_review(conn, TID, r["id"], ACTOR, owner, note)
                    st.rerun()
        with st.expander("維護公司別名"):
            a = st.text_input("別名"); c = st.text_input("正式公司名稱")
            if st.button("新增別名") and a and c:
                C.add_alias(conn, TID, a, c, ACTOR); st.success("已新增")

# ---------- 新增來源 ----------
elif page == "新增來源":
    st.header("新增來源（客戶來信／錄音逐字稿／業務筆記）")
    fields = CFG.all_fields(tenant["industry"])
    with st.form("src"):
        c1, c2, c3 = st.columns(3)
        company = c1.text_input("客戶公司")
        email = c2.text_input("登記信箱（沒有可留空）")
        kind = c3.selectbox("來源類型", list(C.SOURCE_PRIORITY))
        c4, c5 = st.columns(2)
        said_on = c4.date_input("發言／來信日期", value=today)
        ref = c5.text_input("來源編號（例如 M24、檔名）")
        body = st.text_area("原文")
        st.markdown("**從原文擷取的欄位候選值**（未提及的欄位留空）")
        values = {}
        cols = st.columns(3)
        for i, f in enumerate(fields):
            col = cols[i % 3]
            if f.type == "enum":
                v = col.selectbox(f.label, [""] + list(f.options), key=f"f_{f.code}")
            elif f.type == "multi":
                v = col.multiselect(f.label, list(f.options), key=f"f_{f.code}")
            elif f.type == "bool":
                v = {"": "", "是": True, "否": False}[col.selectbox(f.label, ["", "是", "否"], key=f"f_{f.code}")]
            else:
                v = col.text_input(f.label + ("（YYYY-MM-DD）" if f.type == "date" else ""), key=f"f_{f.code}")
            values[f.code] = (f, v)
        approx = st.multiselect("哪些值是約數", [f.label for f in fields])
        if st.form_submit_button("匯入"):
            if not company.strip():
                st.error("請填客戶公司"); st.stop()
            m = C.find_or_create_case(conn, TID, company, email, said_on, ACTOR)
            sid, dup = C.register_source(conn, TID, m.case_id, kind, said_on, body, ref=ref, sender=email,
                                         sent_at=said_on.isoformat())
            if dup:
                st.warning("這份來源與既有來源相同（重複轉寄），已保存紀錄但只計一次。")
            else:
                n = 0
                for code, (f, v) in values.items():
                    if v in ("", None, []):
                        continue
                    if f.type == "number":
                        try:
                            v = float(v); v = int(v) if v.is_integer() else v
                        except ValueError:
                            st.error(f"{f.label} 不是數字"); continue
                    C.add_candidate(conn, TID, m.case_id, sid, code, v, said_on, body[:200], f.label in approx)
                    n += 1
                st.success(f"{'建立新案件' if m.created else '歸入既有案件'}，新增 {n} 個候選值。")
            if m.needs_review:
                st.warning(f"待人工核對：{m.note}")

# ---------- 需求確認與補件 ----------
elif page == "需求確認與補件":
    st.header("需求確認與補件")
    case = case_picker("rq")
    views = C.field_views(conn, CFG, TID, case["id"])
    for v in views:
        f = v.field
        badge = {"已確認": "✅", "建議值": "🟡", "衝突": "🔴", "缺漏": "⚪"}[v.status]
        title = f"{badge} {f.label}{'（必填）' if f.required else ''}：{v.status}"
        if v.status == "已確認":
            title += f" → {v.confirmed}"
        with st.expander(title, expanded=v.status == "衝突"):
            if v.note:
                st.caption(v.note)
            if v.candidates:
                st.table(pd.DataFrame([{"值": c["value"], "來源": c["kind"], "編號": c["ref"], "日期": c["said_on"],
                                        "約數": "是" if c["approximate"] else "", "原句": c["quote"]}
                                       for c in v.candidates]))
            default = v.confirmed if v.status == "已確認" else v.suggested
            raw = st.text_input("確認值（JSON 或文字）", value="" if default is None else json.dumps(default, ensure_ascii=False),
                                key=f"cv_{f.code}")
            reason = st.text_input("採用理由", key=f"cr_{f.code}")
            if st.button("確認此欄位", key=f"cb_{f.code}"):
                try:
                    val = json.loads(raw)
                except json.JSONDecodeError:
                    val = raw
                if f.type == "text" or f.type == "email" or f.type == "date" or f.type == "enum":
                    val = str(val)
                try:
                    C.confirm_field(conn, CFG, TID, case["id"], f.code, val, ACTOR, reason, v.suggested_candidate_id)
                    st.rerun()
                except C.CaseError as e:
                    st.error(str(e))

    st.subheader("補件信預覽")
    letter = C.render_followup_letter(conn, CFG, TID, case["id"])
    if not letter["items"]:
        st.success("必填資料都已取得，請完成確認後推進到提案。")
    elif letter["phone_todo"]:
        st.warning("沒有登記信箱，不可寄信。請改走電話待辦：" + "、".join(i["label"] for i in letter["items"]))
    else:
        st.text(f"收件：{letter['to']}　副本：{letter['cc'] or '（負責業務）'}\n主旨：{letter['subject']}")
        st.text_area("內容", letter["body"], height=220)
        sent_on = st.date_input("補件信寄出日", value=today)
        if st.button("記錄已寄出（試辦：實際寄信於下一步驟串接 SMTP）"):
            due = C.record_followup(conn, CFG, TID, case["id"], sent_on, ACTOR)
            st.success(f"已記錄，追問期限 {due}")

    st.subheader("階段推進")
    st.write(f"目前階段：**{case['stage']}**")
    c1, c2 = st.columns(2)
    to = c1.selectbox("推進到", C.STAGES[1:] + [C.LOST])
    why = c2.text_input("原因／依據")
    if st.button("推進"):
        try:
            C.advance_stage(conn, CFG, TID, case["id"], to, ACTOR, why); st.rerun()
        except C.CaseError as e:
            st.error(str(e))

# ---------- 報價試算 ----------
elif page == "報價試算":
    st.header("報價試算（內部視圖）")
    case = case_picker("qt")
    ind = CFG.industries[tenant["industry"]]
    st.caption(f"{ind.name} 設定：管理費率 {ind.mgmt_fee_rate:.0%}、目標毛利 {ind.target_margin:.0%}、"
               f"底價毛利 {ind.min_margin:.0%}、稅率 {CFG.common.tax_rate:.0%}")
    items = st.data_editor(pd.DataFrame([{"代碼": "item1", "項目": "", "金額": 0}]), num_rows="dynamic",
                           use_container_width=True, key="items")
    c1, c2 = st.columns(2)
    manual = c1.text_input("人工改價（未稅，可留空）")
    budget_v = next((v.confirmed for v in C.field_views(conn, CFG, TID, case["id"])
                     if v.field.code == "budget" and v.status == "已確認"), None)
    budget = c2.text_input("客戶預算（未稅）", value="" if budget_v is None else str(budget_v))
    try:
        q = calculate_quote([(r["代碼"], r["項目"], r["金額"]) for _, r in items.iterrows()],
                            ind.mgmt_fee_rate, ind.target_margin, ind.min_margin, CFG.common.tax_rate, manual or None)
        m = st.columns(6)
        for col, (k, v) in zip(m, [("成本", q.cost), ("管理費", q.mgmt_fee), ("未稅建議", q.suggested_ex_tax),
                                   ("未稅底價", q.floor_ex_tax), ("採用未稅", q.price_ex_tax), ("含稅總價", q.total_incl_tax)]):
            col.metric(k, f"{v:,}")
        st.write(f"毛利率：**{q.margin:.2%}**　所需核准：**{'、'.join(required_approvals(q.margin, q.total_incl_tax, CFG.common.gm_margin_below, CFG.common.gm_total_incl_tax_at_least))}**")
        if budget:
            label, diff = budget_position(budget, q)
            (st.error if label == "預算低於底價" else st.info)(f"{label}：差額 {diff:,} 元")
        if st.button("建立報價版本"):
            try:
                save_quote_version(conn, CFG, TID, case["id"], q, today, ACTOR); st.success("已建立，狀態：待送核")
            except C.CaseError as e:
                st.error(str(e))
    except PricingError as e:
        st.warning(f"試算被阻擋：{e}")
    qs = conn.execute("SELECT version, quote_date, price_ex_tax, total_incl_tax, margin, required_roles, status"
                      " FROM quotes WHERE case_id=? ORDER BY version DESC", (case["id"],)).fetchall()
    if qs:
        st.subheader("報價版本")
        st.dataframe(pd.DataFrame([dict(r) for r in qs]), hide_index=True, use_container_width=True)

# ---------- 待辦與期限 ----------
elif page == "待辦與期限":
    st.header(f"待辦與期限（基準日 {today}）")
    ind = CFG.industries[tenant["industry"]]
    rows = conn.execute("SELECT f.*, c.case_no, c.company_name, c.owner FROM followups f JOIN cases c ON c.id=f.case_id"
                        " WHERE c.tenant_id=? AND f.resolved_on IS NULL", (TID,)).fetchall()
    todo = []
    for r in rows:
        due, status = followup_status(date.fromisoformat(r["sent_on"]), ind.followup_workdays, today, CFG.common.holidays)
        if status != "未到期":
            todo.append({"案號": r["case_no"], "客戶": r["company_name"], "責任人": r["owner"] or "未指定",
                         "事件": "補件追問", "期限": due, "狀態": status, "下一步": "電話或再次來信追問缺漏資料"})
    for r in conn.execute("SELECT * FROM cases WHERE tenant_id=? AND (needs_review=1 OR contact_email IS NULL)", (TID,)):
        todo.append({"案號": r["case_no"], "客戶": r["company_name"], "責任人": r["owner"] or "未指定",
                     "事件": "人工核對" if r["needs_review"] else "電話待辦", "期限": "", "狀態": "待處理",
                     "下一步": r["review_note"] or "以電話補齊資料"})
    st.dataframe(pd.DataFrame(todo), hide_index=True, use_container_width=True) if todo else st.success("目前沒有待辦。")

# ---------- 異動紀錄 ----------
else:
    st.header("異動紀錄")
    ev = conn.execute("SELECT e.at, c.case_no, e.kind, e.actor, e.detail FROM events e LEFT JOIN cases c ON c.id=e.case_id"
                      " WHERE e.tenant_id=? ORDER BY e.id DESC LIMIT 500", (TID,)).fetchall()
    st.dataframe(pd.DataFrame([dict(r) for r in ev]), hide_index=True, use_container_width=True)
