"""登入、註冊與帳號開通畫面（Streamlit）。帳號規則在 casemgr/auth.py。"""
from __future__ import annotations

from typing import Optional

import streamlit as st

from . import auth as A
from .cases import CaseError

_VIEW = "auth_view"
_FLASH = "auth_flash"

_ENTRY_STYLE = """
<style>
.st-key-auth_entry {
    max-width: 64rem;
    margin-inline: auto;
}
.st-key-auth_entry .st-key-auth_hero {
    padding: clamp(1.65rem, 5vw, 3.6rem);
    border: 1px solid #224958;
    border-radius: 1.5rem;
    background:
        radial-gradient(ellipse at top right, #205054 0%, transparent 58%),
        linear-gradient(140deg, #101e32, #142e43);
}
.st-key-auth_hero h1, .st-key-auth_hero strong { color: #f8fafc; }
.st-key-auth_hero h1 { font-size: clamp(2rem, 5vw, 3.5rem); }
.st-key-auth_hero p { color: #c5dcdf; }
.st-key-auth_entry .st-key-auth_employee,
.st-key-auth_entry .st-key-auth_admin_entry,
.st-key-auth_entry .st-key-auth_panel {
    padding: clamp(1rem, 3.2vw, 1.75rem);
    border: 1px solid #dce5ec;
    border-radius: 1rem;
    background: #fff;
    box-shadow: 0 8px 24px rgba(23, 43, 61, .06);
}
.st-key-auth_entry .st-key-auth_employee { border-top: 3px solid #17867a; }
.st-key-auth_entry .st-key-auth_admin_entry { border-top: 3px solid #274660; }
.st-key-auth_entry .st-key-auth_panel {
    width: 100%;
    max-width: 39rem;
    margin-inline: auto;
}
.st-key-auth_entry .st-key-auth_console {
    padding-block: 0.25rem;
}
@media (max-width: 700px) {
    .st-key-auth_entry [data-testid="stHorizontalBlock"]:has(.st-key-auth_employee) {
        flex-wrap: wrap;
    }
    .st-key-auth_entry [data-testid="stHorizontalBlock"]:has(.st-key-auth_employee) > div {
        flex-basis: 100%;
        min-width: 0;
    }
}
</style>
"""


def _go(view: str) -> None:
    """切換畫面（按鈕 callback）。離開管理畫面就清除管理者身分。"""
    st.session_state[_VIEW] = view
    st.session_state.pop("admin", None)


def render(conn, tenants: list[dict], admin_hash: Optional[str]) -> None:
    """未登入時的整個畫面。"""
    view = st.session_state.get(_VIEW, "home")
    st.markdown(_ENTRY_STYLE, unsafe_allow_html=True)
    with st.container(key="auth_entry"):
        if view == "home":
            _home()
            return
        flash = st.session_state.pop(_FLASH, None)
        if flash:
            st.success(flash)
        is_admin_console = view == "admin" and st.session_state.get("admin")
        panel_key = "auth_console" if is_admin_console else "auth_panel"
        with st.container(key=panel_key):
            st.caption("千早數位集團 · 業務案件管理")
            if view == "register":
                _register(conn, tenants)
            elif view == "admin":
                _admin(conn, admin_hash)
            else:
                _login(conn, tenants)


def _home() -> None:
    with st.container(key="auth_hero"):
        st.markdown("**千早數位集團**")
        st.title("業務案件管理")
        st.markdown("管理客戶需求、報價與簽核進度。")
    employee, admin = st.columns(2, gap="medium")
    with employee.container(key="auth_employee"):
        st.subheader("試用企業同仁")
        st.write("登入公司工作區，處理案件與報價。")
        st.button("員工登入", type="primary", use_container_width=True, on_click=_go, args=("login",))
        st.button("申請員工帳號", use_container_width=True, on_click=_go, args=("register",))
    with admin.container(key="auth_admin_entry"):
        st.subheader("千早數位管理者")
        st.write("審核員工申請，管理已開通的帳號。")
        st.button("管理者登入", use_container_width=True, on_click=_go, args=("admin",))


def _login(conn, tenants: list[dict]) -> None:
    st.header("員工登入")
    with st.form("login", border=False):
        username = st.text_input("帳號")
        password = st.text_input("密碼", type="password")
        submitted = st.form_submit_button("登入", type="primary", use_container_width=True)
    if submitted:
        try:
            user = A.authenticate(conn, username, password)
            if user["tenant_id"] not in {t["id"] for t in tenants}:
                raise CaseError("此帳號所屬的公司已不在試用名單，請洽系統管理者。")
            st.session_state["user"] = user
            st.session_state.pop("admin", None)
            st.rerun()
        except CaseError as e:
            st.error(str(e))
    st.caption("忘記密碼？請聯絡千早數位管理者，協助你重新申請帳號。")
    back, register = st.columns(2)
    back.button("返回入口", on_click=_go, args=("home",))
    register.button("申請員工帳號", on_click=_go, args=("register",))


