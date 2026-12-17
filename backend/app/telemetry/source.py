"""Which telemetry backend the MCP tools talk to: the simulator or the live LGTM stack."""

from __future__ import annotations

import inspect
from typing import Any

from app.telemetry.cluster import cluster
from app.telemetry.live import LiveStack


class DataSource:
    def __init__(self) -> None:
        self.mode = "simulated"
        self.live = LiveStack()

    @property
    def backend(self):
        return self.live if self.mode == "live" else cluster

    async def call(self, method: str, *args: Any) -> Any:
        result = getattr(self.backend, method)(*args)
        return await result if inspect.isawaitable(result) else result


source = DataSource()
