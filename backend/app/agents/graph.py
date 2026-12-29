"""LangGraph multi-agent grievance processing pipeline with unified Langfuse v3 tracing & SSE events."""

from __future__ import annotations

from contextlib import nullcontext
import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from backend.app.agents.action import execute_actions, write_ai_audit_log
from backend.app.agents.duplicate import DuplicateResult, detect_and_group_duplicates
from backend.app.agents.guardrails import InjectionReport, detect_prompt_injection
from backend.app.agents.intake import IntakeDraft, run_intake_turn
from backend.app.agents.policy import PolicyEvaluation, evaluate_policy
from backend.app.agents.predictive import PredictiveResult, predict_sla_breach_risk
from backend.app.agents.rag import RAGResult, retrieve_similar_cases
from backend.app.agents.routing import RoutingResult, route_grievance
from backend.app.llm.manager import LLMError, LLMManager
from backend.app.models.models import Grievance
from backend.app.services.events import event_bus
from backend.app.services.observability import get_langfuse_client, redact_pii
from backend.app.services.vector_store import (
    EmbeddingProviderError,
    encode_texts,
    get_embedding_stats,
)

logger = logging.getLogger("complain_solver.graph")


class PipelineState(TypedDict, total=False):
    grievance_id: int
    grievance_code: str
    complaint_text: str
    language: str
    category_id: str | None
    broad_location_taluka: str | None
    urgency: str | None
    affected_population: str | None
    confidence: float | None
    model_used: str | None
    trace_id: str | None
    trace_url: str | None

    intake_draft: dict[str, Any] | None
    security_reports: list[InjectionReport]
    query_embedding: list[float] | None
    embedding_failed: bool
    embedding_error: str | None
    rag: RAGResult
    duplicate: DuplicateResult
    policy: PolicyEvaluation
    predictive: PredictiveResult
    routing: RoutingResult
    action_summary: dict[str, Any]


