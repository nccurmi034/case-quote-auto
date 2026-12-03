"""Streamlit entry point for the employee and administrator portals."""

import streamlit as st

from casemgr import cloudbackup
from casemgr.login_page import render_admin
from casemgr.runtime import backup_if_changed, backup_settings, get_conn, secret
from casemgr.ui import apply_styles


def admin_portal():
    render_admin(get_conn(), secret("CASEMGR_ADMIN_PASSWORD_HASH"))
    with st.expander("雲端備份狀態"):
        st.write("已設定" if backup_settings() else "未設定（資料只存在這台主機，重啟會清空）")
        for k, label in (("restored", "開機還原"), ("last_ok", "最近一次備份成功"), ("last_error", "最近的錯誤")):
            if cloudbackup.status().get(k):
                st.caption(f"{label}：{cloudbackup.status()[k]}")


st.set_page_config(page_title="業務案件管理", layout="wide")
apply_styles()
page = st.navigation(
    [
        st.Page("casemgr/workspace.py", title="員工工作區", default=True),
        st.Page(admin_portal, title="千早數位管理後台", url_path="admin"),
    ],
    position="hidden",
)
try:
    page.run()
finally:
    backup_if_changed()
