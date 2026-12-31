"""Grievance intake, submission, workflow, status transitions, and real DB dashboard endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.agents.action import (
    InvalidStatusTransitionError,
    dispatch_webhook,
    transition_grievance_status,
)
from backend.app.agents.graph import run_grievance_pipeline
from backend.app.agents.guardrails import mask_identity_in_text
from backend.app.agents.intake import run_intake_turn
from backend.app.api.auth import get_current_user
from backend.app.core.config import get_settings
from backend.app.db.session import SessionLocal, get_db
from backend.app.llm.manager import LLMError, LLMManager, get_global_llm_monitoring_stats
from backend.app.models.models import (
    AuditLog,
    Department,
    Dispute,
    Escalation,
    Grievance,
    GrievanceCategory,
    Incident,
    IncidentGrievance,
    Notification,
    StatusHistory,
    User,
)
from backend.app.services.escalation_scheduler import (
    compute_department_bottlenecks,
    escalate_one_level,
    scan_and_escalate_sla_risks,
)
from backend.app.services.hotspots import analyze_recurring_hotspots
from backend.app.services.events import event_bus, format_sse
from backend.app.services.observability import (
    build_project_url,
    build_trace_url,
    get_langfuse_client,
    is_langfuse_configured,
    redact_pii,
)
from backend.app.services.email_service import (
    send_status_update_email,
    send_submission_confirmation_email,
)
from backend.app.services.policy_updater import (
    get_active_policy_version,
    get_required_schema_fields,
)

router = APIRouter(prefix="/api", tags=["grievances"])
logger = logging.getLogger("complain_solver.api.grievances")

AI_ESTIMATE_DISCLAIMER = (
    "AI summaries, confidence scores, and SLA breach risk scores are decision-support estimates, not verified facts."
)


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1, max_length=4000)


class IntakeTurnRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1)


class CreateGrievanceRequest(BaseModel):
    complaint_text: str = Field(..., min_length=5, max_length=4000)
    language: str = Field(default="en", pattern="^(en|hi|mr)$")
    category_id: str | None = None
    broad_location_taluka: str | None = None
    broad_location_locality: str | None = None
    urgency: str | None = Field(default="MEDIUM", pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    affected_population: str | None = Field(
        default="INDIVIDUAL", pattern="^(INDIVIDUAL|HOUSEHOLD|LOCALITY|COMMUNITY_WIDE)$"
    )
    sentiment: str | None = None
    ai_summary: str | None = None
    citizen_email: str | None = Field(default=None, max_length=180)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    confirmed: bool = Field(
        default=False,
        description="Must be True: citizen must explicitly confirm before final submission.",
    )
    run_async: bool = False
    run_intake_in_pipeline: bool = False
    extra_fields: dict[str, str] | None = None
    client_request_id: str | None = Field(default=None, max_length=100)


class StatusUpdateRequest(BaseModel):
    to_status: str
    reason: str = Field(..., min_length=3, max_length=1000)
    resolution_text: str | None = None


class DisputeRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


def _compute_review_status_label(g: Grievance) -> tuple[bool, str]:
    if g.status in {"RESOLVED", "CLOSED"}:
        return False, g.status.title()
    if g.sensitive or g.identity_hiding:
        return True, "Awaiting human review (Sensitive / Identity-Hiding)"
    if g.policy_decision == "HUMAN_REVIEW" or g.status in {"VALIDATION_PENDING", "ESCALATED", "REOPENED", "DISPUTED"}:
        return True, "Awaiting human review"
    if g.status == "RESOLUTION_SUBMITTED":
        return False, "Awaiting citizen confirmation"
    return True, "Awaiting officer action"


def _serialize_grievance(g: Grievance, db: Session) -> dict[str, Any]:
    incident_code = None
    if g.incident_id is not None:
        inc = db.get(Incident, g.incident_id)
        if inc is not None:
            incident_code = inc.incident_code
    department_name = None
    if g.department_id is not None:
        dept = db.get(Department, g.department_id)
        if dept is not None:
            department_name = dept.department_name
    awaiting_human_review, review_status_label = _compute_review_status_label(g)
    sec_audits = (
        db.execute(
            select(AuditLog).where(
                AuditLog.grievance_id == g.id,
                AuditLog.action == "security_prompt_injection_blocked",
            )
        )
        .scalars()
        .all()
    )
    security_alerts = [
        {
            "source": (a.metadata_json or {}).get("source", "complaint_text"),
            "risk_level": (a.metadata_json or {}).get("risk_level", "HIGH"),
            "categories": (a.metadata_json or {}).get("categories", []),
            "blocked_actions": (a.metadata_json or {}).get("blocked_actions", []),
            "matched_rule_ids": (a.metadata_json or {}).get("matched_rule_ids", []),
            "reasoning": a.reasoning,
            "timestamp": a.timestamp.isoformat(),
        }
        for a in sec_audits
    ]
    # Protect identity details in UI/API (always mask phones/Aadhaar/PAN/emails; hide citizen_id for identity_hiding cases)
    safe_complaint_text = mask_identity_in_text(g.complaint_text)
    safe_ai_summary = mask_identity_in_text(g.ai_summary) if g.ai_summary else None
    exposed_citizen_id = None if g.identity_hiding else g.citizen_id
    req_schema = get_required_schema_fields(db, category_id=g.category_id, taluka=g.broad_location_taluka)
    missing_keys = list(g.missing_schema_fields_json or [])
    missing_prompts = [f for f in req_schema if f["field_key"] in missing_keys]
    return {
        "id": g.id,
        "grievance_code": g.grievance_code,
        "citizen_id": exposed_citizen_id,
        "complaint_text": safe_complaint_text,
        "language": g.language,
        "category_id": g.category_id,
        "department_id": g.department_id,
        "department_name": department_name,
        "broad_location_taluka": g.broad_location_taluka,
        "broad_location_locality": g.broad_location_locality,
        "status": g.status,
        "awaiting_human_review": awaiting_human_review,
        "review_status_label": review_status_label,
        "priority": g.priority,
        "priority_score": g.priority_score,
        "urgency": g.urgency,
        "sensitive": g.sensitive,
        "identity_hiding": g.identity_hiding,
        "security_flagged": len(security_alerts) > 0,
        "security_alerts": security_alerts,
        "policy_version": g.policy_version or "V1",
        "extra_fields": g.extra_fields_json or {},
        "missing_schema_fields": missing_keys,
        "missing_schema_prompts": missing_prompts,
        "reminder_count": int(g.reminder_count or 0),
        "last_citizen_reminder_at": (
            g.last_citizen_reminder_at.isoformat() if g.last_citizen_reminder_at else None
        ),
        "escalation_level": int(g.escalation_level or 0),
        "current_owner_role": g.current_owner_role or "DUTY_OFFICER",
        "needs_human_intervention": bool(g.needs_human_intervention),
        "escalation_deadline_history": list(g.escalation_deadline_history_json or []),
        "ai_status": g.ai_status,
        "sentiment": g.sentiment,
        "ai_summary": safe_ai_summary,
        "draft_resolution": g.draft_resolution,
        "resolution_text": g.resolution_text,
        "confidence": g.confidence,
        "policy_decision": g.policy_decision,
        "policy_rule": g.policy_rule,
        "incident_id": g.incident_id,
        "incident_code": incident_code,
        **(lambda _wd: {"worker_status": _wd[0].status, "worker_name": _wd[1]} if _wd else {"worker_status": None, "worker_name": None})(
            db.execute(
                select(__import__("backend.app.models.models", fromlist=["WorkerDispatch"]).WorkerDispatch, __import__("backend.app.models.models", fromlist=["FieldWorker"]).FieldWorker.name)
                .join(
                    __import__("backend.app.models.models", fromlist=["FieldWorker"]).FieldWorker,
                    __import__("backend.app.models.models", fromlist=["WorkerDispatch"]).WorkerDispatch.worker_id
                    == __import__("backend.app.models.models", fromlist=["FieldWorker"]).FieldWorker.id,
                )
                .where(__import__("backend.app.models.models", fromlist=["WorkerDispatch"]).WorkerDispatch.grievance_id == g.id)
                .order_by(__import__("backend.app.models.models", fromlist=["WorkerDispatch"]).WorkerDispatch.attempt_number.desc())
            ).first()
        ),
        "sla_days": g.sla_days,
        "sla_deadline": g.sla_deadline.isoformat() if g.sla_deadline else None,
        "breach_risk_score": g.breach_risk_score,
        "breach_risk_reason": g.breach_risk_reason,
        "trace_id": g.trace_id,
        "trace_url": build_trace_url(g.trace_id),
        "ai_disclaimer": AI_ESTIMATE_DISCLAIMER,
        "created_at": g.created_at.isoformat() if g.created_at else None,
        "updated_at": g.updated_at.isoformat() if g.updated_at else None,
        "resolved_at": g.resolved_at.isoformat() if g.resolved_at else None,
    }


def _run_pipeline_in_background(grievance_id: int, affected_population: str | None) -> None:
    with SessionLocal() as bg_db:
        g = bg_db.get(Grievance, grievance_id)
        if g is not None:
            run_grievance_pipeline(
                bg_db,
                g,
                affected_population=affected_population,
                send_webhook_http=True,
            )


@router.get("/categories")
def list_categories(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    cats = db.execute(select(GrievanceCategory).order_by(GrievanceCategory.category_id)).scalars().all()
    return [
        {
            "category_id": c.category_id,
            "category": c.category,
            "subcategory": c.subcategory,
            "responsible_department_id": c.responsible_department_id,
            "responsible_department": c.responsible_department,
            "sla_days": c.sla_days,
            "sensitive": c.sensitive,
            "identity_hiding": c.identity_hiding,
            "default_priority": c.default_priority,
            "auto_resolution_allowed": c.auto_resolution_allowed,
        }
        for c in cats
    ]


@router.get("/departments")
def list_departments(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    depts = db.execute(select(Department).order_by(Department.department_id)).scalars().all()
    return [
        {
            "department_id": d.department_id,
            "department_name": d.department_name,
            "service_scope": d.service_scope,
            "jurisdiction_type": d.jurisdiction_type,
            "is_real_contact": d.is_real_contact,
        }
        for d in depts
    ]


@router.post("/intake/turn")
def intake_turn(body: IntakeTurnRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """One conversational intake turn. Extracts structured draft; NEVER submits without confirmation."""
    conv = [{"role": m.role, "content": m.content} for m in body.messages]
    lf = get_langfuse_client()
    trace_id: str | None = None
    trace_url: str | None = None

    try:
        mgr = LLMManager()
        if lf is not None:
            with lf.start_as_current_span(name="intake_turn", input=redact_pii({"messages": conv})):
                draft, llm_res = run_intake_turn(conv, db, llm_manager=mgr)
                lf.update_current_trace(
                    name="intake_turn",
                    output=redact_pii(draft.model_dump()),
                    tags=["intake", draft.language],
                    public=True,
                )
                trace_id = lf.get_current_trace_id()
                try:
                    trace_url = lf.get_trace_url(trace_id=trace_id)
                except Exception:
                    trace_url = None
            lf.flush()
        else:
            draft, llm_res = run_intake_turn(conv, db, llm_manager=mgr)
    except LLMError as exc:
        logger.warning("intake_turn_llm_failed err=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ASSISTANT_BUSY",
        ) from exc

    return {
        "draft": draft.model_dump(),
        "provider": llm_res.provider,
        "model": llm_res.model,
        "latency_ms": llm_res.latency_ms,
        "fallback_used": llm_res.fallback_used,
        "trace_id": trace_id,
        "trace_url": trace_url,
        "ai_disclaimer": AI_ESTIMATE_DISCLAIMER,
    }


@router.post("/grievances", status_code=status.HTTP_201_CREATED)
def create_grievance(
    body: CreateGrievanceRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Create a confirmed grievance (saved to DB first!) and execute the LangGraph pipeline."""
    if not body.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit citizen confirmation (confirmed=true) is required before final submission.",
        )

    # Extension 05: Strict idempotency on poor-connectivity retries (same client_request_id -> ONE grievance!)
    clean_req_id = body.client_request_id.strip() if body.client_request_id else None
    if clean_req_id:
        existing_g = db.execute(
            select(Grievance).where(Grievance.client_request_id == clean_req_id)
        ).scalar_one_or_none()
        if existing_g is not None:
            if existing_g.citizen_id != current_user.id and current_user.role == "citizen":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate client_request_id")
            return {
                "grievance": _serialize_grievance(existing_g, db),
                "pipeline": {"status": "IDEMPOTENT_REPLAY", "grievance_code": existing_g.grievance_code},
                "idempotent_replay": True,
            }

    code = f"GRV-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    active_pv = get_active_policy_version(db)
    clean_extra = {
        str(k).strip(): str(v).strip()
        for k, v in (body.extra_fields or {}).items()
        if str(v or "").strip()
    }
    req_schema = get_required_schema_fields(
        db, category_id=body.category_id, taluka=body.broad_location_taluka
    )
    missing_schema = [
        f["field_key"]
        for f in req_schema
        if f["required"] and not clean_extra.get(f["field_key"])
    ]
    clean_email = (body.citizen_email or current_user.email or "").strip() or None
    if clean_email and not current_user.email:
        current_user.email = clean_email
    grievance = Grievance(
        grievance_code=code,
        citizen_id=current_user.id,
        citizen_email=clean_email,
        complaint_text=body.complaint_text.strip(),
        language=body.language,
        category_id=body.category_id,
        broad_location_taluka=body.broad_location_taluka,
        broad_location_locality=body.broad_location_locality,
        status="SUBMITTED",
        urgency=body.urgency,
        sentiment=body.sentiment,
        ai_summary=body.ai_summary or body.complaint_text.strip()[:240],
        confidence=body.confidence,
        ai_status="PENDING",
        policy_version=active_pv.version,
        extra_fields_json=clean_extra or None,
        missing_schema_fields_json=missing_schema or None,
        client_request_id=clean_req_id,
    )
    db.add(grievance)
    db.flush()

    db.add(
        StatusHistory(
            grievance_id=grievance.id,
            from_status=None,
            to_status="SUBMITTED",
            actor=f"user:{current_user.id}",
            reason="Citizen confirmed and submitted grievance.",
        )
    )
    db.commit()
    db.refresh(grievance)

    def _bg_auto_dispatch(gid: int) -> None:
        from backend.app.services.worker_dispatch import auto_offer_worker

        with SessionLocal() as bg_db:
            g_bg = bg_db.get(Grievance, gid)
            if (
                g_bg
                and g_bg.department_id
                and not g_bg.sensitive
                and not g_bg.identity_hiding
                and g_bg.status not in {"RESOLVED", "CLOSED"}
            ):
                try:
                    auto_offer_worker(bg_db, g_bg)
                except Exception:
                    pass

    def _bg_send_confirm(gid: int) -> None:
        with SessionLocal() as bg_db:
            g_bg = bg_db.get(Grievance, gid)
            if g_bg and g_bg.citizen_email:
                send_submission_confirmation_email(bg_db, g_bg, g_bg.citizen_email)

    if body.run_async:
        def _bg_run_and_email(gid: int, pop: str | None) -> None:
            _run_pipeline_in_background(gid, pop)
            _bg_auto_dispatch(gid)
            _bg_send_confirm(gid)

        background_tasks.add_task(_bg_run_and_email, grievance.id, body.affected_population)
        return {"grievance": _serialize_grievance(grievance, db), "pipeline": {"status": "QUEUED"}}

    pipeline_result = run_grievance_pipeline(
        db,
        grievance,
        affected_population=body.affected_population,
        run_intake_in_pipeline=body.run_intake_in_pipeline,
        send_webhook_http=False,
    )
    db.refresh(grievance)
    _bg_auto_dispatch(grievance.id)
    db.refresh(grievance)
    if grievance.citizen_email:
        background_tasks.add_task(_bg_send_confirm, grievance.id)
    return {
        "grievance": _serialize_grievance(grievance, db),
        "pipeline": pipeline_result,
    }


