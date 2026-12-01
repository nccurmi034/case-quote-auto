"""Shared configuration and database for both Streamlit portals."""

import os
from pathlib import Path

import streamlit as st

from casemgr.auth import apply_account_hashes
from casemgr.cases import seed_tenants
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


@st.cache_resource
def get_conn():
    conn = connect(os.environ.get("CASEMGR_DB", "data/casemgr.db"))
    seed_tenants(conn, app_config())
    accounts = secret("accounts")
    if accounts:
        apply_account_hashes(conn, accounts)
    return conn
