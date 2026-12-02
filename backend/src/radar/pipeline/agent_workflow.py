"""Candidate-oriented staged workflow; every network step is separately resumable."""

import re
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

from radar.clients.ai import AIResponseError
from radar.clients.ai_tools import EXTERNAL, AIToolExecutor, evidence_fragment
from radar.core.exceptions.tasks import (
    PermanentError,
    RateLimitError,
    StageDeferred,
    TemporaryError,
)
from radar.pipeline.collection_stage import CollectedRun
from radar.pipeline.durable_ai import BudgetExhausted
from radar.pipeline.extraction import ai_context, validate_refs
from radar.pipeline.logic import canonical_candidate, canonical_text, in_window
from radar.pipeline.research_web import (
    BROWSER_DOMAIN_LIMIT,
    BROWSER_ROUND_LIMIT,
    RUSSIA_SOURCE_KEYS,
    domains_for,
    retrieve,
)

KEY = "agent_checkpoint_v1"
SECTIONS = (
    "clinical",
    "safety",
    "regulatory",
    "patents",
    "technology",
    "alternatives",
    "demand",
)


def rank_candidates(context, studies, events, molecules, limit):
    grouped = defaultdict(
        lambda: {"name": "", "records": set(), "score": 0, "events": set()}
    )
    for e in events:
        include, _ = in_window(
            e.date,
            e.precision,
            e.publication,
            context.period_start,
            context.period_end,
            context.as_of,
        )
        if not include or e.kind not in context.parameters["event_kinds"]:
            continue
        if e.country and e.country not in context.parameters["countries"]:
            continue
        name = canonical_candidate(e.candidate, e.aliases, molecules)
        item = grouped[canonical_text(name)]
        item["name"] = name
        item["records"].add(str(e.record_id))
        fingerprint = (e.kind, e.study_external_id, str(e.date), e.country)
        if fingerprint not in item["events"]:
            item["events"].add(fingerprint)
            item["score"] += (
                4
                if e.kind
                in {
                    "final_results",
                    "interim_results",
                    "terminated",
                    "suspended",
                    "approved",
                    "rejected",
                }
                else 1
            )
    for s in studies:
        key = canonical_text(canonical_candidate(s.candidate, s.aliases, molecules))
        if key in grouped:
            grouped[key]["records"].add(str(s.record_id))
    return [
        {
            "name": x["name"],
            "records": sorted(x["records"]),
            "step": "api",
            "round": 0,
            "extra": [],
            "analysis": None,
            "score": x["score"],
        }
        for x in sorted(
            grouped.values(),
            key=lambda x: (-x["score"], -len(x["records"]), x["name"].casefold()),
        )[:limit]
    ]


def pack_collection(collected):
    return {
        "eligible": sorted(map(str, collected.eligible_record_ids)),
        "all": sorted(map(str, collected.all_record_ids)),
        "coverage": collected.coverage,
        "errors": collected.errors,
        "limitations": collected.limitations,
    }


def unpack_collection(data):
    return CollectedRun(
        eligible_record_ids={UUID(x) for x in data["eligible"]},
        all_record_ids={UUID(x) for x in data["all"]},
        coverage=data["coverage"],
        errors=data["errors"],
        limitations=data["limitations"],
    )


def corpus_for(job, rows, molecules):
    terms = [job["name"]]
    for entry in molecules:
        if canonical_text(entry["name"]) == canonical_text(job["name"]):
            terms.extend(entry.get("aliases", []))
    preferred = set(job["records"]) | set(job["extra"])
    candidates = []
    for row in rows:
        folded = row.content.casefold()
        hits = [
            folded.find(t.casefold()) for t in terms if t and t.casefold() in folded
        ]
        if not hits and str(row.id) not in preferred:
            continue
        # Prefer targeted documents and actual outcome excerpts, then other matching documents.
        score = 4 * (str(row.id) in job["extra"]) + 2 * (str(row.id) in job["records"])
        score += 2 * any(
            t in folded for t in ("outcome", "results", "efficacy", "safety")
        )
        position = min(hits) if hits else 0
        for marker in ("resultssection", "adverseevents", "results:", "conclusions:"):
            index = folded.find(marker)
            if index >= 0:
                position = index
                break
        candidates.append(
            (score, str(row.id), row, max(0, min(len(row.content) - 1, position - 200)))
        )
    # Small evidence packets keep the schema + prompt within the 8k local TPM.
    ranked = sorted(candidates, key=lambda x: (-x[0], x[1]))
    return [
        evidence_fragment(row, start=start, size=1000)
        for _, _, row, start in ranked[:3]
    ]


