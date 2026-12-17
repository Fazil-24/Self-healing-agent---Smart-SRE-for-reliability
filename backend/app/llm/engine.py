"""Reasoning engine: a tool-calling investigation agent on Groq (openai/gpt-oss-120b).

The agent receives the alert, the initial telemetry sweep and the recalled
episode, then decides for itself which MCP tools to call (logs of other
services, metrics, traces, recent changes, dependency health) until it is
confident, and finishes by calling `submit_rca`. It never executes changes:
execution stays behind the policy gate in the graph.

Without a GROQ_API_KEY, or if Groq fails mid-investigation, a deterministic
offline agent runs the same loop with scripted tool choices, so the demo
always completes. Every result says which engine produced it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field, field_validator

from app import config

log = logging.getLogger("engine")

MAX_AGENT_TURNS = 7
RATE_LIMIT_RETRIES = 4
TOOL_RESULT_CHARS = 2500


def _rate_limit_wait(exc: Exception) -> float | None:
    """Seconds to wait if exc is a Groq 429, else None."""
    text = str(exc)
    if "rate_limit" not in text and "429" not in text:
        return None
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", text)
    if not m:
        return 8.0
    return int(m.group(1) or 0) * 60 + float(m.group(2)) + 0.75

# on_thought(text, kind) where kind is "reasoning" | "narration" | "system"
ThoughtSink = Callable[[str, str], Awaitable[None]]
# on_turn(turn_number) marks the start of an agent turn
TurnSink = Callable[[int], Awaitable[None]]
# call_tool(name, args) -> result dict (goes through the MCP gateway)
ToolCaller = Callable[[str, dict], Awaitable[dict]]


class RCAResult(BaseModel):
    rca_summary: str = Field(description="One or two sentences: what broke and what the fix does.")
    root_cause: str = Field(description="The underlying cause, with the causal chain.")
    confidence_score: float = Field(ge=0, le=1, description="0 to 1.")
    risk_level: Literal["LOW", "CRITICAL"] = Field(description="LOW only if reversible, non-destructive and proven.")
    remediation_action_type: str = Field(description="kubectl, sql, redis-cli, ...")
    remediation_target: str = Field(description="The affected service name.")
    remediation_command: str = Field(description="One concrete shell command; chain with && if needed.")
    estimated_mttr: str = Field(description='Short string such as "~40s".')
    avoided_pitfalls: list[str] = Field(default_factory=list, description='"Skipped <action> - <incident id> proved <why>"')
    adapted_strategy: str | None = Field(default=None, description="How the recalled winning fix was adapted, if any.")
    evidence: list[str] = Field(default_factory=list, description="3-5 short facts from the investigation.")

    @field_validator("confidence_score", mode="before")
    @classmethod
    def _pct(cls, v: Any) -> Any:
        v = float(v)
        return v / 100 if v > 1 else v

    @field_validator("risk_level", mode="before")
    @classmethod
    def _risk(cls, v: Any) -> Any:
        return "LOW" if str(v).upper() == "LOW" else "CRITICAL"


AGENT_SYSTEM = """You are an autonomous Site Reliability Engineer agent investigating a live incident.

You are given the alert, an initial telemetry sweep of the affected service (Loki logs, Mimir metrics,
Tempo traces) and, when one exists, an episode recalled from episodic memory: a past incident with the
same symptoms, including the attempts that FAILED and the fix that WORKED.

Investigate with your tools until you can explain the root cause with evidence. Decide yourself what to
check: recent deploys or infra events, upstream dependency health, logs/metrics/traces of related services.
Be efficient: usually 1 to 4 tool calls. Before each tool call, say in one short sentence what you are
checking and why. When you are confident, call submit_rca exactly once. You cannot execute changes;
execution is decided by a separate policy gate.

Rules for submit_rca:
- Fix the root cause, not the symptom: the command must remove the condition that produces the errors.
- Never propose a remediation listed in failed_attempts (of the recalled episode or of this incident).
  For each one you skip, add an avoided_pitfalls entry: "Skipped <action> - <incident id> proved <why>".
