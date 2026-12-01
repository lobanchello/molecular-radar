# Redis / Taskiq / Worker — backend stage

## Architecture and invariants

PostgreSQL is the source of truth for accepted runs, attempts, leases, retry dates and final results. Redis Streams / Taskiq transports only `run_id`, `trace_id` (Taskiq adds its own job ID). No result backend and no SmartRetryMiddleware. No network calls from a PostgreSQL transaction. No frontend or public schema changes: `POST /api/v1/runs` returns 202 after the DB commit, including if publication failed; with no configured pipeline it returns 503 `PIPELINE_UNAVAILABLE` before creating a run. `GET /health` now verifies DB and Redis and returns `503 REDIS_UNAVAILABLE` on a Redis outage, with the old successful JSON unchanged. Existing ACL is unchanged. Read/auth endpoints continue working if Redis is down. Administrative access does not bypass ACL.

`last_enqueued_at` is a committed publication **reservation**, not evidence of broker delivery. Conditional UPDATE permits at most one publisher per reservation window. A crash before XADD delays retry until the reservation expires; a crash after XADD may duplicate it. Reconciler is independent of Taskiq, scans PostgreSQL every 15 seconds, recovers expired running jobs, expires pending jobs past the configured lifetime, and re-enqueues due pending rows. It must remain running. It never uses a network operation inside a DB transaction. It selects expired leases with `FOR UPDATE SKIP LOCKED`; reservation UPDATE protects concurrent publishers. A long backlog can produce duplicate deliveries every reservation window; claim is idempotent. Redis delivery at least once, not exactly once. Redis consumer group starts at `0`, xread_count 1, ACK manual after durable state/no-op. No destructive stream trim by default: for the MVP retain the stream, monitor Redis disk and memory; later implement safe acknowledged-entry retention (do not XTRIM/MAXLEN arbitrary live messages).

`claim` conditionally changes pending -> running and increments attempt_count, sets random attempt_id and heartbeat. Every attempt has a separate lease; attempts cannot overwrite another attempt's progress, source status, or final release. On stale heartbeat the reconciler can retry with a new lease. Heartbeat uses a separate DB session; if it cannot be renewed, the worker cancels processing and does not ACK. Startup of FastAPI no longer touches active runs. Terminal completed/partial/failed are not reclaimed. No automatic taskiq retries; retry schedule and count are in the DB. TemporaryError/TimeoutError and selected transient DB SQLSTATEs retry; PermanentError and unclassified bugs fail. RateLimitError uses parsed Retry-After (seconds or HTTP-date). Full jitter bounded by cap, Retry-After can exceed cap but cannot extend the retry window; 3 attempts total, default 15-minute timeout / 60-minute overall queue window. Source status starts fresh per retry. Failure history across attempts is in structured logs; current API errors are last/current attempt, not a complete historical attempt journal.

### Future real pipeline contract

Configure `PIPELINE_FACTORY=your_module:factory`. In every process the module must be importable; it must not start network calls during import. The factory is sync and accepts `AttemptContext`, returning an executor implementing `async execute(context: RunDetail) -> RunOutput`. Worker calls it once per acquired attempt. Use `attempt.update_progress(...)` for run/source progress, and `async with attempt.transaction() as session:` for all intermediate DB writes; it locks the run and verifies the lease. Build network results outside the transaction; deduplicate raw records by existing stable keys/content hashes; create a private snapshot per attempt and attach it only through `RunService.complete`. Do not reuse uncommitted attempt output or perform irreversible side effects outside this fence. Idempotency for external calls must be designed by the adapter, and retries of side effects require provider keys. Orphan private snapshots created by interrupted attempts may remain; cleanup is a separate maintenance job. The queue stage cannot guarantee correctness of future pipeline adapters that bypass the fenced API. Set connect/read limits in external clients separately; use `parse_retry_after` when mapping HTTP 429; raise TemporaryError/PermanentError explicitly. Do not retry every exception. Completion still validates the frozen release, source coverage, snapshot and evidence using the original service.

