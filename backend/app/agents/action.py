"""Agent 7: Action Agent — validated status transitions, AI_SYSTEM audit logs, assignments, escalations, mock webhooks."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

import httpx
from sqlalchemy.orm import Session

from backend.app.agents.duplicate import DuplicateResult
from backend.app.agents.policy import PolicyEvaluation
from backend.app.agents.predictive import PredictiveResult
from backend.app.agents.rag import RAGResult
from backend.app.agents.routing import RoutingResult
from backend.app.core.config import get_settings
from backend.app.models.models import (
    ALLOWED_STATUS_TRANSITIONS,
    VALID_STATUSES,
    Assignment,
    AuditLog,
    Escalation,
    Grievance,
    Notification,
    StatusHistory,
)
from backend.app.services.events import event_bus

logger = logging.getLogger("complain_solver.action")


class InvalidStatusTransitionError(ValueError):
    """Raised when a grievance status transition violates the configured state machine."""


def transition_grievance_status(
    db: Session,
    grievance: Grievance,
    to_status: str,
    *,
    actor: str,
    reason: str,
) -> StatusHistory:
    """Validate and apply a grievance status transition, recording it in status_history."""
    if to_status not in VALID_STATUSES:
        raise InvalidStatusTransitionError(f"Invalid target status: {to_status!r}")

    current = grievance.status
    if current == to_status:
        entry = StatusHistory(
            grievance_id=grievance.id,
            from_status=current,
            to_status=to_status,
            actor=actor,
            reason=reason,
        )
        db.add(entry)
        return entry

    allowed = ALLOWED_STATUS_TRANSITIONS.get(current, set())
    if to_status not in allowed:
        raise InvalidStatusTransitionError(
            f"Transition {current!r} -> {to_status!r} is not allowed (allowed: {sorted(allowed)})"
        )

    grievance.status = to_status
    if to_status in ("RESOLVED", "CLOSED"):
        grievance.resolved_at = datetime.now(timezone.utc)
    elif to_status == "REOPENED":
        grievance.resolved_at = None

    entry = StatusHistory(
        grievance_id=grievance.id,
        from_status=current,
        to_status=to_status,
        actor=actor,
        reason=reason,
    )
    db.add(entry)
    return entry


def write_ai_audit_log(
    db: Session,
    *,
    grievance_id: int | None,
    action: str,
    model: str | None,
    confidence: float | None,
    reasoning: str,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Write mandatory AI_SYSTEM audit log format: {actor:'AI_SYSTEM', model, confidence, timestamp, reasoning}."""
    log = AuditLog(
        grievance_id=grievance_id,
        actor="AI_SYSTEM",
        action=action,
        model=model or "deterministic_rules",
        confidence=confidence,
        timestamp=datetime.now(timezone.utc),
        reasoning=reasoning,
        metadata_json=metadata,
    )
    db.add(log)
    return log


def dispatch_webhook(
    db: Session,
    *,
    grievance: Grievance,
    event_type: str,
    payload: dict[str, Any],
    send_http: bool = True,
) -> Notification:
    """Dispatch an n8n/Zapier-compatible webhook to configurable WEBHOOK_URL (mock by default).

    NEVER contacts real emails/phones/webhook IDs from department_directory.csv.
    """
    settings = get_settings()
    webhook_url = settings.webhook_url.strip()
    delivery_status = "SIMULATED_ONLY"

    if send_http and webhook_url:
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.post(webhook_url, json={"event": event_type, **payload})
            delivery_status = f"HTTP_{resp.status_code}"
        except Exception as exc:
            logger.info("webhook_dispatch_local_fallback url=%s err=%s", webhook_url, exc)
            delivery_status = "RECORDED_MOCK_FALLBACK"

    notif = Notification(
        grievance_id=grievance.id,
        recipient=webhook_url or "mock_webhook",
        channel="mock_webhook",
        message=f"Webhook event {event_type} for {grievance.grievance_code}",
        status=delivery_status,
        payload_json={"event": event_type, **payload},
    )
    db.add(notif)
    return notif


def select_resolved_precedents(rag: RAGResult, limit: int = 2) -> list[dict[str, Any]]:
    """Select ONLY historical RAG rows that have a non-empty resolution_text and resolved/closed status."""
    precedents: list[dict[str, Any]] = []
    for hit in rag.similar_cases:
        meta = hit.get("metadata") or {}
        res_text = str(meta.get("resolution_text") or "").strip()
        hist_status = str(meta.get("status") or "").strip()
        if res_text and hist_status in {"Resolved", "Closed"}:
            precedents.append(
                {
                    "grievance_id": hit["id"],
                    "status": hist_status,
                    "category": meta.get("category"),
                    "subcategory": meta.get("subcategory"),
                    "broad_location_taluka": meta.get("broad_location_taluka"),
                    "resolution_text": res_text,
                    "similarity": hit.get("similarity"),
                }
            )
            if len(precedents) >= limit:
                break
    return precedents


