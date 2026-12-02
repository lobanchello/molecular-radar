"""Grounded extraction via existing AIClient. Accepted facts remain draft observations."""

import asyncio
import time
from datetime import UTC, datetime

from radar.clients.ai_tools import evidence_fragment
from radar.pipeline.collector import observed_at
from radar.pipeline.logic import (
    CLINICAL,
    REGULATORY,
    canonical_text,
    disease_match,
    manual_event,
)


def fragments(row, size=2400):
    # Exact substring, never fabricate a source excerpt. For structured CT records use deterministic parsing.
    return [
        evidence_fragment(row, start=i, size=size)
        for i in range(0, min(len(row.content), size * 3), size)
    ]


def validate_refs(refs, corpus):
    if not refs:
        return False
    index = {(x["source_record_id"], x["locator"]): x["text"] for x in corpus}
    return all(
        r.get("quote", "").strip()
        and r["quote"] in index.get((r.get("source_record_id"), r.get("locator")), "")
        for r in refs
    )


def ai_events(result, row, corpus):
    """Never infer a study ID or active ingredient from an ungrounded model guess."""
    events = []
    candidates = {}
    for c in result.get("candidates", []):
        if c.get("role") != "investigational" or not validate_refs(
            c.get("evidence"), corpus
        ):
            continue
        if canonical_text(c["name"]) not in canonical_text(row.content):
            continue
        candidates[canonical_text(c["name"])] = c
    for e in result.get("events", []):
        c = candidates.get(canonical_text(e["candidate_name"]))
        if not c or not validate_refs(e.get("evidence"), corpus):
            continue
        if (
            e.get("study_external_id")
            and e["study_external_id"].casefold() not in row.content.casefold()
        ):
            continue
        if e["kind"] in CLINICAL and not e.get("study_external_id"):
            continue
        if e["kind"] in REGULATORY and (
            not e.get("country") or e["country"] not in {"US", "JP", "CN"}
        ):
            continue
        d = e.get("event_date")
        # AI DTO uses first day for imprecise dates; restore original precision representation.
        if d and e["date_precision"] == "month":
            d = d[:7]
        elif d and e["date_precision"] == "year":
            d = d[:4]
        if e["date_precision"] == "unknown":
            d = None
        raw = {
            "candidate": c["name"],
            "kind": e["kind"],
            "country": e.get("country"),
            "event_date": d,
            "date_precision": e["date_precision"],
            "publication_date": e.get("publication_date"),
            "summary": e["summary"],
            "signal": e["signal"],
            "study_external_id": e.get("study_external_id"),
            "quote": e["evidence"][0]["quote"],
            "aliases": [
                a
                for a in c.get("aliases", [])
                if canonical_text(a) in canonical_text(row.content)
            ],
            "product_type": c["product_type"],
            "phase": e.get("phase"),
            "scope": "registry" if e.get("study_external_id") else row.external_id,
        }
        try:
            events.append(manual_event(row, raw))
        except (ValueError, KeyError):
            continue
    return events


def ai_context(attempt, tools=()):
    run = attempt.run
    return {
        "run_id": str(run.id),
        "attempt_id": str(attempt.attempt_id),
        "trace_id": str(attempt.trace_id),
        "disease": run.parameters["disease_dictionary"]["name_en"],
        "period_start": run.period_start.isoformat(),
        "period_end": run.period_end.isoformat(),
        "as_of": run.as_of.isoformat(),
        "countries": run.parameters["countries"],
        "replay": False,
        "allowed_tools": list(tools),
    }