@router.get("/grievances")
def list_grievances(
    status_filter: str | None = Query(default=None, alias="status"),
    department_id: str | None = None,
    sensitive: bool | None = None,
    mine: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(Grievance).order_by(Grievance.created_at.desc())
    if current_user.role == "citizen" or mine:
        stmt = stmt.where(Grievance.citizen_id == current_user.id)
    elif current_user.role == "officer":
        # Officers are strictly scoped to their own department on the backend.
        if current_user.department_id:
            stmt = stmt.where(Grievance.department_id == current_user.department_id)
        else:
            return []
    elif department_id:
        stmt = stmt.where(Grievance.department_id == department_id)

    if status_filter:
        stmt = stmt.where(Grievance.status == status_filter)
    if sensitive is not None:
        stmt = stmt.where(Grievance.sensitive.is_(sensitive))

    rows = db.execute(stmt.limit(200)).scalars().all()
    return [_serialize_grievance(g, db) for g in rows]


@router.get("/grievances/{grievance_code}/events")
async def stream_grievance_events(
    grievance_code: str,
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE stream emitting real agent started/finished events with a one-line result each."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")

    is_terminal_already = g.ai_status in {"COMPLETED", "FAILED"}

    async def event_generator():
        history = event_bus.get_history(grievance_code)
        saw_terminal = False
        for item in history:
            yield format_sse(item)
            if item.get("event") in {"pipeline_finished", "pipeline_failed"}:
                saw_terminal = True

        if saw_terminal or is_terminal_already:
            return

        queue = event_bus.subscribe(grievance_code)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield format_sse(item)
                if item.get("event") in {"pipeline_finished", "pipeline_failed"}:
                    break
        finally:
            event_bus.unsubscribe(grievance_code, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/grievances/{grievance_code}")
def get_grievance_detail(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: grievance is assigned to another department",
        )

    history = (
        db.execute(
            select(StatusHistory).where(StatusHistory.grievance_id == g.id).order_by(StatusHistory.created_at.asc())
        )
        .scalars()
        .all()
    )
    audits = (
        db.execute(select(AuditLog).where(AuditLog.grievance_id == g.id).order_by(AuditLog.timestamp.asc()))
        .scalars()
        .all()
    )
    escalations = (
        db.execute(select(Escalation).where(Escalation.grievance_id == g.id).order_by(Escalation.created_at.asc()))
        .scalars()
        .all()
    )
    disputes = (
        db.execute(select(Dispute).where(Dispute.grievance_id == g.id).order_by(Dispute.created_at.asc()))
        .scalars()
        .all()
    )
    notifications = (
        db.execute(
            select(Notification).where(Notification.grievance_id == g.id).order_by(Notification.created_at.asc())
        )
        .scalars()
        .all()
    )

    return {
        "grievance": _serialize_grievance(g, db),
        "status_history": [
            {
                "from_status": h.from_status,
                "to_status": h.to_status,
                "actor": h.actor,
                "reason": h.reason,
                "created_at": h.created_at.isoformat(),
            }
            for h in history
        ],
        "audit_logs": [
            {
                "actor": a.actor,
                "action": a.action,
                "model": a.model,
                "confidence": a.confidence,
                "timestamp": a.timestamp.isoformat(),
                "reasoning": a.reasoning,
                "metadata": a.metadata_json,
            }
            for a in audits
        ],
        "escalations": [
            {
                "id": e.id,
                "reason": e.reason,
                "risk_score": e.risk_score,
                "escalated_by": e.escalated_by,
                "status": e.status,
                "created_at": e.created_at.isoformat(),
            }
            for e in escalations
        ],
        "disputes": [
            {
                "id": d.id,
                "reason": d.reason,
                "status": d.status,
                "created_at": d.created_at.isoformat(),
            }
            for d in disputes
        ],
        "notifications": [
            {
                "channel": n.channel,
                "status": n.status,
                "message": n.message,
                "event": (n.payload_json or {}).get("event"),
                "created_at": n.created_at.isoformat(),
            }
            for n in notifications
        ],
    }


@router.post("/grievances/{grievance_code}/confirm")
def confirm_resolution(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Citizen confirms resolution -> moves RESOLUTION_SUBMITTED -> RESOLVED -> CLOSED."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: grievance is assigned to another department",
        )

    actor = f"user:{current_user.id}"
    try:
        if g.status == "RESOLUTION_SUBMITTED":
            g.resolution_text = g.resolution_text or g.draft_resolution
            transition_grievance_status(db, g, "RESOLVED", actor=actor, reason="Citizen confirmed resolution.")
        transition_grievance_status(db, g, "CLOSED", actor=actor, reason="Closed upon citizen confirmation.")
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=actor,
            action="citizen_confirm_resolution",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning="Citizen confirmed resolution and closed grievance.",
        )
    )
    db.commit()
    db.refresh(g)
    if g.citizen_email:
        send_status_update_email(
            db,
            g,
            event_label="Resolution confirmed and case closed",
            note="Thank you for confirming the resolution.",
        )
    return {"grievance": _serialize_grievance(g, db)}


