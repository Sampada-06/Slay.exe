"""Extension 05: Silent-Citizen Reminder & Urgent Follow-Up Service.

NON-NEGOTIABLE RULE: Silence NEVER counts as agreement or auto-closes a grievance!
Missing replies trigger polite reminders and flag urgent cases for human attention.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.models import AuditLog, Escalation, Grievance, Notification, SavedDraft


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def scan_silent_citizens(
    db: Session,
    *,
    silence_hours: float = 24.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Find unanswered grievances & unfinished drafts older than silence_hours.

    - Sends a simulated reminder notification (mock_whatsapp).
    - Flags urgent/critical unanswered cases for human review (Escalation row).
    - NEVER changes any grievance status to RESOLVED or CLOSED!
    """
    ref_now = _ensure_utc(now)
    cutoff = ref_now - timedelta(hours=silence_hours)

    reminded_grievances: list[dict[str, Any]] = []
    flagged_urgent: list[str] = []
    reminded_drafts: list[int] = []

    open_cases = (
        db.execute(
            select(Grievance).where(Grievance.status.notin_(["RESOLVED", "CLOSED"]))
        )
        .scalars()
        .all()
    )

    for g in open_cases:
        waiting_for_confirm = g.status == "RESOLUTION_SUBMITTED"
        waiting_for_fields = bool(g.missing_schema_fields_json)
        if not (waiting_for_confirm or waiting_for_fields):
            continue

        last_touch = _ensure_utc(g.last_citizen_reminder_at or g.updated_at or g.created_at)
        if last_touch > cutoff:
            continue

        wait_reason = (
            "confirmation or dispute on the submitted update"
            if waiting_for_confirm
            else f"missing details ({', '.join(g.missing_schema_fields_json or [])})"
        )
        reminder_msg = (
            f"Friendly reminder for {g.grievance_code}: we are still awaiting your {wait_reason}. "
            "Silence is never treated as agreement — your complaint will NOT be auto-closed."
        )
        db.add(
            Notification(
                grievance_id=g.id,
                recipient=f"citizen_user:{g.citizen_id or 'anonymous'}",
                channel="mock_whatsapp",
                message=reminder_msg,
                status="SENT_MOCK",
                payload_json={
                    "event": "citizen.silence_reminder",
                    "grievance_code": g.grievance_code,
                    "wait_reason": wait_reason,
                    "auto_closed": False,
                },
            )
        )
        g.reminder_count = int(g.reminder_count or 0) + 1
        g.last_citizen_reminder_at = ref_now

        is_urgent = (g.urgency or "").upper() in {"HIGH", "CRITICAL"} or (g.priority or "").upper() in {
            "HIGH",
            "CRITICAL",
        }
        escalated_now = False
        if is_urgent:
            existing_open_esc = db.execute(
                select(Escalation).where(
                    Escalation.grievance_id == g.id,
                    Escalation.status == "OPEN",
                    Escalation.reason.like("%Silent citizen%"),
                )
            ).scalar_one_or_none()
            if existing_open_esc is None:
                db.add(
                    Escalation(
                        grievance_id=g.id,
                        reason=(
                            f"Silent citizen on urgent case ({g.priority}/{g.urgency}) awaiting {wait_reason}. "
                            "Flagged for proactive human follow-up; NOT auto-closed."
                        ),
                        risk_score=g.breach_risk_score or 0.75,
                        escalated_by="AI_SYSTEM",
                        status="OPEN",
                    )
                )
                flagged_urgent.append(g.grievance_code)
                escalated_now = True

        db.add(
            AuditLog(
                grievance_id=g.id,
                actor="AI_SYSTEM",
                action="silent_citizen_reminder",
                model="deterministic_reminder_scheduler",
                confidence=1.0,
                timestamp=ref_now,
                reasoning=(
                    f"Sent reminder #{g.reminder_count} awaiting {wait_reason}. "
                    f"Silence never closes case (status remains {g.status})."
                    + (" Urgent case flagged for human attention." if escalated_now else "")
                ),
                metadata_json={
                    "reminder_count": g.reminder_count,
                    "urgent_flagged": escalated_now,
                    "status_kept": g.status,
                },
            )
        )
        reminded_grievances.append(
            {
                "grievance_code": g.grievance_code,
                "status": g.status,
                "reminder_count": g.reminder_count,
                "urgent_flagged": escalated_now,
                "wait_reason": wait_reason,
            }
        )

    # Also remind citizens with unfinished saved drafts
    stale_drafts = db.execute(select(SavedDraft).where(SavedDraft.status == "OPEN")).scalars().all()
    for d in stale_drafts:
        last_touch = _ensure_utc(d.last_reminder_at or d.updated_at or d.created_at)
        if last_touch > cutoff:
            continue
        is_urgent = (d.urgency or "").upper() in {"HIGH", "CRITICAL"}
        db.add(
            Notification(
                grievance_id=None,
                recipient=f"citizen_user:{d.citizen_id}",
                channel="mock_whatsapp",
                message=(
                    f"Reminder: your unfinished grievance draft (#{d.id}) is saved. "
                    "Return anytime to resume and confirm submission."
                    + (" Marked urgent for human awareness." if is_urgent else "")
                ),
                status="SENT_MOCK",
                payload_json={
                    "event": "draft.silence_reminder",
                    "draft_id": d.id,
                    "urgent": is_urgent,
                },
            )
        )
        d.reminder_count = int(d.reminder_count or 0) + 1
        d.last_reminder_at = ref_now
        reminded_drafts.append(d.id)

    db.commit()
    return {
        "reminded_grievance_count": len(reminded_grievances),
        "reminded_grievances": reminded_grievances,
        "urgent_flagged_codes": flagged_urgent,
        "reminded_draft_count": len(reminded_drafts),
        "reminded_draft_ids": reminded_drafts,
        "note": "Silence never counts as agreement; no grievances were auto-closed.",
    }
