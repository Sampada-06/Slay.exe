"""Agent 4: Duplicate Detection & Incident Grouping Agent (never deletes or merges grievances)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.models import Grievance, Incident, IncidentGrievance
from backend.app.services.vector_store import encode_texts


DEFAULT_SIMILARITY_THRESHOLD = 0.78
DEFAULT_WINDOW_DAYS = 14


@dataclass
class DuplicateResult:
    is_duplicate_group: bool
    incident_id: int | None
    incident_code: str | None
    matched_grievance_codes: list[str]
    best_similarity: float
    explanation: str
    embedding_failed: bool = False


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def detect_and_group_duplicates(
    db: Session,
    grievance: Grievance,
    *,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    window_days: int = DEFAULT_WINDOW_DAYS,
    model_name: str | None = None,
    precomputed_embedding: list[float] | None = None,
) -> DuplicateResult:
    """Group semantically similar grievances in the same taluka and time window under one Root Incident ID.

    NEVER deletes, discards, or silently merges grievances: every grievance retains its own
    unique grievance_code and independent status history.
    """
    if not (grievance.broad_location_taluka or "").strip():
        return DuplicateResult(
            is_duplicate_group=False,
            incident_id=None,
            incident_code=None,
            matched_grievance_codes=[],
            best_similarity=0.0,
            explanation="Skipped duplicate grouping because location (taluka) is missing.",
        )

    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
    stmt = select(Grievance).where(
        Grievance.id != grievance.id,
        Grievance.created_at >= cutoff,
        Grievance.broad_location_taluka == grievance.broad_location_taluka,
    )
    if grievance.category_id:
        stmt = stmt.where(Grievance.category_id == grievance.category_id)

    candidates = db.execute(stmt.order_by(Grievance.created_at.desc()).limit(50)).scalars().all()
    if not candidates:
        return DuplicateResult(
            is_duplicate_group=False,
            incident_id=None,
            incident_code=None,
            matched_grievance_codes=[],
            best_similarity=0.0,
            explanation="No recent grievances in the same taluka/time window.",
        )

    if precomputed_embedding is not None:
        target_vec = precomputed_embedding
        cand_vecs = encode_texts([c.complaint_text for c in candidates], model_name)
    else:
        texts = [grievance.complaint_text] + [c.complaint_text for c in candidates]
        vectors = encode_texts(texts, model_name)
        target_vec = vectors[0]
        cand_vecs = vectors[1:]

    matches: list[tuple[Grievance, float]] = []
    for cand, vec in zip(candidates, cand_vecs):
        sim = _cosine_similarity(target_vec, vec)
        # Small locality boost if exact same locality
        if (
            grievance.broad_location_locality
            and cand.broad_location_locality
            and grievance.broad_location_locality.strip().lower()
            == cand.broad_location_locality.strip().lower()
        ):
            sim = min(1.0, sim + 0.04)
        if sim >= similarity_threshold:
            matches.append((cand, round(sim, 4)))

    if not matches:
        return DuplicateResult(
            is_duplicate_group=False,
            incident_id=None,
            incident_code=None,
            matched_grievance_codes=[],
            best_similarity=0.0,
            explanation=(
                f"Checked {len(candidates)} recent grievance(s) in {grievance.broad_location_taluka or 'district'} "
                f"(last {window_days}d); none met similarity threshold {similarity_threshold:.2f}."
            ),
        )

    matches.sort(key=lambda item: item[1], reverse=True)
    best_match, best_sim = matches[0]

    # Reuse existing Incident if any matched grievance already belongs to one; else create new Root Incident
    incident: Incident | None = None
    for cand, _ in matches:
        if cand.incident_id is not None:
            incident = db.get(Incident, cand.incident_id)
            if incident is not None:
                break

    if incident is None:
        incident_code = f"INC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        incident = Incident(
            incident_code=incident_code,
            title=f"{grievance.broad_location_taluka or 'District'}: {grievance.complaint_text[:100]}",
            category_id=grievance.category_id or best_match.category_id,
            broad_location_taluka=grievance.broad_location_taluka,
            broad_location_locality=grievance.broad_location_locality,
            status="OPEN",
        )
        db.add(incident)
        db.flush()

        # Link the original matched grievance(s) to this root incident without modifying their grievance_code
        for cand, sim in matches:
            cand.incident_id = incident.id
            existing_link = db.execute(
                select(IncidentGrievance).where(
                    IncidentGrievance.incident_id == incident.id,
                    IncidentGrievance.grievance_id == cand.id,
                )
            ).scalar_one_or_none()
            if existing_link is None:
                db.add(
                    IncidentGrievance(
                        incident_id=incident.id,
                        grievance_id=cand.id,
                        similarity_score=sim,
                    )
                )

    grievance.incident_id = incident.id
    existing_self = db.execute(
        select(IncidentGrievance).where(
            IncidentGrievance.incident_id == incident.id,
            IncidentGrievance.grievance_id == grievance.id,
        )
    ).scalar_one_or_none()
    if existing_self is None:
        db.add(
            IncidentGrievance(
                incident_id=incident.id,
                grievance_id=grievance.id,
                similarity_score=best_sim,
            )
        )
    db.flush()

    matched_codes = [c.grievance_code for c, _ in matches]
    return DuplicateResult(
        is_duplicate_group=True,
        incident_id=incident.id,
        incident_code=incident.incident_code,
        matched_grievance_codes=matched_codes,
        best_similarity=best_sim,
        explanation=(
            f"Grouped under Root Incident {incident.incident_code} with {len(matched_codes)} similar "
            f"grievance(s) in {grievance.broad_location_taluka or 'district'} within {window_days}d "
            f"(top cosine similarity {best_sim:.2f}). Individual reference numbers preserved."
        ),
    )
