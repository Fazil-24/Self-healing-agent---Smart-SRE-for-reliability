"""Drives graph runs, including the human-in-the-loop pause at execute_fix."""

from __future__ import annotations

import asyncio
import logging
import re
import time

from app import config
from app.agent.graph import build_graph, stage
from app.events import bus
from app.runtime import get_memory
from app.telemetry import live as live_mod
from app.telemetry.cluster import cluster
from app.telemetry.scenarios import SCENARIOS
from app.telemetry.source import source

log = logging.getLogger("runner")


class IncidentRunner:
    def __init__(self) -> None:
        self.graph = build_graph()
        self.pending: dict[str, asyncio.Future] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self._last_no = 103

        self.watch_task: asyncio.Task | None = None
        self.live_status: dict | None = None
        self.cooldown_until = 0.0

    async def _next_id(self) -> str:
        eps = [*await get_memory("simulated").all(), *await get_memory("live").all()]
        nums = [int(m.group(1)) for e in eps if (m := re.fullmatch(r"INC-(\d+)", e["incident_id"]))]
        self._last_no = max([self._last_no, *nums]) + 1
        return f"INC-{self._last_no}"

    def busy(self) -> bool:
        return any(not t.done() for t in self.tasks.values())

    # ---- live mode: a real alert evaluator over Prometheus ------------------------------
    def start_watcher(self) -> None:
        if self.watch_task is None or self.watch_task.done():
            self.watch_task = asyncio.create_task(self._watch())

    async def _watch(self) -> None:
        """Evaluate the alert rules against real Prometheus every few seconds and open an
        incident when one fires: nobody clicks anything, the agent is paged by the alert."""
        live = source.live
        while True:
            await asyncio.sleep(config.LIVE_WATCH_INTERVAL)
            if source.mode != "live":
                continue
            try:
                if not await live.available():
                    self.live_status = {"available": False, "ts": time.time()}
                    continue
                status = await live.monitor()
                self.live_status = {"available": True, **{k: status[k] for k in ("values", "firing", "ts")}}
                if status["firing"] and not self.busy() and time.time() >= self.cooldown_until:
                    await self.start_live(status["firing"][0])
            except Exception:
                log.exception("live watcher tick failed")

    async def start_live(self, rule: dict) -> str:
        iid = await self._next_id()
        alert = {
            "alertname": rule["alertname"],
            "service": live_mod.SERVICE,
            "namespace": "payments",
            "severity": "critical",
            "summary": f"payment-api: {rule['text']} (real Prometheus alert)",
            "source": "prometheus",
            "metric": rule["metric"],
        }
        await bus.emit("incident_started", {"scenario": "live", "label": rule["alertname"], "alert": alert, "live": True}, iid)
        state = {"incident_id": iid, "scenario": "live", "alert": alert, "started_at": time.time(), "live": True}
        self.tasks[iid] = asyncio.create_task(self._run(iid, state))
        return iid

    async def start(self, scenario_key: str) -> str:
        scenario = SCENARIOS[scenario_key]
        cluster.inject(scenario_key)
        iid = await self._next_id()
        alert = {
            "alertname": scenario.alert_name,
            "service": scenario.service,
            "namespace": scenario.namespace,
            "severity": scenario.severity,
            "summary": scenario.alert_summary,
            "source": "alertmanager",
        }
        await bus.emit(
            "incident_started",
            {"scenario": scenario_key, "label": scenario.label, "alert": alert},
            iid,
        )
        state = {"incident_id": iid, "scenario": scenario_key, "alert": alert, "started_at": time.time()}
        self.tasks[iid] = asyncio.create_task(self._run(iid, state))
        return iid

    async def _run(self, iid: str, initial: dict) -> None:
        cfg = {"configurable": {"thread_id": iid}}
        inp: dict | None = initial
        try:
            while True:
                await self.graph.ainvoke(inp, cfg)
                snap = await self.graph.aget_state(cfg)
                if "execute_fix" not in (snap.next or ()):
                    break
                values = snap.values
                decision = values["decision"]
                if decision["mode"] == "auto":
                    await bus.emit("approval_resolved", {"action": "auto", "by": "policy", "command": values["remediation"]["command"]}, iid)
                    inp = None
                    continue

                fut: asyncio.Future = asyncio.get_running_loop().create_future()
                self.pending[iid] = fut
                await bus.emit(
                    "approval_required",
                    {"command": values["remediation"]["command"], "target": values["remediation"]["target"], "decision": decision},
                    iid,
                )
                answer = await fut
                self.pending.pop(iid, None)

                if answer["action"] == "reject":
                    await bus.emit("approval_resolved", {"action": "reject", "by": "human", "reason": answer.get("reason", "")}, iid)
                    await stage(iid, "gate", "failed", "rejected by operator")
                    await bus.emit("incident_rejected", {"reason": answer.get("reason") or "operator rejected the remediation"}, iid)
                    break

                command = (answer.get("command") or values["remediation"]["command"]).strip()
                edited = command != values["remediation"]["command"]
                await self.graph.aupdate_state(
                    cfg,
                    {
                        "remediation": {**values["remediation"], "command": command},
                        "approval": {"by": "human", "edited": edited},
                    },
                )
                await bus.emit("approval_resolved", {"action": "approve", "by": "human", "edited": edited, "command": command}, iid)
                await stage(iid, "gate", "done", "approved (edited)" if edited else "approved")
                inp = None
        except Exception as exc:  # surface anything unexpected to the UI rather than dying silently
            log.exception("incident %s crashed", iid)
            await bus.emit("incident_failed", {"reason": f"{exc.__class__.__name__}: {exc}"}, iid)
        finally:
            self.pending.pop(iid, None)
            if initial.get("live"):
                snap = await self.graph.aget_state(cfg)
                resolved = (snap.values or {}).get("outcome") == "resolved"
                # After a rejected or failed incident the fault is still there; give the operator
                # time before the watcher pages the agent again.
                self.cooldown_until = time.time() + (20 if resolved else 120)

    def resolve(self, iid: str, answer: dict) -> bool:
        fut = self.pending.get(iid)
        if fut is None or fut.done():
            return False
        fut.set_result(answer)
        return True


runner: IncidentRunner | None = None
