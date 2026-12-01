"""登入、註冊與帳號開通畫面（Streamlit）。帳號規則在 casemgr/auth.py。"""
from __future__ import annotations

from typing import Optional

import streamlit as st

from . import auth as A
from .cases import CaseError

_VIEW = "auth_view"
_FLASH = "auth_flash"


def _go(view: str) -> None:
    """切換畫面（按鈕 callback）。離開管理畫面就清除管理者身分。"""
    st.session_state[_VIEW] = view
    st.session_state.pop("admin", None)


def render(conn, tenants: list[dict], admin_hash: Optional[str]) -> None:
    """未登入時的整個畫面。"""
    view = st.session_state.get(_VIEW, "login")
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.title("業務案件管理")
        flash = st.session_state.pop(_FLASH, None)
        if flash:
            st.success(flash)
        if view == "register":
            _register(conn, tenants)
        elif view == "admin":
            _admin(conn, admin_hash)
        else:
            _login(conn, tenants)


def _login(conn, tenants: list[dict]) -> None:
    st.subheader("登入")
    with st.form("login"):
        username = st.text_input("帳號")
        password = st.text_input("密碼", type="password")
        submitted = st.form_submit_button("登入", type="primary")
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
    st.write("還沒有帳號？")
    st.button("註冊新帳號", on_click=_go, args=("register",))
    st.divider()
    st.caption("忘記密碼：請系統管理者停用原帳號後重新註冊。")
    st.button("系統管理者：開通帳號", on_click=_go, args=("admin",))


def _register(conn, tenants: list[dict]) -> None:
    st.subheader("註冊新帳號")
    st.caption("限公司人員名單上的在職人員。送出後需由系統管理者開通才能登入，職務依人員名單決定。")
    if not tenants:
        st.warning("目前沒有試用公司。")
    else:
        tenant = st.selectbox("公司", tenants, format_func=lambda t: t["name"], key="reg_tenant")
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM staff WHERE tenant_id=? AND active=1 ORDER BY id", (tenant["id"],))]
        if not names:
            st.warning("此公司的人員名單待提供，暫時無法註冊。請系統管理者在「試用客戶設定.xlsx」的「人員」分頁填入。")
        else:
            with st.form("register"):
                name = st.selectbox("姓名（人員名單）", names, index=None, placeholder="請選擇你的姓名",
                                    key=f"reg_name_{tenant['id']}")
                username = st.text_input("帳號", help="3 到 32 個字元：英文字母、數字、底線、點或減號；不分大小寫")
                password = st.text_input("密碼", type="password", help=f"至少 {A.MIN_PASSWORD_LEN} 個字元")
                again = st.text_input("再輸入一次密碼", type="password")
                submitted = st.form_submit_button("送出註冊申請", type="primary")
            if submitted:
                try:
                    if not name:
                        raise CaseError("請選擇你的姓名")
                    if password != again:
                        raise CaseError("兩次輸入的密碼不一致")
                    A.register(conn, tenant["id"], name, username, password)
                    st.session_state[_FLASH] = "已送出註冊申請。系統管理者開通後即可登入。"
                    st.session_state[_VIEW] = "login"
                    st.rerun()
                except CaseError as e:
                    st.error(str(e))
    st.button("返回登入", on_click=_go, args=("login",))


def admin_gate(conn, admin_hash: Optional[str]) -> bool:
    """系統管理者驗證。已驗證回傳 True，否則顯示驗證欄位。"""
    if st.session_state.get("admin"):
        return True
    if not admin_hash:
        st.info("尚未設定管理者密碼（CASEMGR_ADMIN_PASSWORD_HASH）。"
                "請在主機上用指令操作，例如 python scripts/accounts.py list。")
        return False
    with st.form("admin_login"):
        password = st.text_input("管理者密碼", type="password")
        submitted = st.form_submit_button("驗證管理者")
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
    st.subheader("帳號開通（系統管理者）")
    if admin_gate(conn, admin_hash):
        _account_list(conn)
    st.button("返回登入", on_click=_go, args=("login",))


def _account_list(conn) -> None:
    pending = A.list_accounts(conn, A.PENDING)
    st.markdown(f"**待開通（{len(pending)}）**")
    if pending:
        st.warning("開通前請當面或電話向本人確認這筆申請是他送出的。開通後即取得名單上的職務權限。")
    for a in pending:
        with st.container(border=True):
            st.text(f"{a['tenant_name']}　{a['name']}（{a['role']}）\n帳號：{a['username']}　申請時間（UTC）：{a['requested_at']}")
            c1, c2 = st.columns(2)
            key = f"{a['staff_id']}_{a['username']}"
            if c1.button("開通", key=f"ok_{key}"):
                _act(lambda: A.approve_account(conn, a["staff_id"], a["username"]))
            if c2.button("拒絕", key=f"no_{key}"):
                _act(lambda: A.remove_account(conn, a["staff_id"]))
    active = A.list_accounts(conn, A.ACTIVE)
    with st.expander(f"已開通的帳號（{len(active)}）"):
        for a in active:
            c1, c2 = st.columns([3, 1])
            note = "" if a["active"] else "　已離職，不能登入"
            c1.text(f"{a['tenant_name']}　{a['name']}（{a['role']}）　{a['username']}{note}")
            if c2.button("停用", key=f"rm_{a['staff_id']}_{a['username']}"):
                _act(lambda: A.remove_account(conn, a["staff_id"]))


def _act(action) -> None:
    try:
        action()
    except CaseError as e:
        st.error(str(e))
    else:
        st.rerun()