```python
from radar.core.exceptions.tasks import TemporaryError
from radar.services.runs import RunOutput

class Executor:
    def __init__(self, attempt):
        self.attempt = attempt

    async def execute(self, context):
        # fetch and validate outside transaction; then use attempt.transaction()
        # and attempt.update_progress(...). Return a real RunOutput only.
        raise NotImplementedError

def factory(attempt):
    return Executor(attempt)
```

### Metrics

Three local Prometheus exporters, default 127.0.0.1:9101 (API), 9102 (worker), 9103 (reconciler); scrape `/metrics`. Single API process and one worker process per port; for multiple workers disable local exporter with `*_METRICS_PORT=0` or use separate container/port. Each process owns its counters; scrape and aggregate with PromQL. Worker heartbeat keys expire automatically; `radar_workers_alive=-1` indicates Redis unavailable, not zero workers. Stream lag and pending count use XINFO GROUPS (not XLEN). Counters for outcomes, duration histogram, publication failures, recovered attempts, DB pending/oldest/running and Redis/reconciliation health. Queue IDs are in structured logs, not metric labels. `docs/queue-alerts.yml` provides example alert rules for a future Prometheus with target job `radar-reconciler`; no Alertmanager/Sentry/Grafana deployment or remote notifications yet. Metrics ports must not be proxied publicly. Job logs include safe run/trace/job IDs, attempt, outcome, and worker identifier; raw secrets or upstream error bodies are never intentionally logged by application code. Third-party logs should remain at INFO or above.

## Windows local development (PowerShell)

Before applying migration, stop existing backend/worker. Do not reset/delete any real database. For migration backup use your usual PostgreSQL backup process. Add dependencies via `uv sync` and commit updated `uv.lock`. `REDIS_URL` overrides REDIS_HOST/PORT/DB/PASSWORD, secret fields are repr-excluded. Run Redis locally using Docker Desktop Linux containers:

```powershell
docker volume create radar_redis_data
docker run -d --name radar-redis -p 127.0.0.1:6379:6379 -v radar_redis_data:/data redis:7.4-alpine redis-server --appendonly yes --maxmemory-policy noeviction
docker exec radar-redis redis-cli ping
```

This is loopback-only dev Redis with no password. Never expose this port externally. If container exists use `docker start radar-redis`. Deployment will use authenticated private Redis and Compose secrets. Stop it with `docker stop radar-redis`; do not delete the volume if you want to preserve messages.

In backend `.env` set `REDIS_HOST=127.0.0.1`, `REDIS_PORT=6379`, `REDIS_DB=0` (or omit to use defaults). Do not set empty REDIS_URL. Set `PIPELINE_FACTORY` only when real implementation exists; no fake clinical releases by default. `uv run alembic upgrade head`, `uv run alembic check`, `uv run pytest -v -rs`. Use `uv run python scripts/export_openapi.py` if desired; frontend contract remains unchanged.

## Full local test on separate DB

