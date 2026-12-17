"""LGTM MCP server: standard tools over Loki, Mimir, Tempo, Grafana and the infra executor.

Each tool dispatches to the active data source: the built-in simulator, or the
real LGTM stack (Prometheus, Loki, Tempo, Grafana) plus the demo service's ops
API when Live mode is on.

The FastAPI app connects to this server in-process (real MCP JSON-RPC over
memory streams). It can also run standalone over stdio so any MCP client,
such as Claude Desktop or the MCP Inspector, can use it:

    python -m app.mcp_server.server            # simulator
    AI_SRE_MODE=live python -m app.mcp_server.server
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from app.telemetry.source import source

mcp = FastMCP("lgtm-sre")


@mcp.tool()
async def loki_query_logs(service: str, time_range: str = "15m") -> dict:
    """Query Loki for a service's logs over a time range (e.g. 15m, 1h). Returns error counts, top log patterns and sample lines."""
    return await source.call("query_logs", service, time_range)


@mcp.tool()
async def mimir_get_metrics(service: str, metric_name: str = "golden_signals") -> dict:
    """Read Mimir/Prometheus metrics for a service. metric_name is one metric or 'golden_signals' for the service's key set."""
    return await source.call("get_metrics", service, metric_name)


@mcp.tool()
async def tempo_get_traces(service: str, status: str = "error") -> dict:
    """Search Tempo for a service's recent traces filtered by status (error|ok). Returns spans with durations."""
    return await source.call("get_traces", service, status)


@mcp.tool()
async def deploy_list_recent_changes(service: str, hours: int = 24) -> dict:
    """List recent deploys, config edits and infra events affecting a service, newest first."""
    return await source.call("recent_changes", service, hours)


@mcp.tool()
async def topology_get_dependencies(service: str) -> dict:
    """List a service's upstream dependencies with their current health."""
    return await source.call("dependencies", service)


@mcp.tool()
async def grafana_create_annotation(service: str, text: str, tags: list[str] | None = None) -> dict:
    """Write an annotation onto the service's Grafana dashboard."""
    return await source.call("annotate", service, text, tags or [])


@mcp.tool()
async def infra_execute_remediation(action_type: str, target: str, command: str, dry_run: bool = False) -> dict:
    """Execute (or dry-run) a remediation command against a target service. Returns status APPLIED, DRY_RUN_OK, FAILED, BLOCKED or NOOP."""
    return await source.call("remediate", action_type, target, command, dry_run)


if __name__ == "__main__":
    source.mode = os.getenv("AI_SRE_MODE", "simulated")
    mcp.run()