async def extract_rows(
    attempt,
    ai,
    rows,
    collected,
    registry,
    *,
    limit=12,
    deadline=float("inf"),
    request_timeout=135,
):
    from radar.clients.ai import AIResponseError
    from radar.clients.ai_tools import EXTERNAL, AIToolExecutor
    from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError
    from radar.pipeline.durable_ai import BudgetExhausted

    events, outputs, notes = [], [], []
    rows = [r for r in rows if observed_at(r, attempt.run.as_of)]
    # Stable bounded ordering; no selected document disappears without a coverage warning.
    rows.sort(
        key=lambda r: (r.updated_at or r.published_at or r.fetched_at, str(r.id)),
        reverse=True,
    )
    # Filter before allocating scarce AI calls. Preserve review warnings.
    relevant = []
    for row in rows:
        if not disease_match(
            [row.content], attempt.run.parameters["disease_dictionary"]
        ):
            notes.append(f"Unstructured indication needs review: {row.external_id}")
            continue
        if fragments(row):
            relevant.append(row)
    rows = relevant
    await attempt.update_progress({"stage": "analyzing", "ai_relevant_documents": len(rows)})
    if not rows:
        notes.append("AI extraction skipped: no relevant text fragments")
    selected = rows if limit == -1 else rows[:limit]
    if len(selected) < len(rows):
        notes.append(f"AI document limit: {len(selected)}/{len(rows)}")
    halted = False
    agent_row = None
    failed_documents = 0
    consecutive_failures = 0
    for index, row in enumerate(selected, 1):
        await attempt.update_progress({
            "stage": "analyzing",
            "ai_document_index": index,
            "ai_document_total": len(selected),
        })
        if time.monotonic() + request_timeout >= deadline:
            notes.append("AI soft time budget reached")
            halted = True
            break
        corpus = fragments(row)
        if not corpus:
            continue
        # Do not let incidental publications become a candidate solely because of an alias.
        if not disease_match(
            [row.content], attempt.run.parameters["disease_dictionary"]
        ):
            notes.append(f"Unstructured indication needs review: {row.external_id}")
            continue
        ctx = ai_context(attempt)
        answer = None
        stop = False
        document_failed = False
        for retry in range(3):
            if time.monotonic() + request_timeout >= deadline:
                notes.append("AI soft time budget reached")
                stop = True
                break
            try:
                answer = await ai.analyze(
                    "extract", ctx, corpus,
                    "Extract investigational candidates for the selected disease and dated events. Do not assign success from study status. Distinguish country/site and national approval. Keep evidence exact; unknowns remain unknown.",
                )
                limits = answer.get("limitations", [])
                if not answer.get("result") and any(
                    x in limits for x in ("CONTEXT_TOO_LARGE", "CONTEXT_BUDGET_EXCEEDED")
                ) and len(corpus) > 1 and retry < 2:
                    outputs.append({"record_id": str(row.id), "response": answer})
                    corpus = corpus[:1]
                    answer = None
                    notes.append("AI context reduced to first source fragment")
                    continue
                break
            except RateLimitError as exc:
                delay = max(1.0, exc.retry_after or 60.0)
                if retry == 2 or delay > 90 or time.monotonic() + delay + request_timeout >= deadline:
                    notes.append("AI rate limit: retry budget or time exhausted")
                    stop = True
                    break
                await attempt.update_progress({"stage": "analyzing", "ai_wait_seconds": round(delay)})
                await asyncio.sleep(delay)
                await attempt.update_progress({"stage": "analyzing", "ai_wait_seconds": 0})
            except AIResponseError as exc:
                if exc.status != 502:
                    notes.append(f"AI extraction unavailable: {exc}")
                    stop = True
                    break
                notes.append(f"AI document failure {row.external_id}: {exc.code}")
                if retry < 2 and len(corpus) > 1:
                    corpus = corpus[:1]
                    continue
                if retry < 2 and exc.code == "MODEL_OUTPUT_INVALID":
                    continue
                document_failed = True
                break
            except BudgetExhausted:
                notes.append("AI run budget exhausted")
                stop = True
                break
            except (TemporaryError, PermanentError) as exc:
                notes.append("AI extraction unavailable: " + type(exc).__name__ + " (" + str(exc) + ")")
                stop = True
                break
        if stop:
            halted = True
            break
        if document_failed:
            failed_documents += 1
            notes.append(f"AI extraction incomplete: document {row.external_id} skipped after errors")
            consecutive_failures += 1
            await attempt.update_progress({"stage": "analyzing", "ai_failed_documents": failed_documents})
            if consecutive_failures >= 5:
                notes.append("AI extraction incomplete: five consecutive document failures; circuit breaker activated")
                halted = True
                break
            continue
        if answer is None:
            continue
        consecutive_failures = 0
        outputs.append({"record_id": str(row.id), "response": answer})
        if answer.get("status") != "completed":
            notes.extend(answer.get("limitations", []) or ["AI extraction incomplete"])
        if answer.get("status") in {"completed", "partial"} and answer.get("result"):
            # Partial results are not automatically true: apply the same evidence checks.
            grounded = ai_events(answer["result"], row, corpus)
            events.extend(grounded)
            if grounded and agent_row is None:
                agent_row = row
        if "RUN_BUDGET_EXHAUSTED" in answer.get("limitations", []):
            halted = True
            break
    # One bounded agent search, then deterministic/structured extraction of any new records in executor.
    if (
        agent_row is not None
        and not halted
        and attempt.run.as_of == datetime.now(UTC).date()
        and time.monotonic() + request_timeout * 2 < deadline
    ):
        tools = tuple(EXTERNAL)
        executor = AIToolExecutor(
            attempt, registry, collected, allowed_tools=tools, max_calls=4
        )
        try:
            async with asyncio.timeout(max(1, deadline - time.monotonic())):
                response, _ = await ai.agent(
                    ai_context(attempt, tools),
                    fragments(agent_row)[:1],
                    "Find additional public evidence for relevant candidate regulatory status or clinical outcomes using allowed tools. Search results are evidence, not final conclusions.",
                    executor,
                    max_steps=2,
                )
            outputs.append({"agent": response, "journal": executor.journal})
            if response.get("status") != "completed":
                notes.append("Agent enrichment incomplete")
        except (TemporaryError, PermanentError, TimeoutError) as exc:
            notes.append("Agent enrichment unavailable: " + type(exc).__name__)
    return events, outputs, notes
