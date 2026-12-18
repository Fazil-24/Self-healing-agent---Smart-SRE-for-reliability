"""Runtime configuration, loaded from backend/.env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_RCA_MODEL = os.getenv("GROQ_RCA_MODEL", "openai/gpt-oss-120b")
GROQ_TRIAGE_MODEL = os.getenv("GROQ_TRIAGE_MODEL", "openai/gpt-oss-20b")

_chroma = Path(os.getenv("CHROMA_DIR", "./data/chroma"))
CHROMA_DIR = _chroma if _chroma.is_absolute() else (BASE_DIR / _chroma).resolve()

MATCH_THRESHOLD = float(os.getenv("MEMORY_MATCH_THRESHOLD", "0.75"))
TRUSTED_PRECEDENT_THRESHOLD = 0.90  # match strong enough to inherit a past fix's trust
AUTO_APPROVE_CONFIDENCE = 0.90
MAX_REMEDIATION_ATTEMPTS = 3

# Live mode: the real LGTM stack from live/docker-compose.yml
# Set LIVE_ENABLED=false when hosted (e.g. on Render): Live mode needs the local Docker stack.
LIVE_ENABLED = os.getenv("LIVE_ENABLED", "true").strip().lower() not in ("0", "false", "no")
LIVE_GRAFANA = os.getenv("LIVE_GRAFANA_URL", "http://localhost:3000").rstrip("/")
LIVE_PROMETHEUS = os.getenv("LIVE_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
LIVE_LOKI = os.getenv("LIVE_LOKI_URL", "http://localhost:3100").rstrip("/")
LIVE_TEMPO = os.getenv("LIVE_TEMPO_URL", "http://localhost:3200").rstrip("/")
LIVE_APP = os.getenv("LIVE_APP_URL", "http://localhost:8081").rstrip("/")
LIVE_VERIFY_TIMEOUT = 150  # seconds to wait for real metrics to recover after a fix
LIVE_STABILITY_SEC = 35  # how long the service must stay healthy (catches fixes that only help briefly)
LIVE_WATCH_INTERVAL = 5

# Optional regex for extra origins, e.g. Vercel preview URLs: https://.*\.vercel\.app
CORS_ORIGIN_REGEX = os.getenv("CORS_ORIGIN_REGEX", "").strip() or None

# Comma-separated. A bare host (what Render's Blueprint passes) is treated as https://host.
CORS_ORIGINS = [
    o if "://" in o else f"https://{o}"
    for o in (x.strip().rstrip("/") for x in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","))
    if o
]


def groq_enabled() -> bool:
    return bool(GROQ_API_KEY) and not GROQ_API_KEY.startswith("gsk_your")