def _draft_resolution_from_precedents(
    grievance: Grievance, rag: RAGResult, routing: RoutingResult
) -> tuple[str, list[dict[str, Any]]]:
    cited = select_resolved_precedents(rag, limit=2)
    dept_label = routing.department_name or "the concerned department"
    if cited:
        precedent_lines = [
            f"- {p['grievance_id']} ({p['broad_location_taluka']}): {p['resolution_text']}" for p in cited
        ]
        draft = (
            f"[AI Draft Update — awaiting citizen confirmation] "
            f"Your complaint ({grievance.grievance_code}) request has been logged and routed to {dept_label}; "
            f"field inspection is pending (the underlying issue is NOT yet fixed on the ground). "
            f"Reference actions taken in similar past resolved cases:\n"
            + "\n".join(precedent_lines)
            + "\nOnce the department completes the work, please confirm resolution or dispute to reopen for officer review."
        )
        return draft, cited
    return (
        f"[AI Draft Update — awaiting citizen confirmation] "
        f"Your complaint ({grievance.grievance_code}) request has been logged and routed to {dept_label}; "
        "field inspection is pending (the underlying issue is NOT yet fixed on the ground). "
        "Please confirm once resolved, or dispute to reopen for officer review."
    ), []


def execute_actions(
    db: Session,
    *,
    grievance: Grievance,
    policy: PolicyEvaluation,
    rag: RAGResult,
    duplicate: DuplicateResult,
    predictive: PredictiveResult,
    routing: RoutingResult,
    model_used: str | None = None,
    trace_id: str | None = None,
    send_webhook_http: bool = False,
    span_factory: Callable[[str, Any], AbstractContextManager[Any]] | None = None,
) -> dict[str, Any]:
    """Persist all agent decisions, assignments, escalations, notifications, and AI_SYSTEM audit logs."""
    make_span = span_factory or (lambda _name, _inp: nullcontext(None))

    grievance.sensitive = policy.sensitive
    grievance.identity_hiding = policy.identity_hiding
    grievance.policy_decision = policy.decision
    grievance.policy_rule = f"{policy.rule_id}: {policy.rule_reason}"
    grievance.priority = policy.priority
    grievance.priority_score = policy.priority_score
    grievance.sla_days = policy.sla_days
    if policy.sla_days is not None:
        grievance.sla_deadline = datetime.now(timezone.utc) + timedelta(days=policy.sla_days)
    grievance.breach_risk_score = predictive.breach_risk_score
    grievance.breach_risk_reason = predictive.explanation
    if routing.department_id:
        grievance.department_id = routing.department_id
    if trace_id:
        grievance.trace_id = trace_id

    # Create Assignment if department resolved
    if routing.department_id and routing.assignee_name:
        db.add(
            Assignment(
                grievance_id=grievance.id,
                department_id=routing.department_id,
                assignee_name=routing.assignee_name,
                assigned_by="AI_SYSTEM",
                is_active=True,
            )
        )

    # Create pre-breach Escalation if predictive agent flags high risk
    if predictive.should_escalate:
        db.add(
            Escalation(
                grievance_id=grievance.id,
                reason=predictive.explanation,
                risk_score=predictive.breach_risk_score,
                escalated_by="AI_SYSTEM",
                status="OPEN",
            )
        )

    # Determine target status strictly obeying non-negotiable rules:
    # - Sensitive / Identity-Hiding NEVER auto-resolved or auto-closed!
    # - Auto-resolve ONLY moves to RESOLUTION_SUBMITTED (citizen confirms or disputes; AI never closes!)
    cited_precedents: list[dict[str, Any]] = []
    if (
        policy.decision == "AUTO_RESOLVE_ELIGIBLE"
        and not policy.sensitive
        and not policy.identity_hiding
        and not routing.needs_human_routing
    ):
        grievance.draft_resolution, cited_precedents = _draft_resolution_from_precedents(grievance, rag, routing)
        target_status = "RESOLUTION_SUBMITTED"
        event_type = "grievance.resolution_submitted"
        transition_reason = f"Policy gate approved {policy.rule_id}; AI drafted resolution awaiting citizen confirmation."
    elif predictive.should_escalate:
        target_status = "ESCALATED"
        event_type = "grievance.escalated"
        transition_reason = f"Pre-breach escalation raised ({predictive.breach_risk_score:.2f}); {policy.rule_id}."
    elif routing.needs_human_routing:
        target_status = "VALIDATION_PENDING"
        event_type = "grievance.human_validation_required"
        transition_reason = routing.reason
    else:
        target_status = "ASSIGNED"
        event_type = "grievance.assigned"
        transition_reason = f"Routed to {routing.department_name} for human review ({policy.rule_id})."

    transition_grievance_status(
        db,
        grievance,
        target_status,
        actor="AI_SYSTEM",
        reason=transition_reason,
    )
    grievance.ai_status = "COMPLETED"

    # Mandatory AI_SYSTEM audit log
    write_ai_audit_log(
        db,
        grievance_id=grievance.id,
        action=f"pipeline_decision:{target_status}",
        model=model_used or "deterministic_rules",
        confidence=grievance.confidence,
        reasoning=(
            f"Policy={policy.decision} ({policy.rule_id}). "
            f"Routing={routing.department_name or 'Human Triage'}. "
            f"Duplicate={duplicate.incident_code or 'None'}. "
            f"SLA_Risk={predictive.breach_risk_score:.2f}."
        ),
        metadata={
            "policy_decision": policy.decision,
            "policy_rule": policy.rule_id,
            "sensitive": policy.sensitive,
            "identity_hiding": policy.identity_hiding,
            "incident_code": duplicate.incident_code,
            "rag_top_ids": [h["id"] for h in rag.similar_cases[:3]],
            "cited_precedent_ids": [p["grievance_id"] for p in cited_precedents],
            "breach_risk_score": predictive.breach_risk_score,
            "trace_id": trace_id,
        },
    )

    # Separate child span + SSE event for citizen notification (zero PII in trace)
    event_bus.emit(
        grievance.grievance_code,
        event="agent_started",
        agent="notification",
        message="Notification dispatch started",
    )
    with make_span(
        "notification_dispatch",
        {
            "grievance_code": grievance.grievance_code,
            "channel": "mock_whatsapp",
            "recipient_role": "citizen",
            "status": target_status,
        },
    ) as notif_sp:
        notif_message = (
            f"Grievance {grievance.grievance_code} status is now {target_status}. "
            f"Department: {routing.department_name or 'Under Human Review'}."
        )
        db.add(
            Notification(
                grievance_id=grievance.id,
                recipient=f"citizen_user:{grievance.citizen_id or 'anonymous'}",
                channel="mock_whatsapp",
                message=notif_message,
                status="SENT_MOCK",
            )
        )
        if notif_sp is not None:
            notif_sp.update(output={"channel": "mock_whatsapp", "status": "SENT_MOCK"})
    event_bus.emit(
        grievance.grievance_code,
        event="agent_finished",
        agent="notification",
        message=f"Simulated citizen notification recorded (mock_whatsapp, status={target_status})",
    )

    # Separate child span + SSE event for webhook dispatch (zero PII in trace)
    webhook_payload = {
        "grievance_code": grievance.grievance_code,
        "status": target_status,
        "policy_decision": policy.decision,
        "policy_rule": policy.rule_id,
        "department_id": routing.department_id,
        "department_name": routing.department_name,
        "mock_webhook_id": routing.mock_webhook_id,
        "incident_code": duplicate.incident_code,
        "breach_risk_score": predictive.breach_risk_score,
        "trace_id": trace_id,
    }
    event_bus.emit(
        grievance.grievance_code,
        event="agent_started",
        agent="webhook",
        message=f"Webhook dispatch started ({event_type})",
    )
    with make_span("webhook_dispatch", {"event_type": event_type, "payload": webhook_payload}) as wh_sp:
        webhook_notif = dispatch_webhook(
            db,
            grievance=grievance,
            event_type=event_type,
            payload=webhook_payload,
            send_http=send_webhook_http,
        )
        if wh_sp is not None:
            wh_sp.update(output={"event_type": event_type, "delivery_status": webhook_notif.status})
    event_bus.emit(
        grievance.grievance_code,
        event="agent_finished",
        agent="webhook",
        message=f"Webhook {event_type} -> {webhook_notif.status}",
    )

    db.commit()
    db.refresh(grievance)
    return {
        "grievance_code": grievance.grievance_code,
        "status": grievance.status,
        "policy_decision": policy.decision,
        "policy_rule": policy.rule_id,
        "department_id": routing.department_id,
        "incident_code": duplicate.incident_code,
        "breach_risk_score": predictive.breach_risk_score,
        "cited_precedents": cited_precedents,
        "notification_status": "SENT_MOCK",
        "webhook_status": webhook_notif.status,
        "trace_id": trace_id,
    }
