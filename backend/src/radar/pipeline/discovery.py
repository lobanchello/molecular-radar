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

DOCUMENT_LIMIT = 2
REGION_HINTS = {
    "US": ["clinicaltrials.gov", "fda.gov", "pubmed.ncbi.nlm.nih.gov"],
    "JP": ["pmda.go.jp", "jrct.mhlw.go.jp", "jrct.niph.go.jp", "mhlw.go.jp", "umin.ac.jp", "jstage.jst.go.jp"],
    "CN": ["cde.org.cn", "chinadrugtrials.org.cn", "nmpa.gov.cn", "chictr.org.cn"],
}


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
    regions = context["countries"] or ["US"]
    region = regions[min(discovery.get("region_index", 0), len(regions) - 1)]
    context["countries"] = [region]
    stage = discovery["step"]
    try:
        if stage == "search":
            domains = REGION_HINTS[region]
            state["browser_searches"] = state.get("browser_searches", 0) + 1
            task = {
                "US": "Investigational drugs clinical trial registry results FDA primary records",
                "JP": "Japan clinical trials PMDA investigational drugs 治験 臨床試験",
                "CN": "China clinical trials investigational drugs NMPA 临床试验 新药",
            }[region] + " " + str(dictionary.get("name", ""))[:100]
            # Saved terminology, not a predetermined candidate list.
            localized = {
                "JP": ("先天性副腎過形成症 21-水酸化酵素欠損症", "副甲状腺機能低下症"),
                "CN": ("先天性肾上腺皮质增生症 21-羟化酶缺乏症", "甲状旁腺功能减退症"),
            }
            folded = " ".join(disease_terms(dictionary)).casefold()
            if region in localized:
                if any(t in folded for t in ("гипопаратиреоз", "hypoparathyroidism")):
                    task += " " + localized[region][1]
                elif any(t in folded for t in ("вдкн", "congenital adrenal hyperplasia", "21-hydroxylase")):
                    task += " " + localized[region][0]
                else:
                    task += " " + " ".join(t for t in disease_terms(dictionary) if any("\u3400" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff" for c in t))[:140]
            answer = await ai.request(
                "research/search",
                {"context": context, "domains": domains, "task": task, "mode": "search"},
            )
            state["outputs"].append(
                {"role": "discovery_researcher", "response": answer}
            )
            discovery["urls"] = (answer.get("result") or {}).get("urls", [])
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
            discovery["pending"] = [rid for rid in record_ids if rid not in seen][:DOCUMENT_LIMIT]
            discovery["seen"] = sorted(seen | set(discovery["pending"]))
            if discovery["pending"]:
                discovery["step"] = "extract"
            else:
                next_region(discovery, regions)
        elif stage == "extract":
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
                    state["notes"].append(
                        "A retrieved discovery document needs review before candidate admission"
                    )
            else:
                state["notes"].append(
                    "A retrieved discovery document did not establish disease relevance"
                )
            discovery["pending"].pop(0)
            if not discovery["pending"]:
                next_region(discovery, regions)
    except RateLimitError as exc:
        from radar.core.config import settings

        delay = max(1, exc.retry_after or 60)
        remaining = (
            settings.job_retry_window_seconds
            - (datetime.now(UTC) - run.created_at).total_seconds()
        )
        if remaining > delay + 180:
            if stage == "search":
                state["browser_searches"] -= 1
            await checkpoint(attempt, state, collected, stage="retry_wait")
            await attempt.update_progress({"ai_wait_seconds": round(delay)})
            raise StageDeferred(delay) from None
        discovery["step"] = "done"
        state["notes"].append("Discovery search quota exceeds the remaining run time")
    except BudgetExhausted:
        discovery["step"] = "done"
        state["notes"].append("AI run budget exhausted before discovery completed")
    except (TemporaryError, PermanentError):
        if stage == "extract" and discovery.get("pending"):
            discovery["pending"].pop(0)
            if not discovery["pending"]:
                next_region(discovery, regions)
        else:
            next_region(discovery, regions)
        state["notes"].append(f"Official document discovery incomplete at {stage}")
    await checkpoint(attempt, state, collected, stage="researching")
    raise StageDeferred(0)
