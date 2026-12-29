"""Pre-breach SLA escalation scheduler and department bottleneck analytics."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.agents.action import (
    dispatch_webhook,
    transition_grievance_status,
    write_ai_audit_log,
)
from backend.app.agents.predictive import _load_historical_resolution_stats
from backend.app.core.config import PROJECT_ROOT
from backend.app.db.session import SessionLocal
from backend.app.models.models import Department, Escalation, Grievance, Notification, StatusHistory

logger = logging.getLogger("complain_solver.escalation_scheduler")

ESCALATION_LADDER: dict[int, str] = {
    0: "DUTY_OFFICER",
    1: "SUPERVISOR",
    2: "SENIOR_OFFICER",
    3: "HUMAN_INTERVENTION",
}


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def escalate_one_level(
    db: Session,
    grievance: Grievance,
    *,
    trigger_key: str,
    reason: str,
    now: datetime | None = None,
    next_deadline_days: int = 2,
    send_webhook_http: bool = False,
) -> dict[str, Any]:
    """Extension 07: Escalate a grievance up ONE level (idempotent per trigger_key).

    Ladder: 0 (DUTY_OFFICER) -> 1 (SUPERVISOR) -> 2 (SENIOR_OFFICER) -> 3 (HUMAN_INTERVENTION).
    Preserves original age (created_at), evidence, previous deadlines, and reasons.
    """
    existing = db.execute(select(Escalation).where(Escalation.trigger_key == trigger_key)).scalar_one_or_none()
    if existing is not None:
        return {
            "status": "ALREADY_PROCESSED",
            "grievance_code": grievance.grievance_code,
            "trigger_key": trigger_key,
            "level": existing.level,
            "owner_role": existing.owner_role,
        }

    ref_now = _ensure_utc(now)
    prev_level = int(grievance.escalation_level or 0)
    if prev_level >= 3:
        grievance.needs_human_intervention = True
        return {
            "status": "MAX_LEVEL_HUMAN_INTERVENTION",
            "grievance_code": grievance.grievance_code,
            "level": 3,
            "owner_role": "HUMAN_INTERVENTION",
        }

    next_level = min(3, prev_level + 1)
    next_owner = ESCALATION_LADDER[next_level]
    prev_deadline = grievance.sla_deadline.isoformat() if grievance.sla_deadline else None
    new_deadline_dt = ref_now + timedelta(days=next_deadline_days) if next_level < 3 else grievance.sla_deadline
    new_deadline_iso = new_deadline_dt.isoformat() if new_deadline_dt else None

    history_entries = list(grievance.escalation_deadline_history_json or [])
    history_entries.append(
        {
            "from_level": prev_level,
            "from_owner_role": ESCALATION_LADDER.get(prev_level, "DUTY_OFFICER"),
            "to_level": next_level,
            "to_owner_role": next_owner,
            "previous_deadline": prev_deadline,
            "new_deadline": new_deadline_iso,
            "reason": reason,
            "trigger_key": trigger_key,
            "escalated_at": ref_now.isoformat(),
        }
    )

    grievance.escalation_level = next_level
    grievance.current_owner_role = next_owner
    grievance.escalation_deadline_history_json = history_entries
    if next_level < 3:
        grievance.sla_deadline = new_deadline_dt
    else:
        grievance.needs_human_intervention = True

    esc = Escalation(
        grievance_id=grievance.id,
        reason=reason,
        risk_score=grievance.breach_risk_score,
        escalated_by="AI_SYSTEM",
        status="OPEN",
        trigger_key=trigger_key,
        level=next_level,
        owner_role=next_owner,
        created_at=ref_now,
    )
    db.add(esc)

    # Notify the new owner (simulated channel)
    db.add(
        Notification(
            grievance_id=grievance.id,
            recipient=f"owner_role:{next_owner}",
            channel="mock_email",
            message=(
                f"Escalated {grievance.grievance_code} to Level {next_level} ({next_owner}). "
                f"Reason: {reason}. Next deadline: {new_deadline_iso or 'immediate human intervention'}."
            ),
            status="SENT_MOCK",
            payload_json={
                "event": "grievance.level_escalated",
                "level": next_level,
                "owner_role": next_owner,
                "trigger_key": trigger_key,
                "previous_deadline": prev_deadline,
                "new_deadline": new_deadline_iso,
            },
        )
    )

    # Keep full status history on the same grievance ID (only transition status if allowed)
    if grievance.status not in {"ESCALATED", "REOPENED", "RESOLVED", "CLOSED"}:
        transition_grievance_status(db, grievance, "ESCALATED", actor="AI_SYSTEM", reason=reason)
    else:
        db.add(
            StatusHistory(
                grievance_id=grievance.id,
                from_status=grievance.status,
                to_status=grievance.status,
                actor="AI_SYSTEM",
                reason=f"Escalated Level {prev_level}->{next_level} ({next_owner}): {reason}",
            )
        )

    write_ai_audit_log(
        db,
        grievance_id=grievance.id,
        action=f"escalated_level_{next_level}:{next_owner}",
        model="deterministic_escalation_ladder",
        confidence=1.0,
        reasoning=reason,
        metadata={
            "trigger_key": trigger_key,
            "from_level": prev_level,
            "to_level": next_level,
            "owner_role": next_owner,
            "previous_deadline": prev_deadline,
            "new_deadline": new_deadline_iso,
            "needs_human_intervention": grievance.needs_human_intervention,
            "original_created_at": grievance.created_at.isoformat() if grievance.created_at else None,
        },
    )

    wh = dispatch_webhook(
        db,
        grievance=grievance,
        event_type="grievance.escalated_level",
        payload={
            "grievance_code": grievance.grievance_code,
            "level": next_level,
            "owner_role": next_owner,
            "previous_deadline": prev_deadline,
            "new_deadline": new_deadline_iso,
            "needs_human_intervention": grievance.needs_human_intervention,
            "reason": reason,
        },
        send_http=send_webhook_http,
    )
    return {
        "status": "ESCALATED",
        "grievance_code": grievance.grievance_code,
        "from_level": prev_level,
        "level": next_level,
        "owner_role": next_owner,
        "previous_deadline": prev_deadline,
        "new_deadline": new_deadline_iso,
        "needs_human_intervention": grievance.needs_human_intervention,
        "trigger_key": trigger_key,
        "webhook_status": wh.status,
    }


def scan_and_escalate_sla_risks(
    db: Session,
    *,
    near_deadline_hours: float = 24.0,
    risk_threshold: float = 0.70,
    simulated_now: datetime | None = None,
    advance_hours: float = 0.0,
    send_webhook_http: bool = False,
) -> list[dict[str, Any]]:
    """Find open grievances near/past deadline (supports simulated clock) and escalate up one level per trigger."""
    now = _ensure_utc(simulated_now) if simulated_now is not None else (
        datetime.now(timezone.utc) + timedelta(hours=advance_hours)
    )
    deadline_cutoff = now + timedelta(hours=near_deadline_hours)

    open_grievances = (
        db.execute(select(Grievance).where(Grievance.status.notin_(["RESOLVED", "CLOSED"]))).scalars().all()
    )

    escalated_items: list[dict[str, Any]] = []
    for g in open_grievances:
        if int(g.escalation_level or 0) >= 3:
            continue

        near_deadline = False
        missed_deadline = False
        hours_remaining: float | None = None
        if g.sla_deadline is not None:
            dl = _ensure_utc(g.sla_deadline)
            hours_remaining = round((dl - now).total_seconds() / 3600.0, 2)
            if dl <= now:
                missed_deadline = True
                near_deadline = True
            elif dl <= deadline_cutoff:
                near_deadline = True

        high_risk = (g.breach_risk_score or 0.0) >= risk_threshold and int(g.escalation_level or 0) == 0
        if not (near_deadline or high_risk):
            continue

        reasons: list[str] = []
        if missed_deadline and hours_remaining is not None:
            reasons.append(f"SLA deadline missed by {abs(hours_remaining):.1f}h (simulated/clock check)")
        elif near_deadline and hours_remaining is not None:
            reasons.append(f"SLA deadline approaching ({hours_remaining:.1f}h remaining before breach)")
        if high_risk:
            reasons.append(f"Estimated SLA breach risk {g.breach_risk_score:.2f} >= {risk_threshold:.2f}")
        reason_text = "Pre-breach/SLA escalation: " + "; ".join(reasons) + "."

        dl_tag = g.sla_deadline.isoformat() if g.sla_deadline else "none"
        trigger_key = f"sla:{g.grievance_code}:lvl{int(g.escalation_level or 0)}:{dl_tag}"
        res = escalate_one_level(
            db,
            g,
            trigger_key=trigger_key,
            reason=reason_text,
            now=now,
            send_webhook_http=send_webhook_http,
        )
        if res.get("status") == "ESCALATED":
            res["hours_remaining"] = hours_remaining
            res["breach_risk_score"] = g.breach_risk_score
            res["reason"] = reason_text
            escalated_items.append(res)

    if escalated_items:
        db.commit()
    return escalated_items


def compute_department_bottlenecks(db: Session, limit: int = 5) -> list[dict[str, Any]]:
    """Surface supervisor bottleneck insights combining real DB open queue load + historical resolution stats."""
    csv_path = str((PROJECT_ROOT / "data" / "raw" / "mock_grievance_history.csv").resolve())
    hist = _load_historical_resolution_stats(csv_path).get("by_dept", {})

    open_rows = db.execute(
        select(Grievance.department_id, func.count())
        .where(
            Grievance.status.notin_(["RESOLVED", "CLOSED"]),
            Grievance.department_id.is_not(None),
        )
        .group_by(Grievance.department_id)
    ).all()
    open_map = {row[0]: int(row[1]) for row in open_rows}

    depts = db.execute(select(Department)).scalars().all()
    insights: list[dict[str, Any]] = []
    for d in depts:
        open_count = open_map.get(d.department_id, 0)
        h = hist.get(d.department_id)
        breach_rate = float(h["breach_rate"]) if h else 0.0
        median_days = float(h["median_days"]) if h else None
        if open_count == 0 and breach_rate < 0.5:
            continue
        pressure_score = round(0.55 * min(1.0, open_count / 10.0) + 0.45 * breach_rate, 3)
        insights.append(
            {
                "department_id": d.department_id,
                "department_name": d.department_name,
                "open_count": open_count,
                "historical_breach_rate": breach_rate,
                "historical_median_days": median_days,
                "bottleneck_score": pressure_score,
                "insight": (
                    f"{d.department_name}: {open_count} open case(s), historical SLA breach rate "
                    f"{breach_rate:.0%} (median {median_days:.1f}d)."
                    if median_days is not None
                    else f"{d.department_name}: {open_count} open case(s)."
                ),
            }
        )

    insights.sort(key=lambda x: (x["open_count"] > 0, x["bottleneck_score"]), reverse=True)
    return insights[:limit]


async def sla_escalation_loop(interval_seconds: float = 60.0) -> None:
    """Background periodic loop checking open cases for pre-breach SLA escalation."""
    while True:
        try:
            with SessionLocal() as db:
                items = scan_and_escalate_sla_risks(db, send_webhook_http=True)
                if items:
                    logger.info("sla_scheduler_escalated count=%d", len(items))
        except Exception as exc:
            logger.warning("sla_scheduler_tick_error err=%s", exc)
        await asyncio.sleep(interval_seconds)
