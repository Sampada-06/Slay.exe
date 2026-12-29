"""Extension 01 API: Live Policy & Schema Updates (no restarts, versioned V1 -> V4, idempotent)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db.session import get_db
from backend.app.models.models import AuditLog, Grievance, PolicyVersion, StatusHistory, User
from backend.app.services.policy_updater import (
    PRESET_FILES,
    apply_policy_update,
    ensure_v1_baseline,
    get_active_policy_version,
    get_required_schema_fields,
    load_preset_policy,
)

router = APIRouter(prefix="/api", tags=["policies"])


class ApplyPolicyRequest(BaseModel):
    preset: str | None = None
    payload: dict[str, Any] | None = None


class SubmitExtraFieldsRequest(BaseModel):
    fields: dict[str, str]


@router.get("/policies/versions")
def list_policy_versions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ensure_v1_baseline(db)
    active = get_active_policy_version(db)
    versions = db.execute(select(PolicyVersion).order_by(PolicyVersion.id.desc())).scalars().all()
    return {
        "active_version": active.version,
        "active_sequence_num": active.sequence_num,
        "available_presets": list(PRESET_FILES.keys()),
        "versions": [
            {
                "id": v.id,
                "version": v.version,
                "sequence_num": v.sequence_num,
                "description": v.description,
                "status": v.status,
                "error_message": v.error_message,
                "applied_by": v.applied_by,
                "applied_at": v.applied_at.isoformat(),
            }
            for v in versions
        ],
    }


@router.get("/policies/schema")
def get_live_schema(
    category_id: str | None = Query(default=None),
    taluka: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return live dynamic form fields required for new complaints under the active policy version."""
    active = get_active_policy_version(db)
    fields = get_required_schema_fields(db, category_id=category_id, taluka=taluka)
    return {
        "active_version": active.version,
        "category_id": category_id,
        "taluka": taluka,
        "fields": fields,
    }


@router.post("/policies/apply")
def apply_live_policy(
    body: ApplyPolicyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only live policy & schema change endpoint (takes effect immediately without restart)."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    if body.preset:
        try:
            payload = load_preset_policy(body.preset)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    elif body.payload:
        payload = body.payload
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either 'preset' (V2, V3, V4, INVALID) or custom JSON 'payload'.",
        )

    result = apply_policy_update(db, payload, actor=f"user:{current_user.id}")
    if result["status"] == "REJECTED":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result)
    return result


@router.post("/grievances/{grievance_code}/fields")
def submit_missing_schema_fields(
    grievance_code: str,
    body: SubmitExtraFieldsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Allow citizen (or officer/admin) to answer newly required details without starting over."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if current_user.role == "officer" and g.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    extra = dict(g.extra_fields_json or {})
    added_keys: list[str] = []
    for k, v in body.fields.items():
        clean_val = str(v or "").strip()
        if clean_val:
            extra[k.strip()] = clean_val
            added_keys.append(k.strip())

    req_fields = get_required_schema_fields(db, category_id=g.category_id, taluka=g.broad_location_taluka)
    missing = [
        f["field_key"]
        for f in req_fields
        if f["required"] and not str(extra.get(f["field_key"]) or "").strip()
    ]
    g.extra_fields_json = extra
    g.missing_schema_fields_json = missing

    actor = f"user:{current_user.id}"
    db.add(
        StatusHistory(
            grievance_id=g.id,
            from_status=g.status,
            to_status=g.status,
            actor=actor,
            reason=f"Added missing schema details ({', '.join(added_keys)}) on same case ID.",
        )
    )
    db.add(
        AuditLog(
            grievance_id=g.id,
            actor=actor,
            action="citizen_supplied_missing_fields",
            model=None,
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=f"Supplied requested details without restarting: {', '.join(added_keys)}.",
            metadata_json={"fields_added": added_keys, "remaining_missing": missing},
        )
    )
    db.commit()
    db.refresh(g)
    return {
        "grievance_code": g.grievance_code,
        "extra_fields": g.extra_fields_json or {},
        "missing_schema_fields": g.missing_schema_fields_json or [],
        "policy_version": g.policy_version or "V1",
    }
