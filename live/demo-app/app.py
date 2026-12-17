"""payment-api: a small, real service for the Live demo.

It serves traffic (with a built-in load generator), emits OpenTelemetry logs,
metrics and traces to the LGTM stack, and has fault switches that cause real
misbehaviour:

  memory_leak   FX-rate cache loses its size bound; heap fills, GC pauses, MemoryErrors (503)
  db_pool       a reconcile job leaks DB connections; the pool exhausts, requests time out (503)
  bad_release   release v2.15.0 throws KeyError on part of the traffic (500)

Config and release live in /data/state.json, so `docker restart` keeps the bad
config: a restart alone does not fix anything, exactly like production.

Ops API (used by the agent's remediation tool):
  POST /admin/config {"key": value}      set a config value
  POST /admin/db/terminate-idle          kill leaked (idle in transaction) connections
  POST /admin/rollback                   roll back to the previous release
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import Observation
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

SERVICE = os.getenv("OTEL_SERVICE_NAME", "payment-api")
STATE_FILE = Path(os.getenv("STATE_FILE", "/data/state.json"))
LOAD_RPS = float(os.getenv("LOAD_RPS", "8"))

# ---- OpenTelemetry --------------------------------------------------------------

resource = Resource.create({"service.name": SERVICE, "service.namespace": "payments", "deployment.environment": "demo"})

tp = TracerProvider(resource=resource)
tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=1000))
trace.set_tracer_provider(tp)
tracer = trace.get_tracer(SERVICE)

reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "5000")))
metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
meter = metrics.get_meter(SERVICE)

lp = LoggerProvider(resource=resource)
lp.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(), schedule_delay_millis=1000))
set_logger_provider(lp)
log = logging.getLogger(SERVICE)
log.setLevel(logging.INFO)
log.addHandler(LoggingHandler(level=logging.INFO, logger_provider=lp))
log.addHandler(logging.StreamHandler())

# ---- persistent config -------------------------------------------------------------

HEALTHY = {
    "release": "v2.14.3",
    "previous_release": "v2.14.2",
    "fx_cache_max_entries": 50000,
    "reconcile_job_enabled": False,
}


def load_config() -> dict:
    try:
        return {**HEALTHY, **json.loads(STATE_FILE.read_text())}
    except (OSError, ValueError):
        return dict(HEALTHY)


def save_config() -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(CONFIG))


CONFIG = load_config()
HEAP_BUDGET_ENTRIES = 120000  # bound of 50k entries sits at ~60% heap; unbounded growth crosses 85% in ~20s
POOL_SIZE = 20


class Runtime:
    """In-process state: lost on restart, like a real process."""

    def __init__(self) -> None:
        self.cache: dict[int, float] = {}
        self.leaked_conns = 0
        self.in_use = 0
        self.started = time.time()


rt = Runtime()


def record_change(kind: str, ref: str, summary: str, author: str) -> None:
    CHANGES.insert(0, {"at": time.time(), "type": kind, "ref": ref, "summary": summary, "author": author})
    del CHANGES[30:]
    Path(STATE_FILE.parent / "changes.json").write_text(json.dumps(CHANGES))


try:
    CHANGES: list[dict] = json.loads((STATE_FILE.parent / "changes.json").read_text())
except (OSError, ValueError):
    CHANGES = []


def heap_ratio() -> float:
    return round(min(0.99, 0.32 + 0.66 * len(rt.cache) / HEAP_BUDGET_ENTRIES), 3)


# ---- metrics ---------------------------------------------------------------------

requests_total = meter.create_counter("app.requests", description="HTTP requests by route and status")
duration = meter.create_histogram("app.request.duration", unit="ms", description="Request latency")
meter.create_observable_gauge("app.heap.used.ratio", [lambda _: [Observation(heap_ratio())]], description="Heap used / budget")
meter.create_observable_gauge("app.fx_cache.entries", [lambda _: [Observation(len(rt.cache))]])
meter.create_observable_gauge("app.db.pool.in_use", [lambda _: [Observation(rt.in_use + rt.leaked_conns)]])
meter.create_observable_gauge("app.db.pool.size", [lambda _: [Observation(POOL_SIZE)]])

# ---- request handling --------------------------------------------------------------


async def fx_lookup(currency: str) -> float:
    with tracer.start_as_current_span("FxRateService.lookup") as span:
        span.set_attribute("fx.currency", currency)
        max_entries = CONFIG["fx_cache_max_entries"]
        for _ in range(300):  # every quote caches a batch of rates
            rt.cache[random.getrandbits(48)] = random.random()
        if max_entries:
            while len(rt.cache) > max_entries:
                rt.cache.pop(next(iter(rt.cache)))
        ratio = heap_ratio()
        if ratio > 0.85:
            pause = random.uniform(0.4, 1.4)
            log.warning("GC pause %dms, heap %d%% used after collection", int(pause * 1000), int(ratio * 100))
            await asyncio.sleep(pause)
            if random.random() < 0.45:
                span.set_status(Status(StatusCode.ERROR, "MemoryError"))
                raise MemoryError(f"FxRateCache exceeded heap budget (entries={len(rt.cache)}, no eviction policy)")
        await asyncio.sleep(random.uniform(0.002, 0.01))
        return 1.08


async def db_write() -> None:
    with tracer.start_as_current_span("PaymentsRepository.save", kind=SpanKind.CLIENT) as span:
        span.set_attribute("db.system", "postgresql")
        waited = 0.0
        while rt.in_use + rt.leaked_conns >= POOL_SIZE:
            await asyncio.sleep(0.1)
            waited += 0.1
            if waited >= 2.0:
                span.set_status(Status(StatusCode.ERROR, "pool timeout"))
                raise TimeoutError(
                    f"connection pool exhausted: {rt.in_use + rt.leaked_conns}/{POOL_SIZE} in use, {rt.leaked_conns} idle in transaction"
                )
        rt.in_use += 1
        try:
            await asyncio.sleep(random.uniform(0.005, 0.02))
        finally:
            rt.in_use -= 1


def apply_fees(merchant: dict) -> float:
    with tracer.start_as_current_span("Pricing.apply_fees") as span:
        if CONFIG["release"] == "v2.15.0" and random.random() < 0.35:
            span.set_status(Status(StatusCode.ERROR, "KeyError"))
            raise KeyError("merchant_tier")  # v2.15.0 assumes every merchant has a tier
        return 0.029


async def handle_authorize() -> tuple[int, dict]:
    with tracer.start_as_current_span("POST /v1/payments/authorize", kind=SpanKind.SERVER) as span:
        span.set_attribute("http.route", "/v1/payments/authorize")
        span.set_attribute("service.version", CONFIG["release"])
        try:
            rate = await fx_lookup(random.choice(["EUR", "GBP", "JPY"]))
            fee = apply_fees({"id": random.randint(1, 900)})
            await db_write()
            span.set_attribute("http.status_code", 200)
            return 200, {"status": "authorized", "rate": rate, "fee": fee}
        except MemoryError as exc:
            log.error("payment authorization failed: MemoryError: %s", exc)
            code = 503
        except TimeoutError as exc:
            log.error("PaymentsRepository.save failed: TimeoutError: %s", exc)
            code = 503
        except KeyError as exc:
            log.error("Unhandled KeyError %s in Pricing.apply_fees (release %s)", exc, CONFIG["release"])
            code = 500
        span.set_status(Status(StatusCode.ERROR))
        span.set_attribute("http.status_code", code)
        return code, {"status": "error"}


# ---- background work ---------------------------------------------------------------


async def reconcile_job() -> None:
    """When enabled, leaks one connection per second (opens a transaction, never commits)."""
    while True:
        await asyncio.sleep(1.0)
        if CONFIG["reconcile_job_enabled"] and rt.leaked_conns < POOL_SIZE:
            rt.leaked_conns += 1
            if rt.leaked_conns % 5 == 0:
                log.warning("%d sessions idle in transaction > 30s holding row locks on payments (nightly-reconcile)", rt.leaked_conns)


async def load_generator() -> None:
    await asyncio.sleep(3)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8080", timeout=10) as client:
        while True:
            try:
                asyncio.create_task(client.post("/v1/payments/authorize"))
            except Exception:
                pass
            await asyncio.sleep(1 / LOAD_RPS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("payment-api %s starting (fx_cache_max_entries=%s)", CONFIG["release"], CONFIG["fx_cache_max_entries"])
    tasks = [asyncio.create_task(load_generator()), asyncio.create_task(reconcile_job())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="payment-api", lifespan=lifespan)


@app.post("/v1/payments/authorize")
async def authorize():
    t0 = time.perf_counter()
    code, body = await handle_authorize()
    ms = (time.perf_counter() - t0) * 1000
    attrs = {"route": "/v1/payments/authorize", "status": str(code)}
    requests_total.add(1, attrs)
    duration.record(ms, attrs)
    return JSONResponse(body, status_code=code)


# ---- admin / ops API ---------------------------------------------------------------

FAULTS = {
    "memory_leak": (
        {"release": "v2.15.0-fx", "fx_cache_max_entries": None},
        ("deploy", "payment-api v2.15.0-fx", "Refactor FxRateService; FxRateCache moved to a plain dict (size bound removed)", "ci/payments"),
    ),
    "db_pool": (
        {"reconcile_job_enabled": True},
        ("cronjob", "nightly-reconcile v1.8.2", "Reconcile job now opens one transaction per merchant batch and commits at the end", "ci/payments"),
    ),
    "bad_release": (
        {"release": "v2.15.0"},
        ("deploy", "payment-api v2.15.0", "New fee engine: Pricing.apply_fees reads merchant_tier for tiered pricing", "ci/payments"),
    ),
}


def snapshot() -> dict:
    return {
        "config": CONFIG,
        "heap_used_ratio": heap_ratio(),
        "cache_entries": len(rt.cache),
        "pool": {"size": POOL_SIZE, "in_use": rt.in_use, "idle_in_transaction": rt.leaked_conns},
        "uptime_s": round(time.time() - rt.started, 1),
    }


@app.get("/admin/state")
async def state():
    return snapshot()


@app.post("/admin/faults/{name}")
async def inject(name: str):
    if name not in FAULTS:
        raise HTTPException(404, f"unknown fault {name}")
    changes, (kind, ref, summary, author) = FAULTS[name]
    if "release" in changes and CONFIG["release"] != changes["release"]:
        CONFIG["previous_release"] = CONFIG["release"]  # a deploy: the running release becomes the rollback target
    CONFIG.update(changes)
    save_config()
    record_change(kind, ref, summary, author)
    log.info("change applied: %s (%s)", ref, summary)
    return snapshot()


@app.post("/admin/reset")
async def reset():
    CONFIG.clear()
    CONFIG.update(HEALTHY)
    save_config()
    rt.cache.clear()
    rt.leaked_conns = 0
    return snapshot()


@app.post("/admin/config")
async def set_config(values: dict):
    unknown = set(values) - set(HEALTHY)
    if unknown:
        raise HTTPException(400, f"unknown config keys: {sorted(unknown)}")
    CONFIG.update(values)
    save_config()
    if CONFIG["fx_cache_max_entries"]:
        while len(rt.cache) > CONFIG["fx_cache_max_entries"]:
            rt.cache.pop(next(iter(rt.cache)))
    record_change("config", "payment-api config", ", ".join(f"{k}={v}" for k, v in values.items()), "ai-sre")
    log.info("config updated: %s", values)
    return snapshot()


@app.post("/admin/db/terminate-idle")
async def terminate_idle():
    n = rt.leaked_conns
    rt.leaked_conns = 0
    record_change("ops", "pg_terminate_backend", f"terminated {n} idle-in-transaction sessions", "ai-sre")
    log.info("terminated %d idle-in-transaction sessions", n)
    return {"terminated": n, **snapshot()}


@app.post("/admin/rollback")
async def rollback():
    prev = CONFIG["previous_release"]
    CONFIG["release"], CONFIG["previous_release"] = prev, CONFIG["release"]
    if prev.startswith("v2.14"):
        CONFIG["fx_cache_max_entries"] = CONFIG["fx_cache_max_entries"] or HEALTHY["fx_cache_max_entries"]
    save_config()
    record_change("deploy", f"payment-api {prev}", "rollback", "ai-sre")
    log.info("rolled back to %s", prev)
    return snapshot()


@app.get("/admin/changes")
async def changes(hours: int = 24):
    cutoff = time.time() - hours * 3600
    return [c for c in CHANGES if c["at"] >= cutoff]


@app.get("/admin/topology")
async def topology():
    pool_used = rt.in_use + rt.leaked_conns
    return [
        {
            "service": "payments-db",
            "kind": "postgres",
            "health": "saturated" if pool_used >= POOL_SIZE * 0.9 else "healthy",
            "note": f"pool {pool_used}/{POOL_SIZE} in use, {rt.leaked_conns} idle in transaction",
        },
        {"service": "fx-rates-provider", "kind": "http", "health": "healthy", "note": "external FX quotes, cached in-process"},
        {"service": "ledger-svc", "kind": "http", "health": "healthy", "note": ""},
    ]


@app.get("/healthz")
async def healthz():
    return {"ok": True}