- If an episode is provided, first confirm with your own tool results that its root cause is present now.
  Only then adapt its winning fix and explain how in adapted_strategy. If the evidence points elsewhere,
  ignore the episode and fix what the evidence shows.
- Check what changed recently and the health of dependencies: the trigger is often a recent change.
- remediation_command: one concrete shell command; remediation_target: the affected service name.
- risk_level LOW only when the fix is reversible, non-destructive and has a proven precedent; otherwise CRITICAL.
- evidence: 3 to 5 short facts you actually observed."""


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_SERVICE = {"type": "string", "description": "Service name, e.g. payment-api"}

AGENT_TOOLS = [
    _fn("loki_query_logs", "Query Loki logs for a service: error counts, top patterns, samples.",
        {"service": _SERVICE, "time_range": {"type": "string", "description": "e.g. 15m, 1h"}}, ["service"]),
    _fn("mimir_get_metrics", "Read Mimir metrics for a service. metric_name='golden_signals' returns the key set.",
        {"service": _SERVICE, "metric_name": {"type": "string"}}, ["service"]),
    _fn("tempo_get_traces", "Search Tempo traces for a service filtered by status.",
        {"service": _SERVICE, "status": {"type": "string", "enum": ["error", "ok"]}}, ["service"]),
    _fn("deploy_list_recent_changes", "Recent deploys, config edits and infra events for a service, newest first.",
        {"service": _SERVICE, "hours": {"type": "integer"}}, ["service"]),
    _fn("topology_get_dependencies", "A service's upstream dependencies and their current health.",
        {"service": _SERVICE}, ["service"]),
    {
        "type": "function",
        "function": {
            "name": "submit_rca",
            "description": "Submit the final root cause analysis and proposed remediation. Call exactly once, last.",
            "parameters": RCAResult.model_json_schema(),
        },
    },
]
INVESTIGATION_TOOLS = {t["function"]["name"] for t in AGENT_TOOLS} - {"submit_rca"}


def _context(service: str, alert: dict, highlights: dict, memory: dict | None, similarity: float, failed_now: list[dict]) -> dict:
    ctx: dict[str, Any] = {"service": service, "alert": alert, "initial_sweep": highlights, "telemetry": highlights}
    if memory:
        ctx["recalled_episode"] = {
            "incident_id": memory["incident_id"],
            "similarity": similarity,
            "title": memory.get("title"),
            "root_cause": memory.get("root_cause"),
            "failed_attempts": memory.get("failed_attempts", []),
            "winning_fix": memory.get("winning_fix"),
        }
    else:
        ctx["recalled_episode"] = None
        ctx["note"] = "NOVEL_ANOMALY: no episode above the similarity threshold; reason from first principles."
    if failed_now:
        ctx["failed_attempts_this_incident"] = failed_now
    return ctx


def _compact(result: dict) -> str:
    """Trim tool output before it goes back to the model (series and long sample lists add tokens, not signal)."""

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items() if k not in ("series", "samples", "ts", "at")}
        if isinstance(v, list):
            return [walk(x) for x in v[:5]]
        if isinstance(v, float):
            return round(v, 3)
        return v

    return json.dumps(walk(result), default=str, separators=(",", ":"))[:TOOL_RESULT_CHARS]


def _extract_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


class ReasoningEngine:
    def __init__(self) -> None:
        self.stats = {"calls": 0, "errors": 0, "last_latency_ms": None, "last_error": None}
        self._agent = None
        self._json = None
        if config.groq_enabled():
            try:
                from langchain_groq import ChatGroq

                base = ChatGroq(
                    model=config.GROQ_RCA_MODEL, temperature=0.1, api_key=config.GROQ_API_KEY, max_retries=1, timeout=60
                )
                self._agent = base.bind_tools(AGENT_TOOLS, tool_choice="auto")
                self._json = base.bind(response_format={"type": "json_object"})
            except Exception as exc:
                log.warning("Groq client unavailable: %s", exc)
                self.stats["last_error"] = str(exc)

    @property
    def online(self) -> bool:
        return self._agent is not None

    def status(self) -> dict:
        return {
            "provider": "groq" if self.online else "offline",
            "rca_model": config.GROQ_RCA_MODEL,
            "mode": "tool-calling agent",
            "online": self.online,
            **self.stats,
        }

    async def investigate(
        self, ctx: dict, on_thought: ThoughtSink, on_turn: TurnSink, call_tool: ToolCaller
    ) -> tuple[RCAResult, dict]:
        """Run the investigation loop. Returns (result, meta)."""
        t0 = time.perf_counter()
        if self._agent is not None:
            try:
                result, turns, tools_used = await self._investigate_groq(ctx, on_thought, on_turn, call_tool)
                latency = round((time.perf_counter() - t0) * 1000)
                self.stats.update(calls=self.stats["calls"] + 1, last_latency_ms=latency, last_error=None)
                return result, {"engine": "groq", "model": config.GROQ_RCA_MODEL, "latency_ms": latency, "turns": turns, "tool_calls": tools_used}
            except Exception as exc:
                log.warning("Groq investigation failed, falling back to offline agent: %s", exc)
                self.stats.update(errors=self.stats["errors"] + 1, last_error=f"{exc.__class__.__name__}: {exc}"[:300])
                await on_thought(f"\n[groq unavailable: {exc.__class__.__name__}; continuing with offline agent]\n", "system")
        result, turns, tools_used = await _investigate_offline(ctx, on_thought, on_turn, call_tool)
        return result, {
            "engine": "offline",
            "model": "heuristic-agent",
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "turns": turns,
            "tool_calls": tools_used,
            "fallback_reason": self.stats["last_error"] or "GROQ_API_KEY not set",
        }

    async def _stream_turn(self, messages: list, on_thought: ThoughtSink):
        """One model turn, streamed. Waits out Groq's tokens-per-minute limit instead of failing."""
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            ai = None
            try:
                async for chunk in self._agent.astream(messages):
                    ai = chunk if ai is None else ai + chunk
                    reasoning = chunk.additional_kwargs.get("reasoning_content")
                    if reasoning:
                        await on_thought(reasoning, "reasoning")
                    if isinstance(chunk.content, str) and chunk.content:
                        await on_thought(chunk.content, "narration")
            except Exception as exc:
                wait = _rate_limit_wait(exc)
                if wait is None or ai is not None or attempt == RATE_LIMIT_RETRIES:
                    raise
                self.stats["rate_limited"] = self.stats.get("rate_limited", 0) + 1
                await on_thought(f"\n[Groq rate limit (tokens/min): waiting {wait:.1f}s, then continuing]\n", "system")
                await asyncio.sleep(wait)
                continue
            if ai is None:
                raise RuntimeError("empty response from model")
            return ai
        raise RuntimeError("unreachable")

    async def _investigate_groq(self, ctx, on_thought, on_turn, call_tool):
        from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

        brief = {k: v for k, v in ctx.items() if k != "telemetry"}  # "telemetry" duplicates initial_sweep
        messages: list = [SystemMessage(AGENT_SYSTEM), HumanMessage(json.dumps(brief, default=str, separators=(",", ":")))]
        tools_used = 0
        for turn in range(1, MAX_AGENT_TURNS + 1):
            await on_turn(turn)
            ai = await self._stream_turn(messages, on_thought)
            messages.append(ai)

            if not ai.tool_calls:
                messages.append(HumanMessage("Continue the investigation with a tool, or call submit_rca if you are confident."))
                continue

            submitted = next((tc for tc in ai.tool_calls if tc["name"] == "submit_rca"), None)
            if submitted:
                return RCAResult.model_validate(submitted["args"]), turn, tools_used

            for tc in ai.tool_calls:
                if tc["name"] not in INVESTIGATION_TOOLS:
                    out = {"error": f"unknown tool {tc['name']}"}
                else:
                    tools_used += 1
                    try:
                        out = await call_tool(tc["name"], tc["args"])
                    except Exception as exc:
                        out = {"error": str(exc)}
                messages.append(ToolMessage(content=_compact(out), tool_call_id=tc["id"]))

        # Turn budget spent: ask for the conclusion as plain JSON.
        await on_turn(MAX_AGENT_TURNS + 1)
        await on_thought("Turn budget reached; writing the conclusion.\n", "system")
        messages.append(HumanMessage("Stop investigating. Reply only with the submit_rca arguments as one JSON object."))
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                msg = await self._json.ainvoke(messages)
                break
            except Exception as exc:
                wait = _rate_limit_wait(exc)
                if wait is None or attempt == RATE_LIMIT_RETRIES:
                    raise
                await on_thought(f"[Groq rate limit: waiting {wait:.1f}s]\n", "system")
                await asyncio.sleep(wait)
        return RCAResult.model_validate(_extract_json(msg.content)), MAX_AGENT_TURNS + 1, tools_used


