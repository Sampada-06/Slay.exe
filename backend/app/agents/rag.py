"""Agent 3: Case Memory (RAG) Agent — top-k similar past cases from ChromaDB (evidence only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.app.services.vector_store import query_history_collection


@dataclass
class RAGResult:
    similar_cases: list[dict[str, Any]] = field(default_factory=list)
    evidence_rationale: str = ""
    collection_name: str = ""
    embedding_model: str = ""
    dev_english_only: bool = False
    embedding_failed: bool = False


def retrieve_similar_cases(
    complaint_text: str,
    *,
    top_k: int = 5,
    chroma_dir: str | None = None,
    model_name: str | None = None,
    collection_name: str | None = None,
    dev_english_only: bool = False,
    precomputed_embedding: list[float] | None = None,
) -> RAGResult:
    """Retrieve top-k historical grievances as supporting evidence only (never the final decision)."""
    hits = query_history_collection(
        complaint_text,
        top_k=top_k,
        chroma_dir=chroma_dir,
        model_name=model_name,
        collection_name=collection_name,
        dev_english_only=dev_english_only,
        precomputed_embedding=precomputed_embedding,
    )
    if not hits:
        return RAGResult(
            similar_cases=[],
            evidence_rationale="No similar historical cases retrieved from vector store.",
        )

    top = hits[0]
    resolved_count = sum(1 for h in hits if h["metadata"].get("resolution_text"))
    categories = sorted({h["metadata"].get("category", "Unknown") for h in hits})
    rationale = (
        f"Supporting evidence only (not a final decision): retrieved {len(hits)} similar past cases "
        f"(top match {top['id']} at cosine similarity {top['similarity']:.2f}; "
        f"{resolved_count}/{len(hits)} have recorded resolutions; categories: {', '.join(categories[:3])})."
    )
    return RAGResult(
        similar_cases=hits,
        evidence_rationale=rationale,
        collection_name=top["collection"],
        embedding_model=top["embedding_model"],
        dev_english_only=top["dev_english_only"],
        embedding_failed=False,
    )
