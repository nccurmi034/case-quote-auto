"""Streamlit entry point for the employee and administrator portals."""

import streamlit as st

from casemgr import cloudbackup, sheetsync
from casemgr.login_page import render_admin
from casemgr.runtime import backup_if_changed, backup_settings, get_conn, secret, sheet_settings
from casemgr.ui import apply_styles


BUILD = "2026-12-03 貼上客戶回信自動比對欄位"


def admin_portal():
    render_admin(get_conn(), secret("CASEMGR_ADMIN_PASSWORD_HASH"))
    with st.expander("雲端備份狀態"):
        st.write("已設定" if backup_settings() else "未設定（資料只存在這台主機，重啟會清空）")
        for k, label in (("restored", "開機還原"), ("last_ok", "最近一次備份成功"), ("last_error", "最近的錯誤")):
            if cloudbackup.status().get(k):
                st.caption(f"{label}：{cloudbackup.status()[k]}")
    link = sheetsync.view_url(secret)
    if link and sheet_settings():
        st.link_button("開啟 Google 試算表（即時同步的後端資料）", link)
    with st.expander("Google 試算表同步狀態"):
        st.write("已設定" if sheet_settings() else "未設定（SHEETS_WEBHOOK_URL、SHEETS_WEBHOOK_TOKEN）")
        st.caption(f"程式版本：{BUILD}")
        for k, label in (("last_ok", "最近一次同步成功"), ("rows", "同步資料列數"), ("last_error", "最近的錯誤")):
            if sheetsync.status().get(k) not in (None, ""):
                st.caption(f"{label}：{sheetsync.status()[k]}")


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
