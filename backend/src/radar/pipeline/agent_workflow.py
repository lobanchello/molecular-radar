"""Candidate-oriented staged workflow; every network step is separately resumable."""

import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID
from urllib.parse import urlsplit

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
from radar.pipeline.numeric_evidence import quoted_scalar, supports_numbers
from radar.pipeline.research_web import (
    BROWSER_ROUND_LIMIT,
    regional_key,
    retrieve,
)
from radar.pipeline.retrieval import lexical_shortlist, normalized_result_hints, retrieve_corpus
from radar.pipeline.source_policy import REGIONAL_DOMAINS, domain_matches, gap_domains, gap_task
from radar.pipeline.search_budget import disable_search, search_time_available
from radar.pipeline.search_planner import publication_gap_query
from radar.pipeline.regulatory_documents import fda_document_urls

log = logging.getLogger(__name__)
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
        lambda: {"name": "", "records": set(), "score": 0, "events": set(), "aliases": set(), "study_identifiers": set()}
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
            grouped[key]["aliases"].update(a for a in s.aliases if a and canonical_text(a) != key)
            grouped[key]["study_identifiers"].add(s.external_id)
    return [
        {
            "name": x["name"],
            "records": sorted(x["records"]),
            "aliases": sorted(x["aliases"]),
            "study_identifiers": sorted(x["study_identifiers"]),
            "step": "api",
            "baseline_first": True,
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
        "browser_cache": collected.browser_cache,
    }


def unpack_collection(data):
    return CollectedRun(
        eligible_record_ids={UUID(x) for x in data["eligible"]},
        all_record_ids={UUID(x) for x in data["all"]},
        coverage=data["coverage"],
        errors=data["errors"],
        limitations=data["limitations"],
        browser_cache=data.get("browser_cache", {}),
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
        pairs[key][1] for key in pairs if regional_key(key) and pairs[key][2]
    }
    return corpus_for(job, [row for row in rows if row.source_id in ids], molecules)


def browser_available(attempt, state):
    from radar.core.config import settings

    return (
        settings.pipeline_browser_search
        and attempt.run.as_of == datetime.now(UTC).date()
        and state.get("browser_searches", 0) < BROWSER_ROUND_LIMIT
        and search_time_available(attempt.run, state)
    )


def grounded_record_ids(state):
    shared = state.get("russia_common") or {}
    groups = [shared.get("observations", []), (shared.get("assessment") or {}).get("alternatives", [])]
    for job in state.get("jobs", []):
        groups.append(job.get("market_observations", []))
        for assessment in (job.get("analysis"), job.get("russia")):
            groups.extend((assessment or {}).get(section, []) for section in SECTIONS)
    return {ref["source_record_id"] for group in groups for item in group for ref in item.get("evidence", [])}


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
            "grounded_record_count": len(grounded_record_ids(state)),
            "ai_responses_count": len(outputs),
            "ai_completed_count": sum(
                x.get("response", {}).get("status") == "completed" for x in outputs
            ),
            "ai_reported_requests": sum(u.get("requests", 0) for u in usage),
            "ai_reported_input_tokens": sum(u.get("input_tokens", 0) for u in usage),
            "ai_reported_output_tokens": sum(u.get("output_tokens", 0) for u in usage),
            "agent_candidates_done": sum(j["step"] == "done" for j in state["jobs"]),
            "agent_candidates_interrupted": sum(bool(j.get("finish_reason")) for j in state["jobs"]),
            "agent_candidates_total": len(state["jobs"]),
            "agent_candidates_analyzed": sum(
                bool(j.get("analysis")) for j in state["jobs"]
            ),
            "agent_candidates_analyzed_russia": sum(bool(j.get("russia")) for j in state["jobs"]),
            "agent_section_progress": {j["name"]: j.get("section_status", {}) for j in state["jobs"]},
            "agent_validation": {j["name"]: j.get("section_validation", {}) for j in state["jobs"]},
            "regional_search_progress": {j["name"]: {"finished_searches": j.get("search_round", 0), "regions": j.get("search_regions", [])} for j in state["jobs"]},
            "market_candidates_with_observations": sum(bool(j.get("market_observations")) for j in state["jobs"]),
            "russia_disease_observations": len(state.get("russia_common", {}).get("observations", [])),
            "russia_disease_stage": state.get("russia_common", {}).get("step", "pending"),
            "browser_disabled_reason": state.get("browser_disabled_reason"),
        }
    )