@router.post("/grievances/{grievance_code}/dispute")
def dispute_resolution(
    grievance_code: str,
    body: DisputeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Citizen disputes a resolution -> DISPUTED -> automatically REOPENED for human review."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: grievance is assigned to another department",
        )

    actor = f"user:{current_user.id}"
    try:
        transition_grievance_status(db, g, "DISPUTED", actor=actor, reason=f"Citizen disputed: {body.reason}")
        transition_grievance_status(
            db, g, "REOPENED", actor="AI_SYSTEM", reason="Automatically reopened upon citizen dispute."
        )
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    dispute = Dispute(grievance_id=g.id, citizen_id=current_user.id, reason=body.reason, status="OPEN")
    db.add(dispute)
    db.flush()
    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=actor,
            action="citizen_dispute_resolution",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=f"Citizen disputed resolution: {body.reason}; case automatically reopened.",
        )
    )
    # Extension 07: Dispute reopens the SAME grievance and escalates up ONE level (idempotent trigger)
    escalation_res = escalate_one_level(
        db,
        g,
        trigger_key=f"dispute:{g.grievance_code}:{dispute.id}",
        reason=f"Citizen disputed resolution: {body.reason}",
        next_deadline_days=2,
        send_webhook_http=False,
    )
    dispatch_webhook(
        db,
        grievance=g,
        event_type="grievance.disputed_reopened",
        payload={
            "grievance_code": g.grievance_code,
            "reason": body.reason,
            "status": g.status,
            "escalation_level": g.escalation_level,
            "owner_role": g.current_owner_role,
        },
        send_http=False,
    )
    db.commit()
    db.refresh(g)
    if g.citizen_email:
        send_status_update_email(
            db,
            g,
            event_label="Complaint reopened after your dispute",
            note=f"Reason: {body.reason}. Your case has been escalated for review.",
        )
    return {
        "grievance": _serialize_grievance(g, db),
        "dispute_id": dispute.id,
        "escalation": escalation_res,
    }


