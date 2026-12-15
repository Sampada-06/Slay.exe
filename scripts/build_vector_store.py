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

import chromadb
from sentence_transformers import SentenceTransformer

from backend.app.core.config import get_settings


COLLECTION_NAME = "grievance_history"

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
    batch_size: int = 128,
) -> dict[str, Any]:
    settings = get_settings()
    src = csv_path or (PROJECT_ROOT / "data" / "raw" / "mock_grievance_history.csv")
    persist_dir = chroma_dir or settings.chroma_dir
    embed_model_name = model_name or settings.embedding_model

    with open(src, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED_HISTORY_COLS:
            raise ValueError(
                f"Unexpected columns in {src.name}: {reader.fieldnames} != {EXPECTED_HISTORY_COLS}"
            )
        rows = list(reader)

    Path(persist_dir).mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=persist_dir)
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )

    model = SentenceTransformer(embed_model_name)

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

    for start in range(0, len(rows), batch_size):
        end = start + batch_size
        batch_docs = documents[start:end]
        batch_embeds = model.encode(batch_docs, normalize_embeddings=True).tolist()
        collection.upsert(
            ids=ids[start:end],
            embeddings=batch_embeds,
            documents=batch_docs,
            metadatas=metadatas[start:end],
        )

    total_count = collection.count()
    return {
        "csv_rows": len(rows),
        "collection_name": COLLECTION_NAME,
        "collection_count": total_count,
        "embedding_model": embed_model_name,
        "chroma_dir": persist_dir,
    }


def query_vector_store(
    query_text: str,
    top_k: int = 5,
    chroma_dir: str | None = None,
    model_name: str | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    persist_dir = chroma_dir or settings.chroma_dir
    embed_model_name = model_name or settings.embedding_model

    client = chromadb.PersistentClient(path=persist_dir)
    collection = client.get_collection(name=COLLECTION_NAME)
    model = SentenceTransformer(embed_model_name)
    query_embedding = model.encode([query_text], normalize_embeddings=True).tolist()

    results = collection.query(
        query_embeddings=query_embedding,
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    hits: list[dict[str, Any]] = []
    for idx in range(len(results["ids"][0])):
        dist = float(results["distances"][0][idx])
        hits.append(
            {
                "id": results["ids"][0][idx],
                "similarity": round(1.0 - dist, 4),
                "document": results["documents"][0][idx],
                "metadata": results["metadatas"][0][idx],
            }
        )
    return hits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build or query the ChromaDB grievance history store.")
    parser.add_argument("--query", type=str, default=None, help="Optional query string to test top-k retrieval.")
    parser.add_argument("--top-k", type=int, default=5, help="Number of results to return for --query.")
    args = parser.parse_args()

    if args.query:
        hits = query_vector_store(args.query, top_k=args.top_k)
        print(f"=== Top {args.top_k} hits for query: {args.query} ===")
        for i, hit in enumerate(hits, start=1):
            meta = hit["metadata"]
            print(
                f"{i}. [{hit['id']}] sim={hit['similarity']} | {meta['category']} / {meta['subcategory']} "
                f"| {meta['broad_location_taluka']} | {hit['document'][:110]}"
            )
    else:
        summary = build_vector_store()
        print("=== Vector Store Build Report ===")
        for k, v in summary.items():
            print(f"  {k}: {v}")
