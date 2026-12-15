"""Shared ChromaDB + local SentenceTransformer embedding helper with model-mismatch guard."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from typing import Any

import chromadb
from sentence_transformers import SentenceTransformer

from backend.app.core.config import get_settings


DEFAULT_COLLECTION_BASE = "grievance_history"
DEV_ENGLISH_ONLY_COLLECTION = "grievance_history_dev_english_only"


class EmbeddingModelMismatchError(ValueError):
    """Raised when querying a ChromaDB collection built with a different embedding model."""


def normalize_model_id(model_name_or_path: str) -> str:
    raw = model_name_or_path.strip()
    p = Path(raw)
    if p.exists():
        return str(p.resolve())
    return raw


def is_dev_english_only_model(model_name_or_path: str) -> bool:
    lower = model_name_or_path.lower()
    return "all-minilm-l6-v2" in lower and "multilingual" not in lower


def collection_name_for_model(model_name_or_path: str, *, dev_english_only: bool = False) -> str:
    if dev_english_only or is_dev_english_only_model(model_name_or_path):
        return DEV_ENGLISH_ONLY_COLLECTION
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", Path(model_name_or_path).name.lower()).strip("_")
    return f"{DEFAULT_COLLECTION_BASE}_{slug}"[:60]


@lru_cache(maxsize=4)
def get_embedder(model_name_or_path: str) -> SentenceTransformer:
    return SentenceTransformer(model_name_or_path)


def encode_texts(texts: list[str], model_name_or_path: str | None = None) -> list[list[float]]:
    model_id = normalize_model_id(model_name_or_path or get_settings().embedding_model)
    embedder = get_embedder(model_id)
    return embedder.encode(texts, normalize_embeddings=True).tolist()


def get_chroma_client(chroma_dir: str | None = None) -> chromadb.PersistentClient:
    persist_dir = chroma_dir or get_settings().chroma_dir
    Path(persist_dir).mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=persist_dir)


def get_or_create_history_collection(
    *,
    chroma_dir: str | None = None,
    model_name: str | None = None,
    collection_name: str | None = None,
    dev_english_only: bool = False,
):
    model_id = normalize_model_id(model_name or get_settings().embedding_model)
    is_dev_en = dev_english_only or is_dev_english_only_model(model_id)
    col_name = collection_name or collection_name_for_model(model_id, dev_english_only=is_dev_en)

    client = get_chroma_client(chroma_dir)
    collection = client.get_or_create_collection(
        name=col_name,
        metadata={
            "hnsw:space": "cosine",
            "embedding_model": model_id,
            "dev_english_only": is_dev_en,
            "label": "dev-english-only" if is_dev_en else "multilingual",
        },
    )
    stored_model = (collection.metadata or {}).get("embedding_model")
    if stored_model and stored_model != model_id:
        raise EmbeddingModelMismatchError(
            f"Collection {col_name!r} was built with embedding model {stored_model!r}, "
            f"refusing to write/query with {model_id!r}."
        )
    return collection, model_id, col_name


def query_history_collection(
    query_text: str,
    *,
    top_k: int = 5,
    chroma_dir: str | None = None,
    model_name: str | None = None,
    collection_name: str | None = None,
    dev_english_only: bool = False,
) -> list[dict[str, Any]]:
    model_id = normalize_model_id(model_name or get_settings().embedding_model)
    is_dev_en = dev_english_only or is_dev_english_only_model(model_id)
    col_name = collection_name or collection_name_for_model(model_id, dev_english_only=is_dev_en)

    client = get_chroma_client(chroma_dir)
    collection = client.get_collection(name=col_name)
    stored_model = (collection.metadata or {}).get("embedding_model")
    if stored_model != model_id:
        raise EmbeddingModelMismatchError(
            f"Refusing to query collection {col_name!r}: built with {stored_model!r}, "
            f"requested model is {model_id!r}."
        )

    query_embedding = encode_texts([query_text], model_id)
    results = collection.query(
        query_embeddings=query_embedding,
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    hits: list[dict[str, Any]] = []
    ids = results.get("ids", [[]])[0]
    for idx in range(len(ids)):
        dist = float(results["distances"][0][idx])
        hits.append(
            {
                "id": ids[idx],
                "similarity": round(max(0.0, 1.0 - dist), 4),
                "document": results["documents"][0][idx],
                "metadata": results["metadatas"][0][idx],
                "collection": col_name,
                "embedding_model": model_id,
                "dev_english_only": bool((collection.metadata or {}).get("dev_english_only", False)),
            }
        )
    return hits
