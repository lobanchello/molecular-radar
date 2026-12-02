# Candidate-oriented agent workflow

## Components

- Existing medical API adapters collect and normalize the initial evidence corpus.
- Researcher selects bounded medical tool calls and searches selected public domains via Groq browser search. Search leads are not clinical facts: the worker retrieves the actual HTML, text or bounded PDF, stores the document, and records coverage limitations.
- Analyst receives candidate-specific excerpts from permitted records. Structured claims must contain exact citations. Missing evidence can trigger one additional research round. Product actions remain conditional and require expert validation.
- PostgreSQL stores the per-run checkpoint. The existing Taskiq queue and reconciler schedule successive steps; quota waits release the worker. A worker interruption can resume from the last committed checkpoint. A network call interrupted before checkpoint commit may be repeated.
- Historical runs use approved saved evidence. Exact replay copies the frozen release, not today's internet.

## Configuration (Compose environment)

| Variable | Default |
| --- | --- |
| RADAR_PIPELINE_AGENT_MODE | true |
| RADAR_PIPELINE_AGENT_CANDIDATES | 3 |
| RADAR_PIPELINE_BROWSER_SEARCH | true |

Candidate count is bounded to 1–5. Researcher tool execution is bounded to two calls per candidate in the initial API planning stage. Browser retrieval is limited to six leads per round. A PDF must be text-readable and within the download and parsing limits; OCR is not provided. Local/provider budgets and the overall run lifetime still apply.

## Run controls

The owner can pause, resume, stop, repeat or replay a terminal release, archive, and delete terminal runs without dependent dossiers or shared snapshots. Pause and stop take effect at stage boundaries, not in the middle of an HTTP request. Archive preserves evidence. A paused run remains subject to the configured overall lifetime.

## Validation

From the repository root:

```powershell
docker compose config --quiet
docker compose up -d --build backend worker reconciler frontend ai
docker compose ps -a
docker compose logs -f worker ai reconciler
```

Run the backend regression suite using the project development environment:
```powershell
cd backend
uv run --locked pytest tests/test_agent_workflow.py tests/test_pipeline_logic.py -q
```

Verify a new current-date run: stage transitions, quote-backed claims, pause/resume, quota deferral, conditional recommendation and exact replay. Compare provider request counters before/after replay. Verify failed sources remain explicitly partial/unavailable, never mark coverage complete solely from browser search. Check owner-only mutation permissions.

## Scope and known limitations

This iteration uses one existing queue with resumable logical stages, not physically separate worker pools. Initial adapter collection is still sequential. Cross-run semantic caching, selective retry of individual failed documents, independently scheduled collection jobs, a preliminary published release during analysis, exhaustive national registry adapters and a full PDF report remain follow-up work. Exact replay is not a new search; live research is not a substitute for archived evidence. Neither exact quotation nor model output establishes clinical efficacy, patent freedom, market size or a binding product decision.
