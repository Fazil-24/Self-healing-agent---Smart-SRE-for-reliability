"""In-process event bus that fans agent events out to SSE subscribers."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections import deque
from typing import Any


class EventBus:
    def __init__(self, history: int = 2000) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._history: deque[dict] = deque(maxlen=history)
        self._ids = itertools.count(1)
        self.latest_incident: str | None = None
        self._latest: list[dict] = []  # every event of the latest incident, for replay (history alone can overflow)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    async def emit(self, type_: str, data: dict[str, Any] | None = None, incident_id: str | None = None) -> dict:
        if type_ == "incident_started" and incident_id:
            self.latest_incident = incident_id
            self._latest = []
        evt = {
            "id": next(self._ids),
            "type": type_,
            "incident_id": incident_id,
            "ts": time.time(),
            "data": data or {},
        }
        self._history.append(evt)
        if incident_id and incident_id == self.latest_incident:
            self._latest.append(evt)
        for q in list(self._subs):
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                pass
        return evt

    def replay(self) -> list[dict]:
        """Events of the latest incident, so a refreshed browser restores its view."""
        return list(self._latest)


bus = EventBus()
