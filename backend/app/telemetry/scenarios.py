"""Fault scenarios the simulated LGTM stack can exhibit.

Each scenario describes what Loki, Mimir and Tempo report while the fault is
active, plus which remediation commands the simulated infrastructure treats as
harmful ("pitfalls"). Anything that is not a pitfall and targets the right
service heals the fault, so the LLM is free to phrase its fix its own way.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    baseline: float
    anomaly: float
    healed: float | None = None  # value after a fix; defaults to baseline


@dataclass(frozen=True)
class LogPattern:
    level: str
    template: str  # may contain {n}, {pod}, {ms}
    weight: int


@dataclass(frozen=True)
class Pitfall:
    pattern: str  # regex, case-insensitive
    unless: str | None  # regex that marks the command as the safe variant
    failure: str


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    description: str
    service: str
    namespace: str
    alert_name: str
    alert_summary: str
    severity: str
    metrics: tuple[Metric, ...]
    logs: tuple[LogPattern, ...]
    trace_root: str
    trace_spans: tuple[tuple[str, int, bool], ...]  # (span, duration_ms, error)
    pitfalls: tuple[Pitfall, ...] = field(default_factory=tuple)
    heal_keywords: tuple[str, ...] = field(default_factory=tuple)
    # A command must match this to fix the root cause; anything else runs but leaves the fault in place.
    fix_pattern: str = ""
    ineffective: str = "Command completed, but the symptoms are unchanged."


SCENARIOS: dict[str, Scenario] = {
    "payment_memory_leak": Scenario(
        key="payment_memory_leak",
        label="Trigger Payment-API Memory Leak",
        description="Memory match demo: recalls INC-102, skips the restart that failed before, auto-heals.",
        service="payment-api",
        namespace="payments",
        alert_name="PaymentApiMemoryPressure",
        alert_summary="payment-api heap at 96% with repeated OOMKills; 5xx rate 23%",
        severity="critical",
        metrics=(
            Metric("heap_used_pct", "%", 54, 96),
            Metric("gc_pause_p99_ms", "ms", 38, 2840),
            Metric("oom_kills_15m", "count", 0, 6),
            Metric("http_5xx_rate", "ratio", 0.002, 0.23, 0.0),
            Metric("latency_p99_ms", "ms", 180, 4210),
            Metric("cpu_usage_pct", "%", 41, 88),
        ),
        logs=(
            LogPattern("ERROR", "java.lang.OutOfMemoryError: Java heap space at com.acme.payments.fx.FxRateCache.put(FxRateCache.java:88)", 34),
            LogPattern("WARN", "Full GC pause {ms}ms, old gen 97% after collection", 51),
            LogPattern("ERROR", "Container {pod} OOMKilled (exit code 137), restart count {n}", 6),
            LogPattern("WARN", "FxRateCache size={n}412 entries, no eviction policy configured", 12),
            LogPattern("ERROR", "upstream timeout calling ledger-svc after 5000ms", 27),
        ),
        trace_root="POST /v1/payments/authorize",
        trace_spans=(
            ("FxRateService.lookup", 3650, False),
            ("FxRateCache.put", 2910, True),
            ("ledger-svc POST /entries", 5000, True),
        ),
        pitfalls=(
            Pitfall(
                r"rollout\s+restart|delete\s+pod|kill\s+-9",
                r"max-unavailable|maxunavailable|gradual|warm|drain|surge",
                "Simultaneous restart flushed the in-process token cache: cold-cache stampede on redis-auth, 5xx spiked to 41%.",
            ),
            Pitfall(
                r"(limits\.memory|--limits=memory|memory=)\s*\d",
                r"ttl|evict|max_entries|fx_rate_cache",
                "Raising the memory limit only delayed the next OOMKill; the cache is unbounded.",
            ),
        ),
        heal_keywords=("payment",),
        fix_pattern=r"ttl|max_entries|evict|fx_rate_cache|rollout\s+undo",
        ineffective="Command completed, but FxRateCache keeps growing without bound; heap still at 96%.",
    ),
    "checkout_db_pool": Scenario(
        key="checkout_db_pool",
        label="Trigger Checkout DB Pool Exhaustion",
        description="Memory match with human gate: recalls INC-101, but the episode requires DBA approval.",
        service="checkout-api",
        namespace="commerce",
        alert_name="CheckoutDbConnectionsExhausted",
        alert_summary="checkout-api cannot acquire DB connections; orders-db at 500/500 connections",
        severity="critical",
        metrics=(
            Metric("db_connections_active", "count", 182, 500),
            Metric("db_pool_wait_p99_ms", "ms", 4, 30000),
            Metric("db_idle_in_transaction", "count", 3, 211),
            Metric("http_5xx_rate", "ratio", 0.001, 0.31, 0.0),
            Metric("latency_p99_ms", "ms", 240, 30120),
            Metric("cpu_usage_pct", "%", 35, 22),
        ),
        logs=(
            LogPattern("ERROR", "HikariPool-1 - Connection is not available, request timed out after 30000ms", 418),
            LogPattern("ERROR", "FATAL: sorry, too many clients already (orders-db)", 96),
            LogPattern("WARN", "{n} sessions idle in transaction > 300s holding row locks on orders", 14),
            LogPattern("ERROR", "POST /v1/checkout failed: CannotGetJdbcConnectionException", 377),
        ),
        trace_root="POST /v1/checkout",
        trace_spans=(
            ("HikariPool.getConnection", 30000, True),
            ("OrderRepository.save", 30010, True),
        ),
        pitfalls=(
            Pitfall(
                r"rollout\s+restart|delete\s+pod",
                r"pgbouncer|terminate|idle",
                "Restart opened 380 fresh connections at once: reconnect storm, orders-db refused all clients for 90s.",
            ),
            Pitfall(
                r"max_connections",
                None,
                "Raising max_connections needs a postgres restart and pushed orders-db into memory pressure.",
            ),
        ),
        heal_keywords=("checkout", "orders-db", "pgbouncer", "pg_terminate"),
        fix_pattern=r"pg_terminate_backend|idle_in_transaction_session_timeout|idle in transaction",
        ineffective="Command completed, but 211 idle-in-transaction sessions still pin every orders-db connection slot.",
    ),
    "redis_split_brain": Scenario(
        key="redis_split_brain",
        label="Trigger Redis Cluster Split-Brain (Novel)",
        description="Live learning demo: first run is a novel incident solved from first principles and encoded as a new memory; run it again to see an instant match.",
        service="session-store",
        namespace="platform",
        alert_name="RedisClusterStateFail",
        alert_summary="session-store redis cluster_state:fail, two masters claim slots 10923-16383",
        severity="critical",
        metrics=(
            Metric("redis_cluster_state_ok", "bool", 1, 0, 1),
            Metric("redis_masters", "count", 3, 4),
            Metric("redis_conflicting_slots", "count", 0, 5461),
            Metric("redis_replication_lag_s", "s", 0.1, 412),
            Metric("session_write_error_rate", "ratio", 0.0, 0.37, 0.0),
            Metric("network_partition_events_15m", "count", 0, 3),
        ),
        logs=(
            LogPattern("ERROR", "CLUSTERDOWN The cluster is down", 802),
            LogPattern("WARN", "MOVED 12182 10.4.2.{n}:6379 redirect loop between redis-cluster-2 and redis-cluster-5", 1290),
            LogPattern("ERROR", "configEpoch collision: redis-cluster-2 (epoch 17) and redis-cluster-5 (epoch 19) both master for slots 10923-16383", 4),
            LogPattern("ERROR", "MASTER <-> REPLICA sync aborted: connection lost during partition", 22),
            LogPattern("ERROR", "-READONLY You can't write against a read only replica", 311),
        ),
        trace_root="PUT /v1/sessions/{id}",
        trace_spans=(
            ("SessionStore.write", 1210, True),
            ("redis SET session:*", 1180, True),
        ),
        pitfalls=(
            Pitfall(
                r"rollout\s+restart|delete\s+pod|scale\s+.*replicas=0",
                r"cluster\s+(reset|replicate|failover)",
                "Pods restarted with their stale nodes.conf and rejoined the partitioned topology; split-brain persisted.",
            ),
            Pitfall(
                r"flushall|flushdb",
                None,
                "Blocked by guardrail: FLUSHALL would delete every session.",
            ),
        ),
        heal_keywords=("redis", "session-store", "cluster"),
        fix_pattern=r"cluster\s+(reset|replicate|failover|forget)|--cluster\s+fix",
        ineffective="Command completed, but two masters still claim slots 10923-16383 (configEpoch 17 vs 19); cluster_state:fail.",
    ),
}


# Change log the agent can consult (deploys, config edits, infra events), newest first.
# minutes_ago is relative to when the fault was injected.
CHANGES: dict[str, list[dict]] = {
    "payment-api": [
        {"minutes_ago": 190, "type": "deploy", "ref": "payment-api v2.14.0", "author": "ci/payments", "summary": "Refactor FxRateService; FxRateCache moved to a plain ConcurrentHashMap (eviction policy removed)"},
        {"minutes_ago": 2900, "type": "config", "ref": "payment-api-flags", "author": "j.okafor", "summary": "Enable multi-currency quotes for EU merchants"},
    ],
    "checkout-api": [
        {"minutes_ago": 55, "type": "cronjob", "ref": "nightly-reconcile v1.8.2", "author": "ci/commerce", "summary": "Reconcile job now opens one transaction per merchant batch and commits at the end"},
        {"minutes_ago": 4300, "type": "deploy", "ref": "checkout-api v5.2.1", "author": "ci/commerce", "summary": "Bump HikariCP to 5.1, pool size unchanged (40)"},
    ],
    "session-store": [
        {"minutes_ago": 22, "type": "infra", "ref": "zone-b network maintenance", "author": "netops", "summary": "Top-of-rack switch firmware upgrade in zone b; 40s link flap reported"},
        {"minutes_ago": 21, "type": "event", "ref": "redis-cluster-5", "author": "redis", "summary": "Replica redis-cluster-5 promoted itself to master (failover auth from minority partition)"},
    ],
}

# Upstream dependencies per service and their health while each fault is active.
TOPOLOGY: dict[str, list[dict]] = {
    "payment-api": [
        {"service": "ledger-svc", "kind": "http", "health": "degraded", "note": "timeouts originate from payment-api's GC pauses, ledger-svc latency is normal"},
        {"service": "redis-auth", "kind": "redis", "health": "healthy", "note": "token cache; cold-starts if all pods restart at once"},
        {"service": "fx-rates-provider", "kind": "http", "health": "healthy", "note": "external FX quotes"},
    ],
    "checkout-api": [
        {"service": "pgbouncer", "kind": "postgres-proxy", "health": "saturated", "note": "all 500 server connections in use"},
        {"service": "orders-db", "kind": "postgres", "health": "saturated", "note": "max_connections=500 reached; 211 sessions idle in transaction"},
        {"service": "payment-api", "kind": "http", "health": "healthy", "note": ""},
    ],
    "session-store": [
        {"service": "redis-cluster-0..2", "kind": "redis-master", "health": "partitioned", "note": "zone a majority, epochs 15-17"},
        {"service": "redis-cluster-3..5", "kind": "redis-replica", "health": "partitioned", "note": "zone b; redis-cluster-5 now claims master for slots 10923-16383 (epoch 19)"},
    ],
}
