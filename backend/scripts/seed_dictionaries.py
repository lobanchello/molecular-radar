"""Local operator seed, insert only; never overwrite expert edits or enable disabled sources."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from radar.db.models import Disease, Source
from radar.db.session import async_session_maker, engine
from radar.repositories.diseases import DiseaseRepository
from radar.schemas.diseases import DiseaseCreate

ROOT = Path(__file__).resolve().parents[1] / "data" / "dictionaries"


async def seed(apply):
    diseases = json.loads((ROOT / "diseases.json").read_text(encoding="utf-8"))[
        "diseases"
    ]
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))["sources"]
    parsed = [DiseaseCreate.model_validate(item) for item in diseases]
    try:
        async with async_session_maker() as session, session.begin():
            disease_repository = DiseaseRepository(session)
            for source in sources:
                existing = await session.scalar(
                    select(Source.id).where(Source.name == source["name"])
                )
                if existing is None and apply:
                    stmt = (
                        insert(Source)
                        .values(**source)
                        .on_conflict_do_nothing(index_elements=[Source.name])
                        .returning(Source.id)
                    )
                    existing = await session.scalar(stmt)
                print(f"source {source['name']}: {existing or 'would insert'}")
            if apply:
                await disease_repository.lock_catalog()
            for disease in parsed:
                row = await disease_repository.get_by_name_and_subtype(
                    disease.name_en, disease.subtype
                )
                existing = row.id if row is not None else None
                if existing is None and apply:
                    data = disease.model_dump(mode="json", exclude={"checked_at"})
                    stmt = (
                        insert(Disease)
                        .values(**data)
                        .on_conflict_do_nothing()
                        .returning(Disease.id)
                    )
                    existing = await session.scalar(stmt)
                print(f"disease {disease.name_en}: {existing or 'would insert'}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Insert missing rows into configured database",
    )
    args = parser.parse_args()
    asyncio.run(
        seed(args.apply),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )
