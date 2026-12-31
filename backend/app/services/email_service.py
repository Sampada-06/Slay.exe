"""Gmail SMTP email notification service with graceful SENT_MOCK fallback."""

from __future__ import annotations

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html
import logging
import smtplib
from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.models.models import Department, Grievance, Notification
from backend.app.services.whatsapp_service import send_grievance_whatsapp

logger = logging.getLogger("complain_solver.email")


def is_smtp_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_user.strip() and s.smtp_password.strip())


def send_email_message(to_email: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str]:
    """Send an email via Gmail SMTP (STARTTLS on port 587). Returns (sent_ok, status_label)."""
    settings = get_settings()
    recipient = (to_email or "").strip()
    if not recipient or "@" not in recipient:
        return False, "SKIPPED_NO_EMAIL"
    if not is_smtp_configured():
        return False, "SENT_MOCK"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{settings.smtp_from_name} <{settings.smtp_user.strip()}>"
    msg["To"] = recipient
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=12) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(settings.smtp_user.strip(), settings.smtp_password.strip())
            server.sendmail(settings.smtp_user.strip(), [recipient], msg.as_string())
        return True, "SENT_EMAIL"
    except Exception as exc:
        logger.warning("Gmail SMTP delivery failed for %s: %s", recipient, exc)
        return False, "FAILED_EMAIL"


