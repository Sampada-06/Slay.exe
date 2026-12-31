"""API routes for Uber-style Field Worker Availability & Timed Dispatch."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db.session import get_db
from backend.app.models.models import Department, FieldVerification, FieldWorker, Grievance, User, WorkerDispatch
from backend.app.services.email_service import send_status_update_email
from backend.app.services.worker_dispatch import (
    DEFAULT_OFFER_TIMEOUT_SECONDS,
    _ensure_utc,
    _find_active_incident_dispatch,
    accept_offer,
    advance_or_decline_offer,
    auto_offer_worker,
    complete_dispatch,
    expire_overdue_offers,
)

router = APIRouter(prefix="/api", tags=["workers"])


class WorkerStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(AVAILABLE|BUSY|OFFLINE)$")


class DispatchCreateRequest(BaseModel):
    timeout_seconds: int = Field(default=DEFAULT_OFFER_TIMEOUT_SECONDS, ge=10, le=600)
    work_deadline: str | None = None


def _parse_optional_deadline(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    val = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(val)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _serialize_worker(w: FieldWorker) -> dict[str, Any]:
    return {
        "id": w.id,
        "name": w.name,
        "department_id": w.department_id,
        "mobile": w.mobile,
        "status": w.status,
        "completed_count": w.completed_count,
    }


def _serialize_dispatch(d: WorkerDispatch, worker_name: str) -> dict[str, Any]:
    return {
        "id": d.id,
        "grievance_id": d.grievance_id,
        "worker_id": d.worker_id,
        "worker_name": worker_name,
        "status": d.status,
        "attempt_number": d.attempt_number,
        "offer_expires_at": _ensure_utc(d.offer_expires_at).isoformat(),
        "work_deadline": _ensure_utc(d.work_deadline).isoformat() if d.work_deadline else None,
        "responded_at": _ensure_utc(d.responded_at).isoformat() if d.responded_at else None,
        "created_at": _ensure_utc(d.created_at).isoformat(),
    }


@router.get("/workers")
def list_workers(
    department_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    stmt = select(FieldWorker).order_by(FieldWorker.department_id, FieldWorker.id)
    if current_user.role == "officer":
        if not current_user.department_id:
            return []
        stmt = stmt.where(FieldWorker.department_id == current_user.department_id)
    elif department_id:
        stmt = stmt.where(FieldWorker.department_id == department_id)
    return [_serialize_worker(w) for w in db.execute(stmt).scalars().all()]


@router.patch("/workers/{worker_id}/status")
def update_worker_status(
    worker_id: int,
    body: WorkerStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    w = db.get(FieldWorker, worker_id)
    if w is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if current_user.role == "officer" and w.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    w.status = body.status
    db.commit()
    db.refresh(w)
    return {"worker": _serialize_worker(w)}


@router.get("/grievances/{grievance_code}/dispatch")
def get_grievance_dispatch(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    # Automatically pass any expired offer to the next available worker on read!
    expire_overdue_offers(db, g)

    rows = (
        db.execute(
            select(WorkerDispatch, FieldWorker.name)
            .join(FieldWorker, WorkerDispatch.worker_id == FieldWorker.id)
            .where(WorkerDispatch.grievance_id == g.id)
            .order_by(WorkerDispatch.attempt_number.desc())
        )
        .all()
    )
    history = [_serialize_dispatch(d, name) for d, name in rows]
    current = next((h for h in history if h["status"] in {"OFFERED", "ACCEPTED", "COMPLETED"}), None)

    linked_info = None
    if current is None:
        linked = _find_active_incident_dispatch(db, g)
        if linked is not None:
            disp, wrk, other_code = linked
            linked_info = {
                "worker_name": wrk.name,
                "status": disp.status,
                "linked_grievance_code": other_code,
            }

    return {
        "current": current,
        "linked_incident_worker": linked_info,
        "history": history,
    }


@router.post("/grievances/{grievance_code}/dispatch")
def trigger_worker_dispatch(
    grievance_code: str,
    body: DispatchCreateRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    timeout = body.timeout_seconds if body else DEFAULT_OFFER_TIMEOUT_SECONDS
    deadline_dt = _parse_optional_deadline(body.work_deadline) if body else None
    return auto_offer_worker(db, g, timeout_seconds=timeout, work_deadline=deadline_dt)


@router.get("/worker/me")
def get_my_worker_portal(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Dedicated Field Worker portal endpoint: profile + incoming timed offers + active & completed jobs."""
    if current_user.role != "worker":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Field Worker role required")

    worker = db.execute(select(FieldWorker).where(FieldWorker.mobile == current_user.mobile)).scalar_one_or_none()
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked field worker profile not found")

    dept = db.get(Department, worker.department_id)
    # Expire any overdue offers assigned to this worker so the next worker gets them automatically
    active_offers = (
        db.execute(
            select(WorkerDispatch).where(
                WorkerDispatch.worker_id == worker.id,
                WorkerDispatch.status == "OFFERED",
            )
        )
        .scalars()
        .all()
    )
    for off in active_offers:
        g_off = db.get(Grievance, off.grievance_id)
        if g_off is not None:
            expire_overdue_offers(db, g_off)

    rows = (
        db.execute(
            select(WorkerDispatch, Grievance)
            .join(Grievance, WorkerDispatch.grievance_id == Grievance.id)
            .where(WorkerDispatch.worker_id == worker.id)
            .order_by(WorkerDispatch.created_at.desc())
            .limit(30)
        )
        .all()
    )
    jobs: list[dict[str, Any]] = []
    for d, g in rows:
        latest_ver = (
            db.execute(
                select(FieldVerification)
                .where(FieldVerification.grievance_id == g.id)
                .order_by(FieldVerification.created_at.desc())
            )
            .scalars()
            .first()
        )
        jobs.append(
            {
                "dispatch_id": d.id,
                "status": d.status,
                "attempt_number": d.attempt_number,
                "offer_expires_at": _ensure_utc(d.offer_expires_at).isoformat(),
                "work_deadline": _ensure_utc(d.work_deadline).isoformat() if d.work_deadline else None,
                "responded_at": _ensure_utc(d.responded_at).isoformat() if d.responded_at else None,
                "grievance_code": g.grievance_code,
                "ai_summary": g.ai_summary or g.complaint_text,
                "complaint_text": g.complaint_text,
                "taluka": g.broad_location_taluka,
                "locality": g.broad_location_locality,
                "grievance_status": g.status,
                "priority": g.priority,
                "sla_deadline": g.sla_deadline.isoformat() if g.sla_deadline else None,
                "verification": (
                    {
                        "verdict": latest_ver.verdict,
                        "matched": list(latest_ver.matched_json or []),
                        "suspicious": list(latest_ver.suspicious_json or []),
                        "uncertain": list(latest_ver.uncertain_json or []),
                        "change_summary": latest_ver.change_summary,
                    }
                    if latest_ver is not None
                    else None
                ),
            }
        )

    return {
        "worker": {
            **_serialize_worker(worker),
            "department_name": dept.department_name if dept else worker.department_id,
        },
        "jobs": jobs,
    }


@router.patch("/worker/me/status")
def update_my_worker_status(
    body: WorkerStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role != "worker":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Field Worker role required")
    worker = db.execute(select(FieldWorker).where(FieldWorker.mobile == current_user.mobile)).scalar_one_or_none()
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked field worker profile not found")
    worker.status = body.status
    db.commit()
    db.refresh(worker)
    return {"worker": _serialize_worker(worker)}


@router.post("/dispatches/{dispatch_id}/accept")
def api_accept_offer(
    dispatch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"worker", "officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Worker, Officer, or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    if current_user.role == "worker":
        w = db.get(FieldWorker, d.worker_id)
        if w is None or w.mobile != current_user.mobile:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your assigned offer")
    res = accept_offer(db, d)
    if res.get("status") == "ACCEPTED":
        g = db.get(Grievance, d.grievance_id)
        if g:
            send_status_update_email(
                db,
                g,
                event_label="Field worker assigned and heading to site",
                note=f"{res.get('worker_name', 'A field worker')} has accepted your complaint.",
            )
    return res


@router.post("/dispatches/{dispatch_id}/timeout")
def api_timeout_offer(
    dispatch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"worker", "officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Worker, Officer, or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    if current_user.role == "worker":
        w = db.get(FieldWorker, d.worker_id)
        if w is None or w.mobile != current_user.mobile:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your assigned offer")
    return advance_or_decline_offer(db, d, reason="TIMED_OUT")


class CompleteDispatchRequest(BaseModel):
    resolution_note: str | None = Field(default=None, max_length=2000)


class SendBackRequest(BaseModel):
    reason: str = Field(default="Proof incomplete — please re-visit and upload clearer photos.", max_length=500)


@router.post("/dispatches/{dispatch_id}/complete")
def api_complete_dispatch(
    dispatch_id: int,
    body: CompleteDispatchRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"worker", "officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Worker, Officer, or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    if current_user.role == "worker":
        w = db.get(FieldWorker, d.worker_id)
        if w is None or w.mobile != current_user.mobile:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your assigned job")

    res = complete_dispatch(db, d)
    g = db.get(Grievance, d.grievance_id)
    if g is not None:
        note = (body.resolution_note or "").strip() if body else ""
        if note:
            g.resolution_text = note

        # If non-sensitive AND AI anti-spoofing verdict is PLAUSIBLE_FOR_REVIEW, move directly to RESOLUTION_SUBMITTED for citizen check!
        latest_ver = (
            db.execute(
                select(FieldVerification)
                .where(FieldVerification.grievance_id == g.id)
                .order_by(FieldVerification.created_at.desc())
            )
            .scalars()
            .first()
        )
        if (
            not g.sensitive
            and not g.identity_hiding
            and latest_ver is not None
            and latest_ver.verdict == "PLAUSIBLE_FOR_REVIEW"
            and g.status in {"ASSIGNED", "IN_PROGRESS", "REOPENED", "ESCALATED"}
        ):
            from backend.app.agents.action import transition_grievance_status

            try:
                transition_grievance_status(
                    db,
                    g,
                    "RESOLUTION_SUBMITTED",
                    actor="AI_SYSTEM",
                    reason="Worker proof passed automated checks; submitted for citizen confirmation.",
                )
            except Exception:
                pass
            send_status_update_email(
                db,
                g,
                event_label="Work completed — please confirm or dispute",
                note=note or "Field worker uploaded repair proof. Please log in to confirm or dispute.",
            )
        db.commit()
    return res


class ManualApproveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.post("/grievances/{grievance_code}/manual-approve")
def manual_approve_proof(
    grievance_code: str,
    body: ManualApproveRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Department Officer / Admin: manually verify suspicious/uncertain proof and pass to citizen & Admin."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if g.status in {"RESOLVED", "CLOSED"}:
        return {"status": g.status, "message": "Grievance is already resolved/closed."}

    from backend.app.models.models import AuditLog, StatusHistory

    note = (
        (body.note or "").strip()
        if body
        else ""
    ) or f"Verified manually by department officer ({current_user.name}) after inspecting submitted proof."

    old_status = g.status
    g.status = "RESOLUTION_SUBMITTED"
    g.resolution_text = note
    db.add(
        StatusHistory(
            grievance_id=g.id,
            from_status=old_status,
            to_status="RESOLUTION_SUBMITTED",
            actor=f"user:{current_user.id}",
            reason=note,
        )
    )
    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=f"user:{current_user.id}",
            action="officer_manual_photo_verification:APPROVED",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=note,
        )
    )
    db.commit()
    db.refresh(g)
    send_status_update_email(
        db,
        g,
        event_label="Manually verified by department officer — please confirm or dispute",
        note=note,
    )
    return {"status": g.status, "message": "Verified manually by department officer — sent to citizen & Admin!"}


@router.post("/grievances/{grievance_code}/send-back-to-worker")
def send_back_to_worker(
    grievance_code: str,
    body: SendBackRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Officer/Admin: send an unsatisfactory/incomplete repair back to the department field worker queue."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    reason = (body.reason if body else "Proof incomplete — please re-visit and re-upload.").strip()
    from backend.app.agents.action import transition_grievance_status

    if g.status in {"RESOLUTION_SUBMITTED", "ASSIGNED", "ESCALATED", "REOPENED"}:
        try:
            transition_grievance_status(
                db, g, "IN_PROGRESS", actor=f"user:{current_user.id}", reason=f"Sent back to worker: {reason}"
            )
        except Exception:
            pass
    db.commit()
    offer = auto_offer_worker(db, g, timeout_seconds=DEFAULT_OFFER_TIMEOUT_SECONDS)
    return {"status": "SENT_BACK", "reason": reason, "dispatch": offer}


class ManualAssignWorkerRequest(BaseModel):
    worker_id: int
    work_deadline: str | None = None


@router.post("/grievances/{grievance_code}/manual-assign-worker")
def manual_assign_worker(
    grievance_code: str,
    body: ManualAssignWorkerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Officer/Admin: manually assign a specific worker directly when auto-dispatch fails or times out."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    worker = db.get(FieldWorker, body.worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if g.department_id and worker.department_id != g.department_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Worker belongs to a different department")

    from backend.app.models.models import AuditLog
    from backend.app.agents.action import transition_grievance_status

    now = datetime.now(timezone.utc)
    # Close any lingering OFFERED dispatches for this grievance
    lingering = (
        db.execute(
            select(WorkerDispatch).where(
                WorkerDispatch.grievance_id == g.id,
                WorkerDispatch.status == "OFFERED",
            )
        )
        .scalars()
        .all()
    )
    for row in lingering:
        row.status = "TIMED_OUT"
        row.responded_at = now

    prev_attempts = (
        db.execute(select(WorkerDispatch).where(WorkerDispatch.grievance_id == g.id)).scalars().all()
    )
    next_attempt = len(prev_attempts) + 1

    parsed_deadline: datetime | None = None
    if body.work_deadline:
        try:
            parsed_deadline = datetime.fromisoformat(body.work_deadline.replace("Z", "+00:00"))
            if parsed_deadline.tzinfo is None:
                parsed_deadline = parsed_deadline.replace(tzinfo=timezone.utc)
        except Exception:
            parsed_deadline = None
    if parsed_deadline is None:
        parsed_deadline = g.sla_deadline or (now + timedelta(hours=24))

    disp = WorkerDispatch(
        grievance_id=g.id,
        worker_id=worker.id,
        department_id=worker.department_id,
        status="ACCEPTED",
        attempt_number=next_attempt,
        offer_expires_at=now,
        work_deadline=parsed_deadline,
        responded_at=now,
    )
    db.add(disp)
    worker.status = "BUSY"

    if g.status in {"SUBMITTED", "VALIDATION_PENDING", "ASSIGNED", "ESCALATED", "REOPENED"}:
        try:
            transition_grievance_status(
                db,
                g,
                "IN_PROGRESS",
                actor=f"user:{current_user.id}",
                reason=f"Manually assigned to field worker {worker.name} by {current_user.name}.",
            )
        except Exception:
            pass

    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=f"user:{current_user.id}",
            action="officer_manual_worker_assign",
            model=None,
            confidence=None,
            timestamp=now,
            reasoning=f"Manually assigned directly to {worker.name} ({worker.mobile}) with deadline {parsed_deadline.isoformat()}.",
        )
    )
    db.commit()
    db.refresh(g)

    send_status_update_email(
        db,
        g,
        event_label="Field worker manually assigned by department",
        note=f"{worker.name} has been assigned to your complaint.",
    )
    return {
        "status": "ACCEPTED",
        "worker_name": worker.name,
        "work_deadline": parsed_deadline.isoformat(),
        "message": f"Manually assigned directly to {worker.name}!",
    }


class AdminDecisionRequest(BaseModel):
    action: str  # "HOLD" | "REJECT"
    reason: str


@router.post("/grievances/{grievance_code}/admin-decision")
def admin_decision(
    grievance_code: str,
    body: AdminDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only: stop/hold or reject a suspicious application with a mandatory reason."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    action = (body.action or "").strip().upper()
    if action not in {"HOLD", "REJECT"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action must be HOLD or REJECT")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A written reason is required")

    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if g.status in {"RESOLVED", "CLOSED"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot hold or reject a closed case")

    from backend.app.models.models import AuditLog, StatusHistory

    target_status = "ON_HOLD" if action == "HOLD" else "REJECTED"
    old_status = g.status
    g.status = target_status
    if target_status == "REJECTED":
        g.resolution_text = f"Rejected by Admin ({current_user.name}): {reason}"
    db.add(
        StatusHistory(
            grievance_id=g.id,
            from_status=old_status,
            to_status=target_status,
            actor=f"user:{current_user.id}",
            reason=reason,
        )
    )
    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=f"user:{current_user.id}",
            action=f"admin_decision:{target_status}",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=reason,
        )
    )
    db.commit()
    db.refresh(g)

    label = (
        "Application placed on hold by Supervisor for review"
        if target_status == "ON_HOLD"
        else "Application rejected by Supervisor"
    )
    send_status_update_email(db, g, event_label=label, note=reason)

    return {
        "status": g.status,
        "message": (
            "Application stopped and placed ON HOLD."
            if target_status == "ON_HOLD"
            else "Application REJECTED and citizen notified."
        ),
    }