def validate_analysis(answer, job, corpus):
    value = answer.get("result")
    if not isinstance(value, dict) or canonical_text(
        value.get("candidate_name", "")
    ) != canonical_text(job["name"]):
        return None
    clean = dict(value)
    for section in SECTIONS:
        clean[section] = [
            c
            for c in value.get(section, [])
            if validate_refs(c.get("evidence"), corpus) and supports_numbers(c)
        ]
    if not any(clean[s] for s in SECTIONS):
        return None
    return clean


def supports_numbers(claim):
    """A numeric assertion needs the same number in its cited text."""
    pattern = r"(?<!\w)[0-9]+(?:[.,][0-9]+)?(?!\w)"
    statement = {
        value.replace(",", ".") for value in re.findall(pattern, claim["statement"])
    }
    evidence = {
        value.replace(",", ".")
        for ref in claim.get("evidence", [])
        for value in re.findall(pattern, ref["quote"])
    }
    return statement <= evidence


def merge_analysis(previous, incoming):
    if not previous:
        return incoming
    combined = {**incoming}
    for section in SECTIONS:
        by_statement = {}
        for claim in [*previous.get(section, []), *incoming.get(section, [])]:
            key = canonical_text(claim["statement"])
            if key not in by_statement:
                by_statement[key] = {**claim}
                continue
            old = by_statement[key]
            refs = {
                (ref["source_record_id"], ref["locator"], ref["quote"]): ref
                for ref in [*old["evidence"], *claim["evidence"]]
            }
            old["evidence"] = list(refs.values())
            old["requires_review"] = old.get("requires_review") or claim.get(
                "requires_review"
            )
        combined[section] = list(by_statement.values())
    combined["limitations"] = list(
        dict.fromkeys(
            [
                *previous.get("limitations", []),
                *incoming.get("limitations", []),
            ]
        )
    )
    if previous.get("proposed_action") != incoming.get("proposed_action"):
        combined["proposed_action"] = "monitor"
        combined["limitations"].append(
            "AI assessments propose different actions; expert review required."
        )
    return combined


def regional_corpus(job, rows, molecules, pairs):
    ids = {
        pairs[key][1] for key in RUSSIA_SOURCE_KEYS if key in pairs and pairs[key][2]
    }
    return corpus_for(job, [row for row in rows if row.source_id in ids], molecules)


def browser_available(attempt, state):
    from radar.core.config import settings

    return (
        settings.pipeline_browser_search
        and attempt.run.as_of == datetime.now(UTC).date()
        and state.get("browser_searches", 0) < BROWSER_ROUND_LIMIT
    )


async def checkpoint(attempt, state, collected, *, stage):
    state["collection"] = pack_collection(collected)
    outputs = state["outputs"]
    usage = [x.get("response", {}).get("usage", {}) for x in outputs]
    await attempt.update_progress(
        {
            KEY: state,
            "stage": stage,
            "raw_record_count": len(collected.all_record_ids),
            "eligible_record_count": len(collected.eligible_record_ids),
            "ai_responses_count": len(outputs),
            "ai_completed_count": sum(
                x.get("response", {}).get("status") == "completed" for x in outputs
            ),
            "ai_reported_requests": sum(u.get("requests", 0) for u in usage),
            "ai_reported_input_tokens": sum(u.get("input_tokens", 0) for u in usage),
            "ai_reported_output_tokens": sum(u.get("output_tokens", 0) for u in usage),
            "agent_candidates_done": sum(j["step"] == "done" for j in state["jobs"]),
            "agent_candidates_total": len(state["jobs"]),
            "agent_candidates_analyzed": sum(
                bool(j.get("analysis")) for j in state["jobs"]
            ),
        }
    )


