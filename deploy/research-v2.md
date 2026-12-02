# Research v2: Perplexity + Qwen

No MAESTRO and no Groq API key are needed. The active provider uses HTTP APIs; the old Groq module and locked dependency remain inactive for compatibility pending dependency-lock cleanup.

## Before updating

Finish or cancel active research runs. Back up PostgreSQL before replacing the image with PostgreSQL 18 + pgvector. Do not remove the Compose volumes. From the repository root in PowerShell, while the old DB is running:

```powershell
docker compose exec db pg_dump -U postgres -d molecule_radar -Fc -f /tmp/radar-before-v2.dump
docker compose cp db:/tmp/radar-before-v2.dump ./radar-before-v2.dump
```

Store the dump privately outside the Git working tree. Verify the backup before proceeding.

## Configure providers

1. Obtain a Perplexity API key at https://www.perplexity.ai/api-platform and activate API billing if required.
2. Obtain a Qwen Model Studio key at https://www.alibabacloud.com/help/en/model-studio/get-api-key. Enable the required models in the correct region/workspace.
3. Run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\init-secrets.ps1`. Existing database, JWT and service secrets are not overwritten. The two new keys are requested without echo.
4. Set `RADAR_QWEN_BASE_URL` in the root .env to the compatible-mode/v1 endpoint from your Model Studio workspace if different from the default international endpoint. Keys must never be committed or pasted into chat. Models are configurable; defaults qwen3.5-plus, qwen3.5-flash, text-embedding-v4 (1024 dimensions). Check provider prices and limits before running a full job.
5. Run:

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=100 vector-init migrate ai worker
docker compose exec db psql -U postgres -d molecule_radar -c "SELECT extversion FROM pg_extension WHERE extname='vector';"
docker compose exec backend alembic current
```

Expect vector-init and migrate to exit 0, migration 0006, and the long-running services to be healthy. The named database volume is unchanged. For cheaper candidate search set RADAR_PERPLEXITY_MODE=search. No keys are needed to edit source files, but both are required to start the real AI service.

## Architecture

- Disease planner and structured extraction use Qwen Flash; section analysis and conditional recommendation use Qwen Plus.
- Existing structured API adapters remain available. Disease discovery uses bounded Perplexity Search queries per selected region; candidate research uses Perplexity Agent API by default. Search results are leads only.
- Public HTTPS documents are fetched independently, with checked DNS and pinned address/TLS, no redirects, limited response size and bounded PDF extraction. Newly discovered domains are cataloged. Unknown publishers are not automatically authoritative.
- The worker selects relevant fragments from the authorized run corpus; Qwen embeddings are cached for immutable source versions and ranked with pgvector cosine distance plus lexical rank. Unavailable embeddings fall back to lexical retrieval.
- Six separately checkpointed analysis tasks cover global clinical/safety, regulatory, patent/technology and Russian access, demand, patent/technology. One bounded gap search and one compact section retry are available. Partial successes are retained. The final recommendation is conditional; quoted evidence is checked, not independently medically verified.
- Historical snapshots never use live research. Replay preserves existing evidence. Russian cohort assumptions and deterministic revenue calculation remain editable and require expert input when unsupported.
- User-facing exports are XLSX only; internal JSON contracts remain.

## Acceptance checks

Run the small live smoke test before a full research job:

```powershell
docker compose exec ai python -m scripts.smoke_hybrid
```

It makes paid API requests (one search, one embedding, one structured Qwen response and optionally one Agent API request). Do not use patient information in test prompts.

Then run one known disease, short period, a small candidate limit. Check discovered domains and original documents, regional section statuses, grounded quotations, budget counters, and Excel export. Repeat with a fresh disease. Test replay of an old release and the new release. Simulate unavailable providers and verify the run is partial rather than silently complete. Validate access control with a separate user.

The migration, full Docker build, provider credentials, actual search quality and end-to-end execution require verification on the deployment machine. No claim is made that live providers or tests have passed.
