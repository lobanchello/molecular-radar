"""Compare a frozen release with a separately labeled review dataset (never model input)."""
import argparse
import json
from pathlib import Path

from radar.pipeline.logic import canonical_text, quality


def key(candidate,kind,country,day,study=None):
    return "|".join([canonical_text(candidate),kind,country or "?",day or "?",study or "?"])


def evaluate(result,gold):
    # Only independently labeled scope, not automatic global coverage claims.
    checked=gold["records"]
    if not checked: raise ValueError("Benchmark is empty")
    expected={key(**r["event"]) for r in checked if r["expected"]}
    scope={key(**r["event"]) for r in checked}
    names={c["id"]:c["name"] for c in result["candidates"]}
    studies={s["id"]:[x["external_id"] for x in s["identifiers"]] for s in result["studies"]}
    found=set()
    unlabeled=0
    for e in result["events"]:
        matched=False
        for sid in studies.get(e.get("study_id"),[None]):
            k=key(names[e["candidate_id"]],e["kind"],e.get("country"),e.get("event_date"),sid)
            if k in scope:
                found.add(k)
                matched=True
        if not matched: unlabeled+=1
    return {**quality(expected,found),"labeled_records":len(checked),"unlabeled_release_events":unlabeled,"scope_note":"Metrics concern only explicitly labeled positive and negative keys. Other events require human review."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("release",type=Path);p.add_argument("gold",type=Path);p.add_argument("--allow-draft",action="store_true")
    a=p.parse_args()
    exported=json.loads(a.release.read_text(encoding="utf-8-sig"));gold=json.loads(a.gold.read_text(encoding="utf-8-sig"))
    draft=not gold.get("reviewer") or gold.get("status")!="reviewed"
    if draft and not a.allow_draft: raise SystemExit("Benchmark not signed off by an expert; use --allow-draft only for diagnostics")
    run=exported["data"]["run"]
    if run["as_of"]!=gold["as_of"]: raise SystemExit("Benchmark cutoff mismatch")
    if gold.get("disease")!=run["parameters"]["disease_dictionary"]["name_en"]: raise SystemExit("Benchmark disease mismatch")
    result=evaluate(exported["data"]["result"],gold)
    print(json.dumps({"draft_only":draft,**result},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
