"""FastAPI entrypoint: REST control plane + SSE stream for the Mission Control UI."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import config, runtime
from app.agent import runner as runner_mod
from app.events import bus
from app.llm.engine import ReasoningEngine
from app.mcp_client import gateway
from app.memory.store import EpisodicMemory
from app.telemetry import live as live_mod
from app.telemetry.scenarios import SCENARIOS
from app.telemetry.source import source

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # the live watcher polls Prometheus every few seconds
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("loading episodic memory at %s (first start downloads the 80MB embedding model)", config.CHROMA_DIR)
    sim = EpisodicMemory(config.CHROMA_DIR)
    live = EpisodicMemory(config.CHROMA_DIR, collection="live_episodes", seeds=[], client=sim._client)
    runtime.memories.update(simulated=sim, live=live)
    seeded = await sim.seed_if_empty()
    await sim.search("warmup", k=1)  # load the ONNX model before the first incident
    log.info("episodic memory ready: %d simulated episodes (%d seeded), %d live", await sim.count(), seeded, await live.count())
    runtime.engine = ReasoningEngine()
    if not runtime.engine.online:
        log.warning("GROQ_API_KEY missing or placeholder: running with the offline reasoning engine")
    await gateway.start()
    runner_mod.runner = runner_mod.IncidentRunner()
    runner_mod.runner.start_watcher()
    yield
    await gateway.stop()


app = FastAPI(title="AI SRE: Self-Healing Infrastructure Agent", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_origin_regex=config.CORS_ORIGIN_REGEX, allow_methods=["*"], allow_headers=["*"])


def _runner() -> runner_mod.IncidentRunner:
    assert runner_mod.runner is not None
    return runner_mod.runner


class SimulateRequest(BaseModel):
    scenario: str


class ApprovalRequest(BaseModel):
    command: str | None = None


class RejectRequest(BaseModel):
    reason: str | None = None


@app.get("/api/health")
async def health():
    count = await runtime.get_memory().count()
    mcp_ok = gateway.mode != "disconnected"
    return {
        "groq": runtime.get_engine().status(),
        "mcp": {
            "transport": gateway.mode,
            "tools": gateway.tools,
            "servers": {name: {"ok": mcp_ok, **stats} for name, stats in gateway.stats.items()},
        },
        "memory": {"count": count, "backend": "chromadb", "embedding": "all-MiniLM-L6-v2", "threshold": config.MATCH_THRESHOLD},
        "busy": _runner().busy(),
        "data_source": await _data_source(),
    }


async def _data_source() -> dict:
    live = source.live
    available = await live.available()
    out = {
        "mode": source.mode,
        "live_available": available,
        "live_hint": ""
        if available
        else "Start the live stack: docker compose -f live/docker-compose.yml up -d --build"
        if config.LIVE_ENABLED
        else "Live mode runs on a local machine with Docker. This hosted demo uses Simulated mode.",
    }
    if available:
        if not live.datasources:
            try:
                await live.setup_grafana()
            except Exception as exc:  # Grafana may still be booting
                log.warning("grafana setup pending: %s", exc)
        out["links"] = live.links()
    if source.mode == "live":
        out["status"] = _runner().live_status
        out["cooldown_sec"] = max(0, round(_runner().cooldown_until - time.time()))
    return out


class ModeRequest(BaseModel):
    mode: str


@app.post("/api/mode")
async def set_mode(req: ModeRequest):
    if req.mode not in ("simulated", "live"):
        raise HTTPException(400, "mode must be simulated or live")
    if _runner().busy():
        raise HTTPException(409, "an incident is in progress")
    if req.mode == "live":
        if not await source.live.available():
            raise HTTPException(503, "live stack is not reachable: docker compose -f live/docker-compose.yml up -d --build")
        await source.live.setup_grafana()
    source.mode = req.mode
    _runner().live_status = None
    await bus.emit("mode_changed", {"mode": req.mode})
    return await _data_source()


@app.get("/api/scenarios")
async def scenarios():
    if source.mode == "live":
        return [{"key": k, "label": f["title"], "description": f["blurb"], "service": live_mod.SERVICE, "severity": "critical", "live": True} for k, f in live_mod.FAULTS.items()]
    return [
        {"key": s.key, "label": s.label, "description": s.description, "service": s.service, "severity": s.severity}
        for s in SCENARIOS.values()
    ]


@app.post("/api/live/faults/{fault}")
async def inject_fault(fault: str):
    """Break the real service. The agent is not told: the alert watcher has to notice."""
    if source.mode != "live":
        raise HTTPException(409, "switch to Live mode first")
    if fault not in live_mod.FAULTS:
        raise HTTPException(404, f"unknown fault '{fault}'")
    if _runner().busy():
        raise HTTPException(409, "an incident is already in progress")
    _runner().cooldown_until = 0
    state = await source.live.inject(fault)
    await bus.emit("fault_injected", {"fault": fault, "title": live_mod.FAULTS[fault]["title"]})
    return {"ok": True, "config": state["config"]}


@app.post("/api/live/reset")
async def reset_live():
    """Restore the demo service to its healthy configuration (outside the agent)."""
    if _runner().busy():
        raise HTTPException(409, "an incident is in progress")
    return await source.live.heal_all()


@app.get("/api/memories")
async def memories():
    return await runtime.get_memory().all()


@app.post("/api/memories/reset")
async def reset_memories():
    if _runner().busy():
        raise HTTPException(409, "an incident is in progress")
    n = await runtime.get_memory().reset()
    await bus.emit("memory_reset", {"count": n})
    return {"count": n}


@app.post("/api/incidents/simulate")
async def simulate(req: SimulateRequest):
    if source.mode == "live":
        raise HTTPException(409, "Live mode: break the service with /api/live/faults/{fault}; the alert watcher opens the incident")
    if req.scenario not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario '{req.scenario}'")
    if _runner().busy():
        raise HTTPException(409, "an incident is already in progress")
    iid = await _runner().start(req.scenario)
    return {"incident_id": iid}


@app.post("/api/incidents/{iid}/approve")
async def approve(iid: str, req: ApprovalRequest):
    if not _runner().resolve(iid, {"action": "approve", "command": req.command}):
        raise HTTPException(404, "no approval pending for this incident")
    return {"ok": True}


@app.post("/api/incidents/{iid}/reject")
async def reject(iid: str, req: RejectRequest):
    if not _runner().resolve(iid, {"action": "reject", "reason": req.reason}):
        raise HTTPException(404, "no approval pending for this incident")
    return {"ok": True}


@app.get("/api/stream")
async def stream():
    queue = bus.subscribe()
    backlog = bus.replay()

    async def gen():
        try:
            yield "retry: 2000\n\n"
            for evt in backlog:
                yield f"data: {json.dumps({**evt, 'replay': True}, default=str)}\n\n"
            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(evt, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
