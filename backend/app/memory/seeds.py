"""Three historical incidents pre-seeded into episodic memory on first start."""

SEED_EPISODES = [
    {
        "incident_id": "INC-101",
        "memory_no": 1,
        "title": "orders-db connection exhaustion from idle-in-transaction workers",
        "service": "checkout-api",
        "symptom_signature": (
            "service checkout-api. log errors: HikariPool- - Connection is not available, request timed out after ms; "
            "FATAL: sorry, too many clients already (orders-db); POST /v1/checkout failed: CannotGetJdbcConnectionException; "
            "sessions idle in transaction > s holding row locks on orders. "
            "metric anomalies: db connections active high, db pool wait p99 ms high, db idle in transaction high, "
            "http 5xx rate high, latency p99 ms high. "
            "failing trace POST /v1/checkout: HikariPool.getConnection error, OrderRepository.save error."
        ),
        "root_cause": (
            "A batch job leaked transactions that stayed 'idle in transaction', pinning 200+ orders-db connections "
            "until the server hit max_connections and every checkout request timed out acquiring one."
        ),
        "failed_attempts": [
            {
                "attempt": 1,
                "action": "Rolling restart of checkout-api",
                "command": "kubectl -n commerce rollout restart deployment/checkout-api",
                "outcome": "FAILED",
                "reason": "Reconnect storm: 380 pods' pools reconnected at once and orders-db refused all clients for 90s.",
            }
        ],
        "winning_fix": {
            "action": "Scale connection pool + drain stale workers",
            "action_type": "sql+kubectl",
            "command": (
                "kubectl -n commerce scale deployment/pgbouncer --replicas=4 && "
                "psql -h orders-db -c \"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE state='idle in transaction' AND state_change < now() - interval '5 minutes'\""
            ),
            "outcome": "SUCCEEDED",
            "duration_sec": 28,
        },
        "resolution_time_sec": 1740,
        "timestamp": "2026-08-21T14:02:00Z",
        "requires_approval": True,
        "approval_policy": "Terminating database sessions needs DBA sign-off.",
        "source": "seed",
        "occurrences": 1,
    },
    {
        "incident_id": "INC-102",
        "memory_no": 2,
        "title": "payment-api heap exhaustion from unbounded FxRateCache",
        "service": "payment-api",
        "symptom_signature": (
            "service payment-api. log errors: java.lang.OutOfMemoryError: Java heap space at "
            "com.acme.payments.fx.FxRateCache.put(FxRateCache.java); Full GC pause ms, old gen % after collection; "
            "upstream timeout calling ledger-svc after ms; Container <pod> OOMKilled (exit code ), restart count. "
            "metric anomalies: heap used pct high, gc pause p99 ms high, oom kills 15m high, http 5xx rate high, latency p99 ms high. "
            "failing trace POST /v1/payments/authorize: FxRateService.lookup slow, FxRateCache.put error, ledger-svc POST /entries error."
        ),
        "root_cause": (
            "Release v2.14.0 removed the eviction policy from FxRateCache. The cache grew without bound until the JVM "
            "spent most of its time in full GC and pods were OOMKilled, timing out authorizations."
        ),
        "failed_attempts": [
            {
                "attempt": 1,
                "action": "Rolling restart of payment-api",
                "command": "kubectl -n payments rollout restart deployment/payment-api",
                "outcome": "FAILED",
                "reason": "Cold-cache stampede: all pods dropped their token cache at once and 5xx spiked to 41%.",
            },
            {
                "attempt": 2,
                "action": "Raise memory limit to 6Gi",
                "command": "kubectl -n payments set resources deployment/payment-api --limits=memory=6Gi",
                "outcome": "FAILED",
                "reason": "Only delayed the next OOMKill by about 9 minutes; the cache is unbounded.",
            },
        ],
        "winning_fix": {
            "action": "Bound FxRateCache (TTL + max entries) and drain leaking workers one at a time",
            "action_type": "kubectl",
            "command": (
                "kubectl -n payments set env deployment/payment-api FX_RATE_CACHE_TTL=300s FX_RATE_CACHE_MAX_ENTRIES=50000 && "
                "kubectl -n payments patch deployment/payment-api -p "
                "'{\"spec\":{\"strategy\":{\"rollingUpdate\":{\"maxUnavailable\":1,\"maxSurge\":1}}}}'"
            ),
            "outcome": "SUCCEEDED",
            "duration_sec": 34,
        },
        "resolution_time_sec": 2310,
        "timestamp": "2026-10-03T03:12:00Z",
        "requires_approval": False,
        "approval_policy": "",
        "source": "seed",
        "occurrences": 1,
    },
    {
        "incident_id": "INC-103",
        "memory_no": 3,
        "title": "inventory-service Kafka consumer rebalance storm",
        "service": "inventory-service",
        "symptom_signature": (
            "service inventory-service. log errors: Consumer group inventory-sync is rebalancing; "
            "CommitFailedException: commit cannot be completed since the group has already rebalanced; "
            "consumer poll timeout has expired, max.poll.interval.ms exceeded, leaving group. "
            "metric anomalies: kafka consumer lag high, consumer rebalances per minute high, stock sync delay s high. "
            "failing trace consume inventory.events: StockProjector.apply slow, KafkaConsumer.commitSync error."
        ),
        "root_cause": (
            "A slow downstream write made each poll batch exceed max.poll.interval.ms, so consumers were evicted, "
            "triggering continuous rebalances and growing lag."
        ),
        "failed_attempts": [
            {
                "attempt": 1,
                "action": "Add partitions to inventory.events",
                "command": "kafka-topics --alter --topic inventory.events --partitions 48",
                "outcome": "FAILED",
                "reason": "More partitions triggered another full rebalance and broke per-SKU ordering.",
            }
        ],
        "winning_fix": {
            "action": "Shrink poll batches and switch to cooperative-sticky assignment",
            "action_type": "kubectl",
            "command": (
                "kubectl -n inventory set env deployment/inventory-service KAFKA_MAX_POLL_RECORDS=200 "
                "KAFKA_MAX_POLL_INTERVAL_MS=600000 KAFKA_PARTITION_ASSIGNMENT_STRATEGY=cooperative-sticky"
            ),
            "outcome": "SUCCEEDED",
            "duration_sec": 41,
        },
        "resolution_time_sec": 3120,
        "timestamp": "2026-11-11T19:47:00Z",
        "requires_approval": False,
        "approval_policy": "",
        "source": "seed",
        "occurrences": 1,
    },
]
