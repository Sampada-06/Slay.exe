"""Uber-style Field Worker Dispatch Service with Timed Offers & Duplicate-Safe Guard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.models import AuditLog, Department, FieldWorker, Grievance, WorkerDispatch

DEFAULT_OFFER_TIMEOUT_SECONDS = 45

DEFAULT_FIELD_WORKERS: list[dict[str, str]] = [
    # D001 — Public Works Department
    {"name": "Mahesh Shinde", "department_id": "D001", "mobile": "8100000101"},
    {"name": "Kavita More", "department_id": "D001", "mobile": "8100000102"},
    {"name": "Ganesh Jadhav", "department_id": "D001", "mobile": "8100000103"},
    # D002 — Water Supply Department
    {"name": "Deepak Chavan", "department_id": "D002", "mobile": "8100000201"},
    {"name": "Snehal Kadam", "department_id": "D002", "mobile": "8100000202"},
    {"name": "Ajay Naik", "department_id": "D002", "mobile": "8100000203"},
    # D003 — Sanitation Department
    {"name": "Ramesh Gaikwad", "department_id": "D003", "mobile": "8100000301"},
    {"name": "Pooja Kamble", "department_id": "D003", "mobile": "8100000302"},
    {"name": "Suresh Waghmare", "department_id": "D003", "mobile": "8100000303"},
    # D005 — Electricity Distribution Department
    {"name": "Nitin Kulkarni", "department_id": "D005", "mobile": "8100000501"},
    {"name": "Swati Bhosale", "department_id": "D005", "mobile": "8100000502"},
    {"name": "Rohan Salve", "department_id": "D005", "mobile": "8100000503"},
    # D017 — District Women Support Cell
    {"name": "Anjali Deshmukh", "department_id": "D017", "mobile": "8100001701"},
    {"name": "Rekha Pawar", "department_id": "D017", "mobile": "8100001702"},
    {"name": "Neha Patil", "department_id": "D017", "mobile": "8100001703"},
]


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def seed_field_workers(db: Session) -> dict[str, int]:
    """Idempotently seed 3 synthetic field workers for each core department."""
    inserted = 0
    skipped = 0
    for item in DEFAULT_FIELD_WORKERS:
        if db.get(Department, item["department_id"]) is None:
            continue
        existing = db.execute(select(FieldWorker).where(FieldWorker.mobile == item["mobile"])).scalar_one_or_none()
        if existing is not None:
            skipped += 1
            continue
        db.add(
            FieldWorker(
                name=item["name"],
                department_id=item["department_id"],
                mobile=item["mobile"],
                status="AVAILABLE",
                completed_count=0,
            )
        )
        inserted += 1
    db.commit()
    return {"inserted": inserted, "skipped": skipped}


def _find_active_incident_dispatch(db: Session, grievance: Grievance) -> tuple[WorkerDispatch, FieldWorker, str] | None:
    """Duplicate-safe guard: check if another ticket in the same incident already has an active/accepted worker."""
    if grievance.incident_id is None:
        return None
    row = (
        db.execute(
            select(WorkerDispatch, FieldWorker, Grievance.grievance_code)
            .join(FieldWorker, WorkerDispatch.worker_id == FieldWorker.id)
            .join(Grievance, WorkerDispatch.grievance_id == Grievance.id)
            .where(
                WorkerDispatch.incident_id == grievance.incident_id,
                WorkerDispatch.grievance_id != grievance.id,
                WorkerDispatch.status.in_(["OFFERED", "ACCEPTED"]),
            )
            .order_by(WorkerDispatch.created_at.desc())
        )
        .first()
    )
    if row is None:
        return None
    return row[0], row[1], row[2]


def _pick_next_available_worker(db: Session, department_id: str, exclude_worker_ids: set[int]) -> FieldWorker | None:
    stmt = (
        select(FieldWorker)
        .where(
            FieldWorker.department_id == department_id,
            FieldWorker.status == "AVAILABLE",
        )
        .order_by(FieldWorker.completed_count.asc(), FieldWorker.id.asc())
    )
    if exclude_worker_ids:
        stmt = stmt.where(FieldWorker.id.notin_(exclude_worker_ids))
    return db.execute(stmt).scalars().first()


def _log_dispatch_audit(db: Session, grievance_id: int, action: str, reasoning: str) -> None:
    db.add(
        AuditLog(
            grievance_id=grievance_id,
            actor="AI_SYSTEM",
            action=action,
            model="uber_style_worker_dispatcher",
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=reasoning,
        )
    )


def auto_offer_worker(
    db: Session,
    grievance: Grievance,
    *,
    timeout_seconds: int = DEFAULT_OFFER_TIMEOUT_SECONDS,
    work_deadline: datetime | None = None,
) -> dict[str, Any]:
    """Offer a grievance to the next available department worker with a timed accept window.

    Duplicate-safe: never dispatches a second worker if another ticket in the same incident already has one.
    """
    if not grievance.department_id:
        return {
            "status": "NO_DEPARTMENT",
            "message": "Assign a department before dispatching a field worker.",
        }

    # Check if already actively offered or accepted on THIS grievance
    existing_active = (
        db.execute(
            select(WorkerDispatch, FieldWorker)
            .join(FieldWorker, WorkerDispatch.worker_id == FieldWorker.id)
            .where(
                WorkerDispatch.grievance_id == grievance.id,
                WorkerDispatch.status.in_(["OFFERED", "ACCEPTED"]),
            )
            .order_by(WorkerDispatch.created_at.desc())
        )
        .first()
    )
    if existing_active is not None:
        disp, wrk = existing_active
        return {
            "status": disp.status,
            "dispatch_id": disp.id,
            "worker_name": wrk.name,
            "message": f"Already {disp.status.lower()} to {wrk.name}.",
        }

    # Duplicate-safe guard across incident group!
    linked = _find_active_incident_dispatch(db, grievance)
    if linked is not None:
        _, wrk, other_code = linked
        _log_dispatch_audit(
            db,
            grievance.id,
            "worker_dispatch:duplicate_skipped",
            f"Skipped new dispatch: incident already assigned to {wrk.name} via {other_code} (no duplicate trip).",
        )
        db.commit()
        return {
            "status": "LINKED_TO_EXISTING_WORKER",
            "worker_name": wrk.name,
            "linked_grievance_code": other_code,
            "message": f"Linked to {wrk.name} (already assigned via {other_code} — no duplicate worker dispatched).",
        }

    prior_rows = (
        db.execute(select(WorkerDispatch).where(WorkerDispatch.grievance_id == grievance.id))
        .scalars()
        .all()
    )
    tried_ids = {r.worker_id for r in prior_rows if r.status in {"TIMED_OUT", "DECLINED"}}
    attempt_num = len(prior_rows) + 1

    worker = _pick_next_available_worker(db, grievance.department_id, tried_ids)
    if worker is None:
        return {
            "status": "NO_WORKERS_AVAILABLE",
            "message": "No more available workers in this department right now. Try resetting availability or retrying later.",
        }

    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(10, min(timeout_seconds, 600)))
    effective_deadline = _ensure_utc(work_deadline) if work_deadline else (
        _ensure_utc(grievance.sla_deadline) if grievance.sla_deadline else (now + timedelta(hours=24))
    )
    disp = WorkerDispatch(
        grievance_id=grievance.id,
        incident_id=grievance.incident_id,
        worker_id=worker.id,
        status="OFFERED",
        attempt_number=attempt_num,
        offer_expires_at=expires,
        work_deadline=effective_deadline,
        created_at=now,
    )
    db.add(disp)
    _log_dispatch_audit(
        db,
        grievance.id,
        "worker_dispatch:offered",
        f"Attempt #{attempt_num}: Offered to {worker.name} ({worker.department_id}) with {timeout_seconds}s accept timer and deadline {effective_deadline.strftime('%d %b %Y, %I:%M %p')}.",
    )
    db.commit()
    db.refresh(disp)
    return {
        "status": "OFFERED",
        "dispatch_id": disp.id,
        "worker_id": worker.id,
        "worker_name": worker.name,
        "attempt_number": disp.attempt_number,
        "offer_expires_at": _ensure_utc(disp.offer_expires_at).isoformat(),
        "work_deadline": _ensure_utc(disp.work_deadline).isoformat() if disp.work_deadline else None,
        "message": f"Offered to {worker.name} — {timeout_seconds}s to accept before auto-reassigning.",
    }


def expire_overdue_offers(db: Session, grievance: Grievance, timeout_seconds: int = DEFAULT_OFFER_TIMEOUT_SECONDS) -> None:
    """Auto-advance any expired OFFERED dispatch for this grievance to the next available worker."""
    now = datetime.now(timezone.utc)
    active = (
        db.execute(
            select(WorkerDispatch)
            .where(WorkerDispatch.grievance_id == grievance.id, WorkerDispatch.status == "OFFERED")
            .order_by(WorkerDispatch.created_at.desc())
        )
        .scalars()
        .first()
    )
    if active is None:
        return
    if _ensure_utc(active.offer_expires_at) <= now:
        advance_or_decline_offer(db, active, reason="TIMED_OUT", timeout_seconds=timeout_seconds)


def accept_offer(db: Session, dispatch: WorkerDispatch) -> dict[str, Any]:
    if dispatch.status != "OFFERED":
        return {"status": dispatch.status, "message": f"Offer is already {dispatch.status.lower()}."}
    worker = db.get(FieldWorker, dispatch.worker_id)
    now = datetime.now(timezone.utc)
    dispatch.status = "ACCEPTED"
    dispatch.responded_at = now
    if worker is not None:
        worker.status = "BUSY"

    grievance = db.get(Grievance, dispatch.grievance_id)
    if grievance is not None and grievance.status in {"SUBMITTED", "VALIDATION_PENDING", "ASSIGNED", "REOPENED", "ESCALATED"}:
        from backend.app.agents.action import transition_grievance_status

        try:
            transition_grievance_status(
                db,
                grievance,
                "IN_PROGRESS",
                actor=f"worker:{worker.id if worker else 'unknown'}",
                reason=f"Field worker {worker.name if worker else ''} accepted the task and started work.",
            )
        except Exception:
            pass

    _log_dispatch_audit(
        db,
        dispatch.grievance_id,
        "worker_dispatch:accepted",
        f"{worker.name if worker else 'Worker'} accepted the task (attempt #{dispatch.attempt_number}).",
    )
    db.commit()
    return {
        "status": "ACCEPTED",
        "worker_name": worker.name if worker else "Worker",
        "message": f"{worker.name if worker else 'Worker'} accepted and is now assigned (BUSY).",
    }


def advance_or_decline_offer(
    db: Session,
    dispatch: WorkerDispatch,
    *,
    reason: str = "TIMED_OUT",
    timeout_seconds: int = DEFAULT_OFFER_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Mark current offer TIMED_OUT/DECLINED and automatically offer to the next AVAILABLE worker."""
    worker = db.get(FieldWorker, dispatch.worker_id)
    grievance = db.get(Grievance, dispatch.grievance_id)
    now = datetime.now(timezone.utc)
    dispatch.status = "DECLINED" if reason == "DECLINED" else "TIMED_OUT"
    dispatch.responded_at = now
    _log_dispatch_audit(
        db,
        dispatch.grievance_id,
        f"worker_dispatch:{dispatch.status.lower()}",
        f"{worker.name if worker else 'Worker'} did not accept ({dispatch.status}). Passing to next available worker.",
    )
    db.commit()

    if grievance is None:
        return {"status": dispatch.status, "message": "Offer expired."}
    next_res = auto_offer_worker(db, grievance, timeout_seconds=timeout_seconds)
    return {
        "previous_status": dispatch.status,
        "previous_worker": worker.name if worker else "Worker",
        "next": next_res,
        "message": f"{worker.name if worker else 'Worker'} {dispatch.status.lower()} → {next_res['message']}",
    }


def complete_dispatch(db: Session, dispatch: WorkerDispatch) -> dict[str, Any]:
    worker = db.get(FieldWorker, dispatch.worker_id)
    now = datetime.now(timezone.utc)
    dispatch.status = "COMPLETED"
    dispatch.responded_at = now
    if worker is not None:
        worker.status = "AVAILABLE"
        worker.completed_count = int(worker.completed_count or 0) + 1
    _log_dispatch_audit(
        db,
        dispatch.grievance_id,
        "worker_dispatch:completed",
        f"{worker.name if worker else 'Worker'} marked field work completed and is now AVAILABLE again.",
    )
    db.commit()
    return {
        "status": "COMPLETED",
        "worker_name": worker.name if worker else "Worker",
        "message": f"{worker.name if worker else 'Worker'} completed the task and is AVAILABLE again.",
    }
