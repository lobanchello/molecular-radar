"""Separate technical completion from usefulness and coverage of the release."""


def classify_outcome(*, events, candidates, coverage, errors, saved, state,
                     unstructured_count, ai_state, analysis_expected):
    state = state or {}
    jobs = state.get("jobs", [])
    discovery = state.get("discovery") or {}
    reasons = []
    if errors or any(row.get("status") != "completed" for row in coverage):
        reasons.append("source_coverage")
    if not coverage:
        reasons.append("no_source_coverage")
    if saved:
        reasons.append("saved_evidence_only")
    if analysis_expected and not state:
        reasons.append("discovery_incomplete")
    if state.get("browser_disabled_reason"):
        reasons.append("web_search_stopped")
    if discovery.get("incomplete") or discovery.get("step") not in {None, "done"}:
        reasons.append("discovery_incomplete")
    if discovery.get("local_remaining", 0) or discovery.get("local_failed", 0):
        reasons.append("local_extraction_incomplete")
    if unstructured_count and not jobs and (not discovery.get("local_started") or discovery.get("local_checked", 0) < discovery.get("local_relevant", unstructured_count)):
        reasons.append("unstructured_not_fully_checked")
    if any(job.get("finish_reason") or job.get("step") != "done" for job in jobs):
        reasons.append("analysis_interrupted")
    if any(status != "grounded" for job in jobs for status in job.get("section_status", {}).values()):
        reasons.append("analysis_gaps")
    has_claims = any(
        any((job.get("analysis") or {}).get(section) for section in ("clinical", "safety", "regulatory", "patents", "technology", "alternatives", "demand"))
        for job in jobs
    )
    if not events or not candidates:
        outcome = "search_incomplete" if reasons else "no_matching_events"
    elif analysis_expected and not has_claims:
        outcome = "analysis_not_performed"
        reasons.append("no_grounded_analysis")
    else:
        outcome = "results_with_limits" if reasons else "results_available"
    return {
        "code": outcome,
        "reasons": list(dict.fromkeys(reasons)),
        "event_count": events,
        "candidate_count": candidates,
        "has_grounded_analysis": has_claims,
        "ai_state": ai_state,
        "version": 1,
    }


def filter_counts(run, events):
    from radar.pipeline.logic import in_window

    counts = {"observed_events": len(events), "outside_period_or_cutoff": 0,
              "excluded_kind": 0, "excluded_country": 0, "matching_events": 0,
              "unknown_jurisdiction": 0}
    for e in events:
        include, _ = in_window(e.date, e.precision, e.publication,
                               run.period_start, run.period_end, run.as_of)
        if not include:
            counts["outside_period_or_cutoff"] += 1
        elif e.kind not in run.parameters["event_kinds"]:
            counts["excluded_kind"] += 1
        elif e.country and e.country not in run.parameters["countries"]:
            counts["excluded_country"] += 1
        else:
            counts["matching_events"] += 1
            if not e.country:
                counts["unknown_jurisdiction"] += 1
    return counts
