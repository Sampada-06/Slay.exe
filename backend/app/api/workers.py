"""API routes for Uber-style Field Worker Availability & Timed Dispatch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db.session import get_db
from backend.app.models.models import FieldWorker, Grievance, User, WorkerDispatch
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
    return auto_offer_worker(db, g, timeout_seconds=timeout)


@router.post("/dispatches/{dispatch_id}/accept")
def api_accept_offer(
    dispatch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    return accept_offer(db, d)


@router.post("/dispatches/{dispatch_id}/timeout")
def api_timeout_offer(
    dispatch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    return advance_or_decline_offer(db, d, reason="TIMED_OUT")


@router.post("/dispatches/{dispatch_id}/complete")
def api_complete_dispatch(
    dispatch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    d = db.get(WorkerDispatch, dispatch_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch not found")
    return complete_dispatch(db, d)
