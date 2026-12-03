"""Loopback browser acceptance fixture. Use a disposable *_test DB and Redis DB."""

import argparse
import asyncio
import json
from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from radar.core.config import settings
from radar.db.models import Disease, Source
from radar.db.session import async_session_maker, engine
from radar.main import app
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from test_pipeline_logic import fixture_record

ROOT = Path(__file__).resolve().parents[2]
DISEASE = "Synthetic browser condition"


def check_environment():
    database = make_url(settings.database_url)
    if not (database.database or "").endswith("_test") or not settings.pipeline_offline:
        raise RuntimeError(
            "Browser fixture requires a dedicated *_test database and PIPELINE_OFFLINE=true"
        )
    return Path(settings.pipeline_manifest)


async def seed(manifest):
    row = fixture_record()
    protocol = row.raw_payload["protocolSection"]
    protocol["conditionsModule"]["conditions"] = [DISEASE]
    protocol["eligibilityModule"] = {
        "minimumAge": "18 Years",
        "maximumAge": "65 Years",
        "eligibilityCriteria": "Inclusion Criteria: Adults with a documented diagnosis.\nExclusion Criteria: Prior test treatment.",
    }
    protocol["sponsorCollaboratorsModule"] = {
        "leadSponsor": {"name": "Synthetic study sponsor"}
    }
    row.raw_payload["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"] = [
        {
            "title": "Synthetic clinical marker",
            "type": "PRIMARY",
            "unitOfMeasure": "ng/dL",
            "timeFrame": "12 weeks",
            "groups": [
                {"id": "T", "title": "Study drug"},
                {"id": "C", "title": "Comparator"},
            ],
            "classes": [
                {
                    "categories": [
                        {
                            "measurements": [
                                {"groupId": "T", "value": "-42.5"},
                                {"groupId": "C", "value": "-3.1"},
                            ]
                        }
                    ]
                }
            ],
        }
    ]
    source = {
        "name": "clinicaltrials",
        "base_url": "https://clinicaltrials.gov",
        "country": "US",
        "kind": "registry",
        "access_method": "api",
        "enabled": True,
    }
    async with async_session_maker() as session, session.begin():
        await session.execute(insert(Source).values(**source).on_conflict_do_nothing())
        await session.execute(
            insert(Disease)
            .values(
                name=DISEASE,
                name_en=DISEASE,
                aliases=[],
            )
            .on_conflict_do_nothing()
        )
    await engine.dispose()
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "records": [
                    {
                        "disease": DISEASE,
                        "source": "clinicaltrials",
                        "record": {
                            "external_id": row.external_id,
                            "title": "Synthetic clinical registry fixture",
                            "url": "https://clinicaltrials.gov/study/"
                            + row.external_id,
                            "content": json.dumps(row.raw_payload, sort_keys=True),
                            "raw_payload": row.raw_payload,
                            "published_at": row.published_at.isoformat(),
                            "updated_at": row.updated_at.isoformat(),
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true")
    args = parser.parse_args()
    manifest = check_environment()
    if args.seed:
        asyncio.run(seed(manifest))
    else:
        import uvicorn

        dist = ROOT / "frontend" / "dist"
        app.mount("/assets", StaticFiles(directory=dist / "assets"))

        @app.get("/{path:path}", include_in_schema=False)
        async def frontend(path: str):
            return FileResponse(dist / "index.html")

        uvicorn.run(app, host="127.0.0.1", port=5189, access_log=False)
