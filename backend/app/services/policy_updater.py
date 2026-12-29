"""Extension 01: Live Policy & Schema Change Engine (V1 -> V2 -> V3 -> V4, zero restarts, idempotent)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.models import (
    Assignment,
    AuditLog,
    CategorySchemaField,
    Department,
    Grievance,
    GrievanceCategory,
    Notification,
    PolicyRuleOverride,
    PolicyVersion,
    StatusHistory,
)


def _write_ai_audit(
    db: Session,
    *,
    grievance_id: int | None,
    action: str,
    model: str,
    confidence: float,
    reasoning: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            grievance_id=grievance_id,
            actor="AI_SYSTEM",
            action=action,
            model=model,
            confidence=confidence,
            timestamp=datetime.now(timezone.utc),
            reasoning=reasoning,
            metadata_json=metadata,
        )
    )

PROJECT_ROOT = Path(__file__).resolve().parents[3]
POLICIES_DIR = PROJECT_ROOT / "data" / "policies"

PRESET_FILES: dict[str, str] = {
    "V2": "policy_v2.json",
    "V3": "policy_v3.json",
    "V4": "policy_v4.json",
    "INVALID": "policy_invalid_sample.json",
}

_VERSION_RE = re.compile(r"^V(\d+)$", re.IGNORECASE)
_FIELD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_CLOSED_STATUSES = {"RESOLVED", "CLOSED"}


def _parse_version_num(version: str) -> int | None:
    m = _VERSION_RE.match((version or "").strip())
    return int(m.group(1)) if m else None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_preset_policy(preset_key: str) -> dict[str, Any]:
    filename = PRESET_FILES.get(preset_key.upper())
    if not filename:
        raise ValueError(f"Unknown policy preset {preset_key!r}. Valid presets: {', '.join(PRESET_FILES)}.")
    path = POLICIES_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Preset policy file missing: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_v1_baseline(db: Session) -> PolicyVersion:
    """Ensure baseline V1 record exists representing the imported master CSV rules."""
    existing = db.execute(
        select(PolicyVersion).where(PolicyVersion.version == "V1", PolicyVersion.status.in_(["ACTIVE", "SUPERSEDED"]))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    v1 = PolicyVersion(
        version="V1",
        sequence_num=1,
        description="Baseline master rules imported from grievance_category_master.csv and department_directory.csv.",
        status="ACTIVE",
        payload_json={"version": "V1", "baseline": True},
        applied_by="AI_SYSTEM",
    )
    db.add(v1)
    db.commit()
    db.refresh(v1)
    return v1


def get_active_policy_version(db: Session) -> PolicyVersion:
    ensure_v1_baseline(db)
    active = (
        db.execute(
            select(PolicyVersion)
            .where(PolicyVersion.status == "ACTIVE")
            .order_by(PolicyVersion.sequence_num.desc())
        )
        .scalars()
        .first()
    )
    return active or ensure_v1_baseline(db)


def get_effective_policy_override(
    db: Session,
    *,
    category_id: str | None,
    taluka: str | None,
) -> PolicyRuleOverride | None:
    """Return taluka-specific live policy override if present, else ALL-taluka override."""
    if not category_id:
        return None
    taluka_clean = (taluka or "").strip()
    if taluka_clean:
        specific = db.execute(
            select(PolicyRuleOverride).where(
                PolicyRuleOverride.category_id == category_id,
                PolicyRuleOverride.taluka_scope == taluka_clean,
            )
        ).scalar_one_or_none()
        if specific is not None:
            return specific
    return db.execute(
        select(PolicyRuleOverride).where(
            PolicyRuleOverride.category_id == category_id,
            PolicyRuleOverride.taluka_scope == "ALL",
        )
    ).scalar_one_or_none()


def get_required_schema_fields(
    db: Session,
    *,
    category_id: str | None,
    taluka: str | None,
) -> list[dict[str, Any]]:
    """Return all live dynamic schema fields applicable to (category_id, taluka)."""
    if not category_id:
        return []
    taluka_clean = (taluka or "").strip()
    scopes = ["ALL"]
    if taluka_clean:
        scopes.append(taluka_clean)

    rows = (
        db.execute(
            select(CategorySchemaField)
            .where(
                CategorySchemaField.category_id == category_id,
                CategorySchemaField.taluka_scope.in_(scopes),
            )
            .order_by(CategorySchemaField.id.asc())
        )
        .scalars()
        .all()
    )
    # Deduplicate by field_key (taluka-specific overrides ALL)
    by_key: dict[str, CategorySchemaField] = {}
    for row in rows:
        if row.field_key not in by_key or row.taluka_scope != "ALL":
            by_key[row.field_key] = row
    return [
        {
            "field_key": r.field_key,
            "label": r.label,
            "prompt_question": r.prompt_question,
            "required": r.required,
            "taluka_scope": r.taluka_scope,
            "version_added": r.version_added,
        }
        for r in by_key.values()
    ]


def validate_policy_update(db: Session, payload: dict[str, Any]) -> tuple[list[str], int | None, bool]:
    """Validate version ordering, schema rules, SLA bounds & safety invariants.

    Returns (errors, sequence_num, is_already_applied).
    """
    ensure_v1_baseline(db)
    errors: list[str] = []

    raw_version = str(payload.get("version") or "").strip().upper()
    seq_num = _parse_version_num(raw_version)
    if seq_num is None or seq_num < 2:
        errors.append("Version must follow format V2, V3, V4, ... (integer >= 2).")
        return errors, seq_num, False

    # Idempotency check: already successfully applied version
    already = db.execute(
        select(PolicyVersion).where(
            PolicyVersion.version == raw_version,
            PolicyVersion.status.in_(["ACTIVE", "SUPERSEDED"]),
        )
    ).scalar_one_or_none()
    if already is not None:
        return [], seq_num, True

    # Strict sequential ordering: next version must be current_seq + 1
    current = get_active_policy_version(db)
    expected_num = current.sequence_num + 1
    if seq_num != expected_num:
        errors.append(
            f"Updates must be applied in order. Current active version is {current.version}; "
            f"expected V{expected_num}, received {raw_version}."
        )

    description = str(payload.get("description") or "").strip()
    if len(description) < 5:
        errors.append("Update description must be at least 5 characters.")

    upsert_depts = payload.get("upsert_departments") or []
    staged_dept_ids: set[str] = set()
    for idx, d in enumerate(upsert_depts):
        did = str(d.get("department_id") or "").strip()
        dname = str(d.get("department_name") or "").strip()
        if not did or not dname:
            errors.append(f"upsert_departments[{idx}]: department_id and department_name are required.")
        else:
            staged_dept_ids.add(did)

    policy_changes = payload.get("policy_changes") or []
    schema_changes = payload.get("schema_changes") or []
    if not policy_changes and not schema_changes:
        errors.append("Update must include at least one entry in policy_changes or schema_changes.")

    for idx, ch in enumerate(policy_changes):
        cid = str(ch.get("category_id") or "").strip()
        cat = db.get(GrievanceCategory, cid) if cid else None
        if cat is None:
            errors.append(f"policy_changes[{idx}]: unknown category_id {cid!r}.")
            continue

        did = str(ch.get("department_id") or cat.responsible_department_id).strip()
        if did not in staged_dept_ids and db.get(Department, did) is None:
            errors.append(f"policy_changes[{idx}]: unknown department_id {did!r}.")

        sla = ch.get("sla_days")
        if not isinstance(sla, int) or isinstance(sla, bool) or sla <= 0 or sla > 365:
            errors.append(f"policy_changes[{idx}]: sla_days must be a positive integer between 1 and 365 (got {sla!r}).")

        # Non-negotiable safety rule: sensitive / identity-hiding categories can NEVER allow auto-resolution
        if (cat.sensitive or cat.identity_hiding) and ch.get("auto_resolution_allowed") is True:
            errors.append(
                f"policy_changes[{idx}]: category {cid} is sensitive/identity-hiding; "
                "auto_resolution_allowed=True is forbidden by safety policy."
            )

    for idx, sc in enumerate(schema_changes):
        cid = str(sc.get("category_id") or "").strip()
        if db.get(GrievanceCategory, cid) is None:
            errors.append(f"schema_changes[{idx}]: unknown category_id {cid!r}.")
        fk = str(sc.get("field_key") or "").strip()
        if not _FIELD_KEY_RE.match(fk):
            errors.append(
                f"schema_changes[{idx}]: field_key {fk!r} must be lowercase snake_case (e.g. 'nearest_landmark')."
            )
        if not str(sc.get("prompt_question") or "").strip():
            errors.append(f"schema_changes[{idx}]: prompt_question is required.")
        if not str(sc.get("label") or "").strip():
            errors.append(f"schema_changes[{idx}]: label is required.")

    return errors, seq_num, False


def apply_policy_update(
    db: Session,
    payload: dict[str, Any],
    *,
    actor: str,
) -> dict[str, Any]:
    """Validate and apply a live policy/schema update without restart.

    - Invalid updates are recorded as REJECTED and previous rules stay untouched.
    - Re-applying an already applied version is strictly idempotent (0 new work orders).
    - Open grievances matching updated rules keep the SAME case ID and history,
      recalculate SLA deadline from ORIGINAL submission date (created_at), and
      surface only missing required schema questions.
    """
    raw_version = str(payload.get("version") or "").strip().upper()
    errors, seq_num, already_applied = validate_policy_update(db, payload)

    if already_applied:
        return {
            "status": "ALREADY_APPLIED",
            "version": raw_version,
            "message": f"Policy {raw_version} is already applied; no duplicate work orders created (idempotent).",
            "updated_open_cases": 0,
            "work_orders_created": 0,
            "affected_grievance_codes": [],
        }

    if errors:
        rejected = PolicyVersion(
            version=raw_version or "INVALID",
            sequence_num=seq_num or 0,
            description=str(payload.get("description") or "Rejected invalid policy update."),
            status="REJECTED",
            error_message="; ".join(errors),
            payload_json=payload,
            applied_by=actor,
        )
        db.add(rejected)
        _write_ai_audit(
            db,
            grievance_id=None,
            action="policy_update_rejected",
            model="deterministic_policy_validator",
            confidence=1.0,
            reasoning=f"Rejected live policy update {raw_version or 'UNKNOWN'}: {'; '.join(errors)}",
            metadata={"version": raw_version, "errors": errors, "actor": actor},
        )
        db.commit()
        return {
            "status": "REJECTED",
            "version": raw_version,
            "errors": errors,
            "message": "Policy update rejected; previous rules remain active.",
        }

    # 1. Upsert any new departments
    for d in payload.get("upsert_departments") or []:
        did = str(d["department_id"]).strip()
        existing_dept = db.get(Department, did)
        if existing_dept is None:
            db.add(
                Department(
                    department_id=did,
                    department_name=str(d["department_name"]).strip(),
                    service_scope=str(d.get("service_scope") or "Updated via live policy."),
                    jurisdiction_type=str(d.get("jurisdiction_type") or "Taluka-level"),
                    jurisdiction_mapping=str(d.get("jurisdiction_mapping") or ""),
                    contact_email_demo=str(d.get("contact_email_demo") or f"{did.lower()}.demo@example.invalid"),
                    contact_channel=str(d.get("contact_channel") or "Mock Portal + Webhook"),
                    mock_webhook_id=str(d.get("mock_webhook_id") or f"WH-{did}"),
                    is_real_contact=False,
                    notes=str(d.get("notes") or f"Created by live policy {raw_version}"),
                )
            )
    db.flush()

    # 2. Apply policy overrides (and update category defaults if taluka == ALL)
    touched_pairs: set[tuple[str, str]] = set()
    for ch in payload.get("policy_changes") or []:
        cid = str(ch["category_id"]).strip()
        taluka_scope = str(ch.get("taluka") or "ALL").strip() or "ALL"
        did = str(ch["department_id"]).strip()
        sla_days = int(ch["sla_days"])
        cat = db.get(GrievanceCategory, cid)
        dept = db.get(Department, did)
        assignee = str(ch.get("assignee_name") or (dept.department_name + " - Duty Officer (Demo)" if dept else cat.default_assignee)).strip()

        override = db.execute(
            select(PolicyRuleOverride).where(
                PolicyRuleOverride.category_id == cid,
                PolicyRuleOverride.taluka_scope == taluka_scope,
            )
        ).scalar_one_or_none()
        if override is None:
            db.add(
                PolicyRuleOverride(
                    category_id=cid,
                    taluka_scope=taluka_scope,
                    department_id=did,
                    assignee_name=assignee,
                    sla_days=sla_days,
                    version_applied=raw_version,
                )
            )
        else:
            override.department_id = did
            override.assignee_name = assignee
            override.sla_days = sla_days
            override.version_applied = raw_version

        if taluka_scope == "ALL" and cat is not None and dept is not None:
            cat.responsible_department_id = dept.department_id
            cat.responsible_department = dept.department_name
            cat.default_assignee = assignee
            cat.sla_days = sla_days

        touched_pairs.add((cid, taluka_scope))

    # 3. Apply live schema field additions
    for sc in payload.get("schema_changes") or []:
        cid = str(sc["category_id"]).strip()
        taluka_scope = str(sc.get("taluka") or "ALL").strip() or "ALL"
        fk = str(sc["field_key"]).strip()
        existing_field = db.execute(
            select(CategorySchemaField).where(
                CategorySchemaField.category_id == cid,
                CategorySchemaField.taluka_scope == taluka_scope,
                CategorySchemaField.field_key == fk,
            )
        ).scalar_one_or_none()
        if existing_field is None:
            db.add(
                CategorySchemaField(
                    category_id=cid,
                    taluka_scope=taluka_scope,
                    field_key=fk,
                    label=str(sc["label"]).strip(),
                    prompt_question=str(sc["prompt_question"]).strip(),
                    required=bool(sc.get("required", True)),
                    version_added=raw_version,
                )
            )
        else:
            existing_field.label = str(sc["label"]).strip()
            existing_field.prompt_question = str(sc["prompt_question"]).strip()
            existing_field.required = bool(sc.get("required", True))
            existing_field.version_added = raw_version

        touched_pairs.add((cid, taluka_scope))

    db.flush()

    # 4. Mark previous ACTIVE version SUPERSEDED and insert new ACTIVE version
    for prev in db.execute(select(PolicyVersion).where(PolicyVersion.status == "ACTIVE")).scalars().all():
        prev.status = "SUPERSEDED"
    new_pv = PolicyVersion(
        version=raw_version,
        sequence_num=seq_num or 2,
        description=str(payload["description"]).strip(),
        status="ACTIVE",
        payload_json=payload,
        applied_by=actor,
    )
    db.add(new_pv)
    db.flush()

    # 5. Live-migrate open grievances keeping SAME case ID & history (SLA counted from original created_at!)
    affected_codes: list[str] = []
    work_orders_created = 0
    seen_gids: set[int] = set()

    for cid, taluka_scope in touched_pairs:
        stmt = select(Grievance).where(
            Grievance.category_id == cid,
            Grievance.status.notin_(list(_CLOSED_STATUSES)),
        )
        if taluka_scope != "ALL":
            stmt = stmt.where(Grievance.broad_location_taluka == taluka_scope)
        open_cases = db.execute(stmt).scalars().all()

        for g in open_cases:
            if g.id in seen_gids:
                continue
            seen_gids.add(g.id)
            changes_note: list[str] = []

            override = get_effective_policy_override(db, category_id=g.category_id, taluka=g.broad_location_taluka)
            if override is not None:
                old_dept = g.department_id
                old_sla = g.sla_days
                g.department_id = override.department_id
                g.sla_days = override.sla_days
                # Count new SLA strictly from ORIGINAL submission timestamp!
                g.sla_deadline = _ensure_utc(g.created_at) + timedelta(days=override.sla_days)

                if old_dept != override.department_id:
                    dept = db.get(Department, override.department_id)
                    dept_label = dept.department_name if dept else override.department_id
                    changes_note.append(f"Department updated {old_dept} -> {dept_label} ({override.department_id})")

                    # Idempotent work-order creation (never creates a duplicate for same grievance + version!)
                    idem_key = f"{g.grievance_code}:{raw_version}:assign"
                    existing_assign = db.execute(
                        select(Assignment).where(Assignment.idempotency_key == idem_key)
                    ).scalar_one_or_none()
                    if existing_assign is None:
                        for active_a in (
                            db.execute(
                                select(Assignment).where(
                                    Assignment.grievance_id == g.id, Assignment.is_active.is_(True)
                                )
                            )
                            .scalars()
                            .all()
                        ):
                            active_a.is_active = False
                        db.add(
                            Assignment(
                                grievance_id=g.id,
                                department_id=override.department_id,
                                assignee_name=override.assignee_name or f"{dept_label} - Duty Officer",
                                assigned_by="AI_SYSTEM",
                                is_active=True,
                                idempotency_key=idem_key,
                                policy_version_applied=raw_version,
                            )
                        )
                        db.add(
                            Notification(
                                grievance_id=g.id,
                                recipient=f"department:{override.department_id}",
                                channel="mock_webhook",
                                message=f"Work order transferred under live policy {raw_version} for {g.grievance_code}",
                                status="DELIVERED_MOCK",
                                payload_json={
                                    "event": "policy.work_order_updated",
                                    "version": raw_version,
                                    "grievance_code": g.grievance_code,
                                    "department_id": override.department_id,
                                    "sla_days": override.sla_days,
                                },
                            )
                        )
                        work_orders_created += 1

                if old_sla != override.sla_days:
                    changes_note.append(
                        f"SLA {old_sla}d -> {override.sla_days}d (counted from original submission {g.created_at.strftime('%Y-%m-%d')})"
                    )

            # Check missing required schema fields (ask ONLY for missing details)
            req_fields = get_required_schema_fields(db, category_id=g.category_id, taluka=g.broad_location_taluka)
            extra = dict(g.extra_fields_json or {})
            missing = [
                f["field_key"]
                for f in req_fields
                if f["required"] and not str(extra.get(f["field_key"]) or "").strip()
            ]
            g.missing_schema_fields_json = missing
            g.policy_version = raw_version
            if missing:
                changes_note.append(f"Missing required field(s): {', '.join(missing)}")

            reason = f"Live policy {raw_version} applied (same case ID & history preserved): " + (
                "; ".join(changes_note) if changes_note else "Rules refreshed."
            )
            db.add(
                StatusHistory(
                    grievance_id=g.id,
                    from_status=g.status,
                    to_status=g.status,
                    actor="AI_SYSTEM",
                    reason=reason,
                )
            )
            _write_ai_audit(
                db,
                grievance_id=g.id,
                action=f"live_policy_migrated:{raw_version}",
                model="deterministic_policy_updater",
                confidence=1.0,
                reasoning=reason,
                metadata={
                    "version": raw_version,
                    "department_id": g.department_id,
                    "sla_days": g.sla_days,
                    "sla_deadline": g.sla_deadline.isoformat() if g.sla_deadline else None,
                    "missing_schema_fields": missing,
                },
            )
            affected_codes.append(g.grievance_code)

    db.commit()
    return {
        "status": "APPLIED",
        "version": raw_version,
        "description": new_pv.description,
        "updated_open_cases": len(affected_codes),
        "work_orders_created": work_orders_created,
        "affected_grievance_codes": affected_codes,
        "message": (
            f"Live policy {raw_version} applied with no restart. "
            f"Updated {len(affected_codes)} open case(s), created {work_orders_created} work order(s)."
        ),
    }
