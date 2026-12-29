"""Agent 3: Case Memory (RAG) Agent — category-filtered top-k similar past cases from ChromaDB (evidence only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.app.agents.guardrails import InjectionReport, scan_rag_hits
from backend.app.services.vector_store import query_history_collection


@dataclass
class RAGResult:
    similar_cases: list[dict[str, Any]] = field(default_factory=list)
    evidence_rationale: str = ""
    collection_name: str = ""
    embedding_model: str = ""
    dev_english_only: bool = False
    embedding_failed: bool = False
    filter_applied: str = "unfiltered"
    injection_reports: list[InjectionReport] = field(default_factory=list)


def retrieve_similar_cases(
    complaint_text: str,
    *,
    top_k: int = 5,
    category_id: str | None = None,
    department_id: str | None = None,
    chroma_dir: str | None = None,
    model_name: str | None = None,
    collection_name: str | None = None,
    dev_english_only: bool = False,
    precomputed_embedding: list[float] | None = None,
) -> RAGResult:
    """Retrieve top-k historical grievances filtered by category_id (or department_id) when known.

    If Intake gave no category, searches unfiltered and explicitly states so in the rationale.
    Retrieved cases are supporting evidence only, never the final decision.
    """
    where: dict[str, Any] | None = None
    filter_label = "unfiltered (no category identified by Intake)"

    if category_id:
        where = {"category_id": category_id}
        filter_label = f"category_id={category_id}"
    elif department_id:
        where = {"department_id": department_id}
        filter_label = f"department_id={department_id}"

    hits = query_history_collection(
        complaint_text,
        top_k=top_k,
        chroma_dir=chroma_dir,
        model_name=model_name,
        collection_name=collection_name,
        dev_english_only=dev_english_only,
        precomputed_embedding=precomputed_embedding,
        where=where,
    )

    # Fallback to department filter only if category filter returned 0 hits
    if not hits and category_id and department_id:
        where = {"department_id": department_id}
        filter_label = f"department_id={department_id} (fallback from empty category_id={category_id})"
        hits = query_history_collection(
            complaint_text,
            top_k=top_k,
            chroma_dir=chroma_dir,
            model_name=model_name,
            collection_name=collection_name,
            dev_english_only=dev_english_only,
            precomputed_embedding=precomputed_embedding,
            where=where,
        )

    if not hits:
        return RAGResult(
            similar_cases=[],
            evidence_rationale=f"No similar historical cases retrieved ({filter_label}).",
            filter_applied=filter_label,
        )

    # Extension 02: scan retrieved history rows for indirect prompt injection & neutralize unsafe text
    injection_reports = scan_rag_hits(hits)

    top = hits[0]
    resolved_count = sum(1 for h in hits if h["metadata"].get("resolution_text"))
    categories = sorted({h["metadata"].get("category", "Unknown") for h in hits})
    rationale = (
        f"Supporting evidence only (not a final decision; filter={filter_label}): "
        f"retrieved {len(hits)} similar past cases "
        f"(top match {top['id']} at cosine similarity {top['similarity']:.2f}; "
        f"{resolved_count}/{len(hits)} have recorded resolutions; categories: {', '.join(categories[:3])})."
    )
    if injection_reports:
        rationale += (
            f" Security note: neutralized {len(injection_reports)} retrieved case(s) "
            "containing untrusted instruction-like text."
        )
    return RAGResult(
        similar_cases=hits,
        evidence_rationale=rationale,
        collection_name=top["collection"],
        embedding_model=top["embedding_model"],
        dev_english_only=top["dev_english_only"],
        embedding_failed=False,
        filter_applied=filter_label,
        injection_reports=injection_reports,
    )