@router.patch("/grievances/{grievance_code}/status")
def officer_update_status(
    grievance_code: str,
    body: StatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Officer/Admin validated status update (logs human user ID)."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")

    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: grievance is assigned to another department",
        )

    # Extension 03: Parent grievance must stay open until all required linked tasks are complete
    if body.to_status in {"RESOLVED", "CLOSED"}:
        from backend.app.api.tasks import has_incomplete_required_tasks

        incomplete = has_incomplete_required_tasks(db, g.id)
        if incomplete > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot mark {body.to_status}: {incomplete} required linked task(s) are still incomplete.",
            )

    actor = f"user:{current_user.id}"
    try:
        transition_grievance_status(db, g, body.to_status, actor=actor, reason=body.reason)
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if body.resolution_text:
        g.resolution_text = body.resolution_text

    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=actor,
            action=f"officer_status_update:{body.to_status}",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=body.reason,
        )
    )
    db.commit()
    db.refresh(g)
    if g.citizen_email:
        send_status_update_email(
            db,
            g,
            event_label=f"Status updated to {body.to_status}",
            note=body.resolution_text or body.reason,
        )
    return {"grievance": _serialize_grievance(g, db)}


class AssignDepartmentRequest(BaseModel):
    department_id: str = Field(..., min_length=2, max_length=20)
    reason: str = Field(default="Assigned by admin for department action.", max_length=500)


