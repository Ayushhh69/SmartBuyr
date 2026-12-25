"""
Price alert email, sent with the standard library only.

Configured through environment variables (see backend/.env.example):
  SMTP_HOST      mail server host. Email is "configured" only when this and SMTP_FROM are set.
  SMTP_PORT      default 587 (465 when SMTP_TLS=ssl, 25 when SMTP_TLS=none)
  SMTP_USER      optional; login is skipped when empty
  SMTP_PASSWORD  optional
  SMTP_FROM      the From address
  SMTP_TLS       starttls (default) | ssl | none
  APP_URL        optional; public address of the site, used for a link in the email
"""

import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 10  # seconds
MAX_NOTIFY_ATTEMPTS = 3

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def is_valid_email(address) -> bool:
    if not isinstance(address, str):
        return False
    address = address.strip()
    if len(address) > 254 or any(c in address for c in "\r\n\t ,;<>"):
        return False
    return bool(_EMAIL_RE.match(address))


def smtp_settings() -> dict:
    mode = (os.getenv("SMTP_TLS") or "starttls").strip().lower()
    if mode not in ("starttls", "ssl", "none"):
        mode = "starttls"
    default_port = {"starttls": 587, "ssl": 465, "none": 25}[mode]
    try:
        port = int(os.getenv("SMTP_PORT") or default_port)
    except ValueError:
        port = default_port
    return {
        "host": (os.getenv("SMTP_HOST") or "").strip(),
        "port": port,
        "user": (os.getenv("SMTP_USER") or "").strip(),
        "password": os.getenv("SMTP_PASSWORD") or "",
        "sender": (os.getenv("SMTP_FROM") or "").strip(),
        "tls": mode,
    }


def email_configured() -> bool:
    s = smtp_settings()
    return bool(s["host"]) and is_valid_email(s["sender"])


def _rupees(value) -> str:
    try:
        return f"Rs. {float(value):,.0f}"
    except (TypeError, ValueError):
        return str(value)


def alert_reason(alert: dict, new_price: float) -> str:
    """One sentence saying why this alert fired, by its kind."""
    kind = alert.get("kind") or "target"
    if kind == "lowest_in_days":
        return f"is at its lowest recorded price in {alert.get('days')} days."
    if kind == "drop_percent":
        return f"has dropped {alert.get('percent')}% or more since you set the alert."
    if kind == "any_drop":
        return "has dropped in price."
    if kind == "back_in_stock":
        return "is back in stock."
    return "has reached your target price."


def build_alert_message(alert: dict, product_id: str, new_price: float) -> EmailMessage:
    s = smtp_settings()
    name = " ".join(str(alert.get("product_name") or "Your tracked product").split())
    kind = alert.get("kind") or "target"
    msg = EmailMessage()
    msg["From"] = s["sender"]
    msg["To"] = alert["user_email"].strip()
    msg["Subject"] = f"Price alert: {name[:120]} is now {_rupees(new_price)}"
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid()
    lines = [
        f"{name} {alert_reason(alert, new_price)}",
        "",
        f"Price now:   {_rupees(new_price)}",
    ]
    if kind == "target":
        lines.append(f"Your target: {_rupees(alert.get('target_price'))}")
    if alert.get("current_price_at_creation") is not None:
        lines.append(f"Price when you set the alert: {_rupees(alert['current_price_at_creation'])}")
    app_url = (os.getenv("APP_URL") or "").strip().rstrip("/")
    if app_url:
        lines += ["", f"See the product: {app_url}/?view=product&pid={product_id}",
                  f"Manage your alerts: {app_url}/?view=alerts"]
    lines += ["", "Prices change quickly, so check the store before you buy.",
              "You are receiving this because you set a price alert on SmartBuyr with this verified address."]
    msg.set_content("\n".join(lines))
    return msg


def send_message(msg: EmailMessage) -> None:
    """Blocking. Returns only when the server accepted the message; raises otherwise."""
    s = smtp_settings()
    if not email_configured():
        raise RuntimeError("email is not configured")
    if s["tls"] == "ssl":
        server = smtplib.SMTP_SSL(s["host"], s["port"], timeout=SMTP_TIMEOUT, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(s["host"], s["port"], timeout=SMTP_TIMEOUT)
    with server:
        if s["tls"] == "starttls":
            server.starttls(context=ssl.create_default_context())
        if s["user"]:
            server.login(s["user"], s["password"])
        refused = server.send_message(msg)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)


def send_alert_email(alert: dict, product_id: str, new_price: float) -> None:
    """Blocking. Returns only when the server accepted the message; raises otherwise."""
    if not email_configured():
        raise RuntimeError("email is not configured")
    if not is_valid_email(alert.get("user_email")):
        raise ValueError("the alert's address is not a valid email address")
    send_message(build_alert_message(alert, product_id, new_price))


def send_text_email(to: str, subject: str, body: str) -> None:
    """Blocking. A plain-text message to one address (sign-in codes use this)."""
    if not is_valid_email(to):
        raise ValueError("not a valid email address")
    s = smtp_settings()
    msg = EmailMessage()
    msg["From"] = s["sender"]
    msg["To"] = to.strip()
    msg["Subject"] = " ".join(subject.split())[:200]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    send_message(msg)
