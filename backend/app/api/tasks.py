"""Extension 03 API: Linked multi-department tasks, dependency blocking & A->B->A hand-off loop detector."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db.session import get_db
from backend.app.models.models import (
    AuditLog,
    Department,
    Escalation,
    Grievance,
    GrievanceTask,
    Notification,
    User,
)

router = APIRouter(prefix="/api", tags=["tasks"])


class CreateTaskRequest(BaseModel):
    preset: str | None = None
    title: str | None = None
    department_id: str | None = None
    owner_name: str | None = None
    deadline_days: int = 3
    depends_on_task_id: int | None = None
    required: bool = True


class UpdateTaskStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(READY|IN_PROGRESS|COMPLETED)$")


class TransferTaskRequest(BaseModel):
    to_department_id: str
    reason: str = Field(..., min_length=3, max_length=500)
    progress_made: bool = False


def _serialize_task(t: GrievanceTask, db: Session, task_map: dict[int, GrievanceTask] | None = None) -> dict[str, Any]:
    dept = db.get(Department, t.department_id) if t.department_id else None
    blocker = None
    can_start_now = t.status != "BLOCKED" and not t.loop_stopped
    if t.depends_on_task_id:
        dep = (task_map or {}).get(t.depends_on_task_id) or db.get(GrievanceTask, t.depends_on_task_id)
        if dep is not None and dep.status != "COMPLETED":
            blocker = dep.title
            can_start_now = False
    return {
        "id": t.id,
        "grievance_id": t.grievance_id,
        "title": t.title,
        "department_id": t.department_id,
        "department_name": dept.department_name if dept else t.department_id,
        "owner_name": t.owner_name,
        "deadline": t.deadline.isoformat() if t.deadline else None,
        "status": t.status,
        "depends_on_task_id": t.depends_on_task_id,
        "blocking_task_title": blocker,
        "can_start_now": can_start_now,
        "required": t.required,
        "transfer_history": list(t.transfer_history_json or []),
        "loop_stopped": t.loop_stopped,
        "escalated_owner": t.escalated_owner,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
    }


def has_incomplete_required_tasks(db: Session, grievance_id: int) -> int:
    rows = (
        db.execute(
            select(GrievanceTask).where(
                GrievanceTask.grievance_id == grievance_id,
                GrievanceTask.required.is_(True),
                GrievanceTask.status != "COMPLETED",
            )
        )
        .scalars()
        .all()
    )
    return len(rows)


@router.get("/grievances/{grievance_code}/tasks")
def list_grievance_tasks(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    tasks = (
        db.execute(
            select(GrievanceTask)
            .where(GrievanceTask.grievance_id == g.id)
            .order_by(GrievanceTask.id.asc())
        )
        .scalars()
        .all()
    )
    tmap = {t.id: t for t in tasks}
    return [_serialize_task(t, db, tmap) for t in tasks]


@router.post("/grievances/{grievance_code}/tasks", status_code=status.HTTP_201_CREATED)
def create_grievance_task(
    grievance_code: str,
    body: CreateTaskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")

    now = datetime.now(timezone.utc)
    if (body.preset or "").lower() == "burst_pipe":
        existing = (
            db.execute(select(GrievanceTask).where(GrievanceTask.grievance_id == g.id)).scalars().all()
        )
        if existing:
            tmap = {t.id: t for t in existing}
            return {"tasks": [_serialize_task(t, db, tmap) for t in existing], "created": 0}

        water_dept = db.get(Department, "D002")
        elec_dept = db.get(Department, "D004") or db.get(Department, "D005") or db.get(Department, "D003")
        road_dept = db.get(Department, "D021") or db.get(Department, "D001")

        t_pipe = GrievanceTask(
            grievance_id=g.id,
            title="Repair burst water pipe",
            department_id=water_dept.department_id if water_dept else None,
            owner_name="Water Supply - Duty Officer",
            deadline=now + timedelta(days=2),
            status="READY",
            required=True,
        )
        db.add(t_pipe)
        db.flush()

        t_light = GrievanceTask(
            grievance_id=g.id,
            title="Inspect damaged streetlight (parallel)",
            department_id=elec_dept.department_id if elec_dept else None,
            owner_name=f"{elec_dept.department_name if elec_dept else 'Electricity'} - Inspector",
            deadline=now + timedelta(days=2),
            status="READY",
            required=True,
        )
        t_road = GrievanceTask(
            grievance_id=g.id,
            title="Road surface repair (waits for pipe fix)",
            department_id=road_dept.department_id if road_dept else None,
            owner_name=f"{road_dept.department_name if road_dept else 'Public Works'} - Crew Lead",
            deadline=now + timedelta(days=5),
            status="BLOCKED",
            depends_on_task_id=t_pipe.id,
            required=True,
        )
        db.add_all([t_light, t_road])
        db.add(
            AuditLog(
                grievance_id=g.id,
                actor=f"user:{current_user.id}",
                action="linked_tasks_created:burst_pipe",
                model=None,
                confidence=None,
                timestamp=now,
                reasoning="Created 3 linked department tasks: Water Supply (READY), Electricity (READY parallel), Road Repair (BLOCKED until pipe fixed).",
            )
        )
        db.commit()
        created_tasks = [t_pipe, t_light, t_road]
        tmap = {t.id: t for t in created_tasks}
        return {"tasks": [_serialize_task(t, db, tmap) for t in created_tasks], "created": 3}

    if not body.title or not body.owner_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide preset='burst_pipe' or both title and owner_name.",
        )
    initial_status = "READY"
    if body.depends_on_task_id:
        dep = db.get(GrievanceTask, body.depends_on_task_id)
        if dep is not None and dep.status != "COMPLETED":
            initial_status = "BLOCKED"
    t = GrievanceTask(
        grievance_id=g.id,
        title=body.title.strip(),
        department_id=body.department_id,
        owner_name=body.owner_name.strip(),
        deadline=now + timedelta(days=body.deadline_days),
        status=initial_status,
        depends_on_task_id=body.depends_on_task_id,
        required=body.required,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return {"task": _serialize_task(t, db)}


@router.patch("/tasks/{task_id}/status")
def update_task_status(
    task_id: int,
    body: UpdateTaskStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    t = db.get(GrievanceTask, task_id)
    if t is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if t.depends_on_task_id and body.status in {"IN_PROGRESS", "COMPLETED"}:
        dep = db.get(GrievanceTask, t.depends_on_task_id)
        if dep is not None and dep.status != "COMPLETED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Task '{t.title}' is BLOCKED until prerequisite task '{dep.title}' is completed.",
            )

    t.status = body.status
    unblocked: list[str] = []
    if body.status == "COMPLETED":
        t.completed_at = datetime.now(timezone.utc)
        # Auto-unblock downstream tasks whose dependency just finished
        dependents = (
            db.execute(
                select(GrievanceTask).where(
                    GrievanceTask.depends_on_task_id == t.id,
                    GrievanceTask.status == "BLOCKED",
                )
            )
            .scalars()
            .all()
        )
        for dep_t in dependents:
            dep_t.status = "READY"
            unblocked.append(dep_t.title)

    db.add(
        AuditLog(
            grievance_id=t.grievance_id,
            actor=f"user:{current_user.id}",
            action=f"task_status:{body.status}",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=(
                f"Task '{t.title}' moved to {body.status}."
                + (f" Unblocked: {', '.join(unblocked)}." if unblocked else "")
            ),
        )
    )
    db.commit()
    db.refresh(t)
    return {"task": _serialize_task(t, db), "unblocked_tasks": unblocked}


@router.post("/tasks/{task_id}/transfer")
def transfer_task(
    task_id: int,
    body: TransferTaskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Transfer a task between departments with automatic A -> B -> A loop detection & senior escalation."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    t = db.get(GrievanceTask, task_id)
    if t is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if t.loop_stopped:
        return {
            "status": "LOOP_ALREADY_STOPPED",
            "escalated_owner": t.escalated_owner or "SENIOR_OFFICER",
            "task": _serialize_task(t, db),
        }

    to_dept = db.get(Department, body.to_department_id)
    if to_dept is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown destination department_id")

    from_dept_id = t.department_id or "UNASSIGNED"
    history = list(t.transfer_history_json or [])

    # Check unchanged ping-pong loop: A -> B -> A (destination was already a previous sender/receiver without progress)
    visited_without_progress: set[str] = {from_dept_id}
    for h in history:
        if not h.get("progress_made"):
            visited_without_progress.add(str(h.get("from_dept")))
            visited_without_progress.add(str(h.get("to_dept")))

    now = datetime.now(timezone.utc)
    is_loop = (not body.progress_made) and (body.to_department_id in visited_without_progress) and len(history) >= 1

    history.append(
        {
            "from_dept": from_dept_id,
            "to_dept": body.to_department_id,
            "reason": body.reason,
            "progress_made": body.progress_made,
            "actor": f"user:{current_user.id}",
            "at": now.isoformat(),
            "loop_detected": is_loop,
        }
    )
    t.transfer_history_json = history

    if is_loop:
        t.loop_stopped = True
        t.status = "LOOP_ESCALATED"
        t.escalated_owner = "SENIOR_OFFICER"
        t.owner_name = "Senior Officer (Loop Arbitration)"
        db.add(
            Escalation(
                grievance_id=t.grievance_id,
                reason=(
                    f"Hand-off loop detected on task '{t.title}' ({from_dept_id} -> {body.to_department_id} unchanged). "
                    "Transfers stopped; Senior Officer assigned ownership."
                ),
                risk_score=0.90,
                escalated_by="AI_SYSTEM",
                status="OPEN",
                level=2,
                owner_role="SENIOR_OFFICER",
            )
        )
        db.add(
            Notification(
                grievance_id=t.grievance_id,
                recipient="owner_role:SENIOR_OFFICER",
                channel="mock_email",
                message=(
                    f"Hand-off loop stopped on task '{t.title}'. Senior Officer now owns resolution."
                ),
                status="SENT_MOCK",
                payload_json={"event": "task.handoff_loop_stopped", "task_id": t.id},
            )
        )
        db.add(
            AuditLog(
                grievance_id=t.grievance_id,
                actor="AI_SYSTEM",
                action="task_handoff_loop_stopped",
                model="deterministic_loop_detector",
                confidence=1.0,
                timestamp=now,
                reasoning=(
                    f"Stopped unchanged transfer loop ({from_dept_id} -> {body.to_department_id}) on '{t.title}'. "
                    "Ownership assigned to SENIOR_OFFICER."
                ),
                metadata_json={"task_id": t.id, "transfer_count": len(history)},
            )
        )
        db.commit()
        db.refresh(t)
        return {
            "status": "LOOP_DETECTED_STOPPED",
            "escalated_owner": "SENIOR_OFFICER",
            "message": f"Hand-off loop detected on '{t.title}'! Transfers stopped and escalated to SENIOR_OFFICER.",
            "task": _serialize_task(t, db),
        }

    t.department_id = body.to_department_id
    t.owner_name = f"{to_dept.department_name} - Duty Officer"
    db.add(
        AuditLog(
            grievance_id=t.grievance_id,
            actor=f"user:{current_user.id}",
            action="task_transferred",
            model=None,
            confidence=None,
            timestamp=now,
            reasoning=f"Transferred task '{t.title}' {from_dept_id} -> {body.to_department_id}: {body.reason}",
        )
    )
    db.commit()
    db.refresh(t)
    return {"status": "TRANSFERRED", "task": _serialize_task(t, db)}