# One Analyst, several independent, checkpointed tasks.
ANALYSIS_TASKS = (
    ("global_clinical", ("clinical", "safety"), False),
    ("global_regulatory", ("regulatory",), False),
    ("russia_access", ("regulatory", "alternatives"), True),
    ("russia_market", ("demand",), True),
    ("global_legal", ("patents", "technology"), False),
    ("russia_legal", ("patents", "technology"), True),
)


def empty_assessment(name):
    return {
        "candidate_name": name, **{key: [] for key in SECTIONS},
        "proposed_action": "monitor", "main_risk": "Необходима экспертная проверка.",
        "conditions": [], "limitations": [],
    }


def market_observations(answer, name, corpus, *, scope="candidate"):
    value = answer.get("result") or {}
    if not isinstance(value, dict) or canonical_text(value.get("candidate_name", "")) != canonical_text(name):
        log.info("market_validation identity_mismatch=true")
        return []
    kept = []
    dropped = {}
    documents = {(ref["source_record_id"], ref["locator"]): ref for ref in corpus}
    for index, item in enumerate(value.get("observations", []), 1):
        if not isinstance(item, dict) or not validate_refs(item.get("evidence"), corpus):
            dropped[index] = "citation"
            continue
        if not quoted_scalar(item.get("value"), [ref["quote"] for ref in item["evidence"]]):
            dropped[index] = "numeric_quote"
            continue
        if scope == "disease" and (item.get("country") != "RU" or item.get("key") not in {"population", "prevalence", "incidence", "access_share", "eligibility_share",
            "price_reference", "age_structure", "procurement_volume", "treatment_duration"}):
            dropped[index] = "scope"
            continue
        reference = item["evidence"][0]
        record = documents[(reference["source_record_id"], reference["locator"])]
        known_date = record.get("published_at") or record.get("updated_at")
        kept.append({**item, "review_status": "unverified", "observation_scope": scope,
                     "date": known_date[:10] if known_date else None,
                     "observed_date": record["fetched_at"][:10] if record.get("fetched_at") else None})
    log.info("market_validation scope=%s accepted=%d rejected_items=%s", scope, len(kept), dropped)
    return kept


def section_assessment(answer, job, corpus, sections, *, diagnostics=None):
    value = answer.get("result")
    if diagnostics is not None:
        diagnostics.update(received=0, accepted=0, rejected={}, limitations=answer.get("limitations", []))
    if not isinstance(value, dict) or canonical_text(value.get("candidate_name", "")) != canonical_text(job["name"]):
        log.info("section_validation candidate=%s identity_mismatch=true", job["name"])
        if diagnostics is not None:
            diagnostics["identity_mismatch"] = True
        return None
    clean = empty_assessment(job["name"])
    dropped = {}
    for index, claim in enumerate(value.get("claims", []), 1):
        if not isinstance(claim, dict):
            dropped[index] = "shape"
            continue
        key = claim.get("section")
        if key not in sections:
            dropped[index] = "section"
            continue
        if not validate_refs(claim.get("evidence"), corpus):
            dropped[index] = "citation"
            continue
        if not isinstance(claim.get("statement"), str) or not supports_numbers(claim):
            dropped[index] = "numbers"
            continue
        clean[key].append({k: v for k, v in claim.items() if k != "section"} | {"requires_review": True})
    if diagnostics is not None:
        diagnostics.update(received=len(value.get("claims", [])), accepted=sum(len(clean[s]) for s in sections), rejected={str(k): v for k, v in dropped.items()})
    log.info("section_validation candidate=%s sections=%s received=%d accepted=%d rejected_items=%s", job["name"], sections, len(value.get("claims", [])), sum(len(clean[s]) for s in sections), dropped)
    if not any(clean[s] for s in sections):
        return None
    clean["limitations"] = list(dict.fromkeys(value.get("limitations", [])))
    return clean


