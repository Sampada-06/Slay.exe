"""FastAPI application entrypoint for Complain Solver."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.api.auth import router as auth_router
from backend.app.api.drafts import router as drafts_router
from backend.app.api.grievances import router as grievances_router
from backend.app.api.policies import router as policies_router
from backend.app.api.tasks import router as tasks_router
from backend.app.api.verification import router as verification_router
from backend.app.api.webhooks import router as webhooks_router
from backend.app.api.workers import router as workers_router
from backend.app.core.config import get_settings
from backend.app.db.session import SessionLocal, get_db, init_db
from backend.app.llm.manager import LLMExhaustedError, LLMManager
from backend.app.services.escalation_scheduler import sla_escalation_loop
from backend.app.services.observability import (
    get_langfuse_client,
    is_langfuse_configured,
    redact_pii,
)
from backend.app.services.seed_users import seed_default_users
from backend.app.services.vector_store import get_or_create_history_collection

logger = logging.getLogger("complain_solver.main")


def _get_vector_store_count() -> int:
    try:
        collection, _, _ = get_or_create_history_collection()
        return int(collection.count())
    except Exception:
        return 0


def _ensure_vector_store_in_background() -> None:
    try:
        existing = _get_vector_store_count()
        if existing >= 800:
            logger.info("vector_store_already_ready rows=%d", existing)
            return
        logger.info("vector_store_background_build_started existing_rows=%d", existing)
        from scripts.build_vector_store import build_vector_store

        report = build_vector_store()
        logger.info("vector_store_background_build_done total_rows=%s", report.get("total_rows"))
    except Exception as exc:
        logger.warning("vector_store_background_build_failed err=%s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    with SessionLocal() as db:
        seed_default_users(db)
    sla_task = asyncio.create_task(sla_escalation_loop(interval_seconds=60.0))
    vec_task = None
    if settings.auto_build_vector_store:
        vec_task = asyncio.create_task(asyncio.to_thread(_ensure_vector_store_in_background))
    yield
    sla_task.cancel()
    try:
        await sla_task
    except asyncio.CancelledError:
        pass
    if vec_task is not None and not vec_task.done():
        vec_task.cancel()
    lf = get_langfuse_client()
    if lf is not None:
        try:
            lf.flush()
        except Exception:
            pass


app = FastAPI(
    title="Complain Solver API",
    version="0.1.0",
    description="Agentic AI Grievance Redressal Backend",
    lifespan=lifespan,
)

_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(drafts_router)
app.include_router(grievances_router)
app.include_router(policies_router)
app.include_router(tasks_router)
app.include_router(verification_router)
app.include_router(webhooks_router)
app.include_router(workers_router)


class LLMTestRequest(BaseModel):
    prompt: str = Field(
        default="In one concise sentence, confirm you are ready to help citizens file grievances.",
        min_length=1,
        max_length=1000,
    )
    use_cache: bool = False


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings = get_settings()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    vec_rows = _get_vector_store_count()
    return {
        "status": "ok" if db_ok else "degraded",
        "app_env": settings.app_env,
        "database_ok": db_ok,
        "vector_store_rows": vec_rows,
        "vector_store_ready": vec_rows >= 800,
        "langfuse_configured": is_langfuse_configured(settings),
        "llm_chain": [
            spec
            for spec in (settings.llm_primary, settings.llm_secondary, settings.llm_tertiary)
            if spec.strip()
        ],
    }


@app.post("/debug/llm-test")
def debug_llm_test(body: LLMTestRequest | None = None) -> dict[str, Any]:
    settings = get_settings()
    if not settings.is_dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint disabled outside dev")

    req = body or LLMTestRequest()
    manager = LLMManager(settings=settings)
    messages = [
        {"role": "system", "content": "You are a helpful civic grievance assistant. Reply concisely."},
        {"role": "user", "content": req.prompt},
    ]

    lf = get_langfuse_client(settings)
    trace_id: str | None = None
    trace_url: str | None = None

    try:
        if lf is not None:
            with lf.start_as_current_span(
                name="debug_llm_test",
                input=redact_pii({"prompt": req.prompt}),
            ):
                with lf.start_as_current_generation(
                    name="central_llm_call",
                    model=settings.llm_primary,
                    input=redact_pii(messages),
                ) as gen:
                    result = manager.generate(messages, use_cache=req.use_cache)
                    gen.update(
                        model=f"{result.provider}:{result.model}",
                        output=redact_pii(result.text),
                        usage_details={
                            "input": result.prompt_tokens,
                            "output": result.completion_tokens,
                            "total": result.total_tokens,
                        },
                        metadata={
                            "provider": result.provider,
                            "fallback_used": result.fallback_used,
                            "latency_ms": result.latency_ms,
                            "attempts": result.attempts,
                            "errors": result.errors,
                        },
                    )
                lf.update_current_trace(
                    name="debug_llm_test",
                    output=redact_pii({"answer": result.text, "provider": result.provider}),
                    tags=["debug", "phase1"],
                    public=True,
                )
                trace_id = lf.get_current_trace_id()
                trace_url = lf.get_trace_url(trace_id=trace_id)
            lf.flush()
        else:
            result = manager.generate(messages, use_cache=req.use_cache)
    except LLMExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"message": "All configured LLM providers failed", "errors": exc.errors},
        ) from exc

    return {
        "answer": result.text,
        "provider": result.provider,
        "model": result.model,
        "fallback_used": result.fallback_used,
        "attempts": result.attempts,
        "errors": result.errors,
        "cached": result.cached,
        "latency_ms": result.latency_ms,
        "tokens": {
            "prompt": result.prompt_tokens,
            "completion": result.completion_tokens,
            "total": result.total_tokens,
        },
        "langfuse_configured": lf is not None,
        "trace_id": trace_id,
        "trace_url": trace_url,
        "daily_stats": manager.get_daily_stats(),
    }
