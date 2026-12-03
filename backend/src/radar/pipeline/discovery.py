"""Checkpointed disease-level discovery from official documents for current runs."""

from datetime import UTC, date, datetime

from radar.clients.ai_tools import evidence_fragment
from radar.core.exceptions.tasks import (
    PermanentError,
    RateLimitError,
    StageDeferred,
    TemporaryError,
)
from radar.pipeline.agent_workflow import checkpoint
from radar.pipeline.durable_ai import BudgetExhausted
from radar.pipeline.extraction import ai_context, ai_events
from radar.pipeline.logic import canonical_text, disease_match, disease_terms
from radar.pipeline.research_web import BROWSER_DOMAIN_LIMIT, domains_for, retrieve
from radar.pipeline.source_policy import DISCOVERY_DOMAINS, regional_task
from radar.pipeline.search_budget import disable_search, search_time_available

DOCUMENT_LIMIT = 2
LOCAL_DOCUMENT_LIMIT = 6
REGION_HINTS = DISCOVERY_DOMAINS


def local_discovery_queue(rows, dictionary, run, *, limit=LOCAL_DOCUMENT_LIMIT):
    """Prioritize recently published/updated, disease-relevant documents already in the run."""
    from radar.pipeline.collector import observed_at

    eligible = [r for r in rows if observed_at(r, run.as_of)
                and disease_match([r.content], dictionary) and r.content.strip()]
    def order(row):
        latest = row.updated_at or row.published_at
        recent = bool(latest and run.period_start <= latest.date() <= run.period_end)
        return (recent, latest or row.fetched_at, str(row.id))
    eligible.sort(key=order, reverse=True)
    return [str(r.id) for r in eligible[:limit]], len(eligible)


def finish_local_document(discovery, *, failed=False):
    discovery["pending"].pop(0)
    key = "local_failed" if failed else "local_checked"
    discovery[key] = discovery.get(key, 0) + 1
    if not discovery["pending"]:
        discovery["step"] = "done"


def next_region(discovery, regions):
    discovery["region_index"] = discovery.get("region_index", 0) + 1
    discovery["step"] = "search" if discovery["region_index"] < len(regions) else "done"
    discovery.pop("pending", None)
    discovery.pop("urls", None)


def discovery_domains(pairs, coverage):
    """Prioritize sources with missing matching data, without requerying every domain."""
    attempted = {row.get("adapter_key"): row for row in coverage}
    needs = {
        key: value
        for key, value in pairs.items()
        if attempted.get(key, {}).get("status") != "completed"
        or not attempted.get(key, {}).get("eligible_record_count", 0)
    }
    return domains_for(needs)[:BROWSER_DOMAIN_LIMIT]


def extract_corpus(row, dictionary):
    if not disease_match([row.content], dictionary):
        return []
    folded = row.content.casefold()
    positions = [
        pos
        for term in disease_terms(dictionary)
        if term and (pos := folded.find(term.casefold())) >= 0
    ]
    start = max(0, min(positions, default=0) - 300)
    return [evidence_fragment(row, start=start, size=2300)]


def quoted_date(value, precision, quote):
    if not isinstance(value, str):
        return False
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return False
    y, m, d = parsed.year, parsed.month, parsed.day
    if precision == "year":
        forms = (f"{y}",)
    elif precision == "month":
        forms = (
            f"{y:04d}-{m:02d}",
            f"{y:04d}/{m:02d}",
            f"{y}年{m}月",
            parsed.strftime("%B %Y"),
            parsed.strftime("%b %Y"),
        )
    elif precision == "day":
        forms = (
            value,
            f"{y:04d}/{m:02d}/{d:02d}",
            f"{y}年{m}月{d}日",
            parsed.strftime("%d %B %Y"),
            parsed.strftime("%B %d, %Y"),
            f"{d} {parsed.strftime('%B %Y')}",
            f"{parsed.strftime('%B')} {d}, {y}",
        )
    else:
        return False
    return any(form.casefold() in quote.casefold() for form in forms)


def grounded_discovery(result, row, corpus):
    """Require literal support for candidate identity, study identifier and date."""
    if not isinstance(result, dict):
        return []
    candidates = [
        candidate
        for candidate in result.get("candidates", [])
        if isinstance(candidate, dict)
        and isinstance(candidate.get("name"), str)
        and any(
            canonical_text(candidate["name"]) in canonical_text(ref.get("quote", ""))
            for ref in candidate.get("evidence", [])
            if isinstance(ref, dict)
        )
    ]
    events = []
    for event in result.get("events", []):
        if not isinstance(event, dict):
            continue
        quotes = " ".join(
            ref.get("quote", "")
            for ref in event.get("evidence", [])
            if isinstance(ref, dict)
        )
        study_id = event.get("study_external_id")
        if study_id and study_id.casefold() not in quotes.casefold():
            continue
        if not quoted_date(
            event.get("event_date"), event.get("date_precision"), quotes
        ):
            continue
        if event.get("publication_date") and not quoted_date(
            event["publication_date"], "day", quotes
        ):
            continue
        events.append(event)
    return ai_events(
        {**result, "candidates": candidates, "events": events}, row, corpus
    )


def saved_events(state, rows):
    by_id = {str(row.id): row for row in rows}
    events = []
    for item in state.get("discovery", {}).get("extractions", []):
        row = by_id.get(item["id"])
        if row:
            events.extend(grounded_discovery(item["result"], row, item["corpus"]))
    return events


