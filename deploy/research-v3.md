# Research release 3 — deployment and verification

This branch is an implementation candidate, not an accepted production release.
No new paid provider, credentials, database migration or destructive data change is required.

## Existing installation

Finish or stop any active release-2 run before switching versions. Keep all existing secret files and the PostgreSQL volume.

```powershell
git status --short
git pull --ff-only origin feat/qwen-research-agents
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose exec ai python -m scripts.smoke_hybrid --agent
```

The complex model defaults to `openai/gpt-oss-120b`; set `RADAR_AI_COMPLEX_MODEL=` in the Compose .env to disable it if the account does not support it. Provider quotas remain authoritative; local quotas are per model and process, while the run ledger remains in PostgreSQL. Web fetches use bounded concurrency; candidate stages use round-robin checkpoints, not concurrent mutations of the run ledger. Same-host HTTPS redirects only. 

## Regression checks

From the repository root, with uv and Python 3.12:

```powershell
uv run --project backend --locked pytest backend/tests/test_release3.py
uv run --project ai --locked pytest ai/tests/test_release3_budget.py
```

Run the existing backend and AI suites as well, and build the frontend. The added tests are not a substitute for a live integration test.

## Live acceptance

Start a fresh search on the same disease, date, countries and filters as the baseline. Compare wall time, source coverage, failed requests, token use and grounded sections. Verify that US, JP and CN are searched separately and Russia evidence is distinguished from international evidence. Check each extracted economic observation against its original document. In a dossier, choose a Russian target cohort, fill required parameters and explicit source/range/assumption fields, then generate the three scenarios. Confirm recalculation and export. The current calculator models continuous daily therapy and a calendar year of launch; the scenario builder assumes uniform starts, with no re-entry. Never treat foreign prices or speculative uptake as established Russian facts.

## Offline replay (Compose 2.24.4+)

Existing installation: no need to regenerate secrets. For a fresh offline-only installation, create local infrastructure secrets with `scripts/init-secrets.ps1 -Replay`. A saved database/snapshot must already be available; an empty database does not magically contain a historical release.

```powershell
docker compose -f compose.yaml -f compose.replay.yaml config --quiet
docker compose -f compose.yaml -f compose.replay.yaml up -d --build
```

Use the saved release's exact replay action in the UI. To return to live mode, run `docker compose up -d` with the original provider keys present. Do not remove volumes.

## Open acceptance items

Full runtime tests, live source availability and coverage, observed speed improvement, provider model support, Windows ACL behavior, Excel parity with the case example, clinical expert verification, independent checks of dictionary terms and source evidence. Scenario values remain human-reviewed; no autonomous invention of missing data.
