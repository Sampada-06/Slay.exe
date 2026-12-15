"""Langfuse v3 observability wrapper with PII redaction."""

from __future__ import annotations

import logging
import re
from typing import Any

from langfuse import Langfuse

from backend.app.core.config import Settings, get_settings

logger = logging.getLogger("complain_solver.observability")

_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_OTP_RE = re.compile(r"(?i)\b(otp|passcode|pin|password|pwd|secret|token)\b(\s*[:=]\s*|\s+is\s+|\s+)([^\s,;]+)")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*")


def redact_pii(data: Any) -> Any:
    """Recursively redact raw phone numbers, OTPs, passwords, and bearer tokens before Langfuse export."""
    if isinstance(data, str):
        text = _BEARER_RE.sub("Bearer [REDACTED]", data)
        text = _OTP_RE.sub(r"\1\2[REDACTED]", text)
        text = _PHONE_RE.sub("[REDACTED_PHONE]", text)
        return text
    if isinstance(data, dict):
        redacted: dict[Any, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(secret in key_lower for secret in ("password", "otp", "secret", "api_key", "token", "mobile", "phone")):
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


def is_langfuse_configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return bool(s.langfuse_public_key.strip() and s.langfuse_secret_key.strip())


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