async def agent_step(
    attempt, ai, state, collected, pairs, rows, molecules, *, registry=None
):
    """Execute at most one network step; defer the next one through the durable queue."""
    job = next((x for x in state["jobs"] if x["step"] != "done"), None)
    if not job:
        return
    context = ai_context(attempt)
    context["countries"] = [c for c in context["countries"] if c in {"US", "JP", "CN"}]
    step = job["step"]
    stage = "researching" if step in {"api", "research", "fetch"} else "analyzing"
    await attempt.update_progress(
        {"stage": stage, "agent_candidate": job["name"], "ai_wait_seconds": 0}
    )
    try:
        if step == "api":
            tools = [
                name
                for name, key in EXTERNAL.items()
                if key in pairs and pairs[key][2] and pairs[key][3] == "api"
            ]
            if (
                registry is not None
                and tools
                and attempt.run.as_of == datetime.now(UTC).date()
                and len(corpus_for(job, rows, molecules)) < 3
            ):
                tool_context = {**context, "allowed_tools": tools}
                answer = await ai.request(
                    "agent/step",
                    {
                        "context": tool_context,
                        "evidence": corpus_for(job, rows, molecules)[:1],
                        "task": f"Choose at most two targeted source searches for {job['name'][:120]} in the specified disease. Request primary evidence on trial outcomes or regulatory status.",
                    },
                )
                executor = AIToolExecutor(
                    attempt, registry, collected, allowed_tools=tools, max_calls=2
                )
                for call in answer.get("calls", [])[:2]:
                    await executor(call)
                ids = {rid for entry in executor.journal for rid in entry["record_ids"]}
                job["extra"] = sorted(set(job["extra"]) | ids)
                state["outputs"].append(
                    {
                        "role": "researcher",
                        "candidate": job["name"],
                        "response": {k: v for k, v in answer.items() if k != "state"},
                        "tool_journal": executor.journal,
                    }
                )
            job["step"] = "research"
        elif step == "research":
            domains = domains_for(pairs)
            russia_pairs = {
                key: pair for key, pair in pairs.items() if key in RUSSIA_SOURCE_KEYS
            }
            russian_domains = domains_for(russia_pairs)
            missing_regional = bool(russian_domains) and not regional_corpus(
                job, rows, molecules, pairs
            )
            if (
                not browser_available(attempt, state)
                or not domains
                or (
                    not missing_regional
                    and not job.get("gaps")
                    and len(corpus_for(job, rows, molecules)) >= 3
                )
            ):
                job["step"] = "analyze"
            else:
                if missing_regional:
                    domains = russian_domains + [
                        domain for domain in domains if domain not in russian_domains
                    ]
                gaps = (
                    ", ".join(job.get("gaps", []))
                    or "clinical outcomes, safety, regulatory status, patents, Russian alternatives"
                )
                answer = await ai.request(
                    "research/search",
                    {
                        "context": context,
                        "domains": domains[:BROWSER_DOMAIN_LIMIT],
                        "task": f"Find primary evidence for {job['name'][:120]}: {gaps[:260]}.",
                    },
                )
                state["browser_searches"] = state.get("browser_searches", 0) + 1
                state["outputs"].append(
                    {"role": "researcher", "candidate": job["name"], "response": answer}
                )
                job["urls"] = (answer.get("result") or {}).get("urls", [])
                job["step"] = "fetch" if job["urls"] else "analyze"
        elif step == "fetch":
            ids, notes = await retrieve(attempt, pairs, collected, job.pop("urls", []))
            new_ids = sorted(set(ids) - set(job["extra"]))
            job["extra"] = sorted(set(job["extra"]) | set(ids))
            state["notes"].extend(notes)
            job["step"] = "analyze" if new_ids or not job["analysis"] else "russia"
        elif step == "russia":
            corpus = regional_corpus(job, rows, molecules, pairs)
            if corpus:
                answer = await ai.analyze(
                    "candidate-analysis",
                    context,
                    corpus,
                    f"Assess only Russia for {job['name'][:100]} and this indication. Cover verified registration, "
                    "standard of care, alternatives, supply and price, population and assumptions, "
                    "patents and manufacturing only as supported by exact local quotes. Do not transfer foreign "
                    "numbers or infer absence from missing records. Mark gaps. Do not suggest prices or a cohort from memory.",
                )
                state["outputs"].append(
                    {
                        "role": "russia_analyst",
                        "candidate": job["name"],
                        "response": answer,
                    }
                )
                job["russia"] = validate_analysis(answer, job, corpus)
            if not job.get("russia"):
                state["notes"].append(
                    f"Russian evidence incomplete for {job['name']}: no grounded local assessment"
                )
            job["step"] = "done"
        else:
            regional_ids = {pairs[k][1] for k in RUSSIA_SOURCE_KEYS if k in pairs}
            corpus = corpus_for(
                job,
                [row for row in rows if row.source_id not in regional_ids],
                molecules,
            )
            if job.get("compact_retry"):
                corpus = corpus[:1]
            if not corpus:
                state["notes"].append(
                    f"AI analysis incomplete: no candidate evidence for {job['name']}"
                )
                job["step"] = "russia"
            else:
                answer = await ai.analyze(
                    "candidate-analysis",
                    context,
                    corpus,
                    f"Analyze international clinical and regulator evidence for {job['name'][:130]}. "
                    "Give concise evidence-based claims and gaps in Russian. Do not infer Russia conditions.",
                )
                state["outputs"].append(
                    {
                        "role": "global_analyst",
                        "candidate": job["name"],
                        "response": answer,
                    }
                )
                analysis = validate_analysis(answer, job, corpus)
                if analysis:
                    job["analysis"] = merge_analysis(job.get("analysis"), analysis)
                    if answer.get("status") != "completed":
                        state["notes"].append(
                            f"AI analysis incomplete for {job['name']}: partial response"
                        )
                    gaps = [s for s in SECTIONS if not analysis[s]]
                    if (
                        gaps
                        and job["round"] == 0
                        and browser_available(attempt, state)
                        and domains_for(pairs)
                    ):
                        job.update(step="research", round=1, gaps=gaps)
                    else:
                        job["step"] = "russia"
                else:
                    state["notes"].append(
                        f"AI analysis incomplete: no grounded analyst result for {job['name']}"
                    )
                    if not job.get("compact_retry"):
                        job["compact_retry"] = True
                    else:
                        job["step"] = "russia"
    except RateLimitError as exc:
        from radar.core.config import settings

        delay = max(1, exc.retry_after or 60)
        remaining = (
            settings.job_retry_window_seconds
            - (datetime.now(UTC) - attempt.run.created_at).total_seconds()
        )
        if delay + 180 < remaining:
            await checkpoint(attempt, state, collected, stage="retry_wait")
            await attempt.update_progress({"ai_wait_seconds": round(delay)})
            raise StageDeferred(delay) from None
        state["notes"].append(
            "AI quota exceeds remaining run lifetime; remaining analysis incomplete"
        )
        for item in state["jobs"]:
            item["step"] = "done"
    except BudgetExhausted:
        state["notes"].append("AI run budget exhausted; remaining analysis incomplete")
        for item in state["jobs"]:
            item["step"] = "done"
    except (TemporaryError, PermanentError) as exc:
        reason = exc.code if isinstance(exc, AIResponseError) else type(exc).__name__
        state["notes"].append(f"AI {step} incomplete for {job['name']}: {reason}")
        if step == "api":
            job["step"] = "research"
        elif step in {"research", "fetch"}:
            job["step"] = "analyze"
        elif step == "russia":
            job["step"] = "done"
        elif not job.get("compact_retry"):
            job["compact_retry"] = True
        else:
            job["step"] = "russia"
    await checkpoint(attempt, state, collected, stage=stage)
    # Even the final AI step yields: finalization starts from a committed checkpoint.
    raise StageDeferred(0)
