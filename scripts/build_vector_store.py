"""Idempotent ChromaDB vector store builder for mock_grievance_history.csv."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.vector_store import (
    encode_texts,
    get_embedding_stats,
    get_or_create_history_collection,
    query_history_collection,
    reset_embedding_stats,
)


EXPECTED_HISTORY_COLS = [
    "grievance_id",
    "complaint_text",
    "category_id",
    "category",
    "subcategory",
    "department_id",
    "broad_location_taluka",
    "broad_location_locality",
    "submission_date",
    "resolution_date",
    "status",
    "resolution_text",
    "citizen_feedback",
    "priority",
    "sla_days",
    "sensitive",
    "identity_hiding",
    "resolution_actor",
    "ai_auto_closed",
    "data_origin",
]


def _build_document_text(row: dict[str, str]) -> str:
    return (
        f"{row['complaint_text'].strip()} "
        f"| Category: {row['category'].strip()} - {row['subcategory'].strip()} "
        f"| Location: {row['broad_location_locality'].strip()}, {row['broad_location_taluka'].strip()}"
    )


def build_vector_store(
    csv_path: Path | None = None,
    chroma_dir: str | None = None,
    model_name: str | None = None,
    collection_name: str | None = None,
    dev_english_only: bool = False,
    batch_size: int = 100,
) -> dict[str, Any]:
    reset_embedding_stats()
    src = csv_path or (PROJECT_ROOT / "data" / "raw" / "mock_grievance_history.csv")

    with open(src, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED_HISTORY_COLS:
            raise ValueError(
                f"Unexpected columns in {src.name}: {reader.fieldnames} != {EXPECTED_HISTORY_COLS}"
            )
        rows = list(reader)

    collection, model_id, col_name = get_or_create_history_collection(
        chroma_dir=chroma_dir,
        model_name=model_name,
        collection_name=collection_name,
        dev_english_only=dev_english_only,
    )

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, Any]] = []

    for row in rows:
        gid = row["grievance_id"].strip()
        ids.append(gid)
        documents.append(_build_document_text(row))
        metadatas.append(
            {
                "grievance_id": gid,
                "category_id": row["category_id"].strip(),
                "category": row["category"].strip(),
                "subcategory": row["subcategory"].strip(),
                "department_id": row["department_id"].strip(),
                "broad_location_taluka": row["broad_location_taluka"].strip(),
                "broad_location_locality": row["broad_location_locality"].strip(),
                "submission_date": row["submission_date"].strip(),
                "resolution_date": row["resolution_date"].strip(),
                "status": row["status"].strip(),
                "resolution_text": row["resolution_text"].strip(),
                "priority": row["priority"].strip(),
                "sla_days": int(row["sla_days"].strip()),
                "sensitive": row["sensitive"].strip().lower() == "true",
                "identity_hiding": row["identity_hiding"].strip().lower() == "true",
                "resolution_actor": row["resolution_actor"].strip(),
                "ai_auto_closed": row["ai_auto_closed"].strip().lower() == "true",
            }
        )

    for batch_num, start in enumerate(range(0, len(rows), batch_size), start=1):
        end = min(start + batch_size, len(rows))
        batch_docs = documents[start:end]
        batch_embeds = encode_texts(batch_docs, model_id)
        collection.upsert(
            ids=ids[start:end],
            embeddings=batch_embeds,
            documents=batch_docs,
            metadatas=metadatas[start:end],
        )
        print(f"  Upserted batch {batch_num}: rows {start + 1}-{end} (total in collection: {collection.count()})", flush=True)

    stats = get_embedding_stats()
    return {
        "csv_rows": len(rows),
        "collection_name": col_name,
        "collection_metadata": collection.metadata,
        "collection_count": collection.count(),
        "embedding_model": model_id,
        "embedding_api_calls": stats["api_calls"],
        "embedding_cache_hits": stats["cache_hits"],
        "texts_embedded_fresh": stats["texts_embedded"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build or query the ChromaDB grievance history store.")
    parser.add_argument("--query", type=str, default=None, help="Optional query string to test top-k retrieval.")
    parser.add_argument("--top-k", type=int, default=5, help="Number of results to return for --query.")
    parser.add_argument("--model", type=str, default=None, help="Override EMBEDDING_MODEL (HF name or local path).")
    parser.add_argument(
        "--dev-english-only",
        action="store_true",
        help="Build/query the dev-english-only collection (for Phase 2 plumbing only; never for Marathi/demo).",
    )
    args = parser.parse_args()

    if args.query:
        hits = query_history_collection(
            args.query,
            top_k=args.top_k,
            model_name=args.model,
            dev_english_only=args.dev_english_only,
        )
        print(f"=== Top {args.top_k} hits for query: {args.query} ===")
        for i, hit in enumerate(hits, start=1):
            meta = hit["metadata"]
            print(
                f"{i}. [{hit['id']}] sim={hit['similarity']} | {meta['category']} / {meta['subcategory']} "
                f"| Taluka: {meta['broad_location_taluka']} | {hit['document'][:110]}"
            )
    else:
        summary = build_vector_store(model_name=args.model, dev_english_only=args.dev_english_only)
        print("=== Vector Store Build Report ===")
        for k, v in summary.items():
            print(f"  {k}: {v}")