@router.patch("/grievances/{grievance_code}/assign")
def admin_assign_department(
    grievance_code: str,
    body: AssignDepartmentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only: assign or transfer a grievance to a department (logs human user ID)."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")

    dept_id = body.department_id.strip().upper()
    dept = db.execute(select(Department).where(Department.department_id == dept_id)).scalar_one_or_none()
    if dept is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Department '{dept_id}' not found. Run scripts/import_data.py to sync departments.",
        )

    prev_dept = g.department_id or "Human Triage"
    g.department_id = dept.department_id
    db.add(
        Assignment(
            grievance_id=g.id,
            department_id=dept.department_id,
            assigned_by=f"user:{current_user.id}",
            reason=body.reason,
        )
    )
    if g.status in {"SUBMITTED", "VALIDATION_PENDING"}:
        transition_grievance_status(
            db,
            g,
            "ASSIGNED",
            actor=f"user:{current_user.id}",
            reason=f"Assigned from {prev_dept} to {dept.department_name} ({dept.department_id}): {body.reason}",
        )
    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=f"user:{current_user.id}",
            action=f"admin_assign_department:{dept.department_id}",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=f"Assigned from {prev_dept} to {dept.department_name} ({dept.department_id}). {body.reason}",
        )
    )
    db.commit()
    db.refresh(g)
    if g.citizen_email:
        send_status_update_email(
            db,
            g,
            event_label=f"Assigned to {dept.department_name} ({dept.department_id})",
            note=body.reason,
        )
    return {"grievance": _serialize_grievance(g, db)}


