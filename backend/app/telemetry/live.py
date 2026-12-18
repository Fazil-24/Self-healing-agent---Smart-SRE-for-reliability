"""Live adapter: the same tool surface as the simulator, backed by a real LGTM stack.

Reads come from the real Prometheus, Loki and Tempo HTTP APIs (the ones inside
grafana/otel-lgtm). The change log and dependency health come from the demo
service's ops API. Remediation runs real actions through a small `ops` command
language (config change, kill leaked DB sessions, rollback, container restart).
Annotations are written to the real Grafana.

Start the stack with:  docker compose -f live/docker-compose.yml up -d --build
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
import urllib.parse
from collections import Counter

import httpx

from app import config
from app.memory.signature import normalise

log = logging.getLogger("live")

SERVICE = "payment-api"
CONTAINER = "demo-payment-api"
DASHBOARD_UID = "ai-sre-payment-api"

_ERR = '(sum(rate(app_requests_total{S,status=~"5.."}[30s])) or vector(0)) / sum(rate(app_requests_total{S}[30s]))'

# name, PromQL (S = service selector), unit, healthy baseline, anomaly test
METRICS = [
    ("http_5xx_rate", _ERR, "ratio", 0.0, lambda v: v > 0.02),
    ("latency_p99_ms", "histogram_quantile(0.99, sum by (le) (rate(app_request_duration_milliseconds_bucket{S}[30s])))", "ms", 50, lambda v: v > 500),
    ("heap_used_pct", "100 * max(app_heap_used_ratio{S})", "%", 60, lambda v: v > 75),
    ("db_pool_in_use", "max(app_db_pool_in_use{S})", "count", 1, lambda v: v >= 17),
    ("fx_cache_entries", "max(app_fx_cache_entries{S})", "count", 50000, lambda v: v > 80000),
    ("request_rate_rps", "sum(rate(app_requests_total{S}[30s]))", "rps", 8, lambda v: v < 1),
]

# Alert rules the watcher evaluates, most specific first.
RULES = [
    ("PaymentApiHeapPressure", "heap_used_pct", lambda v: v > 85, "heap at {v:.0f}%"),
    ("PaymentApiDbPoolSaturated", "db_pool_in_use", lambda v: v >= 17, "DB pool {v:.0f}/20 in use"),
    ("PaymentApiHighErrorRate", "http_5xx_rate", lambda v: v > 0.05, "5xx rate {pct}"),
]

FAULTS = {
    "memory_leak": {
        "title": "Leak memory",
        "blurb": "Ships a release where the FX-rate cache has no size bound. Heap fills, GC stalls, requests fail.",
    },
    "db_pool": {
        "title": "Leak DB connections",
        "blurb": "Enables a reconcile job that opens transactions and never commits. The connection pool runs dry.",
    },
    "bad_release": {
        "title": "Ship a bad release",
        "blurb": "Deploys v2.15.0, whose new fee engine throws on merchants without a tier. A third of payments fail.",
    },
}

OPS_HELP = (
    "Live environment: remediation_command must use only these ops commands (chain with &&):\n"
    "  ops set-config payment-api <key>=<value> [...]   keys: fx_cache_max_entries (int, healthy 50000), reconcile_job_enabled (true|false)\n"
    "  ops db terminate-idle payment-api                 terminate DB sessions idle in transaction\n"
    "  ops rollback payment-api                          roll back to the previous release\n"
    "  ops restart payment-api                           restart the container (config persists across restarts)"
)
_OPS = re.compile(r"^ops\s+(set-config|db\s+terminate-idle|rollback|restart)\s+([\w.-]+)\s*(.*)$", re.I)


def _range_seconds(r: str) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([smh])\s*", r or "15m")
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600}[m.group(2)] if m else 900


def _value(raw: str):
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "none"):
        return None
    try:
        return int(raw)
    except ValueError:
        return raw


class LiveStack:
    def __init__(self) -> None:
        self.http = httpx.AsyncClient(timeout=8)
        self.prom, self.loki, self.tempo = config.LIVE_PROMETHEUS, config.LIVE_LOKI, config.LIVE_TEMPO
        self.grafana, self.app = config.LIVE_GRAFANA, config.LIVE_APP
        self._avail: tuple[float, bool] = (0.0, False)
        self.datasources: dict[str, str] = {}
        self.dashboard_ready = False

    # ---- availability & Grafana setup ------------------------------------------------
    async def available(self) -> bool:
        if not config.LIVE_ENABLED:
            return False
        if time.time() - self._avail[0] < 5:
            return self._avail[1]
        ok = False
        try:
            a, p = await asyncio.gather(self.http.get(f"{self.app}/healthz", timeout=2), self.http.get(f"{self.prom}/-/ready", timeout=2))
            ok = a.status_code == 200 and p.status_code == 200
        except httpx.HTTPError:
            ok = False
        self._avail = (time.time(), ok)
        return ok

    async def setup_grafana(self) -> None:
        r = await self.http.get(f"{self.grafana}/api/datasources", auth=("admin", "admin"))
        r.raise_for_status()
        for ds in r.json():
            self.datasources.setdefault(ds["type"], ds["uid"])
        await self._ensure_dashboard()

    async def _ensure_dashboard(self) -> None:
        prom = {"type": "prometheus", "uid": self.datasources.get("prometheus")}
        loki = {"type": "loki", "uid": self.datasources.get("loki")}
        s = f'service_name="{SERVICE}"'

        def ts(title, expr, unit, x, y, w=8):
            return {
                "type": "timeseries",
                "title": title,
                "datasource": prom,
                "gridPos": {"x": x, "y": y, "w": w, "h": 7},
                "fieldConfig": {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 12}}, "overrides": []},
                "options": {"legend": {"showLegend": False}},
                "targets": [{"refId": "A", "expr": expr.replace("{S", "{" + s).replace("{S}", "{" + s + "}"), "datasource": prom}],
            }

        panels = [
            ts("5xx error rate", _ERR.replace("{S,", "{" + s + ",").replace("{S}", "{" + s + "}"), "percentunit", 0, 0),
            ts("p99 latency", METRICS[1][1].replace("{S}", "{" + s + "}"), "ms", 8, 0),
            ts("Heap used", METRICS[2][1].replace("{S}", "{" + s + "}"), "percent", 16, 0),
            ts("DB pool in use (of 20)", METRICS[3][1].replace("{S}", "{" + s + "}"), "none", 0, 7),
            ts("Requests / s", METRICS[5][1].replace("{S}", "{" + s + "}"), "reqps", 8, 7),
            ts("FX cache entries", METRICS[4][1].replace("{S}", "{" + s + "}"), "short", 16, 7),
            {
                "type": "logs",
                "title": "payment-api logs (warn + error)",
                "datasource": loki,
                "gridPos": {"x": 0, "y": 14, "w": 24, "h": 10},
                "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending"},
                "targets": [{"refId": "A", "expr": f'{{{s}}} | severity_text=~"ERROR|WARN"', "datasource": loki}],
            },
        ]
        dashboard = {
            "uid": DASHBOARD_UID,
            "title": "payment-api · AI SRE live",
            "tags": ["ai-sre"],
            "refresh": "5s",
            "time": {"from": "now-15m", "to": "now"},
            "panels": panels,
            "annotations": {
                "list": [
                    {
                        "name": "AI SRE actions",
                        "enable": True,
                        "iconColor": "#a78bfa",
                        "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                        "target": {"type": "tags", "tags": ["ai-sre"], "matchAny": True, "limit": 100},
                    }
                ]
            },
            "schemaVersion": 39,
        }
        r = await self.http.post(f"{self.grafana}/api/dashboards/db", json={"dashboard": dashboard, "overwrite": True}, auth=("admin", "admin"))
        r.raise_for_status()
        self.dashboard_ready = True

    def links(self) -> dict:
        def explore(ds_type: str, query: dict) -> str:
            uid = self.datasources.get(ds_type)
            panes = {"a": {"datasource": uid, "queries": [{"refId": "A", "datasource": {"type": ds_type, "uid": uid}, **query}], "range": {"from": "now-15m", "to": "now"}}}
            return f"{self.grafana}/explore?schemaVersion=1&orgId=1&panes={urllib.parse.quote(json.dumps(panes))}"

        return {
            "grafana": self.grafana,
            "dashboard": f"{self.grafana}/d/{DASHBOARD_UID}/payment-api?orgId=1&refresh=5s",
            "logs": explore("loki", {"expr": f'{{service_name="{SERVICE}"}} | severity_text=~"ERROR|WARN"'}),
            "metrics": explore("prometheus", {"expr": _ERR.replace("{S,", f'{{service_name="{SERVICE}",').replace("{S}", f'{{service_name="{SERVICE}"}}')}),
            "traces": explore("tempo", {"queryType": "traceql", "query": f'{{resource.service.name="{SERVICE}" && status=error}}'}),
        }

    # ---- Prometheus -------------------------------------------------------------------
    async def _prom(self, expr: str) -> float | None:
        r = await self.http.get(f"{self.prom}/api/v1/query", params={"query": expr})
        res = r.json()["data"]["result"]
        if not res:
            return None
        v = float(res[0]["value"][1])
        return None if v != v else v  # NaN -> None

    async def _prom_series(self, expr: str) -> list[float]:
        now = time.time()
        r = await self.http.get(f"{self.prom}/api/v1/query_range", params={"query": expr, "start": now - 600, "end": now, "step": 30})
        res = r.json()["data"]["result"]
        if not res:
            return []
        return [round(float(v), 4) for _, v in res[0]["values"] if v not in ("NaN", "+Inf")]

    async def get_metrics(self, service: str, metric_name: str = "golden_signals") -> dict:
        sel = f'service_name="{service}"'
        wanted = [m for m in METRICS if metric_name in ("golden_signals", "*", "all", m[0])]

        async def one(m):
            name, expr, unit, base, bad = m
            q = expr.replace("{S,", "{" + sel + ",").replace("{S}", "{" + sel + "}")
            cur, series = await asyncio.gather(self._prom(q), self._prom_series(q))
            return name, cur, series, unit, base, bad

        out = {}
        for name, cur, series, unit, base, bad in await asyncio.gather(*(one(m) for m in wanted)):
            if cur is None:
                continue
            cur = round(cur, 4) if unit == "ratio" else round(cur, 1)
            out[name] = {"current": cur, "baseline": base, "unit": unit, "anomalous": bool(bad(cur)), "series": series[-20:]}
        return {"service": service, "metrics": out, "source": "prometheus"}

    async def monitor(self) -> dict:
        m = (await self.get_metrics(SERVICE))["metrics"]
        values = {k: v["current"] for k, v in m.items()}
        firing = []
        for name, metric, test, fmt in RULES:
            v = values.get(metric)
            if v is not None and test(v):
                firing.append({"alertname": name, "metric": metric, "value": v, "text": fmt.format(v=v, pct=f"{v * 100:.0f}%")})
        return {"service": SERVICE, "values": values, "metrics": m, "firing": firing, "ts": time.time()}

    # ---- Loki -------------------------------------------------------------------------
    async def query_logs(self, service: str, time_range: str = "15m") -> dict:
        secs = _range_seconds(time_range)
        rng = f"{secs}s"
        sel = f'{{service_name="{service}"}}'
        now = time.time_ns()

        async def instant(q: str) -> int:
            r = await self.http.get(f"{self.loki}/loki/api/v1/query", params={"query": q, "time": now})
            res = r.json()["data"]["result"]
            return int(float(res[0]["value"][1])) if res else 0

        lines_req = self.http.get(
            f"{self.loki}/loki/api/v1/query_range",
            params={"query": f'{sel} | severity_text=~"ERROR|WARN"', "start": now - secs * 1_000_000_000, "end": now, "limit": 1000, "direction": "backward"},
        )
        errors, total, lines = await asyncio.gather(
            instant(f'sum(count_over_time({sel} | severity_text="ERROR" [{rng}]))'),
            instant(f"sum(count_over_time({sel} [{rng}]))"),
            lines_req,
        )
        counts: Counter = Counter()
        example: dict[str, tuple[str, str]] = {}
        samples = []
        for stream in lines.json()["data"]["result"]:
            level = stream["stream"].get("severity_text", stream["stream"].get("detected_level", "INFO")).upper()
            for ts, line, *_ in stream["values"]:
                key = f"{level}|{normalise(line)}"
                counts[key] += 1
                example.setdefault(key, (level, line))
                if len(samples) < 8:
                    samples.append({"ts": int(ts) / 1e9, "level": level, "line": line})
        patterns = [{"level": example[k][0], "pattern": example[k][1], "count": c} for k, c in counts.most_common(6)]
        return {"service": service, "time_range": time_range, "total_lines": total, "error_count": errors, "top_patterns": patterns, "samples": samples, "source": "loki"}

    # ---- Tempo ------------------------------------------------------------------------
    async def get_traces(self, service: str, status: str = "error") -> dict:
        now = int(time.time())
        cond = " && status=error" if status == "error" else ""
        r = await self.http.get(f"{self.tempo}/api/search", params={"q": f'{{resource.service.name="{service}"{cond}}}', "limit": 3, "start": now - 600, "end": now})
        found = r.json().get("traces", [])

        async def detail(t):
            d = (await self.http.get(f"{self.tempo}/api/traces/{t['traceID']}")).json()
            spans = []
            for batch in d.get("batches", []):
                for ss in batch.get("scopeSpans", []):
                    for sp in ss.get("spans", []):
                        st = sp.get("status", {})
                        spans.append(
                            {
                                "name": sp["name"],
                                "duration_ms": round((int(sp["endTimeUnixNano"]) - int(sp["startTimeUnixNano"])) / 1e6, 1),
                                "error": st.get("code") == "STATUS_CODE_ERROR",
                                **({"message": st["message"]} if st.get("message") else {}),
                            }
                        )
            spans.sort(key=lambda s: (not s["error"], -s["duration_ms"]))
            return {"trace_id": t["traceID"], "root_span": t.get("rootTraceName"), "duration_ms": t.get("durationMs"), "status": status, "spans": spans[:4]}

        traces = await asyncio.gather(*(detail(t) for t in found))
        err = await self._prom(_ERR.replace("{S,", f'{{service_name="{service}",').replace("{S}", f'{{service_name="{service}"}}'))
        return {"service": service, "status": status, "error_ratio": round(err or 0, 4), "traces": list(traces), "source": "tempo"}

    # ---- change log, topology ---------------------------------------------------------
    async def recent_changes(self, service: str, hours: int = 24) -> dict:
        if service != SERVICE:
            return {"service": service, "hours": hours, "changes": []}
        items = (await self.http.get(f"{self.app}/admin/changes", params={"hours": hours})).json()
        now = time.time()
        return {
            "service": service,
            "hours": hours,
            "changes": [{**{k: c[k] for k in ("type", "ref", "author", "summary")}, "minutes_ago": round((now - c["at"]) / 60, 1)} for c in items],
        }

    async def dependencies(self, service: str) -> dict:
        if service != SERVICE:
            return {"service": service, "dependencies": []}
        return {"service": service, "dependencies": (await self.http.get(f"{self.app}/admin/topology")).json()}

    # ---- remediation ------------------------------------------------------------------
    async def remediate(self, action_type: str, target: str, command: str, dry_run: bool = False) -> dict:
        record = {"ts": time.time(), "action_type": action_type, "target": target, "command": command, "dry_run": dry_run}
        steps = [s.strip() for s in command.split("&&") if s.strip()]
        parsed = []
        for s in steps:
            m = _OPS.match(s)
            if not m:
                return record | {"status": "FAILED", "output": [f"$ {s}", f"Not an ops command, rejected in live mode. {OPS_HELP.splitlines()[0]}"]}
            verb, svc, rest = m.group(1).lower(), m.group(2), m.group(3).strip()
            if svc != SERVICE:
                return record | {"status": "FAILED", "output": [f"$ {s}", f"unknown service '{svc}' (live mode manages {SERVICE})"]}
            parsed.append((s, re.sub(r"\s+", " ", verb), rest))

        if dry_run:
            return record | {"status": "DRY_RUN_OK", "output": [f"$ {command}", f"parsed {len(parsed)} ops step(s): " + "; ".join(p[1] for p in parsed)]}

        out = [f"$ {command}"]
        for raw, verb, rest in parsed:
            if verb == "set-config":
                values = dict(kv.split("=", 1) for kv in rest.split() if "=" in kv)
                r = await self.http.post(f"{self.app}/admin/config", json={k: _value(v) for k, v in values.items()})
                if r.status_code != 200:
                    return record | {"status": "FAILED", "output": out + [f"{raw}: {r.text[:200]}"]}
                st = r.json()
                out.append(f"config set ({', '.join(values)}); heap now {st['heap_used_ratio'] * 100:.0f}%")
            elif verb == "db terminate-idle":
                st = (await self.http.post(f"{self.app}/admin/db/terminate-idle")).json()
                out.append(f"terminated {st['terminated']} idle-in-transaction sessions")
            elif verb == "rollback":
                st = (await self.http.post(f"{self.app}/admin/rollback")).json()
                out.append(f"rolled back; now running {st['config']['release']}")
            elif verb == "restart":
                out.append(await self._restart())
        return record | {"status": "APPLIED", "output": out, "live": True}

    async def _restart(self) -> str:
        docker = shutil.which("docker")
        if not docker:
            return "docker CLI not found; restart skipped"
        proc = await asyncio.create_subprocess_exec(docker, "restart", CONTAINER, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proc.wait()
        for _ in range(30):
            try:
                if (await self.http.get(f"{self.app}/healthz", timeout=1)).status_code == 200:
                    return f"container {CONTAINER} restarted"
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        return f"container {CONTAINER} restarted but not healthy yet"

    # ---- Grafana annotations, fault injection ------------------------------------------
    async def annotate(self, service: str, text: str, tags: list[str]) -> dict:
        r = await self.http.post(
            f"{self.grafana}/api/annotations",
            json={"time": int(time.time() * 1000), "tags": ["ai-sre", *tags], "text": text, "dashboardUID": DASHBOARD_UID},
            auth=("admin", "admin"),
        )
        r.raise_for_status()
        return {"dashboard": f"{service} live", "id": r.json().get("id"), "service": service, "text": text}

    async def inject(self, fault: str) -> dict:
        r = await self.http.post(f"{self.app}/admin/faults/{fault}")
        r.raise_for_status()
        return r.json()

    async def heal_all(self) -> dict:
        return (await self.http.post(f"{self.app}/admin/reset")).json()
