# AI SRE: Self-Healing Infrastructure Agent

An autonomous SRE agent that sweeps the LGTM stack (Loki, Grafana, Tempo, Mimir) over **MCP**, recalls past incidents from an **episodic memory** (including the fixes that *failed*), then hands off to a **tool-calling investigation agent** on **Groq** (`openai/gpt-oss-120b`) that decides for itself what to check. A tiered-autonomy / human-in-the-loop gate decides whether the fix runs; the result is verified and written back to memory. Everything streams live into the UI.

```
detect ─► telemetry_sweep (MCP: Loki ∥ Mimir ∥ Tempo) ─► memory_lookup (ChromaDB)
       ─► investigate: agent loop (Groq picks tools: changes, dependencies, logs, metrics, traces … → submit_rca)
       ─► policy gate ─► ⏸ interrupt_before=execute_fix ─► execute_fix (MCP infra, dry-run first)
       ─► verify_fix (MCP re-query) ─┬─► encode_memory (+ Grafana annotation) ─► END
                                     ├─► investigate   (again, with the failed attempt; max 3 attempts)
                                     └─► escalate
```

It runs in two modes: **Simulated** (built-in scenarios, nothing to install) and **Live** (a real Grafana LGTM stack and a real service in Docker; see [Live mode](#live-mode-a-real-grafana-lgtm-stack)).

The UI follows those steps as **Detect → Recall → Investigate → Decide → Fix → Verify & learn**, one focused view per step, in light or dark theme. Raw MCP calls and model reasoning are in the **Inspect** drawer; all remembered incidents are on the **Memory** page.

## Quick start (about 2 minutes)

You need **Python 3.11–3.13** (ChromaDB's ONNX runtime has no 3.14+ wheels yet) and **Node 18+**.
If your default Python is newer, `pip install uv` and use `uv venv --python 3.12` instead of `python -m venv`.

**Backend** (terminal 1):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

On macOS/Linux use `source .venv/bin/activate` and `cp`. The first start downloads the 80 MB `all-MiniLM-L6-v2` embedding model and seeds 3 historical incidents.

**Frontend** (terminal 2):

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

### Groq

Put your key in `backend/.env` (`GROQ_API_KEY=gsk_...`). Without a key, or if a Groq call fails, a deterministic **offline agent** runs the same loop with scripted tool choices, so the demo always completes. The UI labels which engine produced each result.

On Groq's free tier, `gpt-oss-120b` is limited to 8,000 tokens per minute. Each agent turn resends the conversation, so back-to-back incidents can hit it; the agent then waits out the limit (it says so in the reasoning) instead of failing, which can add 10–30s to an incident.

## Demo script

Pick a scenario on the start screen, or use **Simulate incident** in the header:

| | Scenario | What happens |
|---|---|---|
| **A** | Payment-API memory leak | 97% match with seeded `INC-102`. The rolling restart and memory-limit bump that failed last time are skipped (red callout), the bounded-cache fix is reused (green callout), the gate auto-approves, and the episode is reinforced. |
| **B** | Redis split-brain (novel) | **First run:** `NOVEL_ANOMALY (0% match)`. RCA from first principles, paused for human approval. If the first fix doesn't remove the split-brain, verification catches it and Groq re-plans. The result is encoded as **New Episode #04**, including any failed attempt. **Second run:** ~100% match with #04; the agent skips the fix that failed, applies the one that worked, and auto-heals with no human needed. |
| **C** | Checkout DB pool exhaustion | 99% match with `INC-101`, but that episode carries a DBA approval policy, so the graph pauses for **Approve / Edit / Reject**. |

To see the retry loop, use **Edit command** on B's approval card and approve a known-bad command such as `kubectl -n platform rollout restart statefulset/redis-cluster`. It fails verification, the agent investigates again with the failed attempt, and the episode it learns includes that failure as a pitfall for next time.

**Reset to seeds** on the Memory page restores the 3 seeded episodes.

## Live mode: a real Grafana LGTM stack

The header has a **Simulated | Live** switch. In Live mode nothing is scripted. The agent works against a real observability stack and a real service, both in Docker:

- **`grafana/otel-lgtm`**: Grafana, Loki, Tempo, Prometheus and an OpenTelemetry collector in one container. You don't install Grafana separately.
- **`payment-api`** (`live/demo-app/app.py`): a small FastAPI service with its own load generator (8 req/s). It sends real logs, metrics and traces over OTLP, and has three fault switches that cause real misbehaviour.

Start it (Docker Desktop must be running):

```powershell
docker compose -f live/docker-compose.yml up -d --build
```

Grafana is at http://localhost:3000 (anonymous admin, no login) and payment-api at http://localhost:8081. When the backend sees the stack, the **Live** option turns on. The first switch also provisions a Grafana dashboard, **payment-api · AI SRE live**.

**What changes in Live mode**

| | Simulated | Live |
|---|---|---|
| Who opens the incident | You pick a scenario | An alert watcher evaluates rules against Prometheus every 5s and pages the agent when one fires. You only break the service. |
| `loki_query_logs` | Scenario data | Loki `query_range` and `count_over_time`, grouped into patterns |
| `mimir_get_metrics` | Scenario data | PromQL for 5xx rate, p99, heap, DB pool, traffic |
| `tempo_get_traces` | Scenario data | Tempo TraceQL search plus full trace fetch (span errors and messages) |
| `deploy_list_recent_changes`, `topology_get_dependencies` | Scenario data | The service's real change log and pool state |
| `infra_execute_remediation` | Simulated effect | Real actions through a small `ops` command set: `ops set-config`, `ops db terminate-idle`, `ops rollback`, `ops restart` (a real `docker restart`) |
| Verification | One re-query | Polls Prometheus until the service is healthy **and stays healthy for 35s**. A restart that only helps for a few seconds fails verification. |
| `grafana_create_annotation` | Logged | A real annotation on the Grafana dashboard (purple markers) |
| Memory | Seeded collection | Its own collection, empty at first, learned only from live incidents. A memory only matches if the same alert rule fired, so different failures of one service aren't confused. |

**Live demo script**

1. Switch to **Live**. The strip under the header shows payment-api's real golden signals, with links to the Grafana dashboard and to Explore for logs, metrics and traces. Open Grafana in a second window, or use the **Grafana** tab, which embeds the dashboard.
2. **Break something → Leak memory.** Heap climbs in Grafana. About 20–30s later the `PaymentApiHeapPressure` alert fires and the agent is paged. With empty live memory the incident is novel, so it pauses for your approval.
3. Approve. Watch the fix land in Grafana: heap drops, errors stop, and the agent's annotation appears. The episode is written to **Live memory**.
4. **Leak memory again.** This time the agent recalls the episode, skips any fix that failed before, and (with a ≥ 90% match) heals on its own.
5. Try **Leak DB connections** and **Ship a bad release**. If you approve a weak fix (edit the command to `ops restart payment-api`), the service looks fine briefly, the stability window catches the regression, and the agent re-plans.

**Restore payment-api to healthy** in the Break dialog resets the service without the agent. Stop everything with `docker compose -f live/docker-compose.yml down` (add `-v` to also forget the service's persisted config).

The endpoints can be changed in `backend/.env`: `LIVE_GRAFANA_URL`, `LIVE_PROMETHEUS_URL`, `LIVE_LOKI_URL`, `LIVE_TEMPO_URL`, `LIVE_APP_URL`.

## Hosting on Render (Simulated mode)

`render.yaml` is a Render Blueprint that creates two free services from this repo:

- **self-healing-sre-api**: the FastAPI backend (Python web service, Live mode switched off with `LIVE_ENABLED=false`).
- **self-healing-sre**: the React frontend (static site; free and doesn't use instance hours).

In Render: **New → Blueprint**, pick this repository, then fill in `GROQ_API_KEY`, `CORS_ORIGINS` (the frontend's `https://….onrender.com` address) and `VITE_API_URL` (the backend's address).

Free-tier notes: the backend sleeps after 15 minutes without visitors, and the first visit after that takes 1–2 minutes. Learned memories reset when it sleeps. Live mode stays a local, Docker-only feature.

## How the pieces fit

| Area | Location | Notes |
|---|---|---|
| MCP server | `backend/app/mcp_server/server.py` | Official `mcp` SDK. Tools: `loki_query_logs`, `mimir_get_metrics`, `tempo_get_traces`, `deploy_list_recent_changes`, `topology_get_dependencies`, `grafana_create_annotation`, `infra_execute_remediation`. Runs standalone over stdio: `python -m app.mcp_server.server`. |
| MCP client | `backend/app/mcp_client.py` | One long-lived `ClientSession` over in-memory streams, so every call is real JSON-RPC `tools/call`, mirrored to the UI with latency. |
| Simulated infra | `backend/app/telemetry/cluster.py`, `scenarios.py` | Scenario-driven Loki/Mimir/Tempo data, plus remediation semantics: known pitfall commands fail, commands that miss the root cause run without effect (so verification fails), and only root-cause fixes heal. |
| Live adapter | `backend/app/telemetry/live.py`, `source.py` | Same interface over the real Prometheus, Loki, Tempo and Grafana HTTP APIs and the demo service's ops API. `source.py` routes every MCP tool to the active mode. |
| Live stack | `live/` | `docker-compose.yml` (otel-lgtm + payment-api) and the instrumented demo service. |
| Episodic memory | `backend/app/memory/` | ChromaDB with cosine similarity over a normalised symptom signature. Stores `root_cause`, `failed_attempts`, `winning_fix`, `resolution_time_sec`, `requires_approval`, `occurrences`. |
| Investigation agent | `backend/app/llm/engine.py` | `ChatGroq` + `bind_tools` on `gpt-oss-120b` (temperature 0.1). Streams reasoning each turn, calls the investigation tools through the MCP gateway (never the remediation tool), and finishes with `submit_rca`. Max 7 turns; waits out rate limits; offline fallback included. |
| Graph | `backend/app/agent/graph.py` | LangGraph `StateGraph` + `MemorySaver`, `interrupt_before=["execute_fix"]`, plus the policy gate (`apply_policy`). |
| HITL runner | `backend/app/agent/runner.py` | Resumes immediately on AUTO. On HITL it waits for the UI; edits are applied with `aupdate_state`. |
| API / SSE | `backend/app/main.py` | `GET /api/stream` (SSE), `POST /api/incidents/simulate`, `/approve`, `/reject`, `GET /api/memories`, `POST /api/memories/reset`, `GET /api/health`, `POST /api/mode`, `POST /api/live/faults/{fault}`, `POST /api/live/reset`. |
| UI | `frontend/src/` | React + Vite + Tailwind v4 + Framer Motion + Lucide. |

### Autonomy policy (`apply_policy`)

The model proposes a risk level and a confidence score; the gate then applies deterministic rules, and every rule that fired is listed in the UI:

- **Novel incident** (no match ≥ 75%): forced to `CRITICAL`, confidence capped at 85%, human approval.
- **Recalled episode with `requires_approval`**: `CRITICAL` (for example, DBA sign-off for terminating DB sessions).
- **Trusted precedent** (match ≥ 90%, no failures this run): `LOW`, with confidence calibrated up to the match score.
- **Partial match** (75–90%): the episode is shown to the agent as a hint, but the result is `CRITICAL`, so a human approves.
- **An attempt already failed in this incident**, or **destructive command** (FLUSHALL, DROP, delete namespace, `cluster reset hard`, `--force`, ...): `CRITICAL`.
- **Auto-execute** only when the result is `LOW` and confidence ≥ 90%.

### Memory consolidation

When a trusted precedent (≥ 90% match) is reused and works on the first try, the agent **reinforces** that episode (`occurrences += 1`) instead of storing a near-duplicate. **New episodes** are written for novel incidents, for partial matches, and for any run that learned something new (a failed attempt).