@router.get("/dashboard/stats")
def dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """100% real database aggregations (scoped to department for officers; all departments for admins)."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")

    dept_scope = current_user.department_id if current_user.role == "officer" else None

    total_stmt = select(func.count()).select_from(Grievance)
    by_status_stmt = select(Grievance.status, func.count()).group_by(Grievance.status)
    sensitive_stmt = select(func.count()).select_from(Grievance).where(Grievance.sensitive.is_(True))
    # Count distinct grievances currently in ESCALATED status so the KPI card ALWAYS matches the clicked queue list.
    esc_stmt = select(func.count()).select_from(Grievance).where(Grievance.status == "ESCALATED")
    open_load_stmt = (
        select(Grievance.department_id, func.count())
        .where(Grievance.status.notin_(["RESOLVED", "CLOSED"]), Grievance.department_id.is_not(None))
        .group_by(Grievance.department_id)
        .order_by(func.count().desc())
    )

    if current_user.role == "officer":
        if not dept_scope:
            return {
                "total_grievances": 0,
                "by_status": {},
                "sensitive_grievances": 0,
                "open_escalations": 0,
                "duplicate_incidents": 0,
                "department_open_load": [],
                "department_bottlenecks": [],
            }
        total_stmt = total_stmt.where(Grievance.department_id == dept_scope)
        by_status_stmt = by_status_stmt.where(Grievance.department_id == dept_scope)
        sensitive_stmt = sensitive_stmt.where(Grievance.department_id == dept_scope)
        esc_stmt = esc_stmt.where(Grievance.department_id == dept_scope)
        open_load_stmt = open_load_stmt.where(Grievance.department_id == dept_scope)
        total_incidents = int(
            db.execute(
                select(func.count(func.distinct(IncidentGrievance.incident_id)))
                .join(Grievance, IncidentGrievance.grievance_id == Grievance.id)
                .where(Grievance.department_id == dept_scope)
            ).scalar_one()
        )
    else:
        total_incidents = int(db.execute(select(func.count()).select_from(Incident)).scalar_one())

    total = int(db.execute(total_stmt).scalar_one())
    by_status = {row[0]: int(row[1]) for row in db.execute(by_status_stmt).all()}
    sensitive_count = int(db.execute(sensitive_stmt).scalar_one())
    open_escalations = int(db.execute(esc_stmt).scalar_one())
    dept_open_load = [{"department_id": row[0], "open_count": int(row[1])} for row in db.execute(open_load_stmt).all()]

    return {
        "total_grievances": total,
        "by_status": by_status,
        "sensitive_grievances": sensitive_count,
        "open_escalations": open_escalations,
        "duplicate_incidents": total_incidents,
        "department_open_load": dept_open_load,
        "department_bottlenecks": compute_department_bottlenecks(db, limit=5) if current_user.role == "admin" else [],
    }


@router.get("/incidents")
def list_incidents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Officer/Admin view of duplicate incident groups (department-scoped for officers)."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")

    if current_user.role == "officer" and not current_user.department_id:
        return []

    incidents = db.execute(select(Incident).order_by(Incident.created_at.desc()).limit(50)).scalars().all()
    results: list[dict[str, Any]] = []
    for inc in incidents:
        link_stmt = (
            select(IncidentGrievance, Grievance)
            .join(Grievance, IncidentGrievance.grievance_id == Grievance.id)
            .where(IncidentGrievance.incident_id == inc.id)
            .order_by(Grievance.created_at.asc())
        )
        if current_user.role == "officer":
            link_stmt = link_stmt.where(Grievance.department_id == current_user.department_id)
        links = db.execute(link_stmt).all()
        if current_user.role == "officer" and not links:
            continue
        grievance_rows = []
        for link, g in links:
            awaiting, label = _compute_review_status_label(g)
            grievance_rows.append(
                {
                    "grievance_code": g.grievance_code,
                    "status": g.status,
                    "awaiting_human_review": awaiting,
                    "review_status_label": label,
                    "priority": g.priority,
                    "complaint_text": g.complaint_text,
                    "similarity_score": link.similarity_score,
                    "created_at": g.created_at.isoformat() if g.created_at else None,
                }
            )
        results.append(
            {
                "id": inc.id,
                "incident_code": inc.incident_code,
                "title": inc.title,
                "category_id": inc.category_id,
                "broad_location_taluka": inc.broad_location_taluka,
                "broad_location_locality": inc.broad_location_locality,
                "status": inc.status,
                "grievance_count": len(grievance_rows),
                "grievances": grievance_rows,
                "created_at": inc.created_at.isoformat() if inc.created_at else None,
            }
        )
    return results


@router.post("/grievances/{grievance_code}/retry-ai")
def retry_grievance_ai(
    grievance_code: str,
    run_intake: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Officer/Admin endpoint to retry AI processing on a grievance with ai_status PENDING or FAILED."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")

    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: grievance is assigned to another department",
        )

    pipeline_result = run_grievance_pipeline(
        db,
        g,
        run_intake_in_pipeline=run_intake and (g.category_id is None or g.ai_status in {"PENDING", "FAILED"}),
        send_webhook_http=False,
    )
    db.refresh(g)
    return {"grievance": _serialize_grievance(g, db), "pipeline": pipeline_result}


@router.post("/admin/run-sla-scan")
def trigger_sla_scan(
    near_deadline_hours: float = 24.0,
    advance_hours: float = 0.0,
    simulated_now: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only SLA scan (supports simulated clock via advance_hours or simulated_now ISO timestamp)."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    sim_dt: datetime | None = None
    if simulated_now:
        try:
            sim_dt = datetime.fromisoformat(simulated_now.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid simulated_now ISO date") from exc

    escalated = scan_and_escalate_sla_risks(
        db,
        near_deadline_hours=near_deadline_hours,
        simulated_now=sim_dt,
        advance_hours=advance_hours,
        send_webhook_http=False,
    )
    return {
        "escalated_count": len(escalated),
        "escalated": escalated,
        "advance_hours": advance_hours,
        "simulated_now": sim_dt.isoformat() if sim_dt else None,
    }


@router.get("/admin/hotspots")
def get_recurring_hotspots(
    include_history_csv: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Extension 06: Separate recurring multi-month hotspots from single-incident duplicate clusters."""
    if current_user.role not in {"officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Officer or Admin role required")
    dept_filter = current_user.department_id if current_user.role == "officer" else None
    return analyze_recurring_hotspots(
        db,
        include_history_csv=include_history_csv,
        department_filter=dept_filter,
    )