async def discovery_step(attempt, ai, state, collected, pairs, rows, *, registry=None):
    discovery = state["discovery"]
    run = attempt.run
    dictionary = run.parameters["disease_dictionary"]
    context = ai_context(attempt)
    context["countries"] = [c for c in context["countries"] if c in {"US", "JP", "CN"}]
    regions = context["countries"]
    if not regions:
        discovery["incomplete"] = True
        if discovery["step"] != "local_extract":
            discovery["step"] = "done"
            await checkpoint(attempt, state, collected, stage="researching")
            raise StageDeferred(0)
        regions = ["US"]  # unused by the local extraction context
    region = regions[min(discovery.get("region_index", 0), len(regions) - 1)]
    stage = discovery["step"]
    if stage != "local_extract":
        context["countries"] = [region]
    try:
        if stage == "search" and not search_time_available(run, state):
            discovery["incomplete"] = True
            discovery["step"] = "done"
        elif stage == "search":
            domains = list(REGION_HINTS[region])
            state["browser_searches"] = state.get("browser_searches", 0) + 1
            task = regional_task(dictionary, region)
            answer = await ai.request(
                "research/search",
                {"context": context, "domains": domains, "task": task, "mode": "search"},
            )
            state["outputs"].append(
                {"role": "discovery_researcher", "response": answer}
            )
            discovery["urls"] = (answer.get("result") or {}).get("urls", [])
            if answer.get("status") != "completed":
                discovery["incomplete"] = True
            if discovery["urls"]:
                discovery["step"] = "fetch"
            else:
                next_region(discovery, regions)
        elif stage == "fetch":
            record_ids, notes = await retrieve(
                attempt, pairs, collected, discovery.pop("urls", []), registry=registry
            )
            state["notes"].extend(notes)
            seen = set(discovery.get("seen", []))
            fresh = [rid for rid in record_ids if rid not in seen]
            if notes or len(fresh) > DOCUMENT_LIMIT:
                discovery["incomplete"] = True
            discovery["pending"] = fresh[:DOCUMENT_LIMIT]
            discovery["seen"] = sorted(seen | set(discovery["pending"]))
            if discovery["pending"]:
                discovery["step"] = "extract"
            else:
                next_region(discovery, regions)
        elif stage in {"extract", "local_extract"}:
            record_id = discovery["pending"][0]
            row = next((row for row in rows if str(row.id) == record_id), None)
            corpus = extract_corpus(row, dictionary) if row else []
            if corpus:
                answer = await ai.analyze(
                    "extract",
                    context,
                    corpus,
                    "Extract only investigational candidates and exact dated events for the specified disease. "
                    "Cite candidate name and identified investigational role, and cite the original date "
                    "and study identifier for a clinical event. Do not infer events from a link or title.",
                )
                state["outputs"].append(
                    {
                        "role": "discovery_extract",
                        "record_id": record_id,
                        "response": answer,
                    }
                )
                result = answer.get("result")
                if grounded_discovery(result, row, corpus):
                    discovery.setdefault("extractions", []).append(
                        {"id": record_id, "result": result, "corpus": corpus}
                    )
                else:
                    if isinstance(result, dict) and result.get("events"):
                        discovery["incomplete"] = True
                    state["notes"].append(
                        "A retrieved discovery document needs review before candidate admission"
                    )
            else:
                state["notes"].append(
                    "A retrieved discovery document did not establish disease relevance"
                )
            if stage == "local_extract":
                finish_local_document(discovery, failed=not corpus or not isinstance(answer.get("result"), dict) or answer.get("status") != "completed")
            else:
                discovery["pending"].pop(0)
                if not discovery["pending"]:
                    next_region(discovery, regions)
    except RateLimitError as exc:
        from radar.core.config import settings

        delay = max(1, exc.retry_after or 60)
        remaining = (
            min(settings.job_retry_window_seconds, settings.pipeline_live_budget_seconds)
            - (datetime.now(UTC) - (getattr(run, "started_at", None) or run.created_at)).total_seconds()
        )
        if delay <= settings.pipeline_max_quota_wait_seconds and remaining > delay + 15:
            if stage == "search":
                state["browser_searches"] -= 1
            await checkpoint(attempt, state, collected, stage="retry_wait")
            await attempt.update_progress({"ai_wait_seconds": round(delay)})
            raise StageDeferred(delay) from None
        discovery["incomplete"] = True
        if stage == "local_extract":
            discovery["local_remaining"] += len(discovery["pending"])
            discovery["step"] = "done"
        else:
            next_region(discovery, regions)
        state["notes"].append(f"Discovery {region} quota exceeds permitted wait; retry_after={delay:.0f}s")
    except BudgetExhausted:
        discovery["incomplete"] = True
        if stage == "local_extract":
            discovery["local_remaining"] += len(discovery["pending"])
        discovery["step"] = "done"
        state["notes"].append("AI run budget exhausted before discovery completed")
    except (TemporaryError, PermanentError) as exc:
        discovery["incomplete"] = True
        if stage == "local_extract":
            finish_local_document(discovery, failed=True)
        elif stage == "search" and disable_search(state, exc):
            discovery["step"] = "done"
        elif stage == "extract" and discovery.get("pending"):
            discovery["pending"].pop(0)
            if not discovery["pending"]:
                next_region(discovery, regions)
        else:
            next_region(discovery, regions)
        state["notes"].append(f"Official document discovery incomplete at {stage}")
    await checkpoint(attempt, state, collected, stage="researching")
    raise StageDeferred(0)
