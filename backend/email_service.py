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
import time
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


_NETWORK_TIP = (" This is almost always the network, not the password: a firewall, antivirus ('e-mail shield'), VPN, "
                "or a college / office Wi-Fi that blocks outgoing mail. Try a mobile hotspot, or switch the antivirus "
                "mail scanning off for a minute.")


def explain_smtp_error(exc: Exception, port: Optional[int] = None) -> str:
    """A plain-English reason for an SMTP failure (no secrets in it)."""
    server = f"{EMAIL_HOST}:{port or EMAIL_PORT}"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        hint = ""
        if "gmail" in EMAIL_HOST.lower():
            letters = len(EMAIL_PASSWORD.replace(" ", ""))
            if letters != 16:
                hint = (f" Gmail needs a 16-letter App password (Google Account > Security > 2-Step "
                        f"Verification > App passwords), not your normal password; yours has {letters} "
                        f"characters (spaces are ignored).")
            else:
                hint = (f" The password has the right length (16 letters), so it was probably copied "
                        f"wrongly, deleted/replaced in Google, or created while signed in to a DIFFERENT Google "
                        f"account than {EMAIL_ADDRESS}. Create a new App password while signed in as exactly "
                        f"that account (2-Step Verification must be on) and paste it into .env.")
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
        return f"timed out talking to {server} (a firewall or antivirus may be blocking port {port or EMAIL_PORT})." + _NETWORK_TIP
    if isinstance(exc, ssl.SSLError):
        return f"secure connection to {server} failed ({exc.__class__.__name__})."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return f"{server} closed the connection unexpectedly." + _NETWORK_TIP
    if isinstance(exc, OSError):  # e.g. network unreachable / no internet / blocked by a firewall
        return f"could not reach {server} ({exc.strerror or exc}). Check the internet connection and firewall."
    return f"{type(exc).__name__}: {exc}"


def _ipv4_socket(host, port, timeout, source_address=None):
    """Connect over IPv4 only. Some home networks resolve smtp.gmail.com to IPv6 and then reset the session."""
    last = None
    for family, kind, proto, _name, addr in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(addr)
            return sock
        except OSError as exc:
            last = exc
            sock.close()
    raise last or OSError(f"could not resolve {host} over IPv4")


class _SMTP4(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        return _ipv4_socket(host, port, timeout, self.source_address)


class _SMTP4_SSL(smtplib.SMTP_SSL):
    def _get_socket(self, host, port, timeout):
        sock = _ipv4_socket(host, port, timeout, self.source_address)
        return self.context.wrap_socket(sock, server_hostname=self._host)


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
    # Port 587 (STARTTLS) first, as configured. If the connection itself fails (some networks block or reset
    # 587), Gmail is retried on port 465 (SSL) automatically. A wrong password is final - no retry.
    attempts = [(EMAIL_HOST, EMAIL_PORT)]
    if "gmail" in EMAIL_HOST.lower() and EMAIL_PORT != 465:
        attempts.append((EMAIL_HOST, 465))
    last_reason = "no attempt was made."
    reasons = []
    # each port gets up to 2 tries: Gmail sometimes drops a login that follows another one within seconds
    attempts = [a for a in attempts for _ in range(2)]
    for n, (host, port) in enumerate(attempts):
        if n and attempts[n - 1] == (host, port) and reasons and reasons[-1][0] == port:
            time.sleep(2)
        try:
            if port == 465:
                with _SMTP4_SSL(host, port, timeout=15, context=ssl.create_default_context()) as server:
                    server.login(EMAIL_ADDRESS, password)
                    server.send_message(msg)
            else:
                with _SMTP4(host, port, timeout=15) as server:
                    server.starttls()
                    server.login(EMAIL_ADDRESS, password)
                    server.send_message(msg)
            return True, "delivered"
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused) as smtp_exc:
            last_reason = explain_smtp_error(smtp_exc, port)
            break
        except Exception as smtp_exc:
            last_reason = explain_smtp_error(smtp_exc, port)
            reasons.append((port, last_reason))
    if reasons:  # say what happened on EVERY port, not just the last one
        seen = []
        for port, why in reasons:
            if (port, why) not in seen:
                seen.append((port, why))
        ports = {p for p, _ in seen}
        if len(ports) > 1:
            last_reason = " | ".join(f"port {p}: {w}" for p, w in seen)
    _log_locally(recipient, subject, message, html_message, last_reason)
    return False, last_reason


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