def run_grievance_pipeline(
    db: Session,
    grievance: Grievance,
    *,
    affected_population: str | None = None,
    model_used: str | None = None,
    intake_draft: IntakeDraft | dict[str, Any] | None = None,
    run_intake_in_pipeline: bool = False,
    llm_manager: LLMManager | None = None,
    embedding_model: str | None = None,
    chroma_dir: str | None = None,
    dev_english_only: bool = False,
    send_webhook_http: bool = False,
    enable_langfuse: bool = True,
) -> dict[str, Any]:
    """Execute the full LangGraph pipeline (Intake -> RAG -> Duplicate -> Policy -> Routing -> Predictive -> Action -> Notification/Webhook).

    Per SPEC.md: the grievance MUST already be saved in the DB before this runs.
    If an exception occurs, ai_status is marked FAILED for retry/human review.
    """
    lf = get_langfuse_client() if enable_langfuse else None
    trace_id: str | None = None
    trace_url: str | None = None
    recorded_spans: list[str] = []
    llm_calls: list[dict[str, Any]] = []

    event_bus.clear(grievance.grievance_code)
    event_bus.emit(
        grievance.grievance_code,
        event="pipeline_started",
        agent="pipeline",
        message=f"Processing grievance {grievance.grievance_code}",
    )

    def _span(name: str, input_data: Any):
        recorded_spans.append(name)
        if lf is None:
            return nullcontext(None)
        return lf.start_as_current_span(name=name, input=redact_pii(input_data))

    def intake_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="intake",
            message="Intake agent started",
        )
        with _span(
            "security_guardrails",
            {
                "source": "complaint_text",
                "grievance_code": state["grievance_code"],
            },
        ) as sec_sp:
            complaint_sec = detect_prompt_injection(state["complaint_text"], source="complaint_text")
            sec_reports = [complaint_sec] if complaint_sec.flagged else []
            if complaint_sec.flagged:
                write_ai_audit_log(
                    db,
                    grievance_id=grievance.id,
                    action="security_prompt_injection_blocked",
                    model="deterministic_guardrails",
                    confidence=1.0,
                    reasoning=complaint_sec.summary,
                    metadata=complaint_sec.to_dict(),
                )
            if sec_sp is not None:
                sec_sp.update(output=redact_pii(complaint_sec.to_dict()))
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="guardrails",
                message=(
                    f"Blocked unauthorized instruction ({', '.join(complaint_sec.blocked_actions)}); "
                    "genuine complaint proceeds."
                    if complaint_sec.flagged
                    else "Input checked: no adversarial/unauthorized instructions detected."
                ),
            )

        with _span(
            "intake",
            {
                "complaint_text": state["complaint_text"],
                "language": state.get("language", "en"),
                "mode": "live_llm_extraction" if run_intake_in_pipeline else "confirmed_draft_validation",
            },
        ) as sp:
            updates: PipelineState = {}
            if run_intake_in_pipeline:
                gen_ctx = (
                    lf.start_as_current_generation(
                        name="intake_llm_extraction",
                        model=model_used or "configured_primary",
                        input=redact_pii({"complaint_text": state["complaint_text"]}),
                    )
                    if lf is not None
                    else nullcontext(None)
                )
                with gen_ctx as gen:
                    draft, llm_res = run_intake_turn(
                        [{"role": "user", "content": state["complaint_text"]}],
                        db,
                        llm_manager=llm_manager,
                    )
                    call_info = {
                        "step": "intake",
                        "provider": llm_res.provider,
                        "model": llm_res.model,
                        "tokens": llm_res.total_tokens,
                        "prompt_tokens": llm_res.prompt_tokens,
                        "completion_tokens": llm_res.completion_tokens,
                        "latency_ms": llm_res.latency_ms,
                        "cached": llm_res.cached,
                        "fallback_used": llm_res.fallback_used,
                    }
                    llm_calls.append(call_info)
                    if gen is not None:
                        gen.update(
                            model=f"{llm_res.provider}:{llm_res.model}",
                            output=redact_pii(draft.model_dump()),
                            usage_details={
                                "input": llm_res.prompt_tokens,
                                "output": llm_res.completion_tokens,
                                "total": llm_res.total_tokens,
                            },
                            metadata={"provider": llm_res.provider, "latency_ms": llm_res.latency_ms},
                        )

                grievance.language = draft.language
                grievance.category_id = draft.category_id
                grievance.broad_location_taluka = draft.broad_location_taluka
                grievance.broad_location_locality = draft.broad_location_locality
                grievance.urgency = draft.urgency
                grievance.sentiment = draft.sentiment
                grievance.ai_summary = draft.description
                grievance.confidence = draft.confidence
                db.flush()

                updates = {
                    "language": draft.language,
                    "category_id": draft.category_id,
                    "broad_location_taluka": draft.broad_location_taluka,
                    "urgency": draft.urgency,
                    "affected_population": draft.affected_population,
                    "confidence": draft.confidence,
                    "model_used": f"{llm_res.provider}:{llm_res.model}",
                    "intake_draft": draft.model_dump(),
                }
                summary_line = (
                    f"Extracted category={draft.category_id or 'UNKNOWN'}, taluka={draft.broad_location_taluka or 'MISSING'}, "
                    f"lang={draft.language}, conf={draft.confidence:.2f} via {llm_res.provider}:{llm_res.model}"
                )
            else:
                draft_dict = (
                    intake_draft.model_dump()
                    if isinstance(intake_draft, IntakeDraft)
                    else (intake_draft or {})
                )
                updates = {"intake_draft": draft_dict}
                summary_line = (
                    f"Confirmed draft category={state.get('category_id') or 'UNKNOWN'}, "
                    f"taluka={state.get('broad_location_taluka') or 'MISSING'}, conf={state.get('confidence')}"
                )

            if sp is not None:
                sp.update(
                    output=redact_pii(
                        {
                            "category_id": updates.get("category_id", state.get("category_id")),
                            "broad_location_taluka": updates.get(
                                "broad_location_taluka", state.get("broad_location_taluka")
                            ),
                            "urgency": updates.get("urgency", state.get("urgency")),
                            "confidence": updates.get("confidence", state.get("confidence")),
                            "model_used": updates.get("model_used", state.get("model_used")),
                            "summary": summary_line,
                        }
                    )
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="intake",
                message=summary_line,
            )
            updates["security_reports"] = sec_reports
            return updates

    def rag_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="rag",
            message="Case Memory (RAG) retrieval started",
        )
        with _span("rag_case_memory", {"complaint_text": state["complaint_text"]}) as sp:
            query_vec: list[float] | None = None
            emb_failed = False
            emb_err: str | None = None
            try:
                # Compute ONE query embedding per grievance, shared by RAG and Duplicate
                vecs = encode_texts([state["complaint_text"]], embedding_model)
                query_vec = vecs[0] if vecs else None
                rag_res = retrieve_similar_cases(
                    state["complaint_text"],
                    top_k=5,
                    category_id=state.get("category_id"),
                    chroma_dir=chroma_dir,
                    model_name=embedding_model,
                    dev_english_only=dev_english_only,
                    precomputed_embedding=query_vec,
                )
            except (EmbeddingProviderError, Exception) as exc:
                logger.warning("rag_retrieval_failed err=%s", exc)
                emb_failed = True
                emb_err = f"{type(exc).__name__}: {exc}"
                rag_res = RAGResult(
                    similar_cases=[],
                    evidence_rationale=f"RAG FAILED ({type(exc).__name__}): embedding/vector lookup unavailable; not faked.",
                    embedding_failed=True,
                )
            if rag_res.injection_reports:
                for inj in rag_res.injection_reports:
                    write_ai_audit_log(
                        db,
                        grievance_id=grievance.id,
                        action="security_prompt_injection_blocked",
                        model="deterministic_guardrails",
                        confidence=1.0,
                        reasoning=inj.summary,
                        metadata=inj.to_dict(),
                    )
            if sp is not None:
                sp.update(
                    output=redact_pii(
                        {
                            "count": len(rag_res.similar_cases),
                            "top_ids": [c["id"] for c in rag_res.similar_cases[:5]],
                            "rationale": rag_res.evidence_rationale,
                            "dev_english_only": rag_res.dev_english_only,
                            "embedding_failed": emb_failed,
                            "rag_injection_blocked_count": len(rag_res.injection_reports),
                        }
                    )
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="rag",
                message=rag_res.evidence_rationale,
            )
            all_sec = list(state.get("security_reports") or []) + list(rag_res.injection_reports)
            return {
                "rag": rag_res,
                "security_reports": all_sec,
                "query_embedding": query_vec,
                "embedding_failed": emb_failed,
                "embedding_error": emb_err,
            }

    def duplicate_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="duplicate",
            message="Duplicate detection started",
        )
        with _span(
            "duplicate_detection",
            {"grievance_code": state["grievance_code"], "taluka": state.get("broad_location_taluka")},
        ) as sp:
            emb_failed = bool(state.get("embedding_failed", False))
            if emb_failed:
                dup_res = DuplicateResult(
                    is_duplicate_group=False,
                    incident_id=None,
                    incident_code=None,
                    matched_grievance_codes=[],
                    best_similarity=0.0,
                    explanation=f"Duplicate check FAILED (embedding unavailable: {state.get('embedding_error')}); not faked.",
                    embedding_failed=True,
                )
            else:
                try:
                    dup_res = detect_and_group_duplicates(
                        db,
                        grievance,
                        model_name=embedding_model,
                        precomputed_embedding=state.get("query_embedding"),
                    )
                except (EmbeddingProviderError, Exception) as exc:
                    logger.warning("duplicate_detection_failed err=%s", exc)
                    emb_failed = True
                    dup_res = DuplicateResult(
                        is_duplicate_group=False,
                        incident_id=None,
                        incident_code=None,
                        matched_grievance_codes=[],
                        best_similarity=0.0,
                        explanation=f"Duplicate check FAILED ({type(exc).__name__}); not faked.",
                        embedding_failed=True,
                    )
            if sp is not None:
                sp.update(
                    output=redact_pii(
                        {
                            "is_duplicate_group": dup_res.is_duplicate_group,
                            "incident_code": dup_res.incident_code,
                            "matched_codes": dup_res.matched_grievance_codes,
                            "best_similarity": dup_res.best_similarity,
                            "explanation": dup_res.explanation,
                            "embedding_failed": emb_failed,
                        }
                    )
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="duplicate",
                message=dup_res.explanation,
            )
            return {"duplicate": dup_res, "embedding_failed": emb_failed}

    def policy_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="policy",
            message="Policy master gate evaluation started",
        )
        with _span(
            "policy_master_gate",
            {
                "category_id": state.get("category_id"),
                "confidence": state.get("confidence"),
                "embedding_failed": state.get("embedding_failed", False),
            },
        ) as sp:
            pol_res = evaluate_policy(
                db,
                category_id=state.get("category_id"),
                confidence=state.get("confidence"),
                broad_location_taluka=state.get("broad_location_taluka"),
                urgency=state.get("urgency"),
                affected_population=state.get("affected_population"),
                embedding_failed=bool(state.get("embedding_failed", False)),
            )
            if sp is not None:
                sp.update(
                    output={
                        "decision": pol_res.decision,
                        "rule_id": pol_res.rule_id,
                        "rule_reason": pol_res.rule_reason,
                        "sensitive": pol_res.sensitive,
                        "identity_hiding": pol_res.identity_hiding,
                        "priority": pol_res.priority,
                        "priority_score": pol_res.priority_score,
                    }
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="policy",
                message=f"Policy decision={pol_res.decision} ({pol_res.rule_id}, sensitive={pol_res.sensitive})",
            )
            return {"policy": pol_res}

    def routing_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="routing",
            message="Deterministic routing started",
        )
        with _span(
            "routing_deterministic",
            {"category_id": state.get("category_id"), "taluka": state.get("broad_location_taluka")},
        ) as sp:
            route_res = route_grievance(
                db,
                category_id=state.get("category_id"),
                broad_location_taluka=state.get("broad_location_taluka"),
            )
            if sp is not None:
                sp.update(
                    output={
                        "department_id": route_res.department_id,
                        "department_name": route_res.department_name,
                        "jurisdiction_verified": route_res.jurisdiction_verified,
                        "needs_human_routing": route_res.needs_human_routing,
                        "reason": route_res.reason,
                    }
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="routing",
                message=route_res.reason,
            )
            return {"routing": route_res}

    def predictive_node(state: PipelineState) -> PipelineState:
        pol = state["policy"]
        route = state["routing"]
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="predictive",
            message="Predictive SLA risk analysis started",
        )
        with _span(
            "predictive_sla_risk",
            {
                "category_id": state.get("category_id"),
                "department_id": route.department_id,
                "sla_days": pol.sla_days,
            },
        ) as sp:
            pred_res = predict_sla_breach_risk(
                db,
                category_id=state.get("category_id"),
                department_id=route.department_id,
                sla_days=pol.sla_days,
            )
            if sp is not None:
                sp.update(
                    output={
                        "breach_risk_score": pred_res.breach_risk_score,
                        "should_escalate": pred_res.should_escalate,
                        "explanation": pred_res.explanation,
                    }
                )
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="predictive",
                message=pred_res.explanation,
            )
            return {"predictive": pred_res}

    def action_node(state: PipelineState) -> PipelineState:
        event_bus.emit(
            state["grievance_code"],
            event="agent_started",
            agent="action",
            message="Action execution started",
        )
        with _span(
            "action_execution",
            {"grievance_code": state["grievance_code"], "policy_decision": state["policy"].decision},
        ) as sp:
            summary = execute_actions(
                db,
                grievance=grievance,
                policy=state["policy"],
                rag=state["rag"],
                duplicate=state["duplicate"],
                predictive=state["predictive"],
                routing=state["routing"],
                model_used=state.get("model_used"),
                trace_id=state.get("trace_id"),
                send_webhook_http=send_webhook_http,
                span_factory=_span,
            )
            if sp is not None:
                sp.update(output=redact_pii(summary))
            event_bus.emit(
                state["grievance_code"],
                event="agent_finished",
                agent="action",
                message=f"Final status={summary['status']} (policy={summary['policy_decision']})",
            )
            return {"action_summary": summary}

    builder = StateGraph(PipelineState)
    builder.add_node("intake", intake_node)
    builder.add_node("rag", rag_node)
    builder.add_node("duplicate", duplicate_node)
    builder.add_node("policy", policy_node)
    builder.add_node("routing", routing_node)
    builder.add_node("predictive", predictive_node)
    builder.add_node("action", action_node)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "rag")
    builder.add_edge("rag", "duplicate")
    builder.add_edge("duplicate", "policy")
    builder.add_edge("policy", "routing")
    builder.add_edge("routing", "predictive")
    builder.add_edge("predictive", "action")
    builder.add_edge("action", END)
    compiled = builder.compile()

    initial_state: PipelineState = {
        "grievance_id": grievance.id,
        "grievance_code": grievance.grievance_code,
        "complaint_text": grievance.complaint_text,
        "language": grievance.language,
        "category_id": grievance.category_id,
        "broad_location_taluka": grievance.broad_location_taluka,
        "urgency": grievance.urgency,
        "affected_population": affected_population,
        "confidence": grievance.confidence,
        "model_used": model_used,
    }

    try:
        grievance.ai_status = "PROCESSING"
        db.commit()

        if lf is not None:
            recorded_spans.append("grievance_pipeline")
            with lf.start_as_current_span(
                name="grievance_pipeline",
                input=redact_pii(
                    {
                        "grievance_code": grievance.grievance_code,
                        "category_id": grievance.category_id,
                        "taluka": grievance.broad_location_taluka,
                        "complaint_text": grievance.complaint_text,
                    }
                ),
            ):
                trace_id = lf.get_current_trace_id()
                try:
                    trace_url = lf.get_trace_url(trace_id=trace_id)
                except Exception as url_exc:
                    logger.warning("langfuse_get_trace_url_failed err=%s", url_exc)
                    trace_url = None
                initial_state["trace_id"] = trace_id
                initial_state["trace_url"] = trace_url

                final_state = compiled.invoke(initial_state)

                lf.update_current_trace(
                    name="grievance_pipeline",
                    output=redact_pii(final_state.get("action_summary", {})),
                    tags=["grievance_pipeline", final_state["policy"].decision],
                    public=True,
                )
            lf.flush()
        else:
            recorded_spans.append("grievance_pipeline")
            final_state = compiled.invoke(initial_state)

        event_bus.emit(
            grievance.grievance_code,
            event="pipeline_finished",
            agent="pipeline",
            message=f"Completed pipeline with status={grievance.status}",
        )

        return {
            "grievance_code": grievance.grievance_code,
            "status": grievance.status,
            "ai_status": grievance.ai_status,
            "policy_decision": final_state["policy"].decision,
            "policy_rule": final_state["policy"].rule_id,
            "policy_reason": final_state["policy"].rule_reason,
            "sensitive": final_state["policy"].sensitive,
            "identity_hiding": final_state["policy"].identity_hiding,
            "department_id": final_state["routing"].department_id,
            "department_name": final_state["routing"].department_name,
            "incident_code": final_state["duplicate"].incident_code,
            "duplicate_explanation": final_state["duplicate"].explanation,
            "rag_evidence_rationale": final_state["rag"].evidence_rationale,
            "rag_embedding_failed": final_state["rag"].embedding_failed,
            "duplicate_embedding_failed": final_state["duplicate"].embedding_failed,
            "embedding_stats": get_embedding_stats(),
            "similar_cases": final_state["rag"].similar_cases,
            "cited_precedents": final_state["action_summary"].get("cited_precedents", []),
            "breach_risk_score": final_state["predictive"].breach_risk_score,
            "breach_risk_reason": final_state["predictive"].explanation,
            "draft_resolution": grievance.draft_resolution,
            "spans": recorded_spans,
            "security_flagged": any(r.flagged for r in (final_state.get("security_reports") or [])),
            "security_reports": [r.to_dict() for r in (final_state.get("security_reports") or [])],
            "llm_calls": llm_calls,
            "llm_call_count": len(llm_calls),
            "trace_id": trace_id,
            "trace_url": trace_url,
        }
    except LLMError as exc:
        logger.warning("grievance_pipeline_llm_unavailable code=%s err=%s", grievance.grievance_code, exc)
        db.rollback()
        grievance.ai_status = "PENDING"
        write_ai_audit_log(
            db,
            grievance_id=grievance.id,
            action="pipeline_llm_unavailable",
            model=model_used or "central_llm_manager",
            confidence=None,
            reasoning=f"All LLM providers unavailable ({type(exc).__name__}); grievance saved with ai_status=PENDING for retry/human review.",
        )
        db.commit()
        event_bus.emit(
            grievance.grievance_code,
            event="pipeline_failed",
            agent="pipeline",
            message="LLM providers unavailable; grievance saved with ai_status=PENDING for retry and human review.",
        )
        return {
            "grievance_code": grievance.grievance_code,
            "status": grievance.status,
            "ai_status": grievance.ai_status,
            "error": str(exc),
            "retryable": True,
        }
    except Exception as exc:
        logger.exception("grievance_pipeline_failed code=%s", grievance.grievance_code)
        db.rollback()
        grievance.ai_status = "FAILED"
        write_ai_audit_log(
            db,
            grievance_id=grievance.id,
            action="pipeline_failed",
            model=model_used or "langgraph_pipeline",
            confidence=grievance.confidence,
            reasoning=f"Pipeline failed ({type(exc).__name__}); grievance preserved for retry/human review.",
        )
        db.commit()
        event_bus.emit(
            grievance.grievance_code,
            event="pipeline_failed",
            agent="pipeline",
            message=f"Pipeline failed ({type(exc).__name__}); preserved for human review.",
        )
        raise
