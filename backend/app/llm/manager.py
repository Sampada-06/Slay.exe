"""Central LLM Manager: provider adapters, retry/backoff, fallback, caching, counters, structured output."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.app.core.config import Settings, get_settings

logger = logging.getLogger("complain_solver.llm")

TModel = TypeVar("TModel", bound=BaseModel)

# Process-wide daily counters & recent fallback events for Admin AI Monitoring
_GLOBAL_DAILY_USAGE: dict[str, dict[str, int]] = defaultdict(
    lambda: {
        "calls": 0,
        "cache_hits": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "fallbacks": 0,
    }
)
_GLOBAL_FALLBACK_EVENTS: list[dict[str, Any]] = []
_MAX_FALLBACK_EVENTS = 50


def get_global_llm_monitoring_stats(day: str | None = None) -> dict[str, Any]:
    """Return today's aggregated LLM call/token counters and recent provider fallback events."""
    key = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {
        "date": key,
        "usage": dict(_GLOBAL_DAILY_USAGE[key]),
        "fallback_events": list(reversed(_GLOBAL_FALLBACK_EVENTS[-20:])),
    }


class LLMError(Exception):
    """Base exception for LLM provider failures."""


class AuthenticationError(LLMError):
    """Invalid or missing API key (non-retryable; immediately triggers fallback)."""


class QuotaExceededError(LLMError):
    """Account/project quota exhausted (non-retryable; immediately triggers fallback)."""


class RateLimitError(LLMError):
    """Temporary HTTP 429 rate limit (retryable with backoff, then fallback)."""


class TransientProviderError(LLMError):
    """Timeout, network, or 5xx error (retryable with backoff, then fallback)."""


class InvalidResponseError(LLMError):
    """Provider returned malformed payload or failed structured validation."""


