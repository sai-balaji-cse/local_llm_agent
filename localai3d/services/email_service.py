"""Email composition, validation (To/CC/BCC), and Gmail SMTP delivery."""

from email.message import EmailMessage
import logging
import os
import re
import smtplib
from typing import Any

from dotenv import load_dotenv
from config import BASE_DIR, Config

logger = logging.getLogger("lumen.email")

EMAIL_REGEX = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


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


def _parse_address_list(raw: str, field_label: str, required: bool = False) -> list[str]:
    """Parse and validate comma-separated email addresses, blocking header injection."""
    text = (raw or "").strip()
    if any(ch in text for ch in ("\r", "\n")):
        raise ValueError(f"Invalid line break character in {field_label}.")
    if not text:
        if required:
            raise ValueError("Please enter a valid recipient email address.")
        return []

    addresses = [addr.strip() for addr in text.split(",") if addr.strip()]
    if not addresses and required:
        raise ValueError("Please enter a valid recipient email address.")

    for addr in addresses:
        if not EMAIL_REGEX.match(addr):
            raise ValueError(f"Invalid email address in {field_label}: {addr}")
    return addresses


def validate_email_payload(
    to_address: str,
    subject: str,
    body: str,
    cc_address: str = "",
    bcc_address: str = "",
) -> dict[str, Any]:
    """Validate recipient(s), CC, BCC, subject, and body fields."""
    to_list = _parse_address_list(to_address, "To", required=True)
    cc_list = _parse_address_list(cc_address, "CC", required=False)
    bcc_list = _parse_address_list(bcc_address, "BCC", required=False)

    subject_clean = (subject or "").strip()
    if any(ch in subject_clean for ch in ("\r", "\n")):
        raise ValueError("Subject cannot contain line breaks.")
    if not subject_clean:
        raise ValueError("Please enter an email subject.")

    body_clean = (body or "").strip()
    if not body_clean:
        raise ValueError("Email body cannot be empty.")

    return {
        "to": to_list,
        "cc": cc_list,
        "bcc": bcc_list,
        "subject": subject_clean,
        "body": body_clean,
    }


def send_email(
    to_address: str,
    subject: str,
    body: str,
    confirmed: bool = False,
    cc_address: str = "",
    bcc_address: str = "",
) -> dict[str, Any]:
    """Send an email via Gmail SMTP only after explicit user confirmation."""
    if confirmed is not True:
        raise PermissionError("Explicit user confirmation is required before sending an email.")

    validated = validate_email_payload(
        to_address=to_address,
        subject=subject,
        body=body,
        cc_address=cc_address,
        bcc_address=bcc_address,
    )
    host, port, sender, app_password = _get_smtp_credentials()

    if not sender or not app_password:
        raise RuntimeError(
            "Gmail SMTP credentials are not configured. Set EMAIL_ADDRESS and EMAIL_APP_PASSWORD "
            "in your .env file (see the Setup Guide in the Email Assistant)."
        )

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(validated["to"])
    if validated["cc"]:
        msg["Cc"] = ", ".join(validated["cc"])
    if validated["bcc"]:
        msg["Bcc"] = ", ".join(validated["bcc"])
    msg["Subject"] = validated["subject"]
    msg.set_content(validated["body"])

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
        logger.warning("SMTP authentication failed for %s", _mask_email(sender))
        raise RuntimeError(
            "Gmail authentication failed. Verify EMAIL_ADDRESS and use a 16-character "
            "Google App Password (not your regular Gmail password)."
        ) from exc
    except (smtplib.SMTPConnectError, TimeoutError, OSError) as exc:
        logger.warning("SMTP connection failed (%s:%s): %s", host, port, exc)
        raise RuntimeError(
            f"Could not connect to SMTP server {host}:{port}. Check your internet connection."
        ) from exc
    except smtplib.SMTPException as exc:
        logger.exception("SMTP error while sending email")
        raise RuntimeError(f"SMTP error while sending email: {exc}") from exc

    return {
        "sent": True,
        "to": ", ".join(validated["to"]),
        "cc": ", ".join(validated["cc"]),
        "bcc": ", ".join(validated["bcc"]),
        "subject": validated["subject"],
    }