async def _say(on_thought: ThoughtSink, text: str) -> None:
    for word in re.findall(r"\S+\s*", text):
        await on_thought(word, "narration")
        await asyncio.sleep(0.015)


async def _investigate_offline(ctx, on_thought, on_turn, call_tool):
    service = ctx["service"]
    mem = ctx.get("recalled_episode")
    await on_turn(1)
    if mem:
        await _say(on_thought, f"Symptoms match {mem['incident_id']} at {round(mem['similarity'] * 100)}%. Checking what changed recently before reusing its fix.\n")
    else:
        await _say(on_thought, "No precedent in memory. Starting with recent changes to find what triggered this.\n")
    changes = await call_tool("deploy_list_recent_changes", {"service": service, "hours": 24})
    await on_turn(2)
    latest = (changes.get("changes") or [{}])[0]
    if latest:
        await _say(on_thought, f"Latest change: {latest.get('ref')} {latest.get('minutes_ago')}m before onset ({latest.get('summary', '')[:90]}). Checking dependency health.\n")
    deps = await call_tool("topology_get_dependencies", {"service": service})
    await on_turn(3)
    bad = [d for d in deps.get("dependencies", []) if d["health"] != "healthy"]
    await _say(
        on_thought,
        (f"Unhealthy dependencies: {', '.join(d['service'] for d in bad)}. " if bad else "Dependencies are healthy, so the fault is local. ")
        + "Enough evidence; submitting the RCA.\n",
    )
    result = _offline_rca(ctx)
    if latest:
        result.evidence = [f"change {latest.get('ref')} {latest.get('minutes_ago')}m before onset"] + result.evidence[:4]
    return result, 3, 2


