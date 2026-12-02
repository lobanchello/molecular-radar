# Docker Compose — Molecular Radar

Local/demo deployment. Only Nginx is published (127.0.0.1:8080).
Internet-facing use requires TLS, firewall policy, backups and monitoring.

## Windows / PowerShell

From the repository root, with Docker Desktop running Linux containers:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\init-secrets.ps1
docker.exe compose config --quiet
docker.exe compose build
docker.exe compose up -d
docker.exe compose ps -a
docker.exe compose logs migrate
```

Both Qwen and Perplexity keys are entered hidden. The script generates five random secrets,
protects their directory with NTFS permissions and never overwrites existing
files. For POSIX hosts, use a private directory (mode 0700), generate each of
postgres_admin_password, postgres_password, jwt_secret_key, redis_password,
ai_service_token with openssl rand -hex 32, enter qwen_api_key and perplexity_api_key without echo,
and set files to mode 0444 inside the private directory so non-root containers
can read their mounts. Compose secrets here are local file mounts, not an
encrypted vault; Docker administrators can access them. Keep them out of Git.

Migrate runs Alembic then insert-only dictionary seed. Wait until it exits 0
and all seven long-running services are healthy. Create an application admin
interactively (do not put the password into arguments or environment):

```powershell
docker.exe compose exec backend python -m scripts.create_admin --username admin
curl.exe --noproxy "*" --fail http://127.0.0.1:8080/api/v1/health
```

Open http://127.0.0.1:8080/admin/login. Ordinary accounts use /register and
/login. The SPA uses the same-origin /api/v1 path. API docs and metrics are
not published. AI health probes check its authenticated HTTP endpoint, not
Qwen or Perplexity availability or quota.

## Topology

- frontend: edge_net and internal proxy_net, Vue SPA and Nginx.
- backend: internal proxy_net and data_net.
- worker: data_net, internal ai_net, egress_net for public data sources.
- reconciler, db, redis, migrate: internal data_net.
- ai: ai_net and egress_net for Qwen and Perplexity.
- edge_net is a dedicated non-internal bridge for the published port.
  egress_net is Compose-managed (not an externally provisioned network).
- backend/worker/reconciler/migrate share one Python image.
- PostgreSQL app role radar owns the app database but is not a superuser.
  postgres_admin_password is mounted only in db.
- The two provider keys are mounted only in ai; its service token is shared with worker.
- App images run non-root, with read-only root filesystem and temporary /tmp.
- PostgreSQL 18 persists its data at /var/lib/postgresql; Redis AOF at /data.

## Evidence and persistence

Compose uses its own named volumes. Existing Windows PostgreSQL and Redis
are not copied or modified. If a reviewed historical manifest is needed, place
it in deploy/imports and set RADAR_PIPELINE_MANIFEST=/app/imports/manifest.json
in root .env. The sample synthetic manifest is deliberately not loaded.
Leave empty for live collection. Old backend/.env and ai/.env remain local
development configuration and are excluded from images.

Do not run docker compose down -v unless intentionally deleting all container
data. stop and down without -v preserve the volumes. PostgreSQL init scripts
run only on a fresh cluster. Changing files after initialization does not
automatically rotate PostgreSQL credentials; rotation requires coordination.

## Diagnostics

```powershell
docker.exe compose ps -a
docker.exe compose logs --tail 100 backend worker reconciler ai
docker.exe compose logs migrate
docker.exe compose exec backend alembic current
docker.exe compose exec db psql -U postgres -d molecule_radar -c "SELECT rolname, rolsuper FROM pg_roles WHERE rolname='radar';"
```

Worker and reconciler health probes check local heartbeat/metrics. Compose
does not automatically restart an unhealthy but running process. Inspect logs.
The existing queue lease recovery handles interrupted jobs.

## Updates

Back up persistent data before schema changes. Stop the application first,
then rebuild and rerun migrate:

```powershell
docker.exe compose stop frontend backend worker reconciler
docker.exe compose build
docker.exe compose up -d --force-recreate migrate
docker.exe compose up -d
```

Base images use version tags, not immutable digests. Verify the actual builds
and record image digests on the deployment machine.

## Hybrid research deployment

See [research-v2.md](research-v2.md) for provider registration, database backup, migration and real-provider smoke tests. MAESTRO is not required.