class LLMExhaustedError(LLMError):
    """All configured providers failed."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


@dataclass
class LLMCallResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    cached: bool = False
    fallback_used: bool = False
    attempts: int = 1
    errors: list[str] = field(default_factory=list)


def classify_http_error(status_code: int, body_text: str) -> LLMError:
    lower = body_text.lower()
    if status_code in (401, 403) or "api key not valid" in lower or "invalid api key" in lower or "invalid_api_key" in lower:
        return AuthenticationError(f"HTTP {status_code}: authentication/key error")
    if status_code == 400 and ("api_key_invalid" in lower or "api key" in lower):
        return AuthenticationError(f"HTTP {status_code}: invalid API key")
    if status_code == 429:
        if "quota" in lower or "billing" in lower or "insufficient_quota" in lower:
            return QuotaExceededError(f"HTTP 429: quota exceeded ({body_text[:200]})")
        return RateLimitError(f"HTTP 429: rate limited ({body_text[:200]})")
    if status_code in (408, 500, 502, 503, 504):
        return TransientProviderError(f"HTTP {status_code}: transient provider error")
    return LLMError(f"HTTP {status_code}: {body_text[:200]}")


class BaseLLMProvider(ABC):
    provider_name: str

    def __init__(self, model: str, timeout: float = 30.0) -> None:
        self.model = model
        self.timeout = timeout

    @abstractmethod
    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        raise NotImplementedError


class GeminiProvider(BaseLLMProvider):
    provider_name = "gemini"

    def __init__(self, model: str, api_key: str, timeout: float = 30.0) -> None:
        super().__init__(model=model, timeout=timeout)
        self.api_key = api_key

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        if not self.api_key:
            raise AuthenticationError("GEMINI_API_KEY is not configured")

        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_parts.append({"text": content})
            else:
                gemini_role = "model" if role == "assistant" else "user"
                contents.append({"role": gemini_role, "parts": [{"text": content}]})

        gen_config: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            gen_config["responseMimeType"] = "application/json"
        if thinking_budget is not None:
            gen_config["thinkingConfig"] = {"thinkingBudget": thinking_budget}

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": gen_config,
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, params={"key": self.api_key}, json=payload)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise TransientProviderError(f"Gemini network/timeout error: {exc}") from exc

        latency_ms = (time.perf_counter() - start) * 1000.0
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        data = resp.json()
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise InvalidResponseError(f"Unexpected Gemini response structure: {data}") from exc

        usage = data.get("usageMetadata") or {}
        prompt_tokens = int(usage.get("promptTokenCount", 0))
        completion_tokens = int(usage.get("candidatesTokenCount", 0))
        total_tokens = int(usage.get("totalTokenCount", prompt_tokens + completion_tokens))
        return LLMCallResult(
            text=text,
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=round(latency_ms, 2),
        )


class OpenAICompatibleProvider(BaseLLMProvider):
    def __init__(
        self,
        provider_name: str,
        base_url: str,
        model: str,
        api_key: str,
        timeout: float = 30.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(model=model, timeout=timeout)
        self.provider_name = provider_name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_headers = extra_headers or {}

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        if not self.api_key:
            raise AuthenticationError(f"{self.provider_name.upper()}_API_KEY is not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{self.base_url}/chat/completions"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise TransientProviderError(f"{self.provider_name} network/timeout error: {exc}") from exc

        latency_ms = (time.perf_counter() - start) * 1000.0
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        data = resp.json()
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise InvalidResponseError(f"Unexpected {self.provider_name} response: {data}") from exc

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        total_tokens = int(usage.get("total_tokens", prompt_tokens + completion_tokens))
        return LLMCallResult(
            text=text,
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=round(latency_ms, 2),
        )


class OllamaProvider(BaseLLMProvider):
    provider_name = "ollama"

    def __init__(self, model: str, base_url: str, timeout: float = 30.0) -> None:
        super().__init__(model=model, timeout=timeout)
        self.base_url = base_url.rstrip("/")

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if json_mode:
            payload["format"] = "json"

        url = f"{self.base_url}/api/chat"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise TransientProviderError(f"Ollama network/timeout error: {exc}") from exc

        latency_ms = (time.perf_counter() - start) * 1000.0
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        data = resp.json()
        try:
            text = data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise InvalidResponseError(f"Unexpected Ollama response: {data}") from exc

        prompt_tokens = int(data.get("prompt_eval_count", 0))
        completion_tokens = int(data.get("eval_count", 0))
        return LLMCallResult(
            text=text,
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            latency_ms=round(latency_ms, 2),
        )


DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
_DEPRECATED_GROQ_MODELS = {"llama-3.3-70b-versatile", "llama3-70b-8192", "llama3-8b-8192"}


def parse_provider_spec(spec: str, settings: Settings) -> BaseLLMProvider | None:
    spec = spec.strip()
    if not spec:
        return None
    if ":" in spec:
        provider, model = spec.split(":", 1)
    else:
        provider, model = spec, ""
    provider = provider.strip().lower()
    model = model.strip()

    if provider == "gemini":
        if not settings.gemini_api_key.strip():
            return None  # Silently skip unconfigured provider
        return GeminiProvider(
            model=model or "gemini-2.5-flash",
            api_key=settings.gemini_api_key,
            timeout=settings.llm_timeout_seconds,
        )
    if provider == "groq":
        if not settings.groq_api_key.strip():
            return None  # Silently skip unconfigured provider
        if not model or model in _DEPRECATED_GROQ_MODELS:
            if model in _DEPRECATED_GROQ_MODELS:
                logger.info(
                    "groq_deprecated_model_remapped from=%s to=%s", model, DEFAULT_GROQ_MODEL
                )
            model = DEFAULT_GROQ_MODEL
        return OpenAICompatibleProvider(
            provider_name="groq",
            base_url="https://api.groq.com/openai/v1",
            model=model,
            api_key=settings.groq_api_key,
            timeout=settings.llm_timeout_seconds,
        )
    if provider == "openrouter":
        if not settings.openrouter_api_key.strip():
            return None  # Silently skip unconfigured provider
        return OpenAICompatibleProvider(
            provider_name="openrouter",
            base_url="https://openrouter.ai/api/v1",
            model=model or "google/gemini-2.0-flash-001",
            api_key=settings.openrouter_api_key,
            timeout=settings.llm_timeout_seconds,
            extra_headers={"HTTP-Referer": "http://localhost:8000", "X-Title": "Complain Solver"},
        )
    if provider == "ollama":
        if not settings.ollama_base_url.strip():
            return None
        return OllamaProvider(
            model=model or settings.ollama_model,
            base_url=settings.ollama_base_url,
            timeout=settings.llm_timeout_seconds,
        )
    raise ValueError(f"Unsupported LLM provider in spec: {spec!r}")


def _extract_json_block(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence_match:
        return fence_match.group(1).strip()
    return text


class LLMManager:
    """Centralized LLM router with retry/backoff, provider fallback, disk cache, counters, and Pydantic validation."""

    def __init__(
        self,
        providers: list[BaseLLMProvider] | None = None,
        *,
        settings: Settings | None = None,
        max_retries: int | None = None,
        backoff_base_seconds: float = 0.35,
        cache_enabled: bool | None = None,
        cache_dir: str | Path | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        if providers is not None:
            self.providers = providers
        else:
            self.providers = []
            for spec in (self.settings.llm_primary, self.settings.llm_secondary, self.settings.llm_tertiary):
                p = parse_provider_spec(spec, self.settings)
                if p is not None:
                    self.providers.append(p)

        self.max_retries = self.settings.llm_max_retries if max_retries is None else max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.cache_enabled = self.settings.llm_cache if cache_enabled is None else cache_enabled
        self.cache_dir = Path(cache_dir or self.settings.llm_cache_dir)
        self._daily_usage: dict[str, dict[str, int]] = defaultdict(
            lambda: {"calls": 0, "cache_hits": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        )

    def _today_key(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def get_daily_stats(self, day: str | None = None) -> dict[str, int]:
        key = day or self._today_key()
        return dict(self._daily_usage[key])

    def _cache_key(
        self,
        messages: list[dict[str, str]],
        temperature: float,
        json_mode: bool,
        schema_name: str | None = None,
    ) -> str:
        payload = {
            "messages": messages,
            "temperature": temperature,
            "json_mode": json_mode,
            "schema": schema_name,
        }
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _read_cache(self, key: str) -> LLMCallResult | None:
        path = self.cache_dir / f"{key}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return LLMCallResult(
                text=data["text"],
                provider=data["provider"],
                model=data["model"],
                prompt_tokens=data.get("prompt_tokens", 0),
                completion_tokens=data.get("completion_tokens", 0),
                total_tokens=data.get("total_tokens", 0),
                latency_ms=0.0,
                cached=True,
            )
        except Exception:
            return None

    def _write_cache(self, key: str, result: LLMCallResult) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / f"{key}.json"
        data = {
            "text": result.text,
            "provider": result.provider,
            "model": result.model,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_tokens": result.total_tokens,
        }
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        use_cache: bool | None = None,
        schema_name: str | None = None,
        thinking_budget: int | None = None,
    ) -> LLMCallResult:
        should_cache = self.cache_enabled if use_cache is None else use_cache
        cache_key = self._cache_key(messages, temperature, json_mode, schema_name=schema_name)
        day_key = self._today_key()
        day_stats = self._daily_usage[day_key]
        global_stats = _GLOBAL_DAILY_USAGE[day_key]

        if should_cache:
            cached = self._read_cache(cache_key)
            if cached is not None:
                day_stats["cache_hits"] += 1
                global_stats["cache_hits"] += 1
                logger.info(
                    "llm_call cached=True provider=%s model=%s",
                    cached.provider,
                    cached.model,
                )
                return cached

        if not self.providers:
            raise LLMExhaustedError("No LLM providers configured")

        errors: list[str] = []
        total_attempts = 0

        for idx, provider in enumerate(self.providers):
            for attempt in range(self.max_retries + 1):
                total_attempts += 1
                try:
                    kwargs: dict[str, Any] = {"temperature": temperature, "json_mode": json_mode}
                    if thinking_budget is not None:
                        kwargs["thinking_budget"] = thinking_budget
                    result = provider.generate(messages, **kwargs)
                    result.fallback_used = idx > 0
                    result.attempts = total_attempts
                    result.errors = list(errors)

                    day_stats["calls"] += 1
                    day_stats["prompt_tokens"] += result.prompt_tokens
                    day_stats["completion_tokens"] += result.completion_tokens
                    day_stats["total_tokens"] += result.total_tokens

                    global_stats["calls"] += 1
                    global_stats["prompt_tokens"] += result.prompt_tokens
                    global_stats["completion_tokens"] += result.completion_tokens
                    global_stats["total_tokens"] += result.total_tokens
                    if result.fallback_used:
                        global_stats["fallbacks"] += 1
                        _GLOBAL_FALLBACK_EVENTS.append(
                            {
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "resolved_provider": result.provider,
                                "resolved_model": result.model,
                                "attempts": result.attempts,
                                "latency_ms": round(result.latency_ms, 1),
                                "prior_errors": list(errors[-3:]),
                            }
                        )
                        if len(_GLOBAL_FALLBACK_EVENTS) > _MAX_FALLBACK_EVENTS:
                            del _GLOBAL_FALLBACK_EVENTS[:-_MAX_FALLBACK_EVENTS]

                    logger.info(
                        "llm_call provider=%s model=%s tokens=%d latency_ms=%.2f fallback=%s attempts=%d",
                        result.provider,
                        result.model,
                        result.total_tokens,
                        result.latency_ms,
                        result.fallback_used,
                        result.attempts,
                    )
                    if should_cache:
                        self._write_cache(cache_key, result)
                    return result
                except (AuthenticationError, QuotaExceededError) as exc:
                    msg = f"{provider.provider_name}:{provider.model} -> {type(exc).__name__}: {exc}"
                    errors.append(msg)
                    logger.warning("llm_non_retryable_error %s", msg)
                    break  # immediately fall back to next provider
                except (RateLimitError, TransientProviderError) as exc:
                    msg = f"{provider.provider_name}:{provider.model} (attempt {attempt + 1}) -> {type(exc).__name__}: {exc}"
                    errors.append(msg)
                    logger.warning("llm_retryable_error %s", msg)
                    if attempt < self.max_retries:
                        sleep_s = self.backoff_base_seconds * (2**attempt)
                        if sleep_s > 0:
                            time.sleep(sleep_s)
                    else:
                        break
                except LLMError as exc:
                    msg = f"{provider.provider_name}:{provider.model} -> {type(exc).__name__}: {exc}"
                    errors.append(msg)
                    logger.warning("llm_provider_error %s", msg)
                    break

        raise LLMExhaustedError(
            f"All {len(self.providers)} LLM provider(s) failed: {' | '.join(errors)}",
            errors=errors,
        )

    def generate_structured(
        self,
        messages: list[dict[str, str]],
        response_model: type[TModel],
        *,
        temperature: float = 0.1,
        use_cache: bool | None = None,
        thinking_budget: int | None = None,
    ) -> tuple[TModel, LLMCallResult]:
        """Generate JSON validated against a Pydantic model with one automatic repair retry."""
        schema_json = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
        system_instruction = {
            "role": "system",
            "content": (
                "Respond ONLY with valid JSON matching this JSON Schema (no prose, no markdown fences):\n"
                f"{schema_json}"
            ),
        }
        augmented_messages = [system_instruction, *messages]
        result = self.generate(
            augmented_messages,
            temperature=temperature,
            json_mode=True,
            use_cache=use_cache,
            schema_name=response_model.__name__,
            thinking_budget=thinking_budget,
        )

        try:
            parsed = response_model.model_validate_json(_extract_json_block(result.text))
            return parsed, result
        except (ValidationError, ValueError) as first_err:
            logger.warning("llm_structured_validation_failed model=%s err=%s", response_model.__name__, first_err)
            repair_messages = [
                *augmented_messages,
                {"role": "assistant", "content": result.text},
                {
                    "role": "user",
                    "content": (
                        f"Your previous JSON failed validation with error:\n{first_err}\n"
                        "Return ONLY the corrected valid JSON matching the schema."
                    ),
                },
            ]
            repair_result = self.generate(
                repair_messages,
                temperature=0.0,
                json_mode=True,
                use_cache=False,
                schema_name=f"{response_model.__name__}_repair",
                thinking_budget=thinking_budget,
            )
            try:
                parsed = response_model.model_validate_json(_extract_json_block(repair_result.text))
                return parsed, repair_result
            except (ValidationError, ValueError) as second_err:
                raise InvalidResponseError(
                    f"Structured output failed validation after repair retry: {second_err}"
                ) from second_err