@router.get("/admin/audit-logs")
def list_admin_audit_logs(
    actor_type: str = Query(default="all", pattern="^(all|ai|human)$"),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Admin-only global audit log viewer across all grievances."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    stmt = (
        select(AuditLog, Grievance.grievance_code, Grievance.department_id)
        .outerjoin(Grievance, AuditLog.grievance_id == Grievance.id)
        .order_by(AuditLog.timestamp.desc())
    )
    if actor_type == "ai":
        stmt = stmt.where(AuditLog.actor == "AI_SYSTEM")
    elif actor_type == "human":
        stmt = stmt.where(AuditLog.actor != "AI_SYSTEM")

    rows = db.execute(stmt.limit(limit)).all()
    return [
        {
            "id": a.id,
            "grievance_code": g_code,
            "department_id": dept_id,
            "actor": a.actor,
            "action": a.action,
            "model": a.model,
            "confidence": a.confidence,
            "timestamp": a.timestamp.isoformat(),
            "reasoning": a.reasoning,
        }
        for a, g_code, dept_id in rows
    ]


@router.get("/admin/ai-monitoring")
def get_admin_ai_monitoring(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only AI Monitoring panel data: Langfuse project link, today's LLM counters, and fallback events."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    settings = get_settings()
    monitoring = get_global_llm_monitoring_stats()
    start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    ai_actions_today = int(
        db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.actor == "AI_SYSTEM", AuditLog.timestamp >= start_of_day)
        ).scalar_one()
    )
    pending_ai_count = int(
        db.execute(
            select(func.count()).select_from(Grievance).where(Grievance.ai_status.in_(["PENDING", "FAILED"]))
        ).scalar_one()
    )
    return {
        "langfuse_configured": is_langfuse_configured(settings),
        "langfuse_project_url": build_project_url(settings),
        "date": monitoring["date"],
        "llm_today": monitoring["usage"],
        "fallback_events": monitoring["fallback_events"],
        "providers": {
            "primary": settings.llm_primary,
            "secondary": settings.llm_secondary,
            "tertiary": settings.llm_tertiary,
        },
        "ai_actions_today": ai_actions_today,
        "pending_ai_grievances": pending_ai_count,
    }
