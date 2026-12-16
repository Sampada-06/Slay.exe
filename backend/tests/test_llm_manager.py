from pathlib import Path
from pydantic import BaseModel, Field
import pytest

from backend.app.llm.manager import (
    AuthenticationError,
    BaseLLMProvider,
    InvalidResponseError,
    LLMCallResult,
    LLMExhaustedError,
    LLMManager,
    QuotaExceededError,
    RateLimitError,
    TransientProviderError,
    classify_http_error,
)


class FakeProvider(BaseLLMProvider):
    def __init__(self, provider_name: str, model: str, outcomes: list[Exception | str]) -> None:
        super().__init__(model=model)
        self.provider_name = provider_name
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
    ) -> LLMCallResult:
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else "default-ok"
        if isinstance(outcome, Exception):
            raise outcome
        return LLMCallResult(
            text=outcome,
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            latency_ms=12.5,
        )


def test_error_classification() -> None:
    assert isinstance(classify_http_error(401, "Invalid API key"), AuthenticationError)
    assert isinstance(classify_http_error(403, "Forbidden"), AuthenticationError)
    assert isinstance(classify_http_error(400, "API_KEY_INVALID"), AuthenticationError)
    assert isinstance(classify_http_error(429, "Quota exceeded for project"), QuotaExceededError)
    assert isinstance(classify_http_error(429, "Too many requests, slow down"), RateLimitError)
    assert isinstance(classify_http_error(503, "Service unavailable"), TransientProviderError)


def test_retry_succeeds_on_transient_and_rate_limit(tmp_path: Path) -> None:
    primary = FakeProvider(
        "gemini",
        "gemini-2.5-flash",
        [RateLimitError("429 temp"), TransientProviderError("503 temp"), "recovered answer"],
    )
    mgr = LLMManager(
        providers=[primary],
        max_retries=2,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    res = mgr.generate([{"role": "user", "content": "hello"}])
    assert res.text == "recovered answer"
    assert res.provider == "gemini"
    assert res.fallback_used is False
    assert primary.calls == 3


def test_auth_error_triggers_immediate_fallback_without_retries(tmp_path: Path) -> None:
    primary = FakeProvider("gemini", "gemini-2.5-flash", [AuthenticationError("bad key")])
    secondary = FakeProvider("groq", "llama-3.3-70b-versatile", ["answer from secondary"])
    mgr = LLMManager(
        providers=[primary, secondary],
        max_retries=3,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    res = mgr.generate([{"role": "user", "content": "test fallback"}])
    assert res.text == "answer from secondary"
    assert res.provider == "groq"
    assert res.fallback_used is True
    assert primary.calls == 1  # no wasted retries on invalid key
    assert secondary.calls == 1


def test_retry_exhaustion_falls_back_to_next_provider(tmp_path: Path) -> None:
    primary = FakeProvider(
        "gemini",
        "gemini-2.5-flash",
        [RateLimitError("429"), RateLimitError("429"), RateLimitError("429")],
    )
    secondary = FakeProvider("groq", "llama-3.3-70b-versatile", ["secondary ok"])
    mgr = LLMManager(
        providers=[primary, secondary],
        max_retries=2,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    res = mgr.generate([{"role": "user", "content": "test"}])
    assert res.provider == "groq"
    assert res.fallback_used is True
    assert primary.calls == 3
    assert secondary.calls == 1


def test_all_providers_fail_raises_exhausted(tmp_path: Path) -> None:
    p1 = FakeProvider("gemini", "m1", [QuotaExceededError("quota")])
    p2 = FakeProvider("groq", "m2", [AuthenticationError("bad key")])
    mgr = LLMManager(
        providers=[p1, p2],
        max_retries=1,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    with pytest.raises(LLMExhaustedError) as exc_info:
        mgr.generate([{"role": "user", "content": "fail"}])
    assert len(exc_info.value.errors) == 2


def test_disk_cache_and_daily_counters(tmp_path: Path) -> None:
    primary = FakeProvider("gemini", "gemini-2.5-flash", ["cached reply", "should not be called"])
    mgr = LLMManager(
        providers=[primary],
        max_retries=0,
        backoff_base_seconds=0.0,
        cache_enabled=True,
        cache_dir=tmp_path,
    )
    msgs = [{"role": "user", "content": "same prompt"}]
    first = mgr.generate(msgs)
    second = mgr.generate(msgs)

    assert first.cached is False
    assert second.cached is True
    assert second.text == "cached reply"
    assert primary.calls == 1

    stats = mgr.get_daily_stats()
    assert stats["calls"] == 1
    assert stats["cache_hits"] == 1
    assert stats["total_tokens"] == 15


class SampleDraft(BaseModel):
    category: str
    urgency: str = Field(..., pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")


def test_structured_output_repair_retry(tmp_path: Path) -> None:
    primary = FakeProvider(
        "gemini",
        "gemini-2.5-flash",
        [
            "not valid json at all",
            '{"category": "Roads and Infrastructure", "urgency": "HIGH"}',
        ],
    )
    mgr = LLMManager(
        providers=[primary],
        max_retries=0,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    parsed, res = mgr.generate_structured([{"role": "user", "content": "pothole"}], SampleDraft)
    assert parsed.category == "Roads and Infrastructure"
    assert parsed.urgency == "HIGH"
    assert primary.calls == 2


def test_structured_output_fails_after_repair_retry(tmp_path: Path) -> None:
    primary = FakeProvider("gemini", "gemini-2.5-flash", ["bad1", "bad2"])
    mgr = LLMManager(
        providers=[primary],
        max_retries=0,
        backoff_base_seconds=0.0,
        cache_enabled=False,
        cache_dir=tmp_path,
    )
    with pytest.raises(InvalidResponseError):
        mgr.generate_structured([{"role": "user", "content": "pothole"}], SampleDraft)
    assert primary.calls == 2


def test_unconfigured_providers_silently_skipped_and_deprecated_groq_remapped(tmp_path: Path) -> None:
    from backend.app.core.config import Settings

    s = Settings(
        llm_primary="gemini:gemini-2.5-flash",
        llm_secondary="groq:llama-3.3-70b-versatile",
        llm_tertiary="openrouter:google/gemini-2.0-flash-001",
        gemini_api_key="fake-g",
        groq_api_key="fake-q",
        openrouter_api_key="",  # unconfigured -> must be skipped silently
    )
    mgr = LLMManager(settings=s, cache_enabled=False, cache_dir=tmp_path)
    assert [(p.provider_name, p.model) for p in mgr.providers] == [
        ("gemini", "gemini-2.5-flash"),
        ("groq", "openai/gpt-oss-20b"),
    ]

