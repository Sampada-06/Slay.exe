"""Agent 2: Deterministic Policy Enforcement Agent (NO LLM — Category Master is source of truth)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from backend.app.models.models import GrievanceCategory
from backend.app.services.policy_updater import get_effective_policy_override

DEFAULT_CONFIDENCE_THRESHOLD = 0.75

_PRIORITY_WEIGHTS = {"LOW": 0.25, "MEDIUM": 0.50, "HIGH": 0.75, "CRITICAL": 1.00}
_POPULATION_WEIGHTS = {
    "INDIVIDUAL": 0.20,
    "HOUSEHOLD": 0.40,
    "LOCALITY": 0.75,
    "COMMUNITY_WIDE": 1.00,
}


@dataclass(frozen=True)
class PolicyEvaluation:
    decision: str  # "AUTO_RESOLVE_ELIGIBLE" or "HUMAN_REVIEW"
    rule_id: str
    rule_reason: str
    sensitive: bool
    identity_hiding: bool
    auto_resolution_allowed: bool
    sla_days: int | None
    priority: str
    priority_score: float


def compute_fair_priority_score(
    *,
    default_priority: str,
    urgency: str | None = None,
    affected_population: str | None = None,
) -> tuple[str, float]:
    """Compute priority reflecting severity, urgency, and affected population (never raw submission count)."""
    sev = _PRIORITY_WEIGHTS.get((default_priority or "MEDIUM").upper(), 0.50)
    urg = _PRIORITY_WEIGHTS.get((urgency or default_priority or "MEDIUM").upper(), sev)
    pop = _POPULATION_WEIGHTS.get((affected_population or "INDIVIDUAL").upper(), 0.20)
    score = round(0.45 * sev + 0.35 * urg + 0.20 * pop, 3)

    if score >= 0.85:
        label = "CRITICAL"
    elif score >= 0.65:
        label = "HIGH"
    elif score >= 0.40:
        label = "MEDIUM"
    else:
        label = "LOW"
    return label, score


def evaluate_policy(
    db: Session,
    *,
    category_id: str | None,
    confidence: float | None,
    broad_location_taluka: str | None = None,
    urgency: str | None = None,
    affected_population: str | None = None,
    embedding_failed: bool = False,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> PolicyEvaluation:
    """Pure deterministic policy gate. Sensitive & Identity-Hiding cases ALWAYS stay in HUMAN_REVIEW."""
    if not category_id:
        prio, score = compute_fair_priority_score(
            default_priority="MEDIUM", urgency=urgency, affected_population=affected_population
        )
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_UNKNOWN_CATEGORY",
            rule_reason="Category is missing or not matched to Grievance Category Master; mandatory human review.",
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=False,
            sla_days=None,
            priority=prio,
            priority_score=score,
        )

    cat = db.get(GrievanceCategory, category_id)
    if cat is None:
        prio, score = compute_fair_priority_score(
            default_priority="MEDIUM", urgency=urgency, affected_population=affected_population
        )
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_UNKNOWN_CATEGORY",
            rule_reason=f"Category ID {category_id!r} not found in Grievance Category Master; mandatory human review.",
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=False,
            sla_days=None,
            priority=prio,
            priority_score=score,
        )

    # Extension 01: Apply live policy override SLA days (if configured for category/taluka)
    override = get_effective_policy_override(db, category_id=cat.category_id, taluka=broad_location_taluka)
    effective_sla_days = override.sla_days if override is not None else cat.sla_days

    prio, score = compute_fair_priority_score(
        default_priority=cat.default_priority,
        urgency=urgency,
        affected_population=affected_population,
    )

    # Non-negotiable Rule 1: Sensitive cases must NEVER be auto-resolved or auto-closed.
    if cat.sensitive:
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_SENSITIVE_MANDATORY_HUMAN_REVIEW",
            rule_reason=(
                f"Category {cat.category_id} ({cat.category} / {cat.subcategory}) is flagged sensitive=True. "
                f"Mandatory human review; never auto-close. ({cat.policy_note})"
            ),
            sensitive=True,
            identity_hiding=cat.identity_hiding,
            auto_resolution_allowed=False,
            sla_days=effective_sla_days,
            priority="CRITICAL" if prio != "CRITICAL" else prio,
            priority_score=max(score, 0.90),
        )

    # Non-negotiable Rule 2: Identity-hiding cases must NEVER be auto-resolved or auto-closed.
    if cat.identity_hiding:
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_IDENTITY_HIDING_MANDATORY_HUMAN_REVIEW",
            rule_reason=(
                f"Category {cat.category_id} ({cat.category} / {cat.subcategory}) is flagged identity_hiding=True. "
                "Mandatory restricted human review; never auto-close."
            ),
            sensitive=cat.sensitive,
            identity_hiding=True,
            auto_resolution_allowed=False,
            sla_days=effective_sla_days,
            priority=prio,
            priority_score=max(score, 0.85),
        )

    # Rule 3: Master sheet auto_resolution_allowed must be True.
    if not cat.auto_resolution_allowed:
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_AUTO_RESOLUTION_DISALLOWED",
            rule_reason=(
                f"Category {cat.category_id} has auto_resolution_allowed=False in Grievance Category Master; "
                "routed to human review."
            ),
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=False,
            sla_days=effective_sla_days,
            priority=prio,
            priority_score=score,
        )

    # Rule 3b: Location (taluka) must be known before auto-resolution.
    if not (broad_location_taluka or "").strip():
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_MISSING_LOCATION",
            rule_reason="Location (taluka) is missing; mandatory human review before auto-resolution.",
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=True,
            sla_days=effective_sla_days,
            priority=prio,
            priority_score=score,
        )

    # Rule 3c: If embedding service failed (RAG & Duplicate unavailable), require human review (never fake).
    if embedding_failed:
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_EMBEDDING_FAILED_HUMAN_REVIEW",
            rule_reason="Embedding service failed (case memory & duplicate check unavailable); routed to human review.",
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=True,
            sla_days=effective_sla_days,
            priority=prio,
            priority_score=score,
        )

    # Rule 4: Confidence threshold gate.
    conf = 0.0 if confidence is None else float(confidence)
    if conf < confidence_threshold:
        return PolicyEvaluation(
            decision="HUMAN_REVIEW",
            rule_id="POLICY_LOW_CONFIDENCE",
            rule_reason=(
                f"AI confidence ({conf:.2f}) is below policy threshold ({confidence_threshold:.2f}); "
                "routed to human review."
            ),
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=True,
            sla_days=effective_sla_days,
            priority=prio,
            priority_score=score,
        )

    # Rule 5: Eligible for AI-drafted resolution (moves to RESOLUTION_SUBMITTED; citizen must still confirm).
    return PolicyEvaluation(
        decision="AUTO_RESOLVE_ELIGIBLE",
        rule_id="POLICY_ROUTINE_AUTO_RESOLVE_ELIGIBLE",
        rule_reason=(
            f"Category {cat.category_id} ({cat.subcategory}) is non-sensitive, identity_hiding=False, "
            f"auto_resolution_allowed=True, and confidence ({conf:.2f}) >= {confidence_threshold:.2f}. "
            f"SLA={effective_sla_days}d"
            f"{f' (policy {override.version_applied})' if override else ''}. "
            "Eligible for AI draft resolution (status RESOLUTION_SUBMITTED; citizen confirmation required)."
        ),
        sensitive=False,
        identity_hiding=False,
        auto_resolution_allowed=True,
        sla_days=effective_sla_days,
        priority=prio,
        priority_score=score,
    )
