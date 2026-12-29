"""Extension 05 API: Saved unfinished drafts & silent-citizen reminder scan."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db.session import get_db
from backend.app.models.models import SavedDraft, User
from backend.app.services.citizen_reminders import scan_silent_citizens

router = APIRouter(prefix="/api", tags=["drafts"])


class SaveDraftRequest(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=list)
    draft: dict[str, Any] | None = None
    urgency: str = "MEDIUM"


def _serialize_draft(d: SavedDraft) -> dict[str, Any]:
    return {
        "id": d.id,
        "messages": d.messages_json,
        "draft": d.draft_json,
        "urgency": d.urgency,
        "status": d.status,
        "reminder_count": d.reminder_count,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@router.get("/drafts/current")
def get_current_draft(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the citizen's latest unfinished saved draft so they can resume later."""
    d = (
        db.execute(
            select(SavedDraft)
            .where(SavedDraft.citizen_id == current_user.id, SavedDraft.status == "OPEN")
            .order_by(SavedDraft.updated_at.desc())
        )
        .scalars()
        .first()
    )
    return {"draft": _serialize_draft(d) if d is not None else None}


@router.put("/drafts/current")
def save_current_draft(
    body: SaveDraftRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Create or update the citizen's unfinished saved draft."""
    existing = (
        db.execute(
            select(SavedDraft)
            .where(SavedDraft.citizen_id == current_user.id, SavedDraft.status == "OPEN")
            .order_by(SavedDraft.updated_at.desc())
        )
        .scalars()
        .first()
    )
    if existing is None:
        existing = SavedDraft(
            citizen_id=current_user.id,
            messages_json=body.messages,
            draft_json=body.draft,
            urgency=(body.urgency or "MEDIUM").upper(),
            status="OPEN",
        )
        db.add(existing)
    else:
        existing.messages_json = body.messages
        existing.draft_json = body.draft
        existing.urgency = (body.urgency or "MEDIUM").upper()

    db.commit()
    db.refresh(existing)
    return {"draft": _serialize_draft(existing)}


@router.delete("/drafts/current")
def discard_current_draft(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    open_drafts = (
        db.execute(
            select(SavedDraft).where(SavedDraft.citizen_id == current_user.id, SavedDraft.status == "OPEN")
        )
        .scalars()
        .all()
    )
    for d in open_drafts:
        d.status = "DISCARDED"
    db.commit()
    return {"discarded": len(open_drafts)}


@router.post("/admin/run-silence-scan")
def trigger_silence_scan(
    silence_hours: float = Query(default=24.0, ge=0.0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin-only scan that sends reminders to silent citizens and flags urgent cases (never auto-closes)."""
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return scan_silent_citizens(db, silence_hours=silence_hours)
