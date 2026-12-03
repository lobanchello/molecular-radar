"""Start one release over HTTP, wait for it and print what it contains. No secrets saved.

With --export the frozen release is also written as JSON; that step reads the database
directly and therefore needs the same DATABASE_URL as the API.
"""
import argparse
import asyncio
import json
import os
import time
from collections import Counter
from datetime import UTC, datetime
from getpass import getpass
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx

from radar.pipeline.logic import KINDS

SOURCES = ["clinicaltrials", "fda", "jrct", "pmda", "mhlw", "cde", "nmpa", "chictr"]


def call(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.status_code >= 400:
        try:
            code = response.json().get("code", "HTTP_ERROR")
        except ValueError:
            code = "HTTP_ERROR"
        raise SystemExit(f"{method} {path}: {response.status_code} {code}")
    return response.json()


def pages(client, path):
    offset = 0
    while True:
        page = call(client, "GET", path, params={"limit": 100, "offset": offset})
        yield from page["items"]
        offset += len(page["items"])
        if offset >= page["total"] or not page["items"]:
            break


def wait(client, run_id, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = call(client, "GET", f"runs/{run_id}")
        if run["status"] in {"completed", "partial"}:
            return run
        if run["status"] == "failed":
            raise SystemExit(f"Run {run_id} failed: {[e.get('code') for e in run['errors']]}")
        time.sleep(2)
    raise SystemExit(f"Polling deadline reached, run remains {run_id}")


async def saved_export(run_id, username):
    """JSON export of a frozen run on behalf of its owner; the HTTP API serves XLSX only."""
    from radar.core.security.principal import CurrentUser
    from radar.db.session import async_session_maker, engine
    from radar.repositories.users import UserRepository
    from radar.services.exports import ExportService

    try:
        async with async_session_maker() as session:
            user = await UserRepository(session).get_by_username(username)
            if user is None:
                raise SystemExit("Unknown user")
            principal = CurrentUser(user.id, user.username, user.role, uuid4())
            payload = SimpleNamespace(resource_type="run", resource_id=UUID(str(run_id)), format="json")
            return (await ExportService(session).export(payload, current_user=principal)).content
    finally:
        await engine.dispose()


def summary(run, export):
    result = export["data"]["result"] if export else None
    out = {
        "run_id": run["id"],
        "status": run["status"],
        "snapshot_id": run["snapshot_id"],
        "pipeline_version": run["statistics"].get("pipeline_version"),
        "candidates": run["statistics"].get("candidate_count"),
        "events": run["statistics"].get("event_count"),
        "quality": run["statistics"].get("quality"),
    }
    if result:
        names = {c["id"]: c["name"] for c in result["candidates"]}
        out["candidate_names"] = sorted(names.values(), key=str.casefold)
        out["events_by_kind"] = dict(sorted(Counter(e["kind"] for e in result["events"]).items()))
        out["events_by_country"] = dict(sorted(Counter(e["country"] or "не указана" for e in result["events"]).items()))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8000/api/v1/")
    p.add_argument("--username", required=True)
    p.add_argument("--disease", default="Congenital adrenal hyperplasia")
    p.add_argument("--sources", nargs="+", default=SOURCES)
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--as-of", default=datetime.now(UTC).date().isoformat())
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--export", type=Path, help="write the JSON export of the release to this file")
    a = p.parse_args()
    password = os.environ.get("RADAR_PASSWORD") or getpass("Password: ")
    with httpx.Client(base_url=a.url.rstrip("/") + "/", timeout=60, trust_env=False, follow_redirects=False) as c:
        token = call(c, "POST", "auth/login", data={"username": a.username, "password": password})
        c.headers["Authorization"] = "Bearer " + token["access_token"]
        try:
            diseases = [x for x in pages(c, "diseases") if x["name_en"] == a.disease]
            if len(diseases) != 1:
                raise SystemExit("Disease dictionary missing or ambiguous: seed first")
            sources = {x["name"]: x for x in pages(c, "sources") if x["enabled"]}
            if set(a.sources) - sources.keys():
                raise SystemExit("Selected sources missing or disabled")
            body = {
                "disease_id": diseases[0]["id"],
                "source_ids": [sources[k]["id"] for k in a.sources],
                "countries": ["US", "JP", "CN"],
                "event_kinds": sorted(KINDS),
                "period_start": a.start,
                "period_end": a.as_of,
                "as_of": a.as_of,
            }
            run = wait(c, call(c, "POST", "runs", json=body)["id"], a.timeout)
        finally:
            c.post("auth/logout")
    export = None
    if a.export:
        content = asyncio.run(saved_export(run["id"], a.username))
        a.export.parent.mkdir(parents=True, exist_ok=True)
        a.export.write_bytes(content)
        export = json.loads(content)
    print(json.dumps(summary(run, export), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
