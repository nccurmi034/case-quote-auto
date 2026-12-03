"""Shared configuration and database for both Streamlit portals."""

import os
from pathlib import Path

import streamlit as st

from casemgr.auth import apply_account_hashes, registration_enabled
from casemgr.cases import seed_tenants
from casemgr import cloudbackup
from casemgr.config import load_config
from casemgr.db import connect


def app_config():
    path = os.environ.get("CASEMGR_CONFIG")
    return load_config(Path(path)) if path else load_config()


def secret(key):
    """Read from the environment first, then Streamlit Secrets."""
    if os.environ.get(key):
        return os.environ[key]
    try:
        return st.secrets.get(key)
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        return None


def registration_open() -> bool:
    """公開註冊是否開放：環境變數或 Secrets 的 CASEMGR_REGISTRATION 為 "open" 才開放，未設定一律關閉。"""
    return registration_enabled(secret("CASEMGR_REGISTRATION"))


def db_path() -> str:
    return os.environ.get("CASEMGR_DB", "data/casemgr.db")


def backup_settings():
    return cloudbackup.settings(secret)


def backup_if_changed() -> None:
    """每次畫面更新結束時呼叫：資料庫有變動就背景上傳快照（未設定雲端備份時什麼都不做）。"""
    cloudbackup.maybe_snapshot(db_path(), backup_settings())


@st.cache_resource
def get_conn():
    cloudbackup.restore_if_empty(db_path(), backup_settings())     # 重啟後硬碟是空的，先從備份還原
    conn = connect(db_path())
    seed_tenants(conn, app_config())
    accounts = secret("accounts")
    if accounts:
        apply_account_hashes(conn, accounts)
    return conn
