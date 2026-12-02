# Research v2 — Groq + Tavily (free-tier configuration)

No Alibaba Cloud, Perplexity or MAESTRO credentials are required. Use the existing Groq free-tier account and a Tavily Researcher key (https://app.tavily.com/). Do not enable paid billing or overage. Provider quotas are authoritative; this application cannot guarantee your account's pricing. Tavily uses one basic search credit per request. The process-local safety cap defaults to 30 searches per rolling 24 hours; restarts reset this cap, and the smoke script does not use it.

## Upgrade from the previous release (PowerShell)

Finish or cancel active runs. Ensure the working tree is clean. While the existing database is running, create a private backup:

```powershell
docker compose exec db pg_dump -U postgres -d molecule_radar -Fc -f /tmp/radar-before-v2.dump
docker compose cp db:/tmp/radar-before-v2.dump "$env:USERPROFILE\radar-before-v2.dump"
```

Check that both commands succeeded and the backup is nonempty. Do not remove Compose volumes. The database remains PostgreSQL 18, now with pgvector support.

```powershell
git fetch origin
git switch feat/qwen-research-agents
git pull --ff-only origin feat/qwen-research-agents
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\init-secrets.ps1
```

If the branch is not yet local, use `git switch --track origin/feat/qwen-research-agents` instead. The secrets script preserves the existing Groq key and database/JWT/Redis credentials. It asks for Tavily only if missing. Never paste keys into chat or commit them.

## Default lightweight launch

The root .env can override models and limits; no keys belong there. Defaults:
```dotenv
RADAR_AI_PRIMARY_MODEL=qwen/qwen3.8-27b
RADAR_AI_FAST_MODEL=openai/gpt-oss-20b
RADAR_RAG_ENABLED=false
RADAR_EMBEDDING_MODEL=bge-m3
RADAR_TAVILY_DAILY_LIMIT=30
RADAR_AI_MAX_REQUESTS_PER_RUN=100
RADAR_AI_MAX_TOKENS_PER_RUN=120000
```

If Qwen is unavailable to your Groq account, set RADAR_AI_PRIMARY_MODEL=openai/gpt-oss-120b and recreate ai. Verify that both models are available to your free tier; no cloud fallback is automatic.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=100 vector-init migrate ai worker
docker compose exec backend alembic current
docker compose exec ai python -m scripts.smoke_hybrid --agent
```

Expect vector-init and migrate to exit 0, migration 0006, and the long-running services to be healthy. The smoke probe uses two basic Tavily credits and two Groq generations. Actual usage is subject to account limits. Do not run full research before this succeeds.

## Optional local semantic retrieval

The default is lexical retrieval over authorized document fragments. The optional profile enables Ollama BGE-M3 locally with 1024-dimensional vectors; no third API key. It downloads model weights and uses disk, CPU and RAM. It has no published host port. Use only if your machine has sufficient resources:

```powershell
docker compose --profile rag up -d embeddings
docker compose --profile rag exec embeddings ollama pull bge-m3
```

Set RADAR_RAG_ENABLED=true in the root .env, then:

```powershell
docker compose --profile rag up -d --build
docker compose exec ai python -m scripts.smoke_hybrid --embeddings
```

To disable it set RADAR_RAG_ENABLED=false, run `docker compose --profile rag stop embeddings`, then `docker compose up -d`. The vector cache stays in PostgreSQL. Lexical retrieval remains available if embeddings fail.

## Architecture and limitations

- Researcher: GPT-OSS-20B formulates bounded candidate queries; Tavily Search retrieves URL leads. Regional discovery and gap search can use deterministic queries. No Groq browser_search is used.
- Analyst: Qwen through Groq, with small schema-constrained tasks and exact quote/number checks. GPT-OSS-120B is a configurable alternative. Tool planning with a free-form argument dictionary uses JSON object mode with Pydantic validation.
- Existing clinical and regulatory APIs are optional data sources; dynamic public HTTPS documents are fetched separately, not accepted on the strength of a search snippet. Historical slices never use live research.
- The worker uses independent checkpointed sections and merges grounded draft claims. One bounded gap search and compact retries preserve successful sections.
- Shared lexical retrieval, optional local embedding cache/pgvector ranking and no cross-run unauthorized records.
- Russian market assumptions remain evidence-backed or explicit expert assumptions; Python calculates economics.
- Excel-only user-facing export; JSON remains the internal API format.

## Acceptance checks

Check migration 0006, both keys and smoke probe. Run a small new study with today's as-of date, inspect regional source evidence, section statuses, quota ledger, report citations, Excel export, and replay. Compare with the prior run under equal filters. No clinical or legal claim is considered approved without expert review. Test failures and quotas without purchasing API credits.

The repository changes have not been verified by a real Docker build or live provider test in the assistant environment.
