"""Meta WhatsApp Cloud API notification service with graceful SENT_MOCK fallback."""

from __future__ import annotations

import logging
import re

import httpx
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.models.models import Grievance, Notification, User

logger = logging.getLogger("complain_solver.whatsapp")


def is_whatsapp_configured() -> bool:
    s = get_settings()
    return bool(s.whatsapp_token.strip() and s.whatsapp_phone_number_id.strip())


def is_twilio_configured() -> bool:
    s = get_settings()
    return bool(s.twilio_account_sid.strip() and s.twilio_auth_token.strip() and s.twilio_whatsapp_from.strip())


def send_twilio_whatsapp(to_phone: str, body_text: str) -> tuple[bool, str]:
    """Send a WhatsApp message via Twilio Sandbox REST API over HTTPS."""
    settings = get_settings()
    recipient = normalize_whatsapp_number(to_phone)
    if not recipient:
        return False, "SKIPPED_NO_PHONE"
    sid = settings.twilio_account_sid.strip()
    token = settings.twilio_auth_token.strip()
    from_num = settings.twilio_whatsapp_from.strip()
    if not from_num.startswith("whatsapp:"):
        from_num = f"whatsapp:{from_num}"
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    data = {
        "From": from_num,
        "To": f"whatsapp:+{recipient}",
        "Body": body_text[:1500],
    }
    try:
        resp = httpx.post(url, data=data, auth=(sid, token), timeout=12.0)
        if 200 <= resp.status_code < 300:
            return True, "SENT_WHATSAPP"
        logger.warning("Twilio WhatsApp API error %s for %s: %s", resp.status_code, recipient, resp.text[:300])
        return False, "FAILED_WHATSAPP"
    except Exception as exc:
        logger.warning("Twilio WhatsApp delivery failed for %s: %s", recipient, exc)
        return False, "FAILED_WHATSAPP"


def normalize_whatsapp_number(raw_phone: str | None) -> str:
    """Return digits-only E.164 number without '+' (prefixes default country code for 10-digit numbers)."""
    digits = re.sub(r"\D+", "", raw_phone or "")
    if not digits:
        return ""
    if len(digits) == 10:
        cc = re.sub(r"\D+", "", get_settings().whatsapp_default_country_code or "91")
        return f"{cc}{digits}"
    return digits


def send_whatsapp_text(to_phone: str, body_text: str) -> tuple[bool, str]:
    """Send a plain text WhatsApp message via Twilio Sandbox or Meta Cloud API over HTTPS."""
    settings = get_settings()
    recipient = normalize_whatsapp_number(to_phone)
    if not recipient:
        return False, "SKIPPED_NO_PHONE"
    if is_twilio_configured():
        return send_twilio_whatsapp(recipient, body_text)
    if not is_whatsapp_configured():
        return False, "SENT_MOCK"

    url = (
        f"https://graph.facebook.com/"
        f"{settings.whatsapp_graph_version.strip()}/"
        f"{settings.whatsapp_phone_number_id.strip()}/messages"
    )
    headers = {
        "Authorization": f"Bearer {settings.whatsapp_token.strip()}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "text",
        "text": {"preview_url": False, "body": body_text[:4000]},
    }
    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=12.0)
        if 200 <= resp.status_code < 300:
            return True, "SENT_WHATSAPP"
        logger.warning("Meta WhatsApp API error %s for %s: %s", resp.status_code, recipient, resp.text[:300])
        return False, "FAILED_WHATSAPP"
    except Exception as exc:
        logger.warning("Meta WhatsApp delivery failed for %s: %s", recipient, exc)
        return False, "FAILED_WHATSAPP"


def send_grievance_whatsapp(
    db: Session,
    grievance: Grievance,
    *,
    event_label: str,
    note: str = "",
) -> str:
    """Send citizen a WhatsApp milestone notification and record it in notifications table."""
    user = db.get(User, grievance.citizen_user_id) if grievance.citizen_user_id else None
    phone = (user.mobile if user else "").strip()
    if not phone:
        return "SKIPPED_NO_PHONE"

    note_block = f"\nNote: {note}" if note else ""
    body_text = (
        f"*Complain Solver Update*\n"
        f"Ref: {grievance.grievance_code}\n"
        f"Update: {event_label}\n"
        f"Status: {grievance.status}"
        f"{note_block}\n\n"
        f"Log in to the Citizen Portal to track or confirm/dispute."
    )
    _, status_label = send_whatsapp_text(phone, body_text)
    db.add(
        Notification(
            grievance_id=grievance.id,
            recipient=normalize_whatsapp_number(phone),
            channel="whatsapp",
            message=f"{event_label} ({status_label})",
            status=status_label,
            payload_json={"event": "grievance.whatsapp_update", "status": grievance.status},
        )
    )
    db.commit()
    return status_label
