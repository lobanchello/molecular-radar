from prometheus_client import Counter, Gauge, Histogram

JOBS = Counter("radar_jobs_total", "Worker job outcomes", ["outcome"])
DURATION = Histogram("radar_job_duration_seconds", "Attempt duration")
ENQUEUE = Counter("radar_enqueue_total", "Publish outcomes", ["outcome"])
RECOVERED = Counter(
    "radar_jobs_recovered_total", "Expired leases recovered", ["outcome"]
)
PENDING = Gauge("radar_queue_pending", "Pending runs in PostgreSQL")
OLDEST = Gauge("radar_queue_oldest_age_seconds", "Oldest pending run age")
RUNNING = Gauge("radar_queue_running", "Running runs in PostgreSQL")
WORKERS = Gauge("radar_workers_alive", "Worker heartbeat keys in Redis")
LAG = Gauge("radar_stream_lag", "Consumer group lag; -1 if unavailable")
UNACKED = Gauge(
    "radar_stream_unacknowledged", "Unacknowledged stream entries; -1 if unavailable"
)
RECONCILE_OK = Gauge("radar_reconcile_ok", "Last reconciliation scan succeeded")
REDIS_OK = Gauge("radar_redis_ok", "Last Redis observation succeeded")
