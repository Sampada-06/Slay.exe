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
from backend.app.models.models import Department, Escalation, Grievance

logger = logging.getLogger("complain_solver.escalation_scheduler")


def scan_and_escalate_sla_risks(
    db: Session,
    *,
    near_deadline_hours: float = 24.0,
    risk_threshold: float = 0.70,
    send_webhook_http: bool = False,
) -> list[dict[str, Any]]:
    """Find open grievances near SLA deadline or with high breach risk and raise pre-breach escalations."""
    now = datetime.now(timezone.utc)
    deadline_cutoff = now + timedelta(hours=near_deadline_hours)

    open_grievances = (
        db.execute(
            select(Grievance).where(
                Grievance.status.notin_(["RESOLVED", "CLOSED", "ESCALATED"])
            )
        )
        .scalars()
        .all()
    )

    escalated_items: list[dict[str, Any]] = []
    for g in open_grievances:
        # Skip if already has an OPEN escalation
        existing = (
            db.execute(
                select(Escalation).where(
                    Escalation.grievance_id == g.id,
                    Escalation.status == "OPEN",
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            continue

        near_deadline = False
        hours_remaining: float | None = None
        if g.sla_deadline is not None:
            dl = g.sla_deadline
            if dl.tzinfo is None:
                dl = dl.replace(tzinfo=timezone.utc)
            hours_remaining = round((dl - now).total_seconds() / 3600.0, 2)
            if dl <= deadline_cutoff:
                near_deadline = True

        high_risk = (g.breach_risk_score or 0.0) >= risk_threshold
        if not (near_deadline or high_risk):
            continue

        reasons: list[str] = []
        if near_deadline and hours_remaining is not None:
            if hours_remaining >= 0:
                reasons.append(f"SLA deadline approaching ({hours_remaining:.1f}h remaining before breach)")
            else:
                reasons.append(f"SLA deadline passed by {abs(hours_remaining):.1f}h")
        if high_risk:
            reasons.append(f"Estimated SLA breach risk {g.breach_risk_score:.2f} >= {risk_threshold:.2f}")
        reason_text = "Pre-breach SLA escalation: " + "; ".join(reasons) + "."

        esc = Escalation(
            grievance_id=g.id,
            reason=reason_text,
            risk_score=g.breach_risk_score,
            escalated_by="AI_SYSTEM",
            status="OPEN",
        )
        db.add(esc)

        transition_grievance_status(
            db,
            g,
            "ESCALATED",
            actor="AI_SYSTEM",
            reason=reason_text,
        )

        write_ai_audit_log(
            db,
            grievance_id=g.id,
            action="pre_breach_sla_escalation",
            model="predictive_sla_scheduler",
            confidence=g.breach_risk_score,
            reasoning=reason_text,
            metadata={
                "hours_remaining": hours_remaining,
                "breach_risk_score": g.breach_risk_score,
                "sla_deadline": g.sla_deadline.isoformat() if g.sla_deadline else None,
            },
        )

        wh = dispatch_webhook(
            db,
            grievance=g,
            event_type="grievance.pre_breach_escalation",
            payload={
                "grievance_code": g.grievance_code,
                "status": g.status,
                "department_id": g.department_id,
                "hours_remaining": hours_remaining,
                "breach_risk_score": g.breach_risk_score,
                "reason": reason_text,
            },
            send_http=send_webhook_http,
        )
        escalated_items.append(
            {
                "grievance_code": g.grievance_code,
                "status": g.status,
                "hours_remaining": hours_remaining,
                "breach_risk_score": g.breach_risk_score,
                "reason": reason_text,
                "webhook_status": wh.status,
            }
        )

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
