"""寄信與寄送佇列。

模式（環境變數 MAIL_MODE）：
- dryrun（預設）：不連 SMTP，把信存成 .eml 到 MAIL_OUTBOX_DIR 供預覽。狀態記為「未寄出（預覽）」，
  不算寄出：報價不會變成已寄出、補件信不會開始算追問期限；之後設定好信箱仍可正式寄出。
- test：經 SMTP 實際投遞，但收件與副本一律改寄到 MAIL_TEST_TO 許可測試地址，原收件人寫在信件標頭。
- live：寄給真正的登記窗口。試辦期間不要使用。

寄送以「租戶｜案件｜類型｜版本」為唯一鍵：已寄出不重寄；結果不明時停下來等人工核對，避免盲目重寄。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import smtplib
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Optional

from .cases import CaseError, log_event


def _addr(v: str) -> str:
    """設定值常被連同 <> 或引號、空白一起貼進來；去掉後才是純地址（含 <> 的收件人會被 Gmail 斷線）。"""
    return v.strip().strip("<>\"' ").strip()


class _Env:
    """依序讀取：環境變數優先，其次 getter（例如 Streamlit Secrets）。"""

    def __init__(self, getter=None):
        self._g = getter

    def get(self, key, default=""):
        return os.environ.get(key) or (self._g(key) if self._g else None) or default


@dataclass(frozen=True)
class MailSettings:
    mode: str = "dryrun"
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = ""
    sender: str = ""
    test_to: str = ""
    outbox_dir: str = "data/outbox"
    use_ssl: bool = False
    resend_key: str = ""   # 有設定時改用 Resend HTTPS API 寄信（不走 SMTP）

    @classmethod
    def from_env(cls, getter=None) -> "MailSettings":
        e = _Env(getter)
        return cls(mode=e.get("MAIL_MODE", "dryrun"), host=e.get("SMTP_HOST", ""),
                   port=int(e.get("SMTP_PORT", "587")), user=_addr(e.get("SMTP_USER", "")),
                   password=e.get("SMTP_PASSWORD", "").replace(" ", ""), sender=_addr(e.get("MAIL_FROM", "")),
                   test_to=_addr(e.get("MAIL_TEST_TO", "")), outbox_dir=e.get("MAIL_OUTBOX_DIR", "data/outbox"),
                   use_ssl=e.get("SMTP_SSL", "") == "1",
                   resend_key=e.get("RESEND_API_KEY", "").strip())

    def check(self) -> None:
        if self.mode not in ("dryrun", "test", "live"):
            raise CaseError(f"MAIL_MODE 不合法：{self.mode}")
        if self.mode == "test" and not self.test_to:
            raise CaseError("測試模式需設定 MAIL_TEST_TO（許可測試地址）")
        if self.mode in ("test", "live") and not self.host and not self.resend_key:
            raise CaseError("請設定 SMTP_HOST（或 RESEND_API_KEY）")
        if self.mode in ("test", "live") and not self.sender:
            raise CaseError("請設定 MAIL_FROM（寄件人地址）")
        if self.mode in ("test", "live"):
            for name, val in (("SMTP_HOST", self.host), ("SMTP_USER", self.user), ("SMTP_PASSWORD", self.password),
                              ("MAIL_FROM", self.sender), ("MAIL_TEST_TO", self.test_to),
                              ("RESEND_API_KEY", self.resend_key)):
                if val and not val.isascii():
                    raise CaseError(f"{name} 含有中文或全形字元（可能還留著 <...> 佔位文字）；"
                                    "請到 Secrets 改成實際的英數字內容")


@dataclass
class Attachment:
    filename: str
    content: bytes
    mime: str = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


PREVIEW = "未寄出（預覽）"


class SendUncertain(Exception):
    """已送出請求但不知道對方是否收到。"""


def _deliver_resend(settings: MailSettings, msg: EmailMessage, recipients: list[str]) -> None:
    """經 Resend HTTPS API 投遞。4xx 是明確失敗（信沒送出）；逾時或 5xx 結果不明。"""
    body = msg.get_body(preferencelist=("plain",))
    payload = {"from": settings.sender, "to": recipients, "subject": str(msg["Subject"]),
               "text": body.get_content() if body else ""}
    atts = [{"filename": a.get_filename(), "content": base64.b64encode(a.get_payload(decode=True)).decode()}
            for a in msg.iter_attachments()]
    if atts:
        payload["attachments"] = atts
    req = urllib.request.Request(
        "https://api.resend.com/emails", data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {settings.resend_key}", "Content-Type": "application/json",
                 "User-Agent": "casemgr/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        if exc.code >= 500:
            raise SendUncertain(f"Resend HTTP {exc.code}：{detail}") from exc
        raise RuntimeError(f"Resend HTTP {exc.code}：{detail}") from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
        raise SendUncertain(f"Resend 連線異常：{exc}") from exc


def _deliver(settings: MailSettings, msg: EmailMessage, recipients: list[str], key: str) -> None:
    if settings.mode == "dryrun":
        d = Path(settings.outbox_dir)
        d.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in key)
        (d / f"{datetime.now():%Y%m%d-%H%M%S}-{safe}.eml").write_bytes(bytes(msg))
        return
    if settings.resend_key:
        return _deliver_resend(settings, msg, recipients)
    cls = smtplib.SMTP_SSL if settings.use_ssl else smtplib.SMTP
    where = f"{settings.host}:{settings.port} {'SSL' if settings.use_ssl else 'STARTTLS'}"
    stage = "連線"
    try:
        with cls(settings.host, settings.port, timeout=30) as s:
            if not settings.use_ssl:
                stage = "STARTTLS"
                s.starttls()
            if settings.user:
                stage = "登入"
                s.login(settings.user, settings.password)
            stage = "送信"
            s.send_message(msg, to_addrs=recipients)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPAuthenticationError,
            smtplib.SMTPConnectError, ConnectionRefusedError, socket.gaierror):
        raise  # 明確失敗：信沒有送出
    except (smtplib.SMTPServerDisconnected, socket.timeout, TimeoutError, smtplib.SMTPDataError) as exc:
        if stage in ("連線", "STARTTLS", "登入"):
            # 還沒開始傳信件內容就斷線：信確定沒送出，可直接重試
            raise RuntimeError(f"在「{stage}」階段斷線（{where}）：{exc}") from exc
        raise SendUncertain(f"在「{stage}」階段斷線（{where}）：{exc}") from exc


def send_mail(conn, settings: MailSettings, *, tenant_id: int, case_id: Optional[int], send_type: str,
              doc_version: str, to: list[str], cc: list[str], subject: str, body: str, actor: str,
              attachment: Optional[Attachment] = None,
              precheck: Optional[Callable[[], list[str]]] = None) -> dict:
    """回傳 {"status": 已寄出／已寄過／失敗／結果不明／未寄出（預覽）, ...}。"""
    settings.check()
    if not to or not all(to):
        raise CaseError("沒有收件地址，不可寄信")
    key = f"{tenant_id}|{case_id or '-'}|{send_type}|{doc_version}"
    prev = conn.execute("SELECT * FROM outbox WHERE dedup_key=?", (key,)).fetchone()
    if prev is not None:
        if prev["status"] == "已寄出":
            return {"status": "已寄過", "outbox_id": prev["id"], "note": "同一版本已寄出，不重寄"}
        if prev["status"] in ("寄送中", "結果不明"):
            raise CaseError("上次寄送結果不明，請先人工確認對方是否收到，再到寄送紀錄標記結果")
    # 寄送前重新查核（核准、收件人、附件等）
    if precheck:
        problems = precheck()
        if problems:
            raise CaseError("寄送前檢查未通過：" + "；".join(problems))

    msg = EmailMessage()
    msg["From"] = settings.sender or "（未設定寄件人）"
    msg["Subject"] = f"[測試] {subject}" if settings.mode == "test" else subject
    delivered = to + cc
    if settings.mode == "test":
        msg["To"] = settings.test_to
        msg["X-Original-To"] = ", ".join(to)
        if cc:
            msg["X-Original-Cc"] = ", ".join(cc)
        delivered = [settings.test_to]
    else:
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
    msg.set_content(body)
    if attachment:
        maintype, subtype = attachment.mime.split("/", 1)
        msg.add_attachment(attachment.content, maintype=maintype, subtype=subtype, filename=attachment.filename)

    fields = (tenant_id, case_id, key, send_type, doc_version, ", ".join(to), ", ".join(cc) or None,
              ", ".join(delivered), subject, attachment.sha256 if attachment else None, actor)
    if prev is None:
        cur = conn.execute(
            "INSERT INTO outbox (tenant_id, case_id, dedup_key, send_type, doc_version, to_addr, cc_addr,"
            " delivered_to, subject, attachment_sha256, actor, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,'寄送中')", fields)
        oid = cur.lastrowid
    else:  # 上次明確失敗或只是預覽，可重寄
        oid = prev["id"]
        conn.execute("UPDATE outbox SET to_addr=?, cc_addr=?, delivered_to=?, subject=?, attachment_sha256=?,"
                     " actor=?, status='寄送中', error=NULL, at=datetime('now') WHERE id=?",
                     (fields[5], fields[6], fields[7], subject, fields[9], actor, oid))
    conn.commit()

    try:
        _deliver(settings, msg, delivered, key)
        status, err = (PREVIEW, None) if settings.mode == "dryrun" else ("已寄出", None)
    except SendUncertain as exc:
        status, err = "結果不明", str(exc)
    except Exception as exc:  # noqa: BLE001
        status, err = "失敗", f"{type(exc).__name__}: {exc}"
    conn.execute("UPDATE outbox SET status=?, error=? WHERE id=?", (status, err, oid))
    log_event(conn, tenant_id, case_id, f"寄送{send_type}", actor, status=status, version=doc_version,
              delivered_to=delivered, mode=settings.mode, error=err)
    conn.commit()
    return {"status": status, "outbox_id": oid, "error": err, "delivered_to": delivered}


def mark_outbox_result(conn, tenant_id: int, outbox_id: int, delivered: bool, actor: str, note: str) -> None:
    """人工核對「結果不明」的寄送：確認已收到標為已寄出，否則標為失敗以便重試。"""
    row = conn.execute("SELECT * FROM outbox WHERE id=? AND tenant_id=?", (outbox_id, tenant_id)).fetchone()
    if row is None or row["status"] not in ("結果不明", "寄送中"):
        raise CaseError("只有結果不明的寄送需要人工核對")
    status = "已寄出" if delivered else "失敗"
    conn.execute("UPDATE outbox SET status=?, error=COALESCE(error,'') || ? WHERE id=?",
                 (status, f"｜人工核對：{note}", outbox_id))
    log_event(conn, tenant_id, row["case_id"], "人工核對寄送結果", actor, outbox_id=outbox_id, status=status, note=note)
    conn.commit()
