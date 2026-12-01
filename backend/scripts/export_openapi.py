"""Generate backend OpenAPI without a running server or database connection."""

import argparse
import json
from pathlib import Path

from radar.main import app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "openapi.json",
    )
    args = parser.parse_args()
    spec = app.openapi()
    args.output.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    operations = sum(
        key in {"get", "post", "patch", "put", "delete", "head", "options"}
        for path in spec["paths"].values()
        for key in path
    )
    print(f"{operations} HTTP operations exported to {args.output}")
