"""MCP client gateway used by the agent.

Holds one long-lived MCP ClientSession connected to the LGTM server over
in-memory streams, so every tool call is a real JSON-RPC `tools/call`. Each
call is mirrored to the UI as a `tool_call` event with request, response and
latency.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from contextlib import AsyncExitStack
from typing import Any

from app.events import bus

log = logging.getLogger("mcp-gateway")

SERVER_OF = {
    "loki_query_logs": "Loki",
    "mimir_get_metrics": "Mimir",
    "tempo_get_traces": "Tempo",
    "grafana_create_annotation": "Grafana",
    "deploy_list_recent_changes": "Deploys",
    "topology_get_dependencies": "Topology",
    "infra_execute_remediation": "Infra",
}


def summarize(tool: str, p: dict) -> str:
    """One human-readable line per tool result, for the UI."""
    try:
        if tool == "loki_query_logs":
            top = p["top_patterns"][0]["pattern"] if p.get("top_patterns") else "no patterns"
            return f"{p['error_count']} errors · top: {top[:70]}"
        if tool == "mimir_get_metrics":
            bad = [k for k, v in p["metrics"].items() if v.get("anomalous")]
            return f"{len(bad)} anomalous: {', '.join(bad[:3])}" if bad else "all metrics at baseline"
        if tool == "tempo_get_traces":
            t = p.get("traces", [])
            return f"{len(t)} error traces · {t[0]['root_span']}" if t else "no error traces"
        if tool == "deploy_list_recent_changes":
            c = p.get("changes", [])
            return f"{len(c)} changes · latest: {c[0]['ref']} ({c[0]['minutes_ago']}m ago)" if c else "no recent changes"
        if tool == "topology_get_dependencies":
            d = p.get("dependencies", [])
            bad = [x["service"] for x in d if x["health"] != "healthy"]
            return f"{len(d)} deps · unhealthy: {', '.join(bad)}" if bad else f"{len(d)} deps, all healthy"
        if tool == "infra_execute_remediation":
            return f"{p['status']}{' (dry run)' if p.get('dry_run') else ''}"
        if tool == "grafana_create_annotation":
            return f"annotation #{p['id']} on {p['dashboard']}"
    except (KeyError, IndexError, TypeError):
        pass
    return "ok"


class MCPGateway:
    def __init__(self) -> None:
        self._stack: AsyncExitStack | None = None
        self._session = None
        self._ids = itertools.count(1)
        self.tools: list[str] = []
        self.mode = "disconnected"
        self.stats: dict[str, dict[str, Any]] = {
            name: {"calls": 0, "errors": 0, "last_latency_ms": None} for name in SERVER_OF.values()
        }

    async def start(self) -> None:
        from app.mcp_server.server import mcp

        try:
            from mcp.shared.memory import create_connected_server_and_client_session

            self._stack = AsyncExitStack()
            self._session = await self._stack.enter_async_context(
                create_connected_server_and_client_session(mcp._mcp_server)
            )
            listed = await self._session.list_tools()
            self.tools = [t.name for t in listed.tools]
            self.mode = "mcp-jsonrpc"
            log.info("MCP session up, tools: %s", self.tools)
        except Exception as exc:  # fall back to calling tool functions directly
            log.warning("MCP in-memory session unavailable (%s); using direct tool dispatch", exc)
            self._session = None
            self.tools = list(SERVER_OF)
            self.mode = "direct"

    async def stop(self) -> None:
        if self._stack:
            try:
                await self._stack.aclose()
            except Exception:  # shutdown noise from anyio cancel scopes is harmless here
                pass

    async def _call_raw(self, tool: str, args: dict) -> dict:
        if self._session is not None:
            result = await self._session.call_tool(tool, args)
            if result.isError:
                text = " ".join(getattr(c, "text", "") for c in result.content)
                raise RuntimeError(text or "tool error")
            structured = getattr(result, "structuredContent", None)
            if isinstance(structured, dict) and structured:
                return structured.get("result", structured) if set(structured) == {"result"} else structured
            for c in result.content:
                if getattr(c, "type", None) == "text":
                    return json.loads(c.text)
            return {}
        from app.mcp_server import server

        return getattr(server, tool)(**args)

    async def call(self, tool: str, args: dict, incident_id: str | None = None, phase: str = "") -> dict:
        req_id = next(self._ids)
        server = SERVER_OF.get(tool, "MCP")
        request = {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        t0 = time.perf_counter()
        ok, payload = True, {}
        try:
            payload = await self._call_raw(tool, args)
        except Exception as exc:
            ok, payload = False, {"error": str(exc)}
        latency = round((time.perf_counter() - t0) * 1000, 1)
        st = self.stats[server] if server in self.stats else None
        if st is not None:
            st["calls"] += 1
            st["last_latency_ms"] = latency
            st["errors"] += 0 if ok else 1
        await bus.emit(
            "tool_call",
            {
                "server": server,
                "tool": tool,
                "request": request,
                "response": {"jsonrpc": "2.0", "id": req_id, "result" if ok else "error": payload},
                "latency_ms": latency,
                "ok": ok,
                "transport": self.mode,
                "phase": phase,
                "summary": summarize(tool, payload) if ok else payload.get("error", "error"),
            },
            incident_id,
        )
        if not ok:
            raise RuntimeError(f"{tool} failed: {payload.get('error')}")
        return payload

    async def gather(self, calls: list[tuple[str, dict]], incident_id: str | None = None, phase: str = "") -> list[dict]:
        return await asyncio.gather(*(self.call(t, a, incident_id, phase) for t, a in calls))


gateway = MCPGateway()
