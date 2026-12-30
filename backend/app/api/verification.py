"""Extension 04 API: Before/after field photo verification & anti-spoofing."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.core.config import PROJECT_ROOT
from backend.app.db.session import get_db
from backend.app.models.models import Attachment, AuditLog, FieldVerification, Grievance, User
from backend.app.services.field_verification import UPLOADS_DIR, _decode_image_b64, verify_repair_photos

router = APIRouter(prefix="/api", tags=["verification"])


class VerifyRepairRequest(BaseModel):
    before_image_b64: str = Field(..., min_length=10)
    after_image_b64: str = Field(..., min_length=10)
    before_filename: str = "before.png"
    after_filename: str = "after.png"
    before_gps: dict[str, float] | None = None
    after_gps: dict[str, float] | None = None
    before_taken_at: str | None = None
    after_taken_at: str | None = None


def _serialize_verification(v: FieldVerification) -> dict[str, Any]:
    return {
        "id": v.id,
        "grievance_id": v.grievance_id,
        "before_sha256": v.before_sha256[:12],
        "after_sha256": v.after_sha256[:12],
        "verdict": v.verdict,
        "matched": list(v.matched_json or []),
        "suspicious": list(v.suspicious_json or []),
        "uncertain": list(v.uncertain_json or []),
        "change_summary": v.change_summary,
        "needs_human_review": bool(v.needs_human_review),
        "uploaded_by": v.uploaded_by,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "disclaimer": "AI assessment alone cannot prove that a repair happened. Human reviewer approval is required.",
    }


@router.get("/grievances/{grievance_code}/verifications")
def list_verifications(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    rows = (
        db.execute(
            select(FieldVerification)
            .where(FieldVerification.grievance_id == g.id)
            .order_by(FieldVerification.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_verification(v) for v in rows]


@router.post("/grievances/{grievance_code}/verify-repair", status_code=status.HTTP_201_CREATED)
def submit_repair_verification(
    grievance_code: str,
    body: VerifyRepairRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if current_user.role not in {"worker", "officer", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Worker, Officer, or Admin role required")
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")

    try:
        before_bytes = _decode_image_b64(body.before_image_b64)
        after_bytes = _decode_image_b64(body.after_image_b64)
        rec = verify_repair_photos(
            db,
            g,
            before_bytes=before_bytes,
            after_bytes=after_bytes,
            before_filename=body.before_filename,
            after_filename=body.after_filename,
            before_gps=body.before_gps,
            after_gps=body.after_gps,
            before_taken_at=body.before_taken_at,
            after_taken_at=body.after_taken_at,
            uploaded_by=f"user:{current_user.id}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not inspect uploaded images: {exc}",
        ) from exc

    db.add(
        AuditLog(
            grievance_id=g.id,
            actor="AI_SYSTEM",
            action=f"field_photo_verification:{rec.verdict}",
            model="deterministic_image_forensics",
            confidence=None,
            timestamp=datetime.now(timezone.utc),
            reasoning=rec.change_summary,
            metadata_json={
                "verdict": rec.verdict,
                "matched_count": len(rec.matched_json),
                "suspicious_count": len(rec.suspicious_json),
                "uncertain_count": len(rec.uncertain_json),
                "needs_human_review": True,
            },
        )
    )
    db.commit()
    db.refresh(rec)
    return {"verification": _serialize_verification(rec)}


class BeforePhotoUploadRequest(BaseModel):
    image_b64: str = Field(..., min_length=10)
    filename: str = "before.jpg"


@router.post("/grievances/{grievance_code}/before-photo", status_code=status.HTTP_201_CREATED)
def upload_before_photo(
    grievance_code: str,
    body: BeforePhotoUploadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Optional citizen before-photo upload linked directly to the grievance for Officer verification."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    raw_bytes = _decode_image_b64(body.image_b64)
    ext = Path(body.filename).suffix.lower() if Path(body.filename).suffix else ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    media_type = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"

    out_dir = UPLOADS_DIR / g.grievance_code
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_path = out_dir / f"citizen_before_{uuid.uuid4().hex[:8]}{ext}"
    saved_path.write_bytes(raw_bytes)

    att = Attachment(
        grievance_id=g.id,
        file_path=str(saved_path.relative_to(PROJECT_ROOT)),
        media_type=media_type,
        uploaded_by=f"user:{current_user.id}",
    )
    db.add(att)
    db.commit()
    db.refresh(att)
    return {
        "attachment_id": att.id,
        "filename": saved_path.name,
        "media_type": att.media_type,
        "created_at": att.created_at.isoformat() if att.created_at else None,
    }


@router.get("/grievances/{grievance_code}/before-photo")
def get_before_photo(
    grievance_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch the latest citizen-uploaded before photo (if any) so officers don't have to re-upload it."""
    g = db.execute(select(Grievance).where(Grievance.grievance_code == grievance_code)).scalar_one_or_none()
    if g is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found")
    if current_user.role == "citizen" and g.citizen_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    att = (
        db.execute(
            select(Attachment)
            .where(Attachment.grievance_id == g.id)
            .order_by(Attachment.created_at.desc())
        )
        .scalars()
        .first()
    )
    if att is None:
        return {"before_photo": None}

    abs_path = PROJECT_ROOT / att.file_path
    if not abs_path.exists():
        return {"before_photo": None}

    b64 = base64.b64encode(abs_path.read_bytes()).decode("ascii")
    mime = att.media_type or "image/jpeg"
    return {
        "before_photo": {
            "attachment_id": att.id,
            "filename": abs_path.name,
            "media_type": mime,
            "data_url": f"data:{mime};base64,{b64}",
            "uploaded_by": att.uploaded_by,
            "created_at": att.created_at.isoformat() if att.created_at else None,
        }
    }