def _register(conn, tenants: list[dict]) -> None:
    st.header("申請員工帳號")
    st.caption("請填寫公司登記的姓名。千早數位管理者確認並開通後，即可使用員工帳號登入。")
    if not tenants:
        st.warning("目前沒有試用公司。")
    else:
        companies = {tenant["id"]: tenant["name"] for tenant in tenants}
        tenant_id = st.selectbox("公司", list(companies), format_func=companies.__getitem__, key="reg_tenant")
        has_staff = conn.execute(
            "SELECT 1 FROM staff WHERE tenant_id=? AND active=1 LIMIT 1", (tenant_id,)).fetchone()
        if not has_staff:
            st.warning("此公司的人員名單待提供，暫時無法註冊。請系統管理者在「試用客戶設定.xlsx」的「人員」分頁填入。")
        else:
            with st.form("register", border=False):
                name = st.text_input("姓名", key=f"reg_name_{tenant_id}").strip()
                username = st.text_input("帳號", help="3 到 32 個字元：英文字母、數字、底線、點或減號；不分大小寫")
                password = st.text_input("密碼", type="password", help=f"至少 {A.MIN_PASSWORD_LEN} 個字元")
                again = st.text_input("再輸入一次密碼", type="password")
                submitted = st.form_submit_button("送出開通申請", type="primary", use_container_width=True)
            if submitted:
                try:
                    if not name:
                        raise CaseError("請輸入你的姓名")
                    if password != again:
                        raise CaseError("兩次輸入的密碼不一致")
                    A.register(conn, tenant_id, name, username, password)
                    st.session_state[_FLASH] = "開通申請已送出。請等千早數位管理者開通後，再使用員工帳號登入。"
                    st.session_state[_VIEW] = "login"
                    st.rerun()
                except CaseError as e:
                    st.error(str(e))
    st.button("返回入口", on_click=_go, args=("home",))


def admin_gate(conn, admin_hash: Optional[str]) -> bool:
    """系統管理者驗證。已驗證回傳 True，否則顯示驗證欄位。"""
    if st.session_state.get("admin"):
        return True
    if not admin_hash:
        st.info("尚未設定管理者密碼（CASEMGR_ADMIN_PASSWORD_HASH）。"
                "請在主機上用指令操作，例如 python scripts/accounts.py list。")
        return False
    with st.form("admin_login", border=False):
        password = st.text_input("管理者密碼", type="password")
        submitted = st.form_submit_button("驗證管理者", type="primary", use_container_width=True)
    if submitted:
        try:
            if A.verify_admin(conn, password, admin_hash):
                st.session_state["admin"] = True
                st.rerun()
            st.error("管理者密碼不正確")
        except CaseError as e:
            st.error(str(e))
    return False


def _admin(conn, admin_hash: Optional[str]) -> None:
    if st.session_state.get("admin"):
        title, actions = st.columns([4, 1], vertical_alignment="center")
        title.header("員工帳號管理")
        actions.button("登出管理者", use_container_width=True, on_click=_go, args=("home",))
        _account_list(conn)
    else:
        st.header("管理者登入")
        admin_gate(conn, admin_hash)
        st.button("返回入口", on_click=_go, args=("home",))


def _account_list(conn) -> None:
    pending = A.list_accounts(conn, A.PENDING)
    active = A.list_accounts(conn, A.ACTIVE)
    requests, accounts = st.tabs([f"待開通（{len(pending)}）", f"已開通（{len(active)}）"])
    with requests:
        if pending:
            st.info("開通前請向員工本人確認申請。開通後即取得名單上的職務權限。")
        else:
            st.info("目前沒有待開通的申請。")
        for a in pending:
            with st.container(border=True):
                st.text(f"{a['name']}（{a['role']}）｜{a['tenant_name']}")
                st.caption(f"帳號：{a['username']}　申請時間（UTC）：{a['requested_at']}")
                approve, reject = st.columns(2)
                key = f"{a['staff_id']}_{a['username']}"
                if approve.button("開通", type="primary", key=f"ok_{key}"):
                    _act(lambda: A.approve_account(conn, a["staff_id"], a["username"]))
                if reject.button("拒絕", key=f"no_{key}"):
                    _act(lambda: A.remove_account(conn, a["staff_id"]))
    with accounts:
        if not active:
            st.info("目前沒有已開通的帳號。")
        for a in active:
            with st.container(border=True):
                details, action = st.columns([4, 1], vertical_alignment="center")
                details.text(f"{a['name']}（{a['role']}）｜{a['tenant_name']}")
                note = "" if a["active"] else "　已離職，不能登入"
                details.caption(f"帳號：{a['username']}{note}")
                if action.button("停用", key=f"rm_{a['staff_id']}_{a['username']}"):
                    _act(lambda: A.remove_account(conn, a["staff_id"]))


def _act(action) -> None:
    try:
        action()
    except CaseError as e:
        st.error(str(e))
    else:
        st.rerun()
