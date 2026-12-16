"""Shared ChromaDB + configurable embedding helper (Gemini API or local SentenceTransformer) with disk cache & mismatch guard."""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import time
from typing import Any

import chromadb
import httpx

from backend.app.core.config import get_settings

logger = logging.getLogger("complain_solver.embeddings")

DEFAULT_COLLECTION_BASE = "grievance_history"
DEV_ENGLISH_ONLY_COLLECTION = "grievance_history_dev_english_only"
GEMINI_EMBED_BATCH_LIMIT = 100
GEMINI_EMBED_DIM = 768

_EMBED_STATS = {"api_calls": 0, "cache_hits": 0, "texts_embedded": 0}


class EmbeddingModelMismatchError(ValueError):
    """Raised when querying a ChromaDB collection built with a different embedding model."""


class EmbeddingProviderError(RuntimeError):
    """Raised when an embedding provider fails (never silently faked)."""


def reset_embedding_stats() -> None:
    _EMBED_STATS["api_calls"] = 0
    _EMBED_STATS["cache_hits"] = 0
    _EMBED_STATS["texts_embedded"] = 0


def get_embedding_stats() -> dict[str, int]:
    return dict(_EMBED_STATS)


def normalize_model_id(model_name_or_path: str) -> str:
    raw = model_name_or_path.strip()
    if raw.lower().startswith("gemini:"):
        return f"gemini:{raw.split(':', 1)[1].strip()}"
    p = Path(raw)
    if p.exists():
        return str(p.resolve())
    return raw


def is_gemini_embedding_model(model_id: str) -> bool:
    return model_id.lower().startswith("gemini:")


def is_dev_english_only_model(model_name_or_path: str) -> bool:
    lower = model_name_or_path.lower()
    return "all-minilm-l6-v2" in lower and "multilingual" not in lower


def collection_name_for_model(model_name_or_path: str, *, dev_english_only: bool = False) -> str:
    model_id = normalize_model_id(model_name_or_path)
    if dev_english_only or is_dev_english_only_model(model_id):
        return DEV_ENGLISH_ONLY_COLLECTION
    if is_gemini_embedding_model(model_id):
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", model_id.split(":", 1)[1].lower()).strip("_")
        return f"{DEFAULT_COLLECTION_BASE}_{slug}"[:60]
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", Path(model_id).name.lower()).strip("_")
    return f"{DEFAULT_COLLECTION_BASE}_{slug}"[:60]


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def _embed_cache_path(cache_dir: Path, model_id: str, text: str) -> Path:
    digest = hashlib.sha256(f"{model_id}\n{text}".encode("utf-8")).hexdigest()
    return cache_dir / f"{digest}.json"


def _read_cached_vector(cache_dir: Path, model_id: str, text: str) -> list[float] | None:
    p = _embed_cache_path(cache_dir, model_id, text)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("model") == model_id and isinstance(data.get("vector"), list):
            return data["vector"]
    except Exception:
        return None
    return None


