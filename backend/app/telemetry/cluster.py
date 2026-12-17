"""Simulated cluster behind the LGTM MCP tools.

The MCP tools are real (JSON-RPC over the official SDK); the infrastructure
they observe is simulated so the prototype runs on a laptop. Swap this module
for real Loki/Mimir/Tempo HTTP clients to point the agent at a live stack.
"""

from __future__ import annotations

import random
import re
import time
import uuid
from dataclasses import dataclass, field

from .scenarios import CHANGES, SCENARIOS, TOPOLOGY, Scenario

BACKGROUND_SERVICES = ("api-gateway", "inventory-service", "ledger-svc")


@dataclass
class Fault:
    scenario: Scenario
    started_at: float = field(default_factory=time.time)
    healed: bool = False
    healed_at: float | None = None
    worsened: int = 0
    seed: int = field(default_factory=lambda: random.randint(0, 1_000_000))


def _parse_range(time_range: str) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([smh])\s*", time_range or "15m")
    if not m:
        return 900
    n, unit = int(m.group(1)), m.group(2)
    return n * {"s": 1, "m": 60, "h": 3600}[unit]


def _fmt(v: float) -> float:
    return round(v, 4) if abs(v) < 10 else round(v, 1)


class Cluster:
    def __init__(self) -> None:
        self.faults: dict[str, Fault] = {}
        self.annotations: list[dict] = []
        self.history: list[dict] = []

    # ---- fault lifecycle ---------------------------------------------------
    def inject(self, scenario_key: str) -> Fault:
        scenario = SCENARIOS[scenario_key]
        fault = Fault(scenario)
        self.faults[scenario.service] = fault
        return fault

    def services(self) -> list[str]:
        return sorted({s.service for s in SCENARIOS.values()} | set(BACKGROUND_SERVICES))

    def _active(self, service: str) -> Fault | None:
        f = self.faults.get(service)
        return f if f and not f.healed else None

    # ---- Loki --------------------------------------------------------------
    def query_logs(self, service: str, time_range: str = "15m") -> dict:
        fault = self._active(service)
        seconds = _parse_range(time_range)
        now = time.time()
        if not fault:
            healed = self.faults.get(service)
            return {
                "service": service,
                "time_range": time_range,
                "total_lines": 1840,
                "error_count": 0,
                "top_patterns": [{"level": "INFO", "pattern": "request completed status=200", "count": 1790}],
                "samples": [
                    {"ts": now - 4, "level": "INFO", "line": f"{service} request completed status=200 in 41ms"},
                    *(
                        [{"ts": healed.healed_at, "level": "INFO", "line": "remediation applied, error rate back to baseline"}]
                        if healed and healed.healed_at
                        else []
                    ),
                ],
            }
        rng = random.Random(fault.seed)
        scale = 1 + 0.6 * fault.worsened
        patterns, samples = [], []
        for p in fault.scenario.logs:
            line = p.template.format(
                n=rng.randint(2, 9),
                pod=f"{service}-{rng.choice('6789abcdef')}{rng.randint(10, 99)}c-{rng.choice(['x2k4', 'q8mv', 'h3zt'])}",
                ms=rng.randint(2400, 3100),
            )
            count = max(1, int(p.weight * scale * rng.uniform(0.7, 1.3)))
            patterns.append({"level": p.level, "pattern": line, "count": count})
            samples.append({"ts": round(now - rng.uniform(1, min(seconds, 600)), 3), "level": p.level, "line": line})
        samples.sort(key=lambda s: s["ts"], reverse=True)
        patterns.sort(key=lambda p: p["count"], reverse=True)
        errors = sum(p["count"] for p in patterns if p["level"] == "ERROR")
        return {
            "service": service,
            "time_range": time_range,
            "total_lines": errors * 3 + 900,
            "error_count": errors,
            "top_patterns": patterns,
            "samples": samples,
        }

    # ---- Mimir -------------------------------------------------------------
    def get_metrics(self, service: str, metric_name: str = "golden_signals") -> dict:
        fault = self.faults.get(service)
        scenario = fault.scenario if fault else None
        if scenario is None:
            data = {
                "http_5xx_rate": {"current": 0.001, "baseline": 0.001, "unit": "ratio", "anomalous": False},
                "latency_p99_ms": {"current": 120, "baseline": 120, "unit": "ms", "anomalous": False},
            }
            return {"service": service, "metrics": data}

        rng = random.Random(fault.seed + 7)
        healed = fault.healed
        out = {}
        for m in scenario.metrics:
            if metric_name not in ("golden_signals", "*", "all", m.name):
                continue
            target = (m.healed if m.healed is not None else m.baseline) if healed else m.anomaly
            if not healed and fault.worsened:
                target = m.anomaly + (m.anomaly - m.baseline) * 0.25 * fault.worsened
                if m.unit in ("%",):
                    target = min(target, 99.0)
                if m.unit == "ratio":
                    target = min(target, 0.95)
            series = []
            for i in range(12):
                t = i / 11
                if healed:
                    v = m.anomaly + (target - m.anomaly) * min(1.0, t * 2.2) if i > 5 else m.anomaly
                else:
                    v = m.baseline + (target - m.baseline) * (t ** 1.6)
                jitter = 1 + rng.uniform(-0.03, 0.03)
                series.append(_fmt(v * jitter if m.unit != "bool" else round(v)))
            series[-1] = _fmt(target)
            anomalous = (not healed) and abs(target - m.baseline) > max(abs(m.baseline) * 0.5, 0.01)
            out[m.name] = {
                "current": _fmt(target),
                "baseline": m.baseline,
                "unit": m.unit,
                "anomalous": anomalous,
                "series": series,
            }
        return {"service": service, "metrics": out}

    # ---- Tempo -------------------------------------------------------------
    def get_traces(self, service: str, status: str = "error") -> dict:
        fault = self._active(service)
        if not fault:
            return {"service": service, "status": status, "error_ratio": 0.0, "traces": []}
        rng = random.Random(fault.seed + 13)
        traces = []
        for _ in range(3):
            spans = [
                {"name": name, "duration_ms": int(d * rng.uniform(0.9, 1.1)), "error": err}
                for name, d, err in fault.scenario.trace_spans
            ]
            traces.append(
                {
                    "trace_id": uuid.UUID(int=rng.getrandbits(128)).hex[:16],
                    "root_span": fault.scenario.trace_root,
                    "duration_ms": max(s["duration_ms"] for s in spans) + rng.randint(5, 40),
                    "status": "error",
                    "spans": spans,
                }
            )
        ratio = next((m.anomaly for m in fault.scenario.metrics if m.name.endswith("error_rate") or m.name == "http_5xx_rate"), 0.2)
        return {"service": service, "status": status, "error_ratio": ratio, "traces": traces}

    # ---- Remediation -------------------------------------------------------
    def _resolve_target(self, target: str, command: str) -> Fault | None:
        if target in self.faults:
            return self.faults[target]
        text = f"{target} {command}".lower()
        for service, fault in self.faults.items():
            if service in text or any(k in text for k in fault.scenario.heal_keywords):
                return fault
        return None

    def remediate(self, action_type: str, target: str, command: str, dry_run: bool = False) -> dict:
        fault = self._resolve_target(target, command)
        record = {"ts": time.time(), "action_type": action_type, "target": target, "command": command, "dry_run": dry_run}
        if fault is None or fault.healed:
            record |= {"status": "NOOP", "output": [f"no active fault on '{target}'; nothing changed"]}
            self.history.append(record)
            return record

        lowered = command.lower()
        for pit in fault.scenario.pitfalls:
            if re.search(pit.pattern, lowered) and not (pit.unless and re.search(pit.unless, lowered)):
                blocked = pit.unless is None and "guardrail" in pit.failure.lower()
                if dry_run and not blocked:
                    break  # dry run cannot predict runtime side effects
                status = "BLOCKED" if blocked else "FAILED"
                if not blocked:
                    fault.worsened += 1
                record |= {"status": status, "output": [f"$ {command}", pit.failure]}
                self.history.append(record)
                return record

        if dry_run:
            record |= {
                "status": "DRY_RUN_OK",
                "output": [f"$ {command} --dry-run=server", "validation passed: 0 errors, change set accepted by admission webhooks"],
            }
        elif fault.scenario.fix_pattern and not re.search(fault.scenario.fix_pattern, lowered):
            # Ran fine, fixed nothing: verification will catch it and the agent re-plans.
            record |= {"status": "APPLIED", "output": [f"$ {command}", fault.scenario.ineffective]}
        else:
            fault.healed = True
            fault.healed_at = time.time()
            record |= {
                "status": "APPLIED",
                "output": [f"$ {command}", f"{fault.scenario.service}: change applied, health probes passing"],
            }
        self.history.append(record)
        return record

    # ---- Change log & topology ---------------------------------------------
    def recent_changes(self, service: str, hours: int = 24) -> dict:
        fault = self.faults.get(service)
        anchor = fault.started_at if fault else time.time()
        items = [
            {**c, "at": anchor - c["minutes_ago"] * 60}
            for c in CHANGES.get(service, [])
            if c["minutes_ago"] <= hours * 60
        ]
        return {"service": service, "hours": hours, "changes": items}

    def dependencies(self, service: str) -> dict:
        deps = TOPOLOGY.get(service, [])
        if not self._active(service):
            deps = [{**d, "health": "healthy", "note": ""} for d in deps]
        return {"service": service, "dependencies": deps}

    # ---- Grafana -----------------------------------------------------------
    def annotate(self, service: str, text: str, tags: list[str]) -> dict:
        ann = {"id": len(self.annotations) + 1, "service": service, "text": text, "tags": tags, "time": time.time()}
        self.annotations.append(ann)
        return {"dashboard": f"{service}-overview", **ann}


cluster = Cluster()
