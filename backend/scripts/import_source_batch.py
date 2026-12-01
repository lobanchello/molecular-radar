"""Trusted local operator import, using exactly the existing ImportService validation."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from radar.adapters.registry import MANUAL_KEYS
from radar.db.session import async_session_maker, engine
from radar.repositories.sources import SourceRepository
from radar.schemas.sources import ImportRecord, ImportRequest
from radar.services.imports import ImportService


async def main(path, apply):
    if path.stat().st_size > 32_000_000:
        raise ValueError("Batch file exceeds size limit")
    batch = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(batch, dict)
        or set(batch) != {"source_key", "records"}
        or batch["source_key"] not in MANUAL_KEYS
    ):
        raise ValueError("Manual batch source or structure invalid")
    records = [ImportRecord.model_validate(r) for r in batch["records"]]
    if not 1 <= len(records) <= 1000:
        raise ValueError("Batch must contain 1–1000 records")
    try:
        async with async_session_maker() as session, session.begin():
            source = await SourceRepository(session).get_by_name(batch["source_key"])
            if (
                source is None
                or not source.enabled
                or source.access_method not in {"import", "document", "web"}
            ):
                raise ValueError("Manual source missing, disabled or incompatible")
            service = ImportService(session)
            if not apply:
                for record in records:
                    service._validate_record(record)
                print(f"Validated {len(records)} records for {source.name}; no writes")
                return
            result = await service._import_records_internal(
                ImportRequest(source_id=source.id, records=records)
            )
        print(result.model_dump_json(indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    asyncio.run(
        main(args.path, args.apply),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )
