"""Real integration smoke; only synthetic public test excerpts, not clinical evidence."""

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import httpx


async def main():
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8001",
        headers={"Authorization": "Bearer " + os.environ["AI_SERVICE_TOKEN"]},
        timeout=140,
    ) as c:
        now = datetime.now(UTC)
        rid = str(uuid4())
        ids = [str(uuid4()) for _ in range(3)]
        payload = {
            "context": {
                "run_id": ids[0],
                "attempt_id": ids[1],
                "trace_id": ids[2],
                "disease": "Congenital adrenal hyperplasia",
                "period_start": "2024-01-01",
                "period_end": now.date().isoformat(),
                "as_of": now.date().isoformat(),
                "allowed_tools": ["get_clinical_trial"],
            },
            "task": "Synthetic QA excerpt: classify relevance, do not treat as medical fact.",
            "evidence": [
                {
                    "source_record_id": rid,
                    "locator": "synthetic-test",
                    "text": "A fictional Phase II study investigates TEST-001 in patients with congenital adrenal hyperplasia. No results have been published.",
                    "fetched_at": now.isoformat(),
                }
            ],
        }
        for path in ("health", "relevance"):
            r = await (
                c.get("/internal/v1/" + path)
                if path == "health"
                else c.post("/internal/v1/" + path, json=payload)
            )
            print(r.status_code, r.json())
            r.raise_for_status()
        # Force explicit missing evidence search in a separate agent cycle.
        payload["task"] = (
            "For this test, call get_clinical_trial with external_id NCT04490915 before any summary."
        )
        r = await c.post("/internal/v1/agent/step", json=payload)
        r.raise_for_status()
        d = r.json()
        print("agent status:", d["status"], "calls:", d["calls"], "usage:", d["usage"])
        if d["status"] == "needs_tools":
            payload.update(
                state=d["state"],
                used=d["usage"],
                tool_results=[
                    {
                        "id": x["id"],
                        "status": "unavailable",
                        "note": "Synthetic smoke: worker intentionally did not retrieve a live record.",
                    }
                    for x in d["calls"]
                ],
            )
            r = await c.post("/internal/v1/agent/step", json=payload)
            r.raise_for_status()
            print("resume:", r.json()["status"])


if __name__ == "__main__":
    asyncio.run(main())
