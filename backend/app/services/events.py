"""In-process per-grievance agent event log & SSE pub/sub bus."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
import json
from typing import Any


class GrievanceEventBus:
    """Tracks real agent started/finished events per grievance_code for SSE streaming."""

    def __init__(self) -> None:
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    def clear(self, grievance_code: str) -> None:
        self._history.pop(grievance_code, None)

    def emit(
        self,
        grievance_code: str,
        *,
        event: str,
        agent: str,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "event": event,
            "grievance_code": grievance_code,
            "agent": agent,
            "message": message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if data:
            payload["data"] = data
        self._history[grievance_code].append(payload)

        for queue in list(self._subscribers.get(grievance_code, [])):
            try:
                queue.put_nowait(payload)
            except Exception:
                pass
        return payload

    def get_history(self, grievance_code: str) -> list[dict[str, Any]]:
        return list(self._history.get(grievance_code, []))

    def subscribe(self, grievance_code: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[grievance_code].append(q)
        return q

    def unsubscribe(self, grievance_code: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(grievance_code)
        if subs and q in subs:
            subs.remove(q)


def format_sse(payload: dict[str, Any]) -> str:
    event_name = payload.get("event", "message")
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


event_bus = GrievanceEventBus()
