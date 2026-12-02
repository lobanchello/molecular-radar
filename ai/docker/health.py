import json
from pathlib import Path
from urllib.request import Request, urlopen

try:
    token = Path("/run/secrets/ai_service_token").read_text(encoding="utf-8").strip()
    req = Request(
        "http://127.0.0.1:8001/internal/v1/health",
        headers={"Authorization": "Bearer " + token},
    )
    with urlopen(req, timeout=5) as response:
        result = json.load(response)
    raise SystemExit(0 if result.get("status") == "ok" else 1)
except Exception:
    raise SystemExit(1) from None