# ---- offline engine --------------------------------------------------------

_PLAYBOOK = [
    {
        "match": r"clusterdown|configepoch|split|readonly",
        "root_cause": "A network partition split the session-store Redis cluster: redis-cluster-5 was promoted on the minority side "
        "while redis-cluster-2 kept serving slots 10923-16383. Two masters now claim the same slots (configEpoch 17 vs 19), "
        "clients loop on MOVED redirects and the cluster reports CLUSTERDOWN.",
        "command": "redis-cli -h redis-cluster-5.session-store -p 6379 CLUSTER RESET SOFT && "
        "redis-cli -h redis-cluster-5.session-store -p 6379 CLUSTER REPLICATE $(redis-cli -h redis-cluster-2.session-store -p 6379 CLUSTER MYID) && "
        "redis-cli --cluster fix redis-cluster-0.session-store:6379",
        "action_type": "redis-cli",
        "mttr": "~45s",
        "summary": "Redis split-brain after partition: demote the stale master (higher configEpoch on minority side) and let cluster fix reconcile slots.",
    },
    {
        "match": r"outofmemory|oomkilled|heap",
        "root_cause": "Unbounded in-process cache growth exhausted the JVM heap, causing full-GC storms and OOMKills.",
        "command": "kubectl -n payments set env deployment/payment-api FX_RATE_CACHE_TTL=300s FX_RATE_CACHE_MAX_ENTRIES=50000",
        "action_type": "kubectl",
        "mttr": "~40s",
        "summary": "Heap exhaustion from an unbounded cache; bound the cache and roll pods gradually.",
    },
    {
        "match": r"hikari|too many clients|idle in transaction",
        "root_cause": "Database connections are pinned by sessions idle in transaction, exhausting the server's connection slots.",
        "command": "psql -h orders-db -c \"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state='idle in transaction'\"",
        "action_type": "sql",
        "mttr": "~30s",
        "summary": "Connection exhaustion from leaked transactions; terminate idle-in-transaction sessions.",
    },
]