def finish_incomplete(job, reason):
    statuses = job.setdefault("section_status", {})
    for label, _, _ in ANALYSIS_TASKS:
        statuses.setdefault(label, "not_evaluated")
    if job["step"] != "done":
        job["finish_reason"] = reason
    job["step"] = "done"


def finish_regional_search(job):
    """Revisit regulatory analysis once when regional collection added documents."""
    job["research_complete"] = True
    if job.get("baseline_first") and job.get("section_cursor") == 2 and job.get("regional_records_added"):
        job["section_cursor"] = 1
    job["step"] = "rag"


def advance_section(job, status):
    index = job.get("section_cursor", 0)
    label, _, _ = ANALYSIS_TASKS[index]
    previous = job.setdefault("section_status", {}).get(label)
    job["section_status"][label] = previous if previous in {"grounded", "partial"} and status not in {"grounded", "partial"} else status
    job["section_cursor"] = index + 1
    job.pop("packet", None)
    job.pop("section_retry", None)
    if job.pop("gap_retry_active", False):
        job["section_cursor"] = len(ANALYSIS_TASKS)
        job["step"] = "decision"
    elif job.get("baseline_first") and index == 1 and not job.get("research_complete"):
        # Analyze clinical/regulatory evidence before spending quota on regional leads.
        job["step"] = "research"
    elif job.get("baseline_first") and index == 3 and not job.get("market_attempted"):
        # Economics is a core deliverable, not an afterthought following legal analysis.
        job["step"] = "market"
    else:
        job["step"] = "rag" if index + 1 < len(ANALYSIS_TASKS) else "decision"


def region_rows(rows, pairs, russian):
    ids = {pair[1] for key, pair in pairs.items() if regional_key(key)}
    def local(row):
        host = urlsplit(row.url or "").hostname or ""
        return row.source_id in ids or any(domain_matches(host, domain) for domain in REGIONAL_DOMAINS["RU"]) or host.endswith((".ru", ".su", ".xn--p1ai"))
    return [row for row in rows if local(row) == russian]


def decision_packet(job, rows):
    by_id = {str(r.id): r for r in rows}
    refs = {}
    for assessment in (job.get("analysis"), job.get("russia")):
        for section in SECTIONS:
            for claim in (assessment or {}).get(section, []):
                for ref in claim.get("evidence", []):
                    key = (ref["source_record_id"], ref["locator"])
                    match = re.fullmatch(r"content\[(\d+):(\d+)\]", key[1])
                    row = by_id.get(key[0])
                    if row and match:
                        start, end = int(match[1]), int(match[2])
                        if 0 <= start < end <= len(row.content):
                            refs[key] = evidence_fragment(row, start=start, size=end-start)
    return list(refs.values())[:3]


