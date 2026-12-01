"""TEST DATABASE ONLY: perform real source collection, no medical conclusions."""

import json
import os
from pathlib import Path

import httpx

from radar.adapters.registry import build_registry
from radar.core.http import SourceHTTP
from radar.pipeline.collection_stage import collect_run
from radar.services.runs import RunOutput
from radar.services.snapshots import SnapshotService
from scripts.queue_smoke_pipeline import require_test_database


class CollectionSmokeExecutor:
    def __init__(self, attempt):
        self.attempt = attempt

    async def execute(self, context):
        require_test_database()
        manifest_path = os.getenv("RADAR_MANUAL_MANIFEST")
        manifest = (
            json.loads(Path(manifest_path).read_text(encoding="utf-8"))
            if manifest_path
            else {}
        )
        manual_ids = manifest.get(str(context.disease_id), {})
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=5), trust_env=False
        ) as client:
            collected = await collect_run(
                self.attempt,
                build_registry(
                    SourceHTTP(client), ncbi_email=os.getenv("RADAR_NCBI_EMAIL")
                ),
                limit_per_query=25,
                manual_record_ids=manual_ids,
            )
        note = "TEST ONLY: source collection, not medical analysis. Search limited to 25 records per query."
        async with self.attempt.transaction() as session:
            snapshots = SnapshotService(session)
            if context.snapshot_id is None:
                snap = await snapshots.create(context.as_of, limitations=note)
                snapshot_id = snap.id
                await snapshots.add_records(
                    snapshot_id, sorted(collected.eligible_record_ids, key=str)
                )
            else:
                snapshot_id = context.snapshot_id
        result = {
            key: []
            for key in (
                "candidates",
                "events",
                "studies",
                "cohorts",
                "study_results",
                "patents",
                "alternatives",
            )
        }
        result.update(
            record_ids=sorted(map(str, collected.eligible_record_ids)),
            coverage=collected.coverage,
            limitations=[note, *collected.limitations],
        )
        return RunOutput(
            snapshot_id,
            result,
            statistics={
                "stage": "collection_test_only",
                "test_only": True,
                "raw_record_count": len(collected.all_record_ids),
            },
            errors=collected.errors,
            status="partial",
        )


def factory(attempt):
    require_test_database()
    return CollectionSmokeExecutor(attempt)
