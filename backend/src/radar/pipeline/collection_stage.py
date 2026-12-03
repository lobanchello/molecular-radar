"""Bridge to existing Taskiq AttemptContext and ImportService.

This is a stage, not a medical PipelineExecutor. No fake completed reports.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from radar.adapters.errors import UnsupportedOperation
from radar.core.exceptions.tasks import RateLimitError, TemporaryError
from radar.db.models import SnapshotRecord, Source, SourceRecord, SourceRun
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.sources import ImportRecord, ImportRequest
from radar.services.imports import ImportService

from .collector import StoredPage, collect_query, observed_at
from .search_planner import plan_queries


@dataclass
class CollectedRun:
    eligible_record_ids: set[UUID] = field(default_factory=set)
    all_record_ids: set[UUID] = field(default_factory=set)
    coverage: list[dict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    browser_cache: dict[str, list[str]] = field(default_factory=dict)


async def _store(attempt, source_id, rows):
    async with attempt.transaction() as session:
        records = [ImportRecord.model_validate(r.import_fields()) for r in rows]
        result = await ImportService(session)._import_records_internal(
            ImportRequest(source_id=source_id, records=records)
        )
        stored = await SourceRecordRepository(session).get_by_ids(result.record_ids)
        eligible = tuple(
            row.id for row in stored if observed_at(row, attempt.run.as_of)
        )
        return StoredPage(tuple(result.record_ids), eligible)


async def collect_run(
    attempt,
    registry,
    *,
    molecule_terms=(),
    limit_per_query=500,
    manual_record_ids=None,
    allow_empty=False,
    deadline=None,
):
    run = attempt.run
    molecule_terms = tuple(molecule_terms)
    selected = {UUID(str(x)) for x in run.parameters["source_ids"]}
    async with attempt.transaction() as session:
        pairs = (
            await session.execute(
                select(SourceRun, Source)
                .join(Source, Source.id == SourceRun.source_id)
                .where(SourceRun.run_id == run.id)
            )
        ).all()
        sources = [
            (sr.id, src.id, src.name, src.enabled, src.access_method, src.base_url)
            for sr, src in pairs
            if src.id in selected
        ]
        if {s[1] for s in sources} != selected:
            raise ValueError("Run source set mismatch")
        replay = {}
        if run.snapshot_id is not None:
            rows = (
                await session.execute(
                    select(SourceRecord.id, SourceRecord.source_id)
                    .join(
                        SnapshotRecord,
                        SnapshotRecord.source_record_id == SourceRecord.id,
                    )
                    .where(
                        SnapshotRecord.snapshot_id == run.snapshot_id,
                        SourceRecord.source_id.in_(selected),
                    )
                )
            ).all()
            for rid, sid in rows:
                replay.setdefault(sid, set()).add(rid)
    out = CollectedRun()
    # Sequential sources: bounded external load and no shared concurrent AsyncSession.
    any_checked = False
    transient = []
    for srid, sid, key, enabled, method, base_url in sorted(
        sources, key=lambda x: x[2]
    ):
        now = datetime.now(UTC)
        await attempt.update_progress(
            {"stage": "collecting"},
            srid,
            {
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "records_count": 0,
                "error": None,
                "details": {},
            },
        )
        details = {
            "queries": [],
            "adapter_key": key,
            "method": method,
            "base_url": base_url,
            "warnings": [],
        }
        eligible = set()
        ids = set()
        status = "unavailable"
        if run.snapshot_id is not None:
            # Reuse a previously authorized frozen snapshot, never requery the web.
            eligible = ids = replay.get(sid, set())
            details["replayed_snapshot_id"] = str(run.snapshot_id)
            status = "completed"
            any_checked = True
        elif not enabled:
            details["warnings"].append("Source disabled after run creation")
        else:
            try:
                adapter = registry.get(key)
            except UnsupportedOperation:
                adapter = None
                details["warnings"].append("Adapter not registered")
            if adapter is not None:
                details["adapter_version"] = adapter.version
                if adapter.capabilities.requires_manual_import:
                    # Only explicitly authorized operator manifests; never read all imports.
                    requested = {
                        UUID(str(x)) for x in (manual_record_ids or {}).get(key, ())
                    }
                    if len(requested) > 5000:
                        raise ValueError("Manual record budget exceeded")
                    if requested:
                        async with attempt.transaction() as session:
                            rows = await SourceRecordRepository(session).get_by_ids(
                                sorted(requested, key=str)
                            )
                            if {r.id for r in rows} != requested or any(
                                r.source_id != sid for r in rows
                            ):
                                raise ValueError(
                                    "Manual manifest references invalid source records"
                                )
                            ids.update(requested)
                            eligible.update(
                                r.id for r in rows if observed_at(r, run.as_of)
                            )
                        status = "partial"
                        any_checked = True
                    batch = adapter.batch()
                    if batch.records:
                        # Manual batches come from trusted operator configuration, not agent input.
                        for ix in range(0, len(batch.records), 100):
                            page = await _store(
                                attempt, sid, batch.records[ix : ix + 100]
                            )
                            eligible.update(page.eligible_ids)
                            ids.update(page.record_ids)
                        status = "partial"
                        any_checked = True
                    details["warnings"].extend(batch.warnings)
                    if not ids:
                        details["warnings"].append(
                            "No approved import records supplied; automatic search not implemented"
                        )
                    details["queries"].append(
                        {
                            "query": "manual import",
                            "status": "found" if ids else "not_checked",
                            "records_count": len(ids) if ids else None,
                        }
                    )
                else:
                    queries = plan_queries(
                        run, key, molecule_terms=molecule_terms, limit=limit_per_query
                    )
                    if not queries:
                        details["queries"].append(
                            {
                                "query": "enrichment terms not supplied",
                                "status": "not_checked",
                                "records_count": None,
                            }
                        )
                    results = []

                    async def store(records, source_id=sid):
                        return await _store(attempt, source_id, records)

                    source_deadline = min(deadline, asyncio.get_running_loop().time() + 120) if deadline is not None else None
                    for query in queries:
                        result = await collect_query(adapter, query, store, deadline=source_deadline)
                        results.append(result)
                        ids.update(result.record_ids)
                        eligible.update(result.eligible_ids)
                        details["queries"].append(result.query_log(query))
                        details["warnings"].extend(result.warnings)
                        details.setdefault("query_coverage", []).append(
                            {
                                "expression": query.expression,
                                "total": result.total,
                                "pages": result.pages,
                                "complete": result.complete,
                                "observed_count": len(result.eligible_ids),
                            }
                        )
                        if result.temporary:
                            transient.append(result)
                            # Do not keep hitting a source which exhausted its retries.
                            break
                        if result.error == "COLLECTION_TIME_BUDGET":
                            break
                    if results:
                        any_checked |= any(
                            r.complete or r.seen_external_ids for r in results
                        )
                        if len(results) == len(queries) and all(
                            r.complete for r in results
                        ):
                            status = "completed"
                        elif ids or any(r.complete for r in results):
                            status = "partial"
                        if len(results) < len(queries):
                            for q in queries[len(results) :]:
                                details["queries"].append(
                                    {
                                        "query": q.expression,
                                        "status": "not_checked",
                                        "records_count": None,
                                    }
                                )
        if key in {"fda", "pubchem", "dailymed"} and len(set(molecule_terms)) > 30:
            if status == "completed":
                status = "partial"
            details["warnings"].append(
                "Molecule enrichment budget exhausted (30 unique terms)"
            )
        if run.snapshot_id is None and run.as_of < datetime.now(UTC).date():
            # Current API results are not a historical search even when no records match.
            if status == "completed":
                status = "partial"
            details["warnings"].append(
                "Current search cannot establish historical source coverage; archive verification required"
            )
        if not details["queries"] and run.snapshot_id is None:
            details["queries"].append(
                {
                    "query": "source collection",
                    "status": "not_checked",
                    "records_count": None,
                }
            )
        details["warnings"] = list(dict.fromkeys(details["warnings"]))
        details["raw_record_count"] = len(ids)
        details["eligible_record_count"] = len(eligible)
        error = None if status == "completed" else "SOURCE_COVERAGE_INCOMPLETE"
        if error:
            out.errors.append(
                {
                    "source_id": str(sid),
                    "code": error,
                    "message": "; ".join(
                        details["warnings"]
                        + [q["error"] for q in details["queries"] if q.get("error")]
                    )
                    or "Source coverage is incomplete.",
                }
            )
            out.limitations.append(f"{key}: source coverage incomplete")
        await attempt.update_progress(
            {"stage": "collecting"},
            srid,
            {
                "status": status,
                "finished_at": datetime.now(UTC),
                "records_count": len(ids),
                "error": error,
                "details": details,
            },
        )
        out.all_record_ids.update(ids)
        out.eligible_record_ids.update(eligible)
        out.coverage.append({"source_id": str(sid), "status": status, **details})
        await attempt.update_progress(
            {
                "stage": "collecting",
                "raw_record_count": len(out.all_record_ids),
                "eligible_record_count": len(out.eligible_record_ids),
            }
        )
    # Retry whole job only when no source produced any useful search outcome.
    # A partial report can be produced otherwise, with the missing source explicit.
    if not any_checked and transient and not allow_empty:
        delays = [r.retry_after for r in transient if r.retry_after is not None]
        if delays:
            raise RateLimitError(max(delays))
        raise TemporaryError("All checked sources unavailable")
    return out
