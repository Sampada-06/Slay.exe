"""Agent 6: Deterministic Routing Agent (NO LLM — Category Master + Department Directory only)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from backend.app.models.models import Department, GrievanceCategory
from backend.app.services.policy_updater import get_effective_policy_override


@dataclass(frozen=True)
class RoutingResult:
    department_id: str | None
    department_name: str | None
    assignee_name: str | None
    mock_webhook_id: str | None
    jurisdiction_verified: bool
    needs_human_routing: bool
    reason: str


def _parse_supported_talukas(jurisdiction_mapping: str) -> set[str]:
    text = jurisdiction_mapping or ""
    if ":" in text:
        text = text.split(":", 1)[1]
    return {part.strip().lower() for part in text.split(";") if part.strip()}


def route_grievance(
    db: Session,
    *,
    category_id: str | None,
    broad_location_taluka: str | None,
) -> RoutingResult:
    """Deterministically map category -> department and verify taluka jurisdiction. Never invents a department."""
    if not category_id:
        return RoutingResult(
            department_id=None,
            department_name=None,
            assignee_name=None,
            mock_webhook_id=None,
            jurisdiction_verified=False,
            needs_human_routing=True,
            reason="Category ID missing; routed to human triage (no department invented).",
        )

    cat = db.get(GrievanceCategory, category_id)
    if cat is None:
        return RoutingResult(
            department_id=None,
            department_name=None,
            assignee_name=None,
            mock_webhook_id=None,
            jurisdiction_verified=False,
            needs_human_routing=True,
            reason=f"Category ID {category_id!r} not in master sheet; routed to human triage.",
        )

    # Extension 01: respect live taluka-scoped policy override (e.g., Nanded C001 -> Road Inspection)
    override = get_effective_policy_override(db, category_id=category_id, taluka=broad_location_taluka)
    target_dept_id = override.department_id if override is not None else cat.responsible_department_id
    target_assignee = (
        override.assignee_name if (override is not None and override.assignee_name) else cat.default_assignee
    )
    dept = db.get(Department, target_dept_id)
    if dept is None:
        return RoutingResult(
            department_id=None,
            department_name=None,
            assignee_name=None,
            mock_webhook_id=None,
            jurisdiction_verified=False,
            needs_human_routing=True,
            reason=f"Department ID {target_dept_id!r} not found in directory; human triage required.",
        )

    supported_talukas = _parse_supported_talukas(dept.jurisdiction_mapping)
    taluka_clean = (broad_location_taluka or "").strip()

    if not taluka_clean:
        return RoutingResult(
            department_id=dept.department_id,
            department_name=dept.department_name,
            assignee_name=target_assignee,
            mock_webhook_id=dept.mock_webhook_id,
            jurisdiction_verified=False,
            needs_human_routing=True,
            reason=(
                f"Matched {dept.department_name} ({dept.department_id}) from category master, "
                "but taluka is missing; flagged for human jurisdiction verification."
            ),
        )

    if supported_talukas and taluka_clean.lower() not in supported_talukas:
        return RoutingResult(
            department_id=dept.department_id,
            department_name=dept.department_name,
            assignee_name=target_assignee,
            mock_webhook_id=dept.mock_webhook_id,
            jurisdiction_verified=False,
            needs_human_routing=True,
            reason=(
                f"Taluka {taluka_clean!r} is outside {dept.department_name}'s configured jurisdiction; "
                "flagged for human review."
            ),
        )

    override_note = f" [live policy {override.version_applied}]" if override is not None else ""
    return RoutingResult(
        department_id=dept.department_id,
        department_name=dept.department_name,
        assignee_name=target_assignee,
        mock_webhook_id=dept.mock_webhook_id,
        jurisdiction_verified=True,
        needs_human_routing=False,
        reason=(
            f"Deterministically routed to {dept.department_name} ({dept.department_id}), "
            f"assignee {target_assignee}, jurisdiction verified for taluka {taluka_clean}{override_note}."
        ),
    )
