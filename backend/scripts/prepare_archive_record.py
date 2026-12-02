"""Print hash for an actual saved record; this is not proof of historical availability."""
import argparse
import json
from pathlib import Path

from radar.pipeline.logic import digest
from radar.schemas.sources import ImportRecord

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("record",type=Path);a=p.parse_args()
    data=json.loads(a.record.read_text(encoding="utf-8-sig"));ImportRecord.model_validate(data)
    print(digest(data))
    print("Operator must independently confirm archive URL, version date and literal content.")
