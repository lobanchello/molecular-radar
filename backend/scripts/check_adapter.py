"""Smoke check against live public API. No database or Redis writes."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from uuid import UUID

import httpx

from radar.adapters.registry import build_registry
from radar.adapters.schemas import SearchQuery
from radar.core.exceptions.tasks import PermanentError, TemporaryError
from radar.core.http import SourceHTTP


async def run(args):
    today = datetime.now(UTC).date()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30, connect=5), trust_env=False
    ) as client:
        adapter = build_registry(
            SourceHTTP(client), ncbi_email=os.getenv("RADAR_NCBI_EMAIL")
        ).get(args.source)
        if args.external_id:
            record = await adapter.fetch(args.external_id)
            rows, total, more = [record], None, False
        else:
            q = SearchQuery(
                source_key=args.source,
                disease_id=UUID(int=0),
                period_start=today,
                period_end=today,
                as_of=today,
                expression=args.query,
                molecule_terms=(args.query,)
                if args.source in {"fda", "pubchem"}
                else (),
                purpose="enrichment"
                if args.source in {"fda", "pubchem"}
                else "discovery",
                page_size=args.page_size,
            )
            page = await adapter.search(q)
            rows, total, more = (
                page.records,
                page.total,
                bool(page.next_cursor or page.truncated),
            )
        print(
            json.dumps(
                {
                    "source": args.source,
                    "adapter_version": adapter.version,
                    "total": total,
                    "more": more,
                    "records": [
                        {
                            "external_id": r.external_id,
                            "title": r.title,
                            "url": r.url,
                            "date_precision": r.date_precision,
                        }
                        for r in rows
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", choices=["clinicaltrials", "pubmed", "fda", "pubchem"])
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--id", dest="external_id")
    group.add_argument("--query")
    p.add_argument(
        "--page-size", type=int, default=3, choices=range(1, 21), metavar="1..20"
    )
    try:
        asyncio.run(run(p.parse_args()))
    except (PermanentError, TemporaryError) as exc:
        raise SystemExit(f"Source check failed: {type(exc).__name__}") from None
