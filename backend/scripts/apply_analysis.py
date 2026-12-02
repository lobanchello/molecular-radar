"""Import reviewed/explicitly draft claims, 3 market scenarios, conditional recommendation."""
import argparse
from getpass import getpass
from pathlib import Path
from uuid import UUID

import httpx

from radar.schemas.analysis_import import AnalysisImport


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id",type=UUID,required=True)
    p.add_argument("--file",type=Path,required=True)
    p.add_argument("--username",required=True)
    p.add_argument("--url",default="http://127.0.0.1:8000/api/v1/")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    data=AnalysisImport.model_validate_json(a.file.read_text(encoding="utf-8-sig"))
    if not a.apply:
        print("Valid request schema; no server changes. Add --apply after reviewing the data.")
        return
    with httpx.Client(base_url=a.url.rstrip("/")+"/",timeout=60,trust_env=False) as c:
        r=c.post("auth/login",data={"username":a.username,"password":getpass("Password: ")});r.raise_for_status()
        c.headers["Authorization"]="Bearer "+r.json()["access_token"]
        try:
            r=c.post(f"runs/{a.run_id}/analysis",json=data.model_dump(mode="json"))
            if r.status_code!=201:
                try: code=r.json().get("code","HTTP_ERROR")
                except ValueError: code="HTTP_ERROR"
                raise SystemExit(f"Import failed: {r.status_code} {code}; transaction rolled back")
            result=r.json()
            print("Dossier",result["dossier"]["id"],"scenarios",[s["id"] for s in result["scenarios"]],"missing",result["missing"],"replayed",result["replayed"])
        finally: c.post("auth/logout")

if __name__=="__main__": main()
