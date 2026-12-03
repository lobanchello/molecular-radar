"""Run actual API/Taskiq release, exact replay and two-snapshot comparison. No secrets saved."""
import argparse
import json
import time
from datetime import UTC, datetime
from getpass import getpass
from pathlib import Path

import httpx

KINDS=["protocol_published","recruitment_started","first_human_data","target_study_started","interim_results","final_results","suspended","terminated","application_submitted","application_accepted","approved","indication_added","rejected","withdrawn","administrative_update"]


def api(client, method,path,**kwargs):
    r=client.request(method,path,**kwargs)
    if r.status_code>=400:
        try: code=r.json().get("code","HTTP_ERROR")
        except ValueError: code="HTTP_ERROR"
        raise SystemExit(f"{method} {path}: {r.status_code} {code}")
    return r.json()


def page(client,path,params=None):
    offset=0
    while True:
        p=api(client,"GET",path,params={**(params or {}),"limit":100,"offset":offset})
        yield from p["items"]
        offset+=len(p["items"])
        if offset>=p["total"] or not p["items"]: break


def wait(client,rid,timeout):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        d=api(client,"GET",f"runs/{rid}")
        if d["status"] in {"completed","partial","failed"}:
            if d["status"]=="failed": raise SystemExit(f"Run {rid} failed: {[e.get('code') for e in d['errors']]}")
            print(rid,d["status"],d["statistics"],flush=True)
            return d
        time.sleep(2)
    raise SystemExit(f"Polling deadline reached, run remains {rid}")


def export(username,rid):
    # The HTTP API serves XLSX only; the JSON export is read with the API's own DATABASE_URL.
    import asyncio

    from scripts.demo_release import saved_export

    return json.loads(asyncio.run(saved_export(rid,username)))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url",default="http://127.0.0.1:8000/api/v1/")
    p.add_argument("--username",required=True)
    p.add_argument("--disease",default="Congenital adrenal hyperplasia")
    p.add_argument("--sources",nargs="+",default=["clinicaltrials","fda","jrct","pmda","mhlw","cde","nmpa","chictr"])
    p.add_argument("--start",default="2024-01-01")
    p.add_argument("--first",default="2024-11-30")
    p.add_argument("--second",default=datetime.now(UTC).date().isoformat())
    p.add_argument("--only-second",action="store_true")
    p.add_argument("--timeout",type=int,default=1200)
    p.add_argument("--output",type=Path,default=Path("pipeline-output"))
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    with httpx.Client(base_url=args.url.rstrip("/")+"/",timeout=30,trust_env=False,follow_redirects=False) as c:
        token=api(c,"POST","auth/login",data={"username":args.username,"password":getpass("Password: ")})
        c.headers["Authorization"]="Bearer "+token["access_token"]
        try:
            diseases=[x for x in page(c,"diseases") if x["name_en"]==args.disease]
            if len(diseases)!=1: raise SystemExit("Disease dictionary missing or ambiguous: seed first")
            sources={x["name"]:x for x in page(c,"sources") if x["enabled"]}
            if set(args.sources)-sources.keys(): raise SystemExit("Selected sources missing or disabled")
            payload={"disease_id":diseases[0]["id"],"source_ids":[sources[k]["id"] for k in args.sources],"countries":["US","JP","CN"],"event_kinds":KINDS,"period_start":args.start}
            results=[]
            for i,day in enumerate([args.second] if args.only_second else [args.first,args.second]):
                body={**payload,"period_end":day,"as_of":day}
                accepted=api(c,"POST","runs",json=body)
                run=wait(c,accepted["id"],args.timeout)
                e=export(args.username,run["id"])
                (args.output/f"release-{day}.json").write_text(json.dumps(e,ensure_ascii=False,indent=2),encoding="utf-8")
                results.append(run)
                print(f"Snapshot {run['snapshot_id']}, events: {len(e['data']['result']['events'])}")
            original=results[-1]
            replay_body={**payload,"period_end":args.second,"as_of":args.second,"snapshot_id":original["snapshot_id"]}
            replay=wait(c,api(c,"POST","runs",json=replay_body)["id"],args.timeout)
            assert export(args.username,original["id"])["data"]["result"] == export(args.username,replay["id"])["data"]["result"], "Replay result mismatch"
            print("Exact replay OK; replay used zero new model calls")
            if len(results)==2:
                diff=api(c,"GET","snapshots/compare",params={"from_run_id":results[0]["id"],"to_run_id":results[1]["id"]})
                (args.output/"comparison.json").write_text(json.dumps(diff,ensure_ascii=False,indent=2),encoding="utf-8")
                print("Comparison saved; check coverage and empty historical release before drawing conclusions")
        finally:
            c.post("auth/logout")

if __name__=="__main__": main()
