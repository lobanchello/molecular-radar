"""Compare a frozen release with a separately labeled review dataset (never model input)."""
import argparse
import json
from pathlib import Path

from radar.pipeline.benchmark import evaluate as measure
from radar.pipeline.benchmark import key, release_quality, run_scope

SCOPE_NOTE = "Metrics concern only explicitly labeled positive and negative keys. Other events require human review."

__all__ = ["evaluate", "key", "main"]


def evaluate(result, gold, scope=None):
    # Only independently labeled scope, not automatic global coverage claims.
    return {**measure(result, gold, scope), "scope_note": SCOPE_NOTE}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("release", type=Path)
    p.add_argument("gold", type=Path)
    p.add_argument("--allow-draft", action="store_true")
    a = p.parse_args()
    exported = json.loads(a.release.read_text(encoding="utf-8-sig"))
    gold = json.loads(a.gold.read_text(encoding="utf-8-sig"))
    draft = not gold.get("reviewer") or gold.get("status") != "reviewed"
    if draft and not a.allow_draft:
        raise SystemExit("Benchmark not signed off by an expert; use --allow-draft only for diagnostics")
    run = exported["data"]["run"]
    if run["as_of"] != gold["as_of"]:
        raise SystemExit("Benchmark cutoff mismatch")
    if gold.get("disease") != run["parameters"]["disease_dictionary"]["name_en"]:
        raise SystemExit("Benchmark disease mismatch")
    result = release_quality(exported["data"]["result"], gold, run_scope(run))
    print(json.dumps({"draft_only": draft, **result, "scope_note": SCOPE_NOTE}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