Create a separate database named `molecule_radar_test` through pgAdmin. Never run the smoke test against the primary DB. Run `uv run alembic upgrade head` on the test DB; use environment variables to override `.env` in each terminal, not a committed secret file. Example (replace placeholders locally, don't send password to chat):

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://postgres:<your-url-encoded-password>@localhost:5432/molecule_radar_test'
$env:RADAR_CLINICAL_TEST_DATABASE_URL = $env:DATABASE_URL
$env:RADAR_QUEUE_TEST_REDIS_URL = 'redis://127.0.0.1:6379/15'
$env:REDIS_DB = '15'
$env:QUEUE_NAME = 'radar:test:runs'
$env:QUEUE_GROUP = 'radar-test-workers'
$env:QUEUE_SMOKE_ENABLED = 'true'
$env:PIPELINE_FACTORY = 'scripts.queue_smoke_pipeline:factory'
$env:DOCS_ENABLED = 'true'
# optional shortened timings for failure tests (all terminals must match):
$env:HEARTBEAT_INTERVAL_SECONDS = '3'
$env:HEARTBEAT_EXPIRE_SECONDS = '15'
$env:RECONCILE_INTERVAL_SECONDS = '3'
$env:PENDING_REQUEUE_SECONDS = '10'
```

Ensure REDIS_URL is unset or points at test DB 15 in all terminals (otherwise it overrides REDIS_DB). A real queue and DB must not share test stream names. Set the same values in all backend, worker, reconciler terminals. Do not run pytest's DB integration tests while smoke worker/reconciler are processing rows in the same DB. The test executor also requires an explicit matching test DB URL and name suffix `_test`, and only accepts `QUEUE_TEST_` diseases. It returns partial with empty evidence and explicit TEST_ONLY limitations; not a medical report. Test setup:

```powershell
uv run alembic upgrade head
uv run alembic check
uv run pytest -v -rs
uv run python scripts/create_admin.py --username admin
uv run python -m scripts.seed_queue_smoke
```

Seed tool prints source and disease IDs, not secrets. Start three terminals in backend with the same environment variables:

```powershell
# Terminal 1
uv run uvicorn radar.main:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop --no-access-log
# Terminal 2
uv run python -m scripts.run_worker
# Terminal 3
uv run python -m radar.worker.reconciler
```

For Unix / future container worker: `uv run taskiq worker radar.queue.broker:broker radar.worker.tasks --workers 1 --max-async-tasks 2 --max-prefetch 0 --ack-type manual --wait-tasks-timeout 30`. Windows launcher sets SelectorEventLoopPolicy for psycopg in spawned worker processes; Python 3.12 recommended. If CLI raises Windows-specific multiprocessing errors, use WSL/Linux container worker with network-accessible PostgreSQL and Redis; don't expose DB to public network. Windows execution needs local verification.

Open `http://127.0.0.1:8000/docs`. Authorize as admin/researcher. POST /runs with seeded source_id/disease_id, today's date for period_start, period_end and as_of, countries ["US"], event_kinds ["protocol_published"]. A viewer must get 403 and must not create any run. Check GET /runs/{id} and GET /runs/{id}/sources. Use pgAdmin:

```sql
SELECT id, status, attempt_count, attempt_id, heartbeat_at,
       last_enqueued_at, next_retry_at, trace_id, errors, statistics
FROM runs ORDER BY created_at DESC;
```

| Test disease | Expected |
|---|---|
| QUEUE_TEST_OK | 202, then partial, attempt_count=1, TEST_ONLY evidence empty |
| QUEUE_TEST_RETRY | first temporary failure, pending and next_retry_at, second attempt partial |
| QUEUE_TEST_RATE | not claimed before Retry-After=30s, second attempt partial |
| QUEUE_TEST_PERMANENT | failed, attempt_count=1 |
| QUEUE_TEST_ALWAYS | failed after max tries (default 3) |
| QUEUE_TEST_SLOW | runs for 45s; can restart backend during execution, still partial |
| Redis outage | stop redis before POST, 202 persisted; start redis and worker again, reconciler publishes after reservation; health 503 while down |
| Worker crash | force-kill only test worker process while SLOW is running, restart worker, after heartbeat expiry new attempt starts, stale old attempt can't save |
| Duplicate | manually publish same run_id twice via test script or use concurrent PostgreSQL test; terminal unchanged |
| ACL | owner sees run, other ungranted user gets forbidden/no list item; grant read access then revoke; admin not bypassing ACL |

For duplicate publish from backend (test database only), `uv run python -c "import asyncio; from radar.worker.tasks import execute_run; asyncio.run(execute_run.kiq('<run-id>', '<trace-id>'))"` (repeat). Taskiq does not run DB queries for this command. GET health shape remains old success JSON. Check metrics at `http://127.0.0.1:9101/metrics`, `:9102/metrics`, `:9103/metrics`. Remove test env variables in new terminals before returning to production development. Stop the test processes. Do not keep test factory configured on primary DB.

## Scope and known limitations

No AI, registry adapters, real pipeline, cache/rate limiting, final Docker Compose, or frontend edits in this stage. No external monitoring backend yet; alerts config is provided. Redis stream retention and orphan snapshot cleanup are not automatic. API POST retries from a client after a network-level response loss are not deduplicated across distinct Run rows (API idempotency key is a future enhancement); task idempotency is per existing run_id. Test integration requires actual PostgreSQL/Redis/Taskiq packages, not just Python syntax checks.
