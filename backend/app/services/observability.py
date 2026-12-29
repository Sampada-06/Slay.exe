"""Langfuse v3 observability wrapper with strict PII redaction."""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any

import httpx
from langfuse import Langfuse

from backend.app.core.config import Settings, get_settings

logger = logging.getLogger("complain_solver.observability")

_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_OTP_RE = re.compile(r"(?i)\b(otp|passcode|pin|password|pwd|secret|token)\b(\s*[:=]\s*|\s+is\s+|\s+)([^\s,;]+)")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*")
_USER_REF_RE = re.compile(r"(?i)\b(?:citizen_user|user)\s*:\s*\d+\b")

_SENSITIVE_KEY_EXACT = {
    "user_id",
    "citizen_id",
    "user_name",
    "username",
    "full_name",
    "citizen_name",
    "mobile",
    "phone",
    "phone_number",
    "email",
    "password",
    "otp",
    "secret",
    "api_key",
    "token",
}


def redact_pii(data: Any) -> Any:
    """Recursively redact phone numbers, emails, user IDs, user names, OTPs, passwords, and tokens."""
    if isinstance(data, str):
        text = _BEARER_RE.sub("Bearer [REDACTED]", data)
        text = _OTP_RE.sub(r"\1\2[REDACTED]", text)
        text = _AADHAAR_RE.sub("[REDACTED_ID]", text)
        text = _PHONE_RE.sub("[REDACTED_PHONE]", text)
        text = _PAN_RE.sub("[REDACTED_PAN]", text)
        text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
        text = _USER_REF_RE.sub("[REDACTED_USER]", text)
        return text
    if isinstance(data, dict):
        redacted: dict[Any, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if key_lower in _SENSITIVE_KEY_EXACT or any(
                s in key_lower for s in ("password", "otp", "secret", "api_key", "token", "mobile", "phone")
            ):
                redacted[k] = "[REDACTED]"
            else:
                redacted[k] = redact_pii(v)
        return redacted
    if isinstance(data, list):
        return [redact_pii(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_pii(item) for item in data)
    return data


_langfuse_client: Langfuse | None = None
_cached_project_id: str | None = None


def is_langfuse_configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return bool(s.langfuse_public_key.strip() and s.langfuse_secret_key.strip())


def _resolve_langfuse_project_id(s: Settings) -> str | None:
    global _cached_project_id
    if s.langfuse_project_id.strip():
        return s.langfuse_project_id.strip()
    if _cached_project_id:
        return _cached_project_id

    cache_file = Path(s.llm_cache_dir) / "langfuse_project_id.txt"
    if cache_file.exists():
        val = cache_file.read_text(encoding="utf-8").strip()
        if val:
            _cached_project_id = val
            return val

    host = (s.langfuse_host.strip() or "https://cloud.langfuse.com").rstrip("/")
    try:
        resp = httpx.get(
            f"{host}/api/public/projects",
            auth=(s.langfuse_public_key.strip(), s.langfuse_secret_key.strip()),
            timeout=15.0,
        )
        if resp.status_code == 200:
            data = resp.json().get("data") or []
            if data and data[0].get("id"):
                _cached_project_id = str(data[0]["id"])
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(_cached_project_id, encoding="utf-8")
                return _cached_project_id
    except Exception as exc:
        logger.warning("langfuse_project_id_lookup_failed err=%s", exc)
    return None


def build_project_url(settings: Settings | None = None) -> str | None:
    """Build a clickable Langfuse Cloud project URL for the Admin AI Monitoring panel."""
    s = settings or get_settings()
    if not is_langfuse_configured(s):
        return None
    host = (s.langfuse_host.strip() or "https://cloud.langfuse.com").rstrip("/")
    project_id = _resolve_langfuse_project_id(s)
    if project_id:
        return f"{host}/project/{project_id}"
    return host


def build_trace_url(trace_id: str | None, settings: Settings | None = None) -> str | None:
    """Build a clickable Langfuse Cloud trace URL from trace_id using cached project_id (never 404s)."""
    if not trace_id:
        return None
    s = settings or get_settings()
    if not is_langfuse_configured(s):
        return None
    host = (s.langfuse_host.strip() or "https://cloud.langfuse.com").rstrip("/")
    project_id = _resolve_langfuse_project_id(s)
    if project_id:
        return f"{host}/project/{project_id}/traces/{trace_id}"
    return host


def get_langfuse_client(settings: Settings | None = None) -> Langfuse | None:
    """Return a singleton Langfuse v3 client if keys are configured, else None."""
    global _langfuse_client
    s = settings or get_settings()
    if not is_langfuse_configured(s):
        return None
    if _langfuse_client is None:
        _langfuse_client = Langfuse(
            public_key=s.langfuse_public_key.strip(),
            secret_key=s.langfuse_secret_key.strip(),
            host=s.langfuse_host.strip() or "https://cloud.langfuse.com",
            environment=s.app_env,
            mask=redact_pii,
        )
    return _langfuse_client


def reset_langfuse_client() -> None:
    global _langfuse_client
    if _langfuse_client is not None:
        try:
            _langfuse_client.flush()
        except Exception:
            pass
    _langfuse_client = None