def send_submission_confirmation_email(db: Session, grievance: Grievance, to_email: str | None) -> str:
    """Send citizen a confirmation email containing their full submitted form draft for reference."""
    recipient = (to_email or grievance.citizen_email or "").strip()
    loc = ", ".join(p for p in [grievance.broad_location_locality, grievance.broad_location_taluka] if p) or "Not specified"
    if not recipient:
        try:
            send_grievance_whatsapp(
                db,
                grievance,
                event_label="Complaint received",
                note=f"Category: {grievance.category_id or 'Human Triage'} | Location: {loc}",
            )
        except Exception as exc:
            logger.warning("WhatsApp confirmation skipped for %s: %s", grievance.grievance_code, exc)
        return "SKIPPED_NO_EMAIL"

    dept_label = "Pending assignment"
    if grievance.department_id:
        dept = db.get(Department, grievance.department_id)
        dept_label = f"{dept.department_name} ({dept.department_id})" if dept else grievance.department_id

    sla_text = grievance.sla_deadline.strftime("%d %b %Y, %I:%M %p") if grievance.sla_deadline else "To be confirmed"
    summary = grievance.ai_summary or grievance.complaint_text

    subject = f"[Complain Solver] Complaint Received — Ref {grievance.grievance_code}"
    text_body = (
        f"Namaste,\n\n"
        f"Your grievance has been submitted successfully. Keep this email for your reference.\n\n"
        f"Reference Number : {grievance.grievance_code}\n"
        f"Status           : {grievance.status}\n"
        f"Category         : {grievance.category_id or 'Human Triage'}\n"
        f"Assigned Dept    : {dept_label}\n"
        f"Location         : {loc}\n"
        f"Urgency          : {grievance.urgency}\n"
        f"Target Deadline  : {sla_text}\n\n"
        f"Summary:\n{summary}\n\n"
        f"Your Original Complaint:\n{grievance.complaint_text}\n\n"
        f"You will receive updates on this email as your complaint progresses.\n"
        f"— Complain Solver Grievance Redressal System"
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;color:#1e293b;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
      <div style="background:linear-gradient(90deg,#1e1b4b,#0f766e);padding:18px 22px;color:#fff;">
        <h2 style="margin:0;font-size:18px;">Complaint Submitted Successfully</h2>
        <p style="margin:4px 0 0;font-size:12px;opacity:0.9;">Reference Number: <strong>{html.escape(grievance.grievance_code)}</strong></p>
      </div>
      <div style="padding:20px 22px;font-size:13px;line-height:1.55;">
        <p>Namaste, here is a copy of your submitted grievance form for your reference:</p>
        <table style="width:100%;border-collapse:collapse;margin:12px 0;font-size:12px;">
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;width:36%;">Reference ID</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(grievance.grievance_code)}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Status</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(grievance.status)}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Category</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(grievance.category_id or 'Human Triage')}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Assigned Department</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(dept_label)}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Location</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(loc)}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Urgency</td><td style="padding:6px 8px;border-bottom:1px solid #f1f5f9;">{html.escape(grievance.urgency)}</td></tr>
          <tr><td style="padding:6px 8px;background:#f8fafc;font-weight:bold;">Target Deadline</td><td style="padding:6px 8px;">{html.escape(sla_text)}</td></tr>
        </table>
        <div style="background:#f8fafc;border-radius:8px;padding:12px;margin-top:12px;">
          <p style="margin:0 0 4px;font-weight:bold;font-size:12px;">Summary</p>
          <p style="margin:0;font-size:12px;">{html.escape(summary)}</p>
        </div>
        <div style="background:#f1f5f9;border-radius:8px;padding:12px;margin-top:8px;">
          <p style="margin:0 0 4px;font-weight:bold;font-size:12px;">Your Original Complaint</p>
          <p style="margin:0;font-size:12px;">{html.escape(grievance.complaint_text)}</p>
        </div>
        <p style="margin-top:16px;font-size:11px;color:#64748b;">
          You will receive email notifications here whenever your complaint status changes.
        </p>
      </div>
    </div>
    """

    _, status_label = send_email_message(recipient, subject, text_body, html_body)
    db.add(
        Notification(
            grievance_id=grievance.id,
            recipient=recipient,
            channel="email",
            message=f"Submission confirmation sent for {grievance.grievance_code} ({status_label}).",
            status=status_label,
            payload_json={"event": "grievance.submitted_confirmation", "subject": subject},
        )
    )
    db.commit()
    try:
        send_grievance_whatsapp(
            db,
            grievance,
            event_label="Complaint received",
            note=f"Category: {grievance.category_id or 'Human Triage'} | Location: {loc}",
        )
    except Exception as exc:
        logger.warning("WhatsApp confirmation skipped for %s: %s", grievance.grievance_code, exc)
    return status_label


def send_status_update_email(
    db: Session,
    grievance: Grievance,
    *,
    event_label: str,
    note: str = "",
) -> str:
    """Send citizen an email update on status change, worker assignment, resolution, dispute, or escalation."""
    recipient = (grievance.citizen_email or "").strip()
    if not recipient:
        try:
            send_grievance_whatsapp(db, grievance, event_label=event_label, note=note)
        except Exception as exc:
            logger.warning("WhatsApp status update skipped for %s: %s", grievance.grievance_code, exc)
        return "SKIPPED_NO_EMAIL"

    subject = f"[Complain Solver] Update on {grievance.grievance_code}: {event_label}"
    note_line = f"\nNote: {note}\n" if note else ""
    text_body = (
        f"Namaste,\n\n"
        f"There is an update on your complaint {grievance.grievance_code}.\n"
        f"Update : {event_label}\n"
        f"Status : {grievance.status}\n"
        f"{note_line}\n"
        f"Please log in to the Citizen Portal to track details or confirm/dispute a resolution.\n"
        f"— Complain Solver"
    )
    note_html = f'<p style="margin:8px 0 0;background:#f8fafc;padding:10px;border-radius:8px;font-size:12px;"><strong>Note:</strong> {html.escape(note)}</p>' if note else ""
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;color:#1e293b;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
      <div style="background:#312e81;padding:14px 20px;color:#fff;">
        <h3 style="margin:0;font-size:16px;">Complaint Update — {html.escape(grievance.grievance_code)}</h3>
      </div>
      <div style="padding:18px 20px;font-size:13px;line-height:1.5;">
        <p style="margin:0 0 6px;"><strong>Update:</strong> {html.escape(event_label)}</p>
        <p style="margin:0;"><strong>Current Status:</strong> {html.escape(grievance.status)}</p>
        {note_html}
        <p style="margin-top:14px;font-size:11px;color:#64748b;">
          Open the Citizen Portal anytime to view progress or confirm/dispute a resolution.
        </p>
      </div>
    </div>
    """

    _, status_label = send_email_message(recipient, subject, text_body, html_body)
    db.add(
        Notification(
            grievance_id=grievance.id,
            recipient=recipient,
            channel="email",
            message=f"{event_label} ({status_label})",
            status=status_label,
            payload_json={"event": "grievance.status_update", "status": grievance.status},
        )
    )
    db.commit()
    try:
        send_grievance_whatsapp(db, grievance, event_label=event_label, note=note)
    except Exception as exc:
        logger.warning("WhatsApp status update skipped for %s: %s", grievance.grievance_code, exc)
    return status_label