async def agent_step(attempt, ai, state, collected, pairs, rows, molecules, *, registry=None):
    """One bounded network stage, then durable checkpoint and round-robin scheduling."""
    jobs = state["jobs"]
    if not jobs:
        return
    cursor = state.get("cursor", 0) % len(jobs)
    now = datetime.now(UTC).timestamp()
    idx = next((i for i in [(cursor+n) % len(jobs) for n in range(len(jobs))]
                if jobs[i]["step"] != "done" and jobs[i].get("retry_at", 0) <= now), None)
    if idx is None:
        waiting = [j.get("retry_at", now) for j in jobs if j["step"] != "done"]
        if waiting:
            raise StageDeferred(max(1, min(waiting) - now))
        return
    job = jobs[idx]
    job.pop("retry_at", None)
    aliases = list(dict.fromkeys([*job.get("aliases", []), *(
        alias for molecule in molecules
        if canonical_text(molecule["name"]) == canonical_text(job["name"])
        for alias in molecule.get("aliases", []) if alias
    )]))
    alias_hint = ", ".join(aliases)[:100]
    identity_hint = f" Known aliases: {alias_hint}." if alias_hint else ""
    context = ai_context(attempt)
    context["countries"] = [c for c in context["countries"] if c in {"US", "JP", "CN"}]
    step = job["step"]
    # Preserve active checkpoints from the previous release.
    if step in {"analyze", "russia"}:
        step = job["step"] = "rag"
    stage = "researching" if step in {"api", "research", "fetch", "gap_fetch"} else "analyzing"
    await attempt.update_progress({"stage": stage, "agent_candidate": job["name"], "ai_wait_seconds": 0})
    try:
        if step == "api":
            tools = [name for name, key in EXTERNAL.items()
                     if key in pairs and pairs[key][2] and pairs[key][3] == "api"]
            if registry is not None and tools and attempt.run.as_of == datetime.now(UTC).date() and len(corpus_for(job, rows, molecules)) < 2:
                answer = await ai.request("agent/step", {
                    "context": {**context, "allowed_tools": tools},
                    "evidence": corpus_for(job, rows, molecules)[:1],
                    "task": f"Choose at most two targeted source searches for {job['name'][:120]} in this disease.",
                })
                executor = AIToolExecutor(attempt, registry, collected, allowed_tools=tools, max_calls=2)
                for call in answer.get("calls", [])[:2]:
                    await executor(call)
                job["extra"] = sorted(set(job["extra"]) | {rid for entry in executor.journal for rid in entry["record_ids"]})
                state["outputs"].append({"role": "researcher_tool_plan", "candidate": job["name"],
                    "response": {k: v for k, v in answer.items() if k != "state"}, "tool_journal": executor.journal})
            from radar.core.config import settings
            if (settings.pipeline_browser_search and attempt.run.as_of == datetime.now(UTC).date()
                    and "US" in context["countries"] and "fda" in pairs and pairs["fda"][2] and search_time_available(attempt.run, state)):
                urls = fda_document_urls(rows, [job["name"], *aliases], attempt.run.as_of)
                if urls:
                    ids, notes = await retrieve(attempt, pairs, collected, urls, registry=registry)
                    job["extra"] = sorted(set(job["extra"]) | set(ids))
                    state["notes"].extend(notes)
                    log.info("fda_primary_documents candidate=%s requested=%d retrieved=%d", job["name"], len(urls), len(ids))
            job["step"] = "rag" if job.get("baseline_first") else "research"
        elif step == "research":
            regions = job.setdefault("search_regions", ["RU", *context["countries"]])
            round_no = job.get("search_round", 0)
            if round_no >= len(regions) or not browser_available(attempt, state):
                finish_regional_search(job)
            else:
                region = regions[round_no]
                dictionary = attempt.run.parameters["disease_dictionary"]
                statuses = job.get("section_status", {})
                gap = "russia_market" if region == "RU" else (
                    "global_regulatory" if statuses.get("global_regulatory") != "grounded" else "global_clinical"
                )
                task = gap_task(dictionary, {**job, "aliases": aliases}, gap, region)
                domains = list(REGIONAL_DOMAINS[region])
                answer = await ai.request("research/search", {
                    "context": {**context, "countries": [] if region == "RU" else [region]},
                    "domains": domains, "task": task, "mode": "search",
                })
                state["browser_searches"] = state.get("browser_searches", 0) + 1
                state["outputs"].append({"role": "researcher", "region": region,
                                         "candidate": job["name"], "response": answer})
                job["urls"] = (answer.get("result") or {}).get("urls", [])
                job["search_round"] = round_no + 1
                job["step"] = "fetch" if job["urls"] else "research"
        elif step == "fetch":
            ids, notes = await retrieve(attempt, pairs, collected, job.pop("urls", []), registry=registry)
            if set(ids) - set(job["extra"]) - set(job["records"]):
                job["regional_records_added"] = True
            job["extra"] = sorted(set(job["extra"]) | set(ids))
            state["notes"].extend(notes)
            if job.get("search_round", 0) < len(job.get("search_regions", ["RU", *context["countries"]])):
                job["step"] = "research"
            else:
                finish_regional_search(job)
        elif step == "rag":
            index = job.get("section_cursor", 0)
            if index >= len(ANALYSIS_TASKS):
                job["step"] = "decision"
            else:
                label, sections, russian = ANALYSIS_TASKS[index]
                corpus, mode, trace = await retrieve_corpus(
                    attempt, ai, context, job, region_rows(rows, pairs, russian), molecules, sections
                )
                if trace:
                    state["outputs"].append(trace)
                if corpus:
                    job["packet"] = corpus
                    job.setdefault("section_retrieval", {})[label] = mode
                    job["step"] = "section"
                else:
                    state["notes"].append(f"AI {label} incomplete for {job['name']}: no evidence")
                    advance_section(job, "no_evidence")
        elif step == "section":
            label, sections, russian = ANALYSIS_TASKS[job.get("section_cursor", 0)]
            corpus = job.get("packet", [])
            if job.get("section_retry") and job["section_retry"] != "grounding":
                corpus = corpus[:1]
            task = (f"Candidate: {job['name'][:120]}. Market: {'Russia only' if russian else 'international only'}. "
                    f"Requested sections: {', '.join(sections)}. Russian claims; cite exact evidence." + identity_hint)
            if job.get("section_retry") == "grounding":
                task += " Retry: one literal result or safety claim. Copy a complete exact quote. No extra numbers or reference UUID in statement."
            if "clinical" in sections:
                hints = normalized_result_hints(job, rows, corpus, limit=max(0, 460 - len(task)))
                if hints:
                    task += " Registry result hints (verify quotes): " + hints
            answer = await ai.analyze("candidate-section", context, corpus, task[:500])
            state["outputs"].append({"role": "russia_analyst" if russian else "global_analyst",
                "candidate": job["name"], "section": label, "response": answer})
            diagnostic = {}
            assessment = section_assessment(answer, job, corpus, sections, diagnostics=diagnostic)
            job.setdefault("section_validation", {}).setdefault(label, []).append(diagnostic)
            if assessment:
                target = "russia" if russian else "analysis"
                job[target] = merge_analysis(job.get(target), assessment)
                covered = all(assessment[s] for s in sections)
                advance_section(job, "grounded" if covered else "partial")
                if not covered:
                    state["notes"].append(f"AI {label} incomplete for {job['name']}: evidence gaps")
            elif not job.get("section_retry") and any(
                code in {"CONTEXT_BUDGET_EXCEEDED", "CONTEXT_TOO_LARGE"}
                for code in answer.get("limitations", [])
            ) and len(corpus) > 1:
                job["section_retry"] = True
            elif not job.get("section_retry") and (
                (answer.get("result") or {}).get("claims")
                or any(str(code).startswith("UNGROUNDED_ITEMS_DROPPED:") for code in answer.get("limitations", []))
                or (label == "global_clinical" and any(
                    any(marker in fragment.get("text", "") for marker in ('"measurements"', '"seriousNumAffected"'))
                    for fragment in corpus
                ))
            ):
                job["section_retry"] = "grounding"
            else:
                state["notes"].append(f"AI {label} incomplete for {job['name']}: no grounded claims; limitations={answer.get('limitations', [])}")
                advance_section(job, "invalid_or_insufficient")
        elif step == "gap_fetch":
            ids, notes = await retrieve(attempt, pairs, collected, job.pop("urls", []), registry=registry)
            new_ids = set(ids) - set(job["extra"]) - set(job["records"])
            job["extra"] = sorted(set(job["extra"]) | set(ids))
            state["notes"].extend(notes)
            if new_ids:
                job["section_cursor"] = job["gap_index"]
                job["gap_retry_active"] = True
                job["step"] = "rag"
            else:
                job["step"] = "decision"
        elif step in {"market", "decision"}:
            if not job.get("market_attempted"):
                # One bounded economic extraction, no additional model call without evidence.
                # Preserve raw observations separately; do not silently make them MarketInputs.
                local = lexical_shortlist(job, region_rows(rows, pairs, True), molecules, ("market_economics",), limit=1)
                foreign = lexical_shortlist(job, region_rows(rows, pairs, False), molecules, ("dose_economics",), limit=2 if local else 3)
                corpus = local + foreign
                if job.get("market_retry"):
                    corpus = corpus[:2]
                job["market_attempted"] = True
                if corpus:
                    try:
                        answer = await ai.analyze(
                            "market-evidence", context, corpus,
                            (f"Candidate: {job['name'][:120]}." + identity_hint + " Extract explicit price, dose, package, patient counts and shares; exact unit, denominator, country, population. No predictions or assumptions.")[:500],
                        )
                    except RateLimitError:
                        job["market_attempted"] = False
                        raise
                    except BudgetExhausted:
                        state["notes"].append("Economic extraction incomplete: run budget exhausted")
                    except (TemporaryError, PermanentError) as exc:
                        if getattr(exc, "code", None) in {"MODEL_OUTPUT_INVALID", "PROVIDER_REJECTED"} and not job.get("market_retry"):
                            job["market_retry"] = True
                            job["market_attempted"] = False
                        else:
                            state["notes"].append(f"Economic extraction incomplete for {job['name']}: {getattr(exc, 'code', type(exc).__name__)}")
                    else:
                        state["outputs"].append({"role": "market_analyst", "candidate": job["name"], "response": answer})
                        job["market_observations"] = market_observations(answer, job["name"], corpus)
                        if not job["market_observations"]:
                            state["notes"].append(f"AI market incomplete for {job['name']}: no grounded numeric observations")
                    if step == "market" and job["market_attempted"]:
                        job["step"] = "rag"
                    state["cursor"] = (idx + 1) % len(jobs)
                    await checkpoint(attempt, state, collected, stage="analyzing")
                    raise StageDeferred(0)
                state["notes"].append(f"AI market incomplete for {job['name']}: no suitable economic evidence")
            if step == "market":
                job["step"] = "rag"
                await checkpoint(attempt, state, collected, stage="analyzing")
                raise StageDeferred(0)
            missing = next((i for i in (0, 1, 3, 2, 4, 5)
                            if job.get("section_status", {}).get(ANALYSIS_TASKS[i][0]) in
                            {"no_evidence", "partial", "invalid_or_insufficient"}), None)
            from radar.core.config import settings
            if (
                settings.pipeline_gap_search and missing == 0 and not job.get("pubmed_gap_attempted")
                and registry is not None and "pubmed" in pairs and pairs["pubmed"][2]
                and attempt.run.as_of == datetime.now(UTC).date()
                and search_time_available(attempt.run, state, ignore_web_stop=True)
            ):
                job["pubmed_gap_attempted"] = True
                executor = AIToolExecutor(attempt, registry, collected, allowed_tools=["search_publications"], max_calls=1)
                query = publication_gap_query(attempt.run.parameters["disease_dictionary"], {**job, "aliases": aliases})
                await executor({"id": "pubmed-gap", "name": "search_publications", "arguments": {"query": query, "limit": 4}})
                ids = {rid for entry in executor.journal for rid in entry["record_ids"]}
                new_ids = ids - set(job["extra"]) - set(job["records"])
                if new_ids:
                    job["extra"] = sorted(set(job["extra"]) | ids)
                    job["section_cursor"] = 0
                    job["gap_retry_active"] = True
                    job["step"] = "rag"
                    state["cursor"] = (idx + 1) % len(jobs)
                    await checkpoint(attempt, state, collected, stage="researching")
                    raise StageDeferred(0)
            if settings.pipeline_gap_search and missing is not None and not job.get("gap_attempted") and browser_available(attempt, state):
                job["gap_attempted"] = True
                job["gap_index"] = missing
                label, _, russian = ANALYSIS_TASKS[missing]
                task = gap_task(attempt.run.parameters["disease_dictionary"], {**job, "aliases": aliases}, label,
                                "RU" if russian else next(iter(context["countries"]), "US"))
                answer = await ai.request("research/search", {
                    "context": {**context, "countries": []} if russian else context,
                    "domains": gap_domains(context["countries"], russian), "task": task[:500], "mode": "search",
                })
                state["browser_searches"] = state.get("browser_searches", 0) + 1
                state["outputs"].append({"role": "gap_researcher", "candidate": job["name"],
                                         "section": label, "response": answer})
                job["urls"] = (answer.get("result") or {}).get("urls", [])
                job["step"] = "gap_fetch" if job["urls"] else "decision"
                state["cursor"] = (idx + 1) % len(jobs)
                await checkpoint(attempt, state, collected, stage="researching")
                raise StageDeferred(0)
            corpus = decision_packet(job, rows)
            if job.get("analysis") and corpus:
                answer = await ai.analyze("recommendations/generate", context, corpus,
                    f"Candidate {job['name'][:120]}. Conditional product action only; prioritize monitoring if evidence insufficient. "
                    "Return at most two short grounded rationales and concrete reconsideration conditions in Russian.")
                state["outputs"].append({"role": "decision_analyst", "candidate": job["name"], "response": answer})
                value = answer.get("result") or {}
                if canonical_text(value.get("candidate_name", "")) == canonical_text(job["name"]) and any(
                    validate_refs(c.get("evidence"), corpus) and supports_numbers(c) for c in value.get("rationale", [])
                ):
                    job["analysis"]["proposed_action"] = value.get("proposed_action") or "monitor"
                    job["analysis"]["conditions"] = value.get("conditions", [])[:4]
            job["step"] = "done"
        else:
            raise PermanentError("Unknown agent stage")
    except RateLimitError as exc:
        from radar.core.config import settings
        delay = max(1, exc.retry_after or 60)
        remaining = min(settings.pipeline_live_budget_seconds, settings.job_retry_window_seconds) - (datetime.now(UTC) - (getattr(attempt.run, "started_at", None) or attempt.run.created_at)).total_seconds()
        log.info("quota_wait run=%s candidate=%s stage=%s retry_after=%.1f remaining=%.1f local=%s",
                 attempt.run.id, job["name"], step, delay, remaining, getattr(exc, "local", False))
        if delay <= settings.pipeline_max_quota_wait_seconds and delay + 15 < remaining:
            job["retry_at"] = datetime.now(UTC).timestamp() + delay
            state["cursor"] = (idx + 1) % len(jobs)
            await checkpoint(attempt, state, collected, stage="retry_wait")
            await attempt.update_progress({"ai_wait_seconds": round(delay)})
            raise StageDeferred(0) from None
        state["notes"].append(f"AI {step} incomplete for {job['name']}: quota exceeds remaining run time")
        if step == "section":
            advance_section(job, "quota")
        elif step == "research":
            job["search_round"] = job.get("search_round", 0) + 1
            job["step"] = "research"
        elif step in {"api", "fetch"}:
            job["step"] = "rag" if step == "api" and job.get("baseline_first") else "research"
        elif step == "market":
            job["market_attempted"] = True
            job["step"] = "rag"
        elif step == "gap_fetch":
            job["step"] = "decision"
        else:
            job["step"] = "done"
    except BudgetExhausted:
        state["notes"].append("AI run budget exhausted; remaining analysis incomplete")
        for item in jobs:
            finish_incomplete(item, "budget")
    except (TemporaryError, PermanentError) as exc:
        reason = exc.code if isinstance(exc, AIResponseError) else type(exc).__name__
        state["notes"].append(f"AI {step} incomplete for {job['name']}: {reason}")
        if step == "research" and disable_search(state, exc):
            finish_regional_search(job)
        elif step == "decision" and disable_search(state, exc):
            job["step"] = "decision"
        elif step in {"api", "fetch"}:
            job["step"] = "rag" if step == "api" and job.get("baseline_first") else "research"
        elif step == "research":
            job["search_round"] = job.get("search_round", 0) + 1
            job["step"] = "research"
        elif step == "section":
            if reason in {"MODEL_OUTPUT_INVALID", "PROVIDER_REJECTED"} and not job.get("section_retry"):
                job["section_retry"] = True
            else:
                advance_section(job, "failed")
        elif step == "rag":
            advance_section(job, "failed")
        elif step == "gap_fetch":
            job["step"] = "decision"
        else:
            job["step"] = "done"
    state["cursor"] = (idx + 1) % len(jobs)
    await checkpoint(attempt, state, collected, stage=stage)
    raise StageDeferred(0)
