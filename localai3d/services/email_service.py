"""Email composition and Gmail SMTP delivery using environment credentials."""

from email.message import EmailMessage
import os
import re
import smtplib
from typing import Any

from dotenv import load_dotenv
from config import BASE_DIR, Config

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _get_smtp_credentials() -> tuple[str, int, str, str]:
    """Read SMTP settings dynamically from environment / .env without exposing secrets."""
    load_dotenv(BASE_DIR / ".env", override=False)
    host = os.getenv("SMTP_HOST", Config.SMTP_HOST).strip() or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT", str(Config.SMTP_PORT)) or 587)
    sender = os.getenv("EMAIL_ADDRESS", Config.EMAIL_ADDRESS).strip()
    app_password = os.getenv("EMAIL_APP_PASSWORD", Config.EMAIL_APP_PASSWORD).strip()
    return host, port, sender, app_password


def _mask_email(address: str) -> str:
    """Mask an email address for safe status display."""
    if "@" not in address:
        return ""
    local, domain = address.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*"
    else:
        masked_local = local[:2] + "***"
    return f"{masked_local}@{domain}"


def get_email_config_status() -> dict[str, Any]:
    """Return safe configuration metadata without leaking credentials."""
    host, port, sender, app_password = _get_smtp_credentials()
    configured = bool(sender and app_password)
    return {
        "configured": configured,
        "smtp_host": host,
        "smtp_port": port,
        "sender_hint": _mask_email(sender) if sender else "",
    }


def validate_email_payload(to_address: str, subject: str, body: str) -> tuple[str, str, str]:
    """Validate recipient, subject, and body fields."""
    to_clean = (to_address or "").strip()
    subject_clean = (subject or "").strip()
    body_clean = (body or "").strip()

    if not to_clean or not EMAIL_REGEX.match(to_clean):
        raise ValueError("Please enter a valid recipient email address.")
    if not subject_clean:
        raise ValueError("Please enter an email subject.")
    if not body_clean:
        raise ValueError("Email body cannot be empty.")

    return to_clean, subject_clean, body_clean


def send_email(
    to_address: str,
    subject: str,
    body: str,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Send an email via Gmail SMTP only after explicit user confirmation."""
    if confirmed is not True:
        raise PermissionError("Explicit user confirmation is required before sending an email.")

    to_clean, subject_clean, body_clean = validate_email_payload(to_address, subject, body)
    host, port, sender, app_password = _get_smtp_credentials()

    if not sender or not app_password:
        raise RuntimeError(
            "Gmail SMTP credentials are not configured. Set EMAIL_ADDRESS and EMAIL_APP_PASSWORD "
            "in your .env file (see the Setup Guide in the Email Assistant)."
        )

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_clean
    msg["Subject"] = subject_clean
    msg.set_content(body_clean)

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(sender, app_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(sender, app_password)
                server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            "Gmail authentication failed. Verify EMAIL_ADDRESS and use a 16-character "
            "Google App Password (not your regular Gmail password)."
        ) from exc
    except (smtplib.SMTPConnectError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Could not connect to SMTP server {host}:{port}. Check your internet connection."
        ) from exc
    except smtplib.SMTPException as exc:
        raise RuntimeError(f"SMTP error while sending email: {exc}") from exc

    return {
        "sent": True,
        "to": to_clean,
        "subject": subject_clean,
    }
