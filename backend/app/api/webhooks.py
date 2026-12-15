"""Built-in mock webhook receiver (n8n/Zapier-compatible local target)."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

_RECENT_EVENTS: deque[dict[str, Any]] = deque(maxlen=100)


@router.post("/mock-receiver")
def receive_mock_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    record = {
        "received_at": datetime.now(timezone.utc).isoformat(),
        "event": payload.get("event", "unknown"),
        "payload": payload,
    }
    _RECENT_EVENTS.appendleft(record)
    return {"received": True, "event": record["event"], "received_at": record["received_at"]}


@router.get("/mock-receiver/events")
def list_mock_webhook_events(limit: int = 20) -> dict[str, Any]:
    return {"count": len(_RECENT_EVENTS), "events": list(_RECENT_EVENTS)[: max(1, min(limit, 100))]}
