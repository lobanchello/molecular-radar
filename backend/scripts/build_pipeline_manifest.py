"""CSV (semicolon) -> local source manifest. No automatic claim of historical availability."""
import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from radar.pipeline.logic import manual_event
from radar.schemas.sources import ImportRecord


def build(path):
    grouped={}
    with path.open(encoding="utf-8-sig",newline="") as handle:
        for ix,r in enumerate(csv.DictReader(handle,delimiter=";"),2):
            def need(k):
                if not r.get(k," ").strip(): raise ValueError(f"Line {ix}: {k} required")
                return r[k].strip()
            record={"external_id":need("external_id"),"url":need("url"),"content":need("content"),"title":r.get("title") or None,"published_at":r.get("published_at") or None,"updated_at":r.get("updated_at") or None,"raw_payload":None}
            ImportRecord.model_validate(record)
            event={"candidate":need("candidate"),"kind":need("kind"),"country":r.get("country") or None,"event_date":r.get("event_date") or None,"date_precision":need("date_precision"),"publication_date":r.get("publication_date") or None,"study_external_id":r.get("study_external_id") or None,"phase":r.get("phase") or None,"summary":need("summary"),"quote":need("quote"),"signal":r.get("signal") or "unknown","reviewer":need("reviewer")}
            manual_event(SimpleNamespace(id=uuid4(),external_id=record["external_id"],content=record["content"]),event)
            key=(need("disease"),need("source"),record["external_id"],record["content"])
            item=grouped.setdefault(key,{"disease":key[0],"source":key[1],"record":record,"events":[],"public_for_ai":False})
            if item["record"]!=record: raise ValueError(f"Line {ix}: conflicting record metadata")
            if event not in item["events"]: item["events"].append(event)
    return {"version":1,"records":list(grouped.values()),"cohorts":[]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("csv",type=Path);p.add_argument("output",type=Path);a=p.parse_args()
    if a.output.exists(): raise SystemExit("Output already exists; choose a new path")
    a.output.write_text(json.dumps(build(a.csv),ensure_ascii=False,indent=2),encoding="utf-8")
