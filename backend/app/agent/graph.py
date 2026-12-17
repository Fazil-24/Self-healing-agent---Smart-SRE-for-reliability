"""LangGraph state machine for the self-healing loop.

detect -> telemetry_sweep -> memory_lookup -> investigate (agent) -> [interrupt] execute_fix -> verify_fix
                                                   ^                                      |
                                                   +------ retry with failed attempt -----+--> encode_memory
                                                                                          +--> escalate

The graph is compiled with interrupt_before=["execute_fix"]. The runner
resumes immediately when the policy gate decided AUTO, and waits for a human
decision from the UI when it decided HITL.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from app import config
from app.events import bus
from app.llm.engine import _context
from app.mcp_client import gateway
from app.memory.signature import build_signature
from app.runtime import get_engine, get_memory
from app.telemetry.live import OPS_HELP
from app.telemetry.source import source


class AgentState(TypedDict, total=False):
    incident_id: str
    scenario: str
    alert: dict
    started_at: float
    telemetry: dict
    signature: dict
    memory_match: dict | None
    similarity: float
    nearest: dict | None
    rca: dict
    rca_meta: dict
    decision: dict
    remediation: dict
    approval: dict
    execution: dict
    verification: dict
    failed_attempts: list[dict]
    attempts: int
    outcome: str
    live: bool


async def stage(iid: str, name: str, status: str, detail: str = "", **extra: Any) -> None:
    await bus.emit("stage", {"stage": name, "status": status, "detail": detail, **extra}, iid)


async def note(iid: str, message: str, level: str = "info") -> None:
    await bus.emit("log", {"level": level, "message": message}, iid)


# ---- nodes -------------------------------------------------------------------


async def detect(state: AgentState) -> dict:
    iid, alert = state["incident_id"], state["alert"]
    await stage(iid, "detect", "active", alert["summary"])
    await note(iid, f"webhook received: {alert['alertname']} severity={alert['severity']} service={alert['service']}")
    await asyncio.sleep(0.35)
    await stage(iid, "detect", "done", alert["alertname"])
    return {"attempts": 0, "failed_attempts": []}


async def telemetry_sweep(state: AgentState) -> dict:
    iid, service = state["incident_id"], state["alert"]["service"]
    await stage(iid, "telemetry", "active", "querying Loki, Mimir and Tempo in parallel")
    logs, metrics, traces = await gateway.gather(
        [
            ("loki_query_logs", {"service": service, "time_range": "15m"}),
            ("mimir_get_metrics", {"service": service, "metric_name": "golden_signals"}),
            ("tempo_get_traces", {"service": service, "status": "error"}),
        ],
        iid,
        phase="sweep",
    )
    signature = build_signature(service, logs, metrics, traces, alert=state["alert"]["alertname"] if state.get("live") else None)
    await bus.emit("telemetry", {"signature": signature, "metrics": metrics["metrics"]}, iid)
    await stage(iid, "telemetry", "done", f"{logs['error_count']} errors, {len(signature['highlights']['metric_anomalies'])} anomalous metrics")
    return {"telemetry": {"logs": logs, "metrics": metrics, "traces": traces}, "signature": signature}


async def memory_lookup(state: AgentState) -> dict:
    iid = state["incident_id"]
    await stage(iid, "memory", "active", "embedding symptom signature (all-MiniLM-L6-v2)")
    t0 = time.perf_counter()
    results = await get_memory().search(state["signature"]["text"], k=3)
    query_ms = round((time.perf_counter() - t0) * 1000, 1)
    if state.get("live"):
        # Live: a memory only counts if the same alert rule fired. Text similarity alone confuses
        # different failures of one service (same template, same root span).
        alertname = state["alert"]["alertname"]
        results = [(e, s) for e, s in results if e.get("alertname") == alertname]
    top, sim = results[0] if results else (None, 0.0)
    matched = top is not None and sim >= config.MATCH_THRESHOLD
    await asyncio.sleep(0.4)  # let the UI scan animation breathe
    await bus.emit(
        "memory_result",
        {
            "novel": not matched,
            "similarity": sim if matched else 0.0,
            "nearest_similarity": sim,
            "threshold": config.MATCH_THRESHOLD,
            "episode": top if matched else None,
            "nearest": top,
            "candidates": [{"incident_id": e["incident_id"], "title": e.get("title"), "similarity": s} for e, s in results],
            "query_ms": query_ms,
        },
        iid,
    )
    detail = f"{round(sim * 100)}% match with {top['incident_id']}" if matched else "NOVEL_ANOMALY (0% match)"
    await stage(iid, "memory", "done", detail, matched=matched)
    return {"memory_match": top if matched else None, "similarity": sim if matched else 0.0, "nearest": top}


_DANGEROUS = re.compile(
    r"flushall|flushdb|drop\s+(table|database)|delete\s+(namespace|ns|pvc)|rm\s+-rf|truncate\s+table|cluster\s+reset\s+hard|--force\b",
    re.I,
)


def apply_policy(rca: dict, match: dict | None, sim: float, failed_now: list[dict]) -> dict:
    risk, conf, notes = rca["risk_level"], float(rca["confidence_score"]), []
    notes.append(f"Model assessment: risk {risk}, confidence {round(conf * 100)}%.")
    if match is None:
        if risk != "CRITICAL":
            notes.append("Novel incident with no precedent: escalated to CRITICAL.")
        risk, conf = "CRITICAL", min(conf, 0.85)
    elif match.get("requires_approval"):
        risk = "CRITICAL"
        notes.append(f"{match['incident_id']} carries an approval policy: {match.get('approval_policy') or 'human sign-off required'}")
    elif sim >= config.TRUSTED_PRECEDENT_THRESHOLD and not failed_now:
        if risk == "CRITICAL":
            notes.append(f"Precedent trust: the same fix was verified on {match['incident_id']}; downgraded to LOW.")
        risk = "LOW"
        if conf < sim:
            notes.append(f"Confidence calibrated to memory match ({round(sim * 100)}%).")
            conf = sim
    elif sim < config.TRUSTED_PRECEDENT_THRESHOLD:
        # A partial match is a hint, not a precedent: the symptoms only resemble a past incident.
        if risk != "CRITICAL":
            notes.append(
                f"Only a partial match with {match['incident_id']} ({round(sim * 100)}% < {round(config.TRUSTED_PRECEDENT_THRESHOLD * 100)}%): "
                "not a trusted precedent, escalated to CRITICAL."
            )
        risk = "CRITICAL"
    if failed_now:
        risk = "CRITICAL"
        notes.append(f"{len(failed_now)} attempt(s) already failed in this incident: human approval required.")
    if _DANGEROUS.search(rca["remediation_command"]):
        risk = "CRITICAL"
        notes.append("Command matches the destructive-operation guardrail.")
    auto = risk == "LOW" and conf >= config.AUTO_APPROVE_CONFIDENCE
    notes.append(
        "AUTO-APPROVED: LOW risk and confidence >= 90%." if auto else "Paused for human approval (interrupt_before=execute_fix)."
    )
    return {"mode": "auto" if auto else "hitl", "risk_level": risk, "confidence": round(conf, 3), "notes": notes}


async def investigate(state: AgentState) -> dict:
    iid, service = state["incident_id"], state["alert"]["service"]
    engine = get_engine()
    failed_now = state.get("failed_attempts", [])
    retry = bool(failed_now)
    attempt = state.get("attempts", 0) + 1
    await stage(iid, "investigate", "active", "re-investigating after a failed fix" if retry else "agent is choosing what to check", retry=retry)

    match = state.get("memory_match")
    if match:
        match = {**match, "similarity": state.get("similarity", 0)}
    ctx = _context(service, state["alert"], state["signature"]["highlights"], match, state.get("similarity", 0), failed_now)
    if state.get("live"):
        ctx["environment"] = OPS_HELP

    async def on_thought(text: str, kind: str) -> None:
        await bus.emit("thought", {"text": text, "kind": kind, "attempt": attempt}, iid)

    async def on_turn(n: int) -> None:
        await bus.emit("agent_turn", {"turn": n, "attempt": attempt}, iid)

    async def call_tool(name: str, args: dict) -> dict:
        return await gateway.call(name, args, iid, phase="investigate")

    label = engine.status()["rca_model"] if engine.online else "offline agent"
    await note(iid, f"investigation agent started ({label}), attempt {attempt}")
    result, meta = await engine.investigate(ctx, on_thought, on_turn, call_tool)
    rca = result.model_dump()
    decision = apply_policy(rca, state.get("memory_match"), state.get("similarity", 0), failed_now)
    await stage(iid, "investigate", "done", f"{meta['tool_calls']} tool calls in {meta['turns']} turns")
    await bus.emit("rca", {"result": rca, "meta": meta, "attempt": attempt}, iid)
    await bus.emit("decision", decision, iid)
    await stage(iid, "gate", "waiting" if decision["mode"] == "hitl" else "done", decision["mode"].upper())
    return {
        "rca": rca,
        "rca_meta": meta,
        "decision": decision,
        "approval": {},
        "remediation": {
            "action_type": rca["remediation_action_type"],
            "target": rca["remediation_target"] or service,
            "command": rca["remediation_command"],
        },
    }


async def execute_fix(state: AgentState) -> dict:
    iid = state["incident_id"]
    rem = state["remediation"]
    await stage(iid, "execute", "active", rem["command"][:80])
    args = {"action_type": rem["action_type"], "target": rem["target"], "command": rem["command"]}
    dry = await gateway.call("infra_execute_remediation", {**args, "dry_run": True}, iid, phase="execute")
    if dry["status"] == "BLOCKED":
        result = dry
    else:
        await asyncio.sleep(0.4)
        result = await gateway.call("infra_execute_remediation", {**args, "dry_run": False}, iid, phase="execute")
    await bus.emit("execution", {"dry_run": dry, "result": result}, iid)
    await stage(iid, "execute", "done" if result["status"] == "APPLIED" else "failed", result["status"])
    return {"execution": result, "attempts": state.get("attempts", 0) + 1}


def _error_metric(metrics: dict) -> tuple[str, float]:
    for name, m in metrics.items():
        if "error" in name or "5xx" in name:
            return name, m["current"]
    name = next(iter(metrics))
    return name, metrics[name]["current"]


async def _watch_recovery(iid: str) -> None:
    """Live mode: real metrics need time to move (30s rate windows, 5s export). Poll Prometheus until
    the service is healthy and has stayed healthy for a stability window, or the deadline passes."""
    live = source.live
    t0, healthy_since = time.time(), None
    while time.time() - t0 < config.LIVE_VERIFY_TIMEOUT:
        await asyncio.sleep(5)
        status = await live.monitor()
        anomalous = [k for k, m in status["metrics"].items() if m["anomalous"]]
        v = status["values"]
        err, heap, pool = v.get("http_5xx_rate", 0), v.get("heap_used_pct", 0), v.get("db_pool_in_use", 0)
        if anomalous:
            healthy_since = None
            detail = f"waiting for recovery: {', '.join(anomalous)} (5xx {err * 100:.1f}%, heap {heap:.0f}%, pool {pool:.0f}/20)"
        else:
            healthy_since = healthy_since or time.time()
            held = time.time() - healthy_since
            detail = f"healthy for {held:.0f}s of {config.LIVE_STABILITY_SEC}s (5xx {err * 100:.1f}%, heap {heap:.0f}%)"
            if held >= config.LIVE_STABILITY_SEC:
                await stage(iid, "verify", "active", "stable; final check")
                return
        await stage(iid, "verify", "active", detail)


async def verify_fix(state: AgentState) -> dict:
    iid, service = state["incident_id"], state["alert"]["service"]
    await stage(iid, "verify", "active", "observing recovery window")
    if state.get("live") and state["execution"]["status"] == "APPLIED":
        await _watch_recovery(iid)
    else:
        await asyncio.sleep(1.2)
    metrics, logs = await gateway.gather(
        [
            ("mimir_get_metrics", {"service": service, "metric_name": "golden_signals"}),
            ("loki_query_logs", {"service": service, "time_range": "20s" if state.get("live") else "1m"}),
        ],
        iid,
        phase="verify",
    )
    before = state["telemetry"]["metrics"]["metrics"]
    after = metrics["metrics"]
    name, err_after = _error_metric(after)
    if state["alert"].get("metric") in after:  # live: headline the metric the alert fired on
        name = state["alert"]["metric"]
        err_after = after[name]["current"]
    healed = state["execution"]["status"] == "APPLIED" and not any(m["anomalous"] for m in after.values()) and logs["error_count"] == 0
    verification = {
        "healed": healed,
        "error_metric": name,
        "error_unit": after.get(name, {}).get("unit", "ratio"),
        "error_before": before.get(name, {}).get("current"),
        "error_after": err_after,
        "log_errors_after": logs["error_count"],
        "metrics_before": {k: v["current"] for k, v in before.items()},
        "metrics_after": {k: v["current"] for k, v in after.items()},
        "series": {k: v.get("series", []) for k, v in after.items()},
    }
    await bus.emit("verification", verification, iid)
    out: dict = {"verification": verification}
    if healed:
        await stage(iid, "verify", "done", f"{name} {verification['error_before']} -> {err_after}")
    else:
        rem = state["remediation"]
        failed = {
            "attempt": state.get("attempts", 1),
            "action": rem["command"] if len(rem["command"]) <= 70 else rem["command"][:67] + "...",
            "edited_by_operator": bool(state.get("approval", {}).get("edited")),
            "command": rem["command"],
            "outcome": state["execution"]["status"],
            "reason": _failure_reason(state["execution"], after, logs),
        }
        out["failed_attempts"] = state.get("failed_attempts", []) + [failed]
        await note(iid, f"verification failed: {failed['reason']}", "error")
        await stage(iid, "verify", "failed", "fix did not hold")
    return out


def _failure_reason(execution: dict, after: dict, logs: dict) -> str:
    if execution["status"] != "APPLIED" or not execution.get("live"):
        return " ".join(execution.get("output", [])[1:]) or "error rate did not recover"
    bad = [f"{k}={m['current']}" for k, m in after.items() if m["anomalous"]]
    return f"applied, but the service did not recover: {', '.join(bad) or 'metrics ok'}; {logs['error_count']} error logs in the last 20s"


def route_after_verify(state: AgentState) -> str:
    if state["verification"]["healed"]:
        return "encode_memory"
    if state.get("attempts", 0) < config.MAX_REMEDIATION_ATTEMPTS:
        return "investigate"
    return "escalate"


def _short_title(summary: str, limit: int = 80) -> str:
    """First clause of the RCA summary, cut on a word boundary."""
    text = re.split(r"(?<=[.;:])\s|,\s(?:resulting|causing|leading|which)\b", summary.strip(), maxsplit=1)[0].rstrip(".;:, ")
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


async def encode_memory(state: AgentState) -> dict:
    iid, service = state["incident_id"], state["alert"]["service"]
    memory = get_memory()
    elapsed = time.time() - state["started_at"]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rca, rem = state["rca"], state["remediation"]
    match, failed_now = state.get("memory_match"), state.get("failed_attempts", [])
    await stage(iid, "learn", "active", "writing episode to memory")

    await gateway.call(
        "grafana_create_annotation",
        {"service": service, "text": f"{iid} auto-remediated: {rem['command'][:120]}", "tags": ["ai-sre", iid]},
        iid,
        phase="learn",
    )

    if match and not failed_now and state.get("similarity", 0) >= config.TRUSTED_PRECEDENT_THRESHOLD:
        # Same failure mode, same fix worked: consolidate into the existing episode.
        # (A partial match that healed is stored as its own episode, so memories don't blur together.)
        episode = await memory.reinforce(match, now, elapsed)
        await bus.emit("memory_encoded", {"episode": episode, "new": False, "incident_id": iid}, iid)
        detail = f"reinforced {episode['incident_id']} (seen {episode['occurrences']}x)"
    else:
        episode = await memory.add(
            {
                "incident_id": iid,
                "title": _short_title(rca["rca_summary"]),
                "service": service,
                "alertname": state["alert"]["alertname"],
                "symptom_signature": state["signature"]["text"],
                "root_cause": rca["root_cause"],
                "failed_attempts": failed_now,
                "winning_fix": {
                    "action": (rca.get("adapted_strategy") or rca["rca_summary"])[:120],
                    "action_type": rem["action_type"],
                    "command": rem["command"],
                    "outcome": "SUCCEEDED",
                    "duration_sec": round(elapsed),
                },
                "resolution_time_sec": round(elapsed, 1),
                "timestamp": now,
                "requires_approval": bool(match and match.get("requires_approval")),
                "approval_policy": (match or {}).get("approval_policy", ""),
                "source": "learned",
                "occurrences": 1,
                "approved_by": state.get("approval", {}).get("by", "policy"),
            }
        )
        await bus.emit("memory_encoded", {"episode": episode, "new": True, "incident_id": iid}, iid)
        detail = f"NEW EPISODE LEARNED #{episode['memory_no']:02d}"
    await stage(iid, "learn", "done", detail)
    await bus.emit("incident_resolved", {"mttr_sec": round(elapsed, 1), "attempts": state.get("attempts", 1)}, iid)
    return {"outcome": "resolved"}


async def escalate(state: AgentState) -> dict:
    iid = state["incident_id"]
    await bus.emit(
        "incident_failed",
        {"reason": f"{state.get('attempts', 0)} remediation attempts failed; paging on-call", "failed_attempts": state.get("failed_attempts", [])},
        iid,
    )
    return {"outcome": "escalated"}


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("detect", detect)
    g.add_node("telemetry_sweep", telemetry_sweep)
    g.add_node("memory_lookup", memory_lookup)
    g.add_node("investigate", investigate)
    g.add_node("execute_fix", execute_fix)
    g.add_node("verify_fix", verify_fix)
    g.add_node("encode_memory", encode_memory)
    g.add_node("escalate", escalate)
    g.set_entry_point("detect")
    g.add_edge("detect", "telemetry_sweep")
    g.add_edge("telemetry_sweep", "memory_lookup")
    g.add_edge("memory_lookup", "investigate")
    g.add_edge("investigate", "execute_fix")
    g.add_edge("execute_fix", "verify_fix")
    g.add_conditional_edges("verify_fix", route_after_verify, ["encode_memory", "investigate", "escalate"])
    g.add_edge("encode_memory", END)
    g.add_edge("escalate", END)
    return g.compile(checkpointer=MemorySaver(), interrupt_before=["execute_fix"])
