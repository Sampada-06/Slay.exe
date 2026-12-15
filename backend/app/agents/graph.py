"""LangGraph multi-agent grievance processing pipeline with Langfuse v3 tracing."""

from __future__ import annotations

from contextlib import nullcontext
import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from backend.app.agents.action import execute_actions, write_ai_audit_log
from backend.app.agents.duplicate import DuplicateResult, detect_and_group_duplicates
from backend.app.agents.policy import PolicyEvaluation, evaluate_policy
from backend.app.agents.predictive import PredictiveResult, predict_sla_breach_risk
from backend.app.agents.rag import RAGResult, retrieve_similar_cases
from backend.app.agents.routing import RoutingResult, route_grievance
from backend.app.models.models import Grievance
from backend.app.services.observability import get_langfuse_client, redact_pii

logger = logging.getLogger("complain_solver.graph")


class PipelineState(TypedDict, total=False):
    grievance_id: int
    grievance_code: str
    complaint_text: str
    category_id: str | None
    broad_location_taluka: str | None
    urgency: str | None
    affected_population: str | None
    confidence: float | None
    model_used: str | None
    trace_id: str | None
    trace_url: str | None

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
    embedding_model: str | None = None,
    chroma_dir: str | None = None,
    dev_english_only: bool = False,
    send_webhook_http: bool = False,
    enable_langfuse: bool = True,
) -> dict[str, Any]:
    """Execute the LangGraph pipeline for an already-persisted Grievance.

    Per SPEC.md: the grievance MUST already be saved in the DB before this runs.
    If an exception occurs, ai_status is marked FAILED for retry/human review.
    """
    lf = get_langfuse_client() if enable_langfuse else None
    trace_id: str | None = None
    trace_url: str | None = None

    def _span(name: str, input_data: Any):
        if lf is None:
            return nullcontext(None)
        return lf.start_as_current_span(name=name, input=redact_pii(input_data))

    def rag_node(state: PipelineState) -> PipelineState:
        with _span("rag_case_memory", {"complaint_text": state["complaint_text"]}) as sp:
            try:
                rag_res = retrieve_similar_cases(
                    state["complaint_text"],
                    top_k=5,
                    chroma_dir=chroma_dir,
                    model_name=embedding_model,
                    dev_english_only=dev_english_only,
                )
            except Exception as exc:
                logger.warning("rag_retrieval_unavailable err=%s", exc)
                rag_res = RAGResult(
                    similar_cases=[],
                    evidence_rationale=f"Case memory unavailable ({type(exc).__name__}); proceeding without precedents.",
                )
            if sp is not None:
                sp.update(
                    output=redact_pii(
                        {
                            "count": len(rag_res.similar_cases),
                            "top_ids": [c["id"] for c in rag_res.similar_cases[:5]],
                            "rationale": rag_res.evidence_rationale,
                            "dev_english_only": rag_res.dev_english_only,
                        }
                    )
                )
            return {"rag": rag_res}

    def duplicate_node(state: PipelineState) -> PipelineState:
        with _span(
            "duplicate_detection",
            {"grievance_code": state["grievance_code"], "taluka": state.get("broad_location_taluka")},
        ) as sp:
            try:
                dup_res = detect_and_group_duplicates(
                    db,
                    grievance,
                    model_name=embedding_model,
                )
            except Exception as exc:
                logger.warning("duplicate_detection_unavailable err=%s", exc)
                dup_res = DuplicateResult(
                    is_duplicate_group=False,
                    incident_id=None,
                    incident_code=None,
                    matched_grievance_codes=[],
                    best_similarity=0.0,
                    explanation=f"Duplicate check skipped ({type(exc).__name__}).",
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
                        }
                    )
                )
            return {"duplicate": dup_res}

    def policy_node(state: PipelineState) -> PipelineState:
        with _span(
            "policy_master_gate",
            {"category_id": state.get("category_id"), "confidence": state.get("confidence")},
        ) as sp:
            pol_res = evaluate_policy(
                db,
                category_id=state.get("category_id"),
                confidence=state.get("confidence"),
                urgency=state.get("urgency"),
                affected_population=state.get("affected_population"),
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
            return {"policy": pol_res}

    def routing_node(state: PipelineState) -> PipelineState:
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
                        "assignee_name": route_res.assignee_name,
                        "jurisdiction_verified": route_res.jurisdiction_verified,
                        "needs_human_routing": route_res.needs_human_routing,
                        "reason": route_res.reason,
                    }
                )
            return {"routing": route_res}

    def predictive_node(state: PipelineState) -> PipelineState:
        pol = state["policy"]
        route = state["routing"]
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
            return {"predictive": pred_res}

    def action_node(state: PipelineState) -> PipelineState:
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
            )
            if sp is not None:
                sp.update(output=redact_pii(summary))
            return {"action_summary": summary}

    builder = StateGraph(PipelineState)
    builder.add_node("rag", rag_node)
    builder.add_node("duplicate", duplicate_node)
    builder.add_node("policy", policy_node)
    builder.add_node("routing", routing_node)
    builder.add_node("predictive", predictive_node)
    builder.add_node("action", action_node)

    builder.add_edge(START, "rag")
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
                trace_url = lf.get_trace_url(trace_id=trace_id)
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
            final_state = compiled.invoke(initial_state)

        return {
            "grievance_code": grievance.grievance_code,
            "status": grievance.status,
            "ai_status": grievance.ai_status,
            "policy_decision": final_state["policy"].decision,
            "policy_rule": final_state["policy"].rule_id,
            "policy_reason": final_state["policy"].rule_reason,
            "department_id": final_state["routing"].department_id,
            "department_name": final_state["routing"].department_name,
            "incident_code": final_state["duplicate"].incident_code,
            "duplicate_explanation": final_state["duplicate"].explanation,
            "rag_evidence_rationale": final_state["rag"].evidence_rationale,
            "similar_cases": final_state["rag"].similar_cases,
            "breach_risk_score": final_state["predictive"].breach_risk_score,
            "breach_risk_reason": final_state["predictive"].explanation,
            "draft_resolution": grievance.draft_resolution,
            "trace_id": trace_id,
            "trace_url": trace_url,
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
        raise