def _write_cached_vector(cache_dir: Path, model_id: str, text: str, vector: list[float]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = _embed_cache_path(cache_dir, model_id, text)
    p.write_text(json.dumps({"model": model_id, "vector": vector}), encoding="utf-8")


def _encode_via_gemini(
    texts: list[str],
    model_id: str,
    *,
    api_key: str | None = None,
    timeout: float = 30.0,
    max_retries: int = 2,
) -> list[list[float]]:
    settings = get_settings()
    key = settings.gemini_api_key.strip() if api_key is None else api_key.strip()
    if not key:
        raise EmbeddingProviderError("GEMINI_API_KEY is not configured for Gemini embeddings.")

    gemini_model = model_id.split(":", 1)[1].strip() or "gemini-embedding-001"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:batchEmbedContents"
    out_vectors: list[list[float]] = []

    for start in range(0, len(texts), GEMINI_EMBED_BATCH_LIMIT):
        batch = texts[start : start + GEMINI_EMBED_BATCH_LIMIT]
        payload = {
            "requests": [
                {
                    "model": f"models/{gemini_model}",
                    "content": {"parts": [{"text": txt}]},
                    "outputDimensionality": GEMINI_EMBED_DIM,
                }
                for txt in batch
            ]
        }

        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                _EMBED_STATS["api_calls"] += 1
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(url, params={"key": key}, json=payload)
                if resp.status_code in (400, 401, 403):
                    raise EmbeddingProviderError(f"Gemini embedding auth/request error HTTP {resp.status_code}: {resp.text[:200]}")
                if resp.status_code == 429:
                    last_err = EmbeddingProviderError(f"Gemini embedding rate-limited HTTP 429: {resp.text[:200]}")
                    if attempt < max_retries:
                        delay_match = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', resp.text)
                        sleep_s = float(delay_match.group(1)) + 2.0 if delay_match else 62.0
                        logger.info("gemini_embed_429_backoff sleeping=%.1fs attempt=%d", sleep_s, attempt + 1)
                        time.sleep(sleep_s)
                        continue
                    raise last_err
                if resp.status_code in (500, 502, 503, 504):
                    last_err = EmbeddingProviderError(f"Gemini embedding transient HTTP {resp.status_code}: {resp.text[:200]}")
                    if attempt < max_retries:
                        time.sleep(0.5 * (2**attempt))
                        continue
                    raise last_err
                if resp.status_code >= 400:
                    raise EmbeddingProviderError(f"Gemini embedding HTTP {resp.status_code}: {resp.text[:200]}")

                data = resp.json()
                embs = data.get("embeddings") or []
                if len(embs) != len(batch):
                    raise EmbeddingProviderError(
                        f"Gemini embedding count mismatch: got {len(embs)}, expected {len(batch)}"
                    )
                for item in embs:
                    out_vectors.append(_l2_normalize([float(x) for x in item["values"]]))
                last_err = None
                break
            except EmbeddingProviderError:
                raise
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_err = EmbeddingProviderError(f"Gemini embedding network error: {exc}")
                if attempt < max_retries:
                    time.sleep(0.5 * (2**attempt))
                    continue
                raise last_err from exc
            except Exception as exc:
                raise EmbeddingProviderError(f"Gemini embedding unexpected error: {exc}") from exc

        if last_err is not None:
            raise last_err

    return out_vectors


@lru_cache(maxsize=4)
def get_embedder(model_name_or_path: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name_or_path)


def encode_texts(
    texts: list[str],
    model_name_or_path: str | None = None,
    *,
    use_cache: bool = True,
    gemini_api_key: str | None = None,
) -> list[list[float]]:
    """Encode texts using configured EMBEDDING_MODEL (Gemini API with disk cache, or local SentenceTransformer)."""
    if not texts:
        return []
    settings = get_settings()
    model_id = normalize_model_id(model_name_or_path or settings.embedding_model)
    cache_dir = Path(settings.llm_cache_dir) / "embeddings"

    results: list[list[float] | None] = [None] * len(texts)
    missing_indices: list[int] = []
    missing_texts: list[str] = []

    if use_cache:
        for i, txt in enumerate(texts):
            cached = _read_cached_vector(cache_dir, model_id, txt)
            if cached is not None:
                results[i] = cached
                _EMBED_STATS["cache_hits"] += 1
            else:
                missing_indices.append(i)
                missing_texts.append(txt)
    else:
        missing_indices = list(range(len(texts)))
        missing_texts = list(texts)

    if missing_texts:
        if is_gemini_embedding_model(model_id):
            computed = _encode_via_gemini(missing_texts, model_id, api_key=gemini_api_key)
        else:
            try:
                embedder = get_embedder(model_id)
                computed = embedder.encode(missing_texts, normalize_embeddings=True).tolist()
            except Exception as exc:
                raise EmbeddingProviderError(f"Local embedding model {model_id!r} failed: {exc}") from exc

        _EMBED_STATS["texts_embedded"] += len(missing_texts)
        for idx, txt, vec in zip(missing_indices, missing_texts, computed):
            results[idx] = vec
            if use_cache:
                _write_cached_vector(cache_dir, model_id, txt, vec)

    return [v for v in results if v is not None]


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
    precomputed_embedding: list[float] | None = None,
    where: dict[str, Any] | None = None,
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

    query_embedding = [precomputed_embedding] if precomputed_embedding is not None else encode_texts([query_text], model_id)
    query_kwargs: dict[str, Any] = {
        "query_embeddings": query_embedding,
        "n_results": top_k,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        query_kwargs["where"] = where
    results = collection.query(**query_kwargs)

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
