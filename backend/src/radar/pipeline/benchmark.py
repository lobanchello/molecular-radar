"""Compare a release with a separately labeled benchmark. Never an input to discovery."""

import json
from pathlib import Path

from radar.pipeline.logic import canonical_text, quality

# A registry states that a study stopped, not when: such release events carry no event date.
UNDATED = frozenset({"terminated", "suspended"})


def key(candidate, kind, country, day, study=None):
    # A labeled stop date cannot be compared with an unknown one; the study identifies the event.
    if kind in UNDATED:
        day = None
    return "|".join([canonical_text(candidate), kind, country or "?", day or "?", study or "?"])


def run_scope(run):
    """Filters of a run, from the executor context or from an exported run object."""
    get = run.get if isinstance(run, dict) else lambda name: getattr(run, name)
    parameters = get("parameters")
    return {
        "as_of": str(get("as_of")),
        "period_start": str(get("period_start")),
        "period_end": str(get("period_end")),
        "countries": set(parameters["countries"]),
        "event_kinds": set(parameters["event_kinds"]),
    }


def labeled_in_scope(event, scope):
    # A release cannot be blamed for events outside its own window and filters. The labeled
    # stop date still places a stop in or out of the window: it is the only date the label has.
    if scope is None:
        return True
    day = event.get("day")
    return (
        event["kind"] in scope["event_kinds"]
        and (event.get("country") is None or event["country"] in scope["countries"])
        and (day is None or scope["period_start"][: len(day)] <= day <= min(scope["period_end"], scope["as_of"]))
    )


def evaluate(result, gold, scope=None):
    """Metrics on explicitly labeled keys only; other release events stay unlabeled."""
    checked = [r for r in gold["records"] if labeled_in_scope(r["event"], scope)]
    if not gold["records"]:
        raise ValueError("Benchmark is empty")
    expected = {key(**r["event"]) for r in checked if r["expected"]}
    labeled = {key(**r["event"]) for r in checked}
    names = {
        c["id"]: {c["name"], *(a["alias"] for a in c.get("aliases", []))}
        for c in result["candidates"]
    }
    studies = {
        s["id"]: [x["external_id"] for x in s["identifiers"]] for s in result["studies"]
    }
    cutoff = gold.get("as_of")
    found = set()
    unlabeled = 0
    for e in result["events"]:
        # The benchmark knows nothing after its own cutoff; such events are neither hits nor errors.
        # An undated stop is placed by the publication of the registry record that reports it.
        when = e.get("event_date") or e.get("publication_date")
        if cutoff and when and when > cutoff:
            continue
        matched = False
        for sid in studies.get(e.get("study_id"), [None]):
            for name in names[e["candidate_id"]]:
                k = key(name, e["kind"], e.get("country"), e.get("event_date"), sid)
                if k in labeled:
                    found.add(k)
                    matched = True
        if not matched:
            unlabeled += 1
    return {
        **quality(expected, found),
        "labeled_records": len(checked),
        "unlabeled_release_events": unlabeled,
    }


def release_quality(result, gold, scope=None):
    """The `statistics.quality` object of a run."""
    reviewed = gold.get("status") == "reviewed" and bool(gold.get("reviewer"))
    measured = evaluate(result, gold, scope)
    return {
        "benchmark_status": "reviewed" if reviewed else "draft",
        "labeled_records": measured["labeled_records"],
        **{k: measured[k] for k in ("tp", "fp", "fn", "precision", "recall", "missing", "unexpected")},
        "unlabeled_release_events": measured["unlabeled_release_events"],
    }


def load_benchmark(path, disease):
    """Benchmark for this disease, or None when another disease is labeled."""
    gold = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(gold.get("records"), list):
        raise TypeError("Unsupported benchmark")
    return gold if gold.get("disease") == disease else None