_LIVE_PLAYBOOK = [
    {
        "match": r"heap|memoryerror|gc pause",
        "root_cause": "Release v2.15.0-fx removed the FxRateCache size bound; the cache grows without limit, filling the heap and causing GC stalls and MemoryErrors.",
        "command": "ops set-config payment-api fx_cache_max_entries=50000",
        "action_type": "config",
        "mttr": "~30s",
        "summary": "Heap exhaustion from an unbounded FX-rate cache; restore the cache size bound.",
    },
    {
        "match": r"pool exhausted|idle in transaction",
        "root_cause": "The nightly-reconcile job opens transactions and never commits, pinning DB connections until the pool is exhausted.",
        "command": "ops set-config payment-api reconcile_job_enabled=false && ops db terminate-idle payment-api",
        "action_type": "config",
        "mttr": "~30s",
        "summary": "Connection pool exhausted by leaked reconcile transactions; disable the job and terminate the idle sessions.",
    },
]


def _telemetry_text(ctx: dict) -> str:
    h = ctx["telemetry"]
    return " ".join(p["pattern"] for p in h.get("log_patterns", [])).lower()


def _evidence(ctx: dict) -> list[str]:
    h = ctx["telemetry"]
    ev = [f"{p['count']}x {p['level']}: {p['pattern'][:90]}" for p in h.get("log_patterns", [])[:2]]
    ev += [
        f"{a['name']} = {a['current']}{'' if a['unit'] in ('count', 'ratio', 'bool') else a['unit']} (baseline {a['baseline']})"
        for a in h.get("metric_anomalies", [])[:3]
    ]
    return ev


def _offline_rca(ctx: dict) -> RCAResult:
    service = ctx["service"]
    mem = ctx.get("recalled_episode")
    failed_now = ctx.get("failed_attempts_this_incident", [])
    if mem:
        fix = mem["winning_fix"]
        pitfalls = [
            f"Skipped '{f['action']}' - {mem['incident_id']} proved it failed: {f['reason']}"
            for f in mem.get("failed_attempts", [])
        ]
        return RCAResult(
            rca_summary=f"Recurrence of {mem['incident_id']} ({mem['title']}). Telemetry matches the recalled episode at "
            f"{round(mem['similarity'] * 100)}%; applying its proven fix and skipping {len(pitfalls)} known-bad remediation(s).",
            root_cause=mem["root_cause"],
            confidence_score=min(0.97, 0.6 + mem["similarity"] * 0.38),
            risk_level="LOW",
            remediation_action_type=fix.get("action_type", "kubectl"),
            remediation_target=service,
            remediation_command=fix["command"],
            estimated_mttr=f"~{fix.get('duration_sec', 40)}s",
            avoided_pitfalls=pitfalls,
            adapted_strategy=f"Re-applying '{fix['action']}' (succeeded in {fix.get('duration_sec')}s on {mem['incident_id']}) "
            f"with parameters unchanged: current error profile and saturation match the historical incident.",
            evidence=_evidence(ctx),
        )
    text = _telemetry_text(ctx)
    play = next((p for p in (_LIVE_PLAYBOOK if ctx.get("environment") else _PLAYBOOK) if re.search(p["match"], text)), None)
    if play is None:
        play = {
            "root_cause": "A recent change degraded the service; error onset correlates with the latest rollout.",
            "command": f"ops rollback {service}" if ctx.get("environment") else f"kubectl rollout undo deployment/{service}",
            "action_type": "kubectl",
            "mttr": "~60s",
            "summary": "Unclassified degradation; roll back the latest deployment.",
        }
    return RCAResult(
        rca_summary=play["summary"] + (" Previous attempt in this incident failed; trying an alternative." if failed_now else ""),
        root_cause=play["root_cause"],
        confidence_score=0.78,
        risk_level="CRITICAL",
        remediation_action_type=play["action_type"],
        remediation_target=service,
        remediation_command=play["command"],
        estimated_mttr=play["mttr"],
        avoided_pitfalls=[],
        adapted_strategy=None,
        evidence=_evidence(ctx),
    )

