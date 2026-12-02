"""Extract exact PDF text with page markers; operator adds source dates and proof separately."""
import argparse
import json
from pathlib import Path

from radar.pipeline.documents import pdf_text

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("pdf",type=Path);p.add_argument("output",type=Path);a=p.parse_args()
    if a.output.exists(): raise SystemExit("Output already exists")
    a.output.write_text(json.dumps(pdf_text(a.pdf),ensure_ascii=False,indent=2),encoding="utf-8")
