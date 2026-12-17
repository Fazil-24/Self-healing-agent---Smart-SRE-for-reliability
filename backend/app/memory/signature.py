"""Turns raw LGTM telemetry into a compact, embeddable symptom signature.

Numbers, pod hashes and IPs are normalised away so two occurrences of the same
failure mode embed close together even when the exact values differ.
"""

from __future__ import annotations

import re

_POD = re.compile(r"\b[a-z0-9-]+-[0-9a-f]{2,}c?-[a-z0-9]{4}\b")
_IP = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b")
_NUM = re.compile(r"\b\d[\d,.]*\b")


def normalise(line: str) -> str:
    line = _POD.sub("<pod>", line)
    line = _IP.sub("<ip>", line)
    line = _NUM.sub("", line)
    return re.sub(r"\s{2,}", " ", line).strip(" ,:")


def build_signature(service: str, logs: dict, metrics: dict, traces: dict, alert: str | None = None) -> dict:
    """Returns {"text": embeddable string, "highlights": structured view for the UI}.

    alert: the firing alert rule (live mode), split into words and put first, since it names the failing resource."""
    patterns = [p for p in logs.get("top_patterns", []) if p["level"] in ("ERROR", "WARN")][:5]
    log_terms = [normalise(p["pattern"]) for p in patterns]

    anomalies = []
    for name, m in metrics.get("metrics", {}).items():
        if not m.get("anomalous"):
            continue
        direction = "high" if m["current"] > m["baseline"] else "low"
        anomalies.append({"name": name, "current": m["current"], "baseline": m["baseline"], "unit": m["unit"], "direction": direction})
    metric_terms = [f"{a['name'].replace('_', ' ')} {a['direction']}" for a in anomalies]

    span_terms: list[str] = []
    root = None
    for t in traces.get("traces", [])[:1]:
        root = t["root_span"]
        span_terms = [f"{s['name']} {'error' if s['error'] else 'slow'}" for s in t["spans"]]

    alert_words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", alert).lower() if alert else ""
    text = (
        (f"alert {alert_words}. " if alert else "")
        + f"service {service}. "
        f"log errors: {'; '.join(log_terms) or 'none'}. "
        f"metric anomalies: {', '.join(metric_terms) or 'none'}. "
        f"failing trace {root or 'none'}: {', '.join(span_terms) or 'none'}."
    )
    return {
        "text": text,
        "highlights": {
            "service": service,
            "error_count": logs.get("error_count", 0),
            "log_patterns": [{"level": p["level"], "pattern": p["pattern"], "count": p["count"]} for p in patterns],
            "metric_anomalies": anomalies,
            "trace_root": root,
            "trace_spans": span_terms,
            "error_ratio": traces.get("error_ratio", 0),
        },
    }
