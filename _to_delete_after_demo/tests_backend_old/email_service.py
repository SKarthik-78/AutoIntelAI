"""
backend/email_service.py
AutoIntel AI - Email Service

FIXED:
- send_email() used to return True even when the SMTP send failed (the
  message was just written to a log file), so callers reported "sent"
  for mail that was never delivered. It now returns True ONLY when the
  SMTP server accepted the message. When e-mail isn't configured or
  delivery fails, the message is still saved to logs/sent_emails.txt
  (handy in development) but the function returns False.
- Uses EMAIL_HOST / EMAIL_PORT from backend.config instead of hard-coded
  Gmail values.
- send_email_detailed() returns (delivered, reason). The dashboard used to
  say "sent" whenever the notification was merely SAVED, and a failed e-mail
  was silently dropped; now the real reason (e.g. Gmail rejecting the
  password) is passed back and shown. send_email() still returns a bool.
"""

import smtplib
import socket
import ssl
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional, Tuple

from backend.config import (
    DEFAULT_EMAIL_TO,
    EMAIL_ADDRESS,
    EMAIL_HOST,
    EMAIL_PASSWORD,
    EMAIL_PORT,
    PROJECT_ROOT,
)


def _is_configured() -> bool:
    return bool(
        EMAIL_ADDRESS
        and EMAIL_PASSWORD
        and "your_" not in EMAIL_PASSWORD.lower()  # old placeholder value
    )


def _log_locally(recipient: str, subject: str, message: str,
                 html_message: Optional[str], reason: str) -> None:
    try:
        log_dir = PROJECT_ROOT / "logs"
        log_dir.mkdir(exist_ok=True)
        log_file = log_dir / "sent_emails.txt"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write("\n==================================================\n")
            f.write(f"TIMESTAMP: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"NOT DELIVERED: {reason}\n")
            f.write(f"FROM: {EMAIL_ADDRESS}\n")
            f.write(f"TO: {recipient}\n")
            f.write(f"SUBJECT: {subject}\n")
            f.write(f"MESSAGE:\n{message}\n")
            if html_message:
                f.write(f"HTML MESSAGE:\n{html_message}\n")
            f.write("==================================================\n")
        print(f"[Email Service] Not delivered ({reason}); saved to {log_file.name}.")
    except Exception as log_exc:
        print(f"[Email Service] Failed to log email locally: {log_exc}")


def explain_smtp_error(exc: Exception) -> str:
    """A plain-English reason for an SMTP failure (no secrets in it)."""
    server = f"{EMAIL_HOST}:{EMAIL_PORT}"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        hint = ""
        if "gmail" in EMAIL_HOST.lower():
            hint = (f" Gmail needs a 16-character App password (Google Account > Security > 2-Step "
                    f"Verification > App passwords), not your normal password; your EMAIL_PASSWORD is "
                    f"{len(EMAIL_PASSWORD)} characters long.")
        return f"the mail server rejected the e-mail address / password (error {exc.smtp_code}).{hint}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "the recipient address was refused by the mail server (check the customer's e-mail)."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "the sender address (EMAIL_ADDRESS) was refused by the mail server."
    if isinstance(exc, smtplib.SMTPConnectError) or isinstance(exc, ConnectionRefusedError):
        return f"could not connect to {server}."
    if isinstance(exc, socket.gaierror):
        return f"could not find the mail server {EMAIL_HOST} (no internet connection, or EMAIL_HOST is wrong)."
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"timed out talking to {server} (a firewall or antivirus may be blocking port {EMAIL_PORT})."
    if isinstance(exc, ssl.SSLError):
        return f"secure connection to {server} failed ({exc.__class__.__name__})."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return f"{server} closed the connection unexpectedly."
    if isinstance(exc, OSError):  # e.g. network unreachable / no internet / blocked by a firewall
        return f"could not reach {server} ({exc.strerror or exc}). Check the internet connection and firewall."
    return f"{type(exc).__name__}: {exc}"


def send_email_detailed(
    to_email: Optional[str] = None,
    subject: str = "",
    message: str = "",
    html_message: Optional[str] = None,
) -> Tuple[bool, str]:
    """Send an e-mail. Returns (delivered, reason); reason is "delivered" on success."""
    recipient = to_email or DEFAULT_EMAIL_TO or EMAIL_ADDRESS
    if not recipient:
        return False, "no recipient e-mail address."

    if not _is_configured():
        reason = "e-mail is not set up: EMAIL_ADDRESS / EMAIL_PASSWORD are missing in .env."
        _log_locally(recipient, subject, message, html_message, reason)
        return False, reason

    msg = MIMEMultipart("alternative")
    msg["From"] = EMAIL_ADDRESS
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(message, "plain"))
    if html_message:
        msg.attach(MIMEText(html_message, "html"))

    # Google shows App passwords as "abcd efgh ijkl mnop"; the spaces are not part of the password.
    password = EMAIL_PASSWORD.replace(" ", "") if "gmail" in EMAIL_HOST.lower() else EMAIL_PASSWORD
    try:
        with smtplib.SMTP(EMAIL_HOST, EMAIL_PORT, timeout=15) as server:
            server.starttls()
            server.login(EMAIL_ADDRESS, password)
            server.send_message(msg)
        return True, "delivered"
    except Exception as smtp_exc:
        reason = explain_smtp_error(smtp_exc)
        _log_locally(recipient, subject, message, html_message, reason)
        return False, reason


def send_email(
    to_email: Optional[str] = None,
    subject: str = "",
    message: str = "",
    html_message: Optional[str] = None,
) -> bool:
    """Send an e-mail. Returns True only if it was actually delivered."""
    if not (to_email or DEFAULT_EMAIL_TO or EMAIL_ADDRESS):
        raise ValueError("No recipient email configured for outgoing mail.")
    return send_email_detailed(to_email, subject, message, html_message)[0]
