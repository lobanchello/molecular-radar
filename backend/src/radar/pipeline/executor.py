"""Production release executor. Analytics/dossier edits remain independent API operations."""

import asyncio
import json
import time
from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
from sqlalchemy import select

from radar.adapters.registry import build_registry
from radar.core.config import settings
from radar.core.exceptions.tasks import PermanentError, StageDeferred, TemporaryError
from radar.core.http import SourceHTTP
from radar.normalization.identifiers import research_code
from radar.pipeline.agent_workflow import (
    KEY as AGENT_KEY,
)
from radar.pipeline.agent_workflow import (
    agent_step,
    checkpoint,
    finish_incomplete,
    grounded_record_ids,
    rank_candidates,
    unpack_collection,
)
from radar.pipeline.benchmark import load_benchmark, release_quality, run_scope
from radar.pipeline.collection_stage import CollectedRun, _store, collect_run
from radar.pipeline.collector import collect_query
from radar.pipeline.discovery import discovery_domains, discovery_step, local_discovery_queue, saved_events
from radar.pipeline.durable_ai import ACCOUNTING_KEY, KEY, DurableAIClient
from radar.pipeline.extraction import extract_rows
from radar.pipeline.logic import (
    REPLAYABLE_PIPELINE_VERSIONS,
    VERSION,
    background_therapy,
    canonical_candidate,
    canonical_text,
    clinical_observations,
    fda_approval_observations,
    manual_event,
    molecule_index,
)
from radar.pipeline.manifest import archive_verifier, import_manifest, load_manifest
from radar.pipeline.persistence import build_release
from radar.pipeline.research_web import domains_for
from radar.pipeline.russia_common import shared_russia_step
from radar.pipeline.search_planner import plan_queries
from radar.pipeline.outcome import classify_outcome, filter_counts
from radar.pipeline.structured_facts import candidate_facts
from radar.repositories.source_records import SourceRecordRepository
from radar.services.runs import RunOutput, RunService
from radar.services.snapshots import SnapshotService

ROOT = Path(__file__).resolve().parents[3]
ROLE_REVIEW = "Intervention role requires review"
# Releases whose drafts already applied the negative-signal rule; a replay must draft the same action.
NEGATIVE_SIGNAL_RULE_VERSIONS = frozenset({"radar-release-3.3", VERSION})
FDA_INDICATION_NOTE = (
    "Одобрения FDA взяты из Drugs@FDA; показание по заявке подтверждается инструкцией или документом регулятора"
)


def background_therapies():
    """Team list of replacement therapies; an absent file excludes nothing."""
    try:
        data = json.loads((ROOT / "data/dictionaries/background_therapies.json").read_text(encoding="utf-8"))
        return [x for x in data["substances"] if isinstance(x, dict) and x.get("name")]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def benchmark_quality(context, result, notes):
    """Optional self-check against the configured labeled set of the same disease."""
    if not settings.pipeline_benchmark:
        return None
    try:
        gold = load_benchmark(settings.pipeline_benchmark, context.parameters["disease_dictionary"]["name_en"])
        return release_quality(result, gold, run_scope(context)) if gold else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        notes.append("Контрольный набор прочитать не удалось, показатели качества не рассчитаны")
        return None


def same_filters(run, previous):
    return (
        run.disease_id == previous.disease_id
        and run.as_of == previous.as_of
        and run.period_start == previous.period_start
        and run.period_end == previous.period_end
        and all(
            set(map(str, run.parameters[k])) == set(map(str, previous.parameters[k]))
            for k in ("source_ids", "countries", "event_kinds")
        )
    )


def collection_deadline(run, fraction):
    started = run.started_at or run.created_at
    elapsed = (datetime.now(UTC) - started).total_seconds()
    run_budget = min(settings.pipeline_live_budget_seconds, settings.job_timeout, settings.job_retry_window_seconds)
    return asyncio.get_running_loop().time() + max(0, run_budget * fraction - elapsed)


class RadarPipelineExecutor:
    completes_run = (
        True  # worker's existing completion path is retained for legacy executors
    )

    def __init__(self, attempt):
        self.attempt = attempt
        self.notes = []
        self.outputs = []
        self.started = time.monotonic()
        self.background = background_therapies()

    async def progress(self, stage, **stats):
        await self.attempt.update_progress(
            {"stage": stage, "pipeline_version": VERSION, **stats}
        )

    async def source_pairs(self):
        from radar.db.models import Source, SourceRun

        async with self.attempt.transaction() as session:
            pairs = (
                await session.execute(
                    select(SourceRun, Source)
                    .join(Source, Source.id == SourceRun.source_id)
                    .where(SourceRun.run_id == self.attempt.run.id)
                )
            ).all()
            return {
                s.name: (sr.id, s.id, s.enabled, s.access_method) for sr, s in pairs
            }

    async def rows(self, ids):
        async with self.attempt.transaction() as session:
            return await SourceRecordRepository(session).get_by_ids(
                sorted(ids, key=str)
            )

    async def replay(self, context):
        from radar.db.models import Run, SourceRun
        from radar.services._common import frozen_run

        async with self.attempt.transaction() as session:
            previous_id = UUID(context.parameters["replay_of_run_id"])
            previous, result = await frozen_run(session, previous_id)
            row = await session.get(Run, context.id)
            if (
                previous.owner_id != row.owner_id
                or previous.snapshot_id != context.snapshot_id
                or not same_filters(context, previous)
            ):
                raise PermanentError("Exact authorized release replay required")
            previous_version = previous.statistics.get("pipeline_version")

            if previous.statistics.get("test_only") or previous_version not in REPLAYABLE_PIPELINE_VERSIONS:
                raise PermanentError("This snapshot is not a production release")
            old = {
                x.source_id: x
                for x in (
                    await session.scalars(
                        select(SourceRun).where(SourceRun.run_id == previous.id)
                    )
                ).all()
            }
            new = (
                await session.scalars(
                    select(SourceRun).where(SourceRun.run_id == context.id)
                )
            ).all()
            now = datetime.now(UTC)
            for source_run in new:
                prior = old[source_run.source_id]
                source_run.status = prior.status
                source_run.records_count = prior.records_count
                source_run.error = prior.error
                source_run.started_at = now
                source_run.finished_at = now
                source_run.details = {
                    **(prior.details or {}),
                    "replayed_from_run_id": str(previous.id),
                }
            await session.flush()
            stats = {
                **{
                    k: v
                    for k, v in previous.statistics.items()
                    if k not in {AGENT_KEY, KEY, ACCOUNTING_KEY, "control", "archived"}
                },
                "ai_state": "replayed",
                "ai_reported_requests": 0,
                "ai_reported_input_tokens": 0,
                "ai_reported_output_tokens": 0,
                "stage": "finished",
                "pipeline_version": previous_version,
                "replay_of_run_id": str(previous.id),
                "ai_requests_this_run": 0,
                ACCOUNTING_KEY: {"dispatched": 0, "responses": 0, "failed": 0},
            }
            output = RunOutput(
                context.snapshot_id,
                deepcopy(result),
                statistics=stats,
                errors=deepcopy(previous.errors or []),
                status=previous.status,
            )
            await RunService(session, attempt_id=self.attempt.attempt_id).complete(
                context.id, output
            )
            await create_automatic_analysis(
                session, context, context.snapshot_id, result
            )
            return output

    async def saved_collection(self, pairs, manual_ids, archive):
        out = CollectedRun()
        for key, (srid, sid, enabled, method) in pairs.items():
            ids = manual_ids.get(key, set())
            out.eligible_record_ids.update(ids)
            out.all_record_ids.update(ids)
            status = "partial" if ids else "unavailable"
            now = datetime.now(UTC)
            details = {
                "adapter_key": key,
                "method": method,
                "collection_mode": "saved_manifest",
                "queries": [
                    {
                        "query": "operator-approved saved records",
                        "status": "found" if ids else "not_checked",
                        "records_count": len(ids) if ids else None,
                    }
                ],
                "raw_record_count": len(ids),
                "eligible_record_count": len(ids),
                "archive_record_count": len(ids & archive.keys()),
                "warnings": ["Saved records only; not exhaustive search"],
            }
            await self.attempt.update_progress(
                {"stage": "collecting"},
                srid,
                {
                    "status": status,
                    "started_at": now,
                    "finished_at": now,
                    "records_count": len(ids),
                    "error": "SOURCE_COVERAGE_INCOMPLETE",
                    "details": details,
                },
            )
            out.coverage.append({"source_id": str(sid), "status": status, **details})
            out.errors.append(
                {
                    "source_id": str(sid),
                    "code": "SOURCE_COVERAGE_INCOMPLETE",
                    "message": "Only saved approved records were examined.",
                }
            )
            out.limitations.append(
                f"{key}: saved evidence only; source coverage incomplete"
            )
        return out

    async def merge_manual(self, out, pairs, manual_ids, archive):
        for key, ids in manual_ids.items():
            if not ids:
                continue
            out.all_record_ids.update(ids)
            out.eligible_record_ids.update(ids)
            srid, sid, _, _ = pairs[key]
            coverage = next(
                (x for x in out.coverage if x["source_id"] == str(sid)), None
            )
            if coverage is None:
                continue
            # Existing collector may have skipped API-source imports. Preserve provenance and count distinct rows.
            coverage["operator_record_ids"] = sorted(map(str, ids))
            coverage["archive_record_count"] = len(ids & archive.keys())
            coverage["status"] = "partial"
            coverage.setdefault("warnings", []).append(
                "Operator-supplied records; completeness not inferred"
            )
            await self.attempt.update_progress(
                {"stage": "collecting"},
                srid,
                {
                    "status": "partial",
                    "records_count": max(coverage.get("raw_record_count", 0), len(ids)),
                    "error": "SOURCE_COVERAGE_INCOMPLETE",
                    "details": {
                        k: v
                        for k, v in coverage.items()
                        if k not in {"source_id", "status"}
                    },
                },
            )
            if not any(x.get("source_id") == str(sid) for x in out.errors):
                out.errors.append(
                    {
                        "source_id": str(sid),
                        "code": "SOURCE_COVERAGE_INCOMPLETE",
                        "message": "Operator import coverage is bounded.",
                    }
                )

    async def enrich(self, context, registry, pairs, out, names, *, deadline):
        # Enrich only actually discovered names, never the expected golden dataset.
        # Trademark markers are display metadata, not distinct search terms.
        names = list(dict.fromkeys(n.replace("®", "").replace("™", "").strip() for n in names if n.strip()))
        names = [name for name in names if name]
        for key in ("fda", "dailymed", "pubchem"):
            if key not in pairs or not pairs[key][2] or not names:
                continue
            srid, sid, _, method = pairs[key]
            details = {
                "adapter_key": key,
                "method": method,
                "queries": [],
                "warnings": [],
                "collection_mode": "candidate_enrichment",
            }
            ids = set()
            eligible = set()
            complete = True

            async def store(records, source_id=sid):
                return await _store(self.attempt, source_id, records)

            limit = 2 if key == "dailymed" else 20
            for query in plan_queries(context, key, molecule_terms=names[:8], limit=limit):
                if asyncio.get_running_loop().time() >= deadline:
                    complete = False
                    details["warnings"].append("Enrichment time budget reached")
                    break
                response = await collect_query(
                    registry.get(key), query, store, max_pages=3, deadline=deadline
                )
                ids.update(response.record_ids)
                eligible.update(response.eligible_ids)
                complete &= response.complete
                details["queries"].append(response.query_log(query))
                details["warnings"].extend(response.warnings)
                if response.temporary or response.error == "COLLECTION_TIME_BUDGET":
                    complete = False
                    break
            if len(names) > 8:
                complete = False
                details["warnings"].append("Enrichment candidate budget reached")
            # Drugs@FDA application data do not establish the indication by themselves.
            if key == "fda":
                complete = False
                details["warnings"].append(
                    "Approval indication must be confirmed by label/regulator evidence"
                )
            prior = next((x for x in out.coverage if x["source_id"] == str(sid)), {})
            if prior.get("operator_record_ids"):
                complete = False
                details["operator_record_ids"] = prior["operator_record_ids"]
            out.all_record_ids.update(ids)
            out.eligible_record_ids.update(eligible)
            status = (
                "completed"
                if complete
                else "partial"
                if ids or prior.get("operator_record_ids")
                else "unavailable"
            )
            details.update(
                raw_record_count=len(ids), eligible_record_count=len(eligible)
            )
            out.coverage = [x for x in out.coverage if x["source_id"] != str(sid)]
            out.coverage.append({"source_id": str(sid), "status": status, **details})
            out.errors = [x for x in out.errors if x.get("source_id") != str(sid)]
            out.limitations = [
                x for x in out.limitations if not x.startswith(key + ":")
            ]
            if status != "completed":
                out.errors.append(
                    {
                        "source_id": str(sid),
                        "code": "SOURCE_COVERAGE_INCOMPLETE",
                        "message": "; ".join(
                            details["warnings"]
                            or [
                                q["error"] for q in details["queries"] if q.get("error")
                            ]
                        )
                        or "Bounded candidate enrichment.",
                    }
                )
                out.limitations.append(key + ": enrichment coverage incomplete")
            now = datetime.now(UTC)
            await self.attempt.update_progress(
                {"stage": "enriching"},
                srid,
                {
                    "status": status,
                    "finished_at": now,
                    "records_count": max(
                        len(ids), len(prior.get("operator_record_ids", []))
                    ),
                    "error": None if complete else "SOURCE_COVERAGE_INCOMPLETE",
                    "details": details,
                },
            )

    def normalize(self, rows, pairs, annotations, dictionary, molecules):
        keys = {v[1]: k for k, v in pairs.items()}
        studies = []
        events = []
        unstructured = []
        approvals = []
        latest = {}
        index = molecule_index(molecules)
        for row in rows:
            if keys.get(row.source_id) == "clinicaltrials":
                k = (row.source_id, row.external_id)
                rank = (
                    row.updated_at or row.published_at or row.fetched_at,
                    row.fetched_at,
                    str(row.id),
                )
                if k not in latest or rank > latest[k][0]:
                    latest[k] = (rank, row.id)
        for row in rows:
            entry = annotations.get(row.id, {})
            for e in entry.get("events", []):
                events.append(manual_event(row, e))
            if (
                keys.get(row.source_id) == "clinicaltrials"
                and isinstance(row.raw_payload, dict)
                and "protocolSection" in row.raw_payload
                and latest[(row.source_id, row.external_id)][1] == row.id
            ):
                try:
                    so, eo, notes = clinical_observations(row, dictionary, molecules, self.background, index)
                except (KeyError, ValueError, TypeError, AttributeError):
                    self.notes.append(f"Unparseable registry record {row.external_id}")
                    continue
                studies.extend(so)
                events.extend(eo)
                self.notes.extend(notes)
                # Ambiguous intervention roles may be extracted by AI from observed records.
                if (
                    any(n.startswith(ROLE_REVIEW) for n in notes)
                    and not so
                    and (not entry or entry.get("public_for_ai") is True)
                ):
                    unstructured.append(row)
            elif (
                keys.get(row.source_id) == "fda"
                and isinstance(row.raw_payload, dict)
                and not entry.get("events")
            ):
                approvals.append(row)
            if (
                keys.get(row.source_id) in {"pubmed", "fda"}
                and not entry.get("events")
                and (not entry or entry.get("public_for_ai") is True)
            ):
                unstructured.append(row)
        owners = defaultdict(set)
        for study in studies:
            if not research_code(study.candidate):
                for alias in study.aliases:
                    if code := research_code(alias):
                        owners[code].add(study.candidate)
        configured = {
            code for entry in molecules for value in [entry["name"], *entry.get("aliases", [])]
            if (code := research_code(value))
        }
        for item in [*studies, *events]:
            code = research_code(item.candidate)
            if code and code not in configured and len(owners[code]) == 1:
                item.candidate = next(iter(owners[code]))
        # Approvals attach only to dictionary molecules or candidates already seen in this disease's studies.
        known = defaultdict(set)
        for study in studies:
            for value in [study.candidate, *study.aliases]:
                known[research_code(value) or canonical_text(value)].add(study.candidate)
        for row in approvals:
            try:
                found, notes = fda_approval_observations(row, molecules, known, self.background, index)
            except (KeyError, ValueError, TypeError, AttributeError):
                self.notes.append(f"Unparseable FDA application {row.external_id}")
                continue
            events.extend(found)
            self.notes.extend(notes)
            if found:
                self.notes.append(FDA_INDICATION_NOTE)
        return studies, events, unstructured

    def without_background(self, events, molecules):
        """Extracted events for a listed replacement therapy are reported, not released."""
        listed = {entry["name"] for entry in molecules}
        index = molecule_index(molecules)
        kept = []
        for e in events:
            if canonical_candidate(e.candidate, e.aliases, molecules, index) not in listed and background_therapy(
                e.candidate, self.background
            ):
                self.notes.append(
                    "Известное вещество заместительной терапии, кандидатом не выведено: "
                    f"{e.candidate} ({e.study_external_id or e.scope or 'источник без идентификатора'})"
                )
                continue
            kept.append(e)
        return kept

    async def execute(self, context):
        if context.snapshot_id is not None:
            return await self.replay(context)
        await self.progress("collecting")
        dictionary = context.parameters["disease_dictionary"]
        reference = json.loads(
            (ROOT / "data/dictionaries/molecules.json").read_text(encoding="utf-8")
        )
        molecules = reference["molecules"]
        pairs = await self.source_pairs()
        source_map = {key: v[1] for key, v in pairs.items() if v[2]}
        state = context.statistics.get(AGENT_KEY)
        agent_mode = bool(state) or settings.pipeline_agent_mode
        ai_token = (
            settings.ai_service_token and settings.ai_service_token.get_secret_value()
        )
        browser_ready = (
            agent_mode
            and ai_token
            and settings.pipeline_browser_search
            and context.as_of == datetime.now(UTC).date()
        )
        if state:
            # Only the checkpoint's exact corpus is reused; no live collection on resumption.
            manual_ids = {
                k: {UUID(x) for x in v} for k, v in state["manual_ids"].items()
            }
            archive = {UUID(k): v for k, v in state["archive"].items()}
            annotations = {UUID(k): v for k, v in state["annotations"].items()}
            manifest = state["manifest"]
            molecules = state.get("molecules", molecules)
            saved = state["saved"]
            self.notes = list(state["notes"])
            self.outputs = list(state["outputs"])
        else:
            manifest = load_manifest(settings.pipeline_manifest or None)
            manual_ids, archive, annotations = await import_manifest(
                self.attempt, manifest, source_map
            )
            saved = (
                settings.pipeline_offline or context.as_of < datetime.now(UTC).date()
            )
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=5), trust_env=False
        ) as http:
            registry = build_registry(
                SourceHTTP(http, request_budget=settings.pipeline_source_requests),
                ncbi_email=settings.pipeline_ncbi_email or None,
            )
            if state:
                collected = unpack_collection(state["collection"])
            elif saved:
                collected = await self.saved_collection(pairs, manual_ids, archive)
            else:
                # Collector persists exact versioned source data; source failures remain partial.
                try:
                    collected = await collect_run(
                        self.attempt,
                        registry,
                        limit_per_query=settings.pipeline_record_limit,
                        manual_record_ids=manual_ids,
                        allow_empty=bool(browser_ready),
                        deadline=collection_deadline(context, 0.5),
                    )
                except (TemporaryError, TimeoutError):
                    if not manual_ids:
                        raise
                    collected = await self.saved_collection(pairs, manual_ids, archive)
                    self.notes.append(
                        "Live collection unavailable; only explicitly approved saved evidence used"
                    )
                await self.merge_manual(collected, pairs, manual_ids, archive)
            await self.progress(
                "normalizing", raw_record_count=len(collected.all_record_ids)
            )
            rows = await self.rows(collected.eligible_record_ids)
            studies, events, unstructured = self.normalize(
                rows, pairs, annotations, dictionary, molecules
            )
            if state and state.get("discovery"):
                events.extend(self.without_background(saved_events(state, rows), molecules))
            if not saved and not state:
                names = sorted(
                    {x.candidate for x in [*studies, *events]}, key=canonical_text
                )
                await self.enrich(context, registry, pairs, collected, names, deadline=collection_deadline(context, 0.6))
                rows = await self.rows(collected.eligible_record_ids)
                studies, events, unstructured = self.normalize(
                    rows, pairs, annotations, dictionary, molecules
                )
            ai_state = (
                "offline"
                if saved
                else "no_token"
                if not settings.ai_service_token
                or not settings.ai_service_token.get_secret_value()
                else "no_documents"
                if not unstructured
                else "time_budget"
            )
            ai_input_count = len(unstructured)
            if agent_mode and not saved and ai_token:
                public_rows = [
                    r
                    for r in rows
                    if r.id not in annotations
                    or annotations[r.id].get("public_for_ai") is True
                ]
                public_ids = {str(r.id) for r in public_rows}

                def ranked_jobs():
                    return rank_candidates(
                        context,
                        [s for s in studies if str(s.record_id) in public_ids],
                        [e for e in events if str(e.record_id) in public_ids],
                        molecules,
                        settings.pipeline_agent_candidates,
                    )

                if state is None:
                    jobs = ranked_jobs()
                    state = {
                        "jobs": jobs,
                        "outputs": [],
                        "notes": list(self.notes),
                        "saved": saved,
                        "molecules": molecules,
                        "manifest": {
                            "cohorts": [
                                c
                                for c in manifest.get("cohorts", [])
                                if c.get("disease") == dictionary["name_en"]
                            ]
                        },
                        "manual_ids": {
                            k: sorted(map(str, v)) for k, v in manual_ids.items()
                        },
                        "archive": {str(k): v for k, v in archive.items()},
                        "annotations": {
                            str(k): {a: b for a, b in v.items() if a != "record"}
                            for k, v in annotations.items()
                        },
                    }
                    if browser_ready:
                        state["discovery"] = {"step": "search"}
                    elif not jobs:
                        state["discovery"] = {"step": "done", "incomplete": True}
                        state["notes"].append(
                            "No ranked candidate with eligible, attributable events"
                        )
                    await checkpoint(
                        self.attempt, state, collected, stage="researching"
                    )
                    raise StageDeferred(0)
                discovery = state.get("discovery")
                stopped = (
                    context.statistics.get("control") == "stop_requested"
                    or (datetime.now(UTC) - (context.started_at or context.created_at)).total_seconds() + 15
                    >= min(settings.pipeline_live_budget_seconds, settings.job_retry_window_seconds)
                )
                if stopped:
                    state["notes"].append(
                        "AI analysis incomplete: stopped by owner or remaining time budget exhausted"
                    )
                    for job in state["jobs"]:
                        finish_incomplete(job, "owner_stop" if context.statistics.get("control") == "stop_requested" else "time_budget")
                elif discovery and discovery["step"] != "done" and (browser_ready or discovery["step"] == "local_extract"):
                    async with DurableAIClient(
                        self.attempt,
                        settings.ai_service_url,
                        ai_token,
                        timeout=settings.pipeline_ai_timeout,
                    ) as ai:
                        await discovery_step(
                            self.attempt, ai, state, collected, pairs, public_rows, registry=registry
                        )
                if discovery and not discovery.get("ranked") and not stopped:
                    state["jobs"] = ranked_jobs()
                    if not state["jobs"] and not discovery.get("local_started"):
                        pending, relevant_count = local_discovery_queue(
                            [r for r in unstructured if str(r.id) in public_ids],
                            dictionary, context,
                            limit=min(6, settings.pipeline_ai_document_limit) if settings.pipeline_ai_document_limit >= 0 else 6,
                        )
                        discovery.update(local_started=True, local_relevant=relevant_count,
                                         local_checked=0, local_failed=0,
                                         local_remaining=relevant_count - len(pending))
                        if pending:
                            discovery.update(step="local_extract", pending=pending)
                            await checkpoint(self.attempt, state, collected, stage="analyzing")
                            raise StageDeferred(0)
                    discovery["ranked"] = True
                    if not state["jobs"]:
                        state["notes"].append(
                            "No ranked candidate after official document discovery; unsupported candidates were excluded"
                        )
                    await checkpoint(
                        self.attempt, state, collected, stage="researching"
                    )
                    raise StageDeferred(0)
                if not stopped and state["jobs"] and state.get("russia_common", {}).get("step") != "done":
                    async with DurableAIClient(self.attempt, settings.ai_service_url, ai_token, timeout=settings.pipeline_ai_timeout) as ai:
                        await shared_russia_step(self.attempt, ai, state, collected, pairs, public_rows, registry=registry, search=bool(browser_ready))
                if any(j["step"] != "done" for j in state["jobs"]):
                    async with DurableAIClient(
                        self.attempt,
                        settings.ai_service_url,
                        ai_token,
                        timeout=settings.pipeline_ai_timeout,
                    ) as ai:
                        # Keep durable checkpoints, but execute short consecutive stages
                        # without waiting for the reconciler after every successful call.
                        from radar.db.models import Run as ActiveRun

                        batch_deadline = time.monotonic() + 30
                        for _ in range(12):
                            async with self.attempt.transaction() as session:
                                active = await session.get(ActiveRun, context.id)
                                stop_requested = active.statistics.get("control") in {"stop_requested", "pause_requested", "paused"}
                            if stop_requested:
                                raise StageDeferred(0)
                            if (datetime.now(UTC) - (context.started_at or context.created_at)).total_seconds() + 15 >= settings.pipeline_live_budget_seconds:
                                state["notes"].append("Live analysis time budget exhausted; remaining sections not evaluated")
                                for job in state["jobs"]:
                                    finish_incomplete(job, "time_budget")
                                await checkpoint(self.attempt, state, collected, stage="analyzing")
                                break
                            try:
                                await agent_step(
                                    self.attempt, ai, state, collected, pairs,
                                    public_rows, molecules, registry=registry,
                                )
                            except StageDeferred as exc:
                                if exc.delay > 0:
                                    raise
                            if not any(j["step"] != "done" for j in state["jobs"]):
                                break
                            if time.monotonic() >= batch_deadline:
                                raise StageDeferred(0)
                            rows = await self.rows(collected.eligible_record_ids)
                            public_rows = [
                                r for r in rows if r.id not in annotations
                                or annotations[r.id].get("public_for_ai") is True
                            ]
                        else:
                            raise StageDeferred(0)
                    rows = await self.rows(collected.eligible_record_ids)
                    studies, events, unstructured = self.normalize(
                        rows, pairs, annotations, dictionary, molecules
                    )
                    if state.get("discovery"):
                        events.extend(self.without_background(saved_events(state, rows), molecules))
                self.outputs = state["outputs"]
                self.notes = list(dict.fromkeys([*self.notes, *state["notes"]]))
                ai_state = "responses_saved" if self.outputs else "no_responses"
            elif (
                settings.ai_service_token is not None
                and settings.ai_service_token.get_secret_value()
                and not saved
                and unstructured
                and time.monotonic() - self.started < settings.job_timeout - 180
            ):
                await self.progress("analyzing")
                async with DurableAIClient(
                    self.attempt,
                    settings.ai_service_url,
                    settings.ai_service_token.get_secret_value(),
                    timeout=settings.pipeline_ai_timeout,
                ) as ai:
                    ai_events, outputs, notes = await extract_rows(
                        self.attempt,
                        ai,
                        unstructured,
                        collected,
                        registry,
                        limit=settings.pipeline_ai_document_limit,
                        deadline=self.started + settings.job_timeout - 90,
                        request_timeout=settings.pipeline_ai_timeout,
                    )
                self.outputs = outputs
                ai_state = "responses_saved" if outputs else "no_responses"
                self.notes.extend(notes)
                # Re-read additional records admitted by agent tools. No tool output by itself becomes a medical fact.
                rows = await self.rows(collected.eligible_record_ids)
                studies, events, _ = self.normalize(
                    rows, pairs, annotations, dictionary, molecules
                )
                events.extend(self.without_background(ai_events, molecules))
            elif unstructured:
                self.notes.append(
                    "Unstructured records were not semantically extracted (offline mode, no AI token or time budget)"
                )
        if not rows:
            self.notes.append(
                "No evidence demonstrably available for this cutoff; supply approved saved versions"
            )
        if not events:
            self.notes.append(
                "No eligible event observations found; not proof of no world events"
            )
        if archive:
            self.notes.append(
                "Reconstruction from operator-attested versioned records; archive attestations are not independent automated verification"
            )
        self.notes.extend(collected.limitations)
        self.notes.append(
            "Research observations remain drafts; clinical/market/legal conclusions require expert verification"
        )
        await self.progress("finalizing")
        from radar.db.models import Run

        async with self.attempt.transaction() as session:
            result = await build_release(
                session,
                context,
                rows,
                studies,
                events,
                manifest,
                self.notes,
                annotations=annotations,
                molecules=molecules,
                reference_meta=reference.get("metadata"),
            )
            if not result["events"]:
                self.notes.append("Release has no events matching selected filters")
            quality = benchmark_quality(context, result, self.notes)
            # Distinguish algorithm and input dictionary versions, do not imply exhaustive search.
            structured_source_ids = {pair[1] for key, pair in pairs.items() if key in {"fda", "dailymed"}}
            structured_rows = [r for r in rows if r.source_id in structured_source_ids and r.id not in annotations]
            result["candidate_facts"] = {
                c["id"]: candidate_facts(c, structured_rows, context.as_of) for c in result["candidates"]
            }
            result.update(
                coverage=collected.coverage,
                limitations=sorted(set(self.notes)),
                pipeline_version=VERSION,
                ai_outputs=self.outputs,
                candidate_priorities=[
                    {"name": j["name"], "score": j["score"]}
                    for j in (state or {}).get("jobs", [])
                ],
                candidate_analyses={
                    j["name"]: j["analysis"]
                    for j in (state or {}).get("jobs", [])
                    if j.get("analysis")
                },
                russia_analyses={
                    j["name"]: j["russia"]
                    for j in (state or {}).get("jobs", [])
                    if j.get("russia")
                },
                market_observations={j["name"]: j["market_observations"] for j in (state or {}).get("jobs", []) if j.get("market_observations")},
                russia_disease_evidence=(state or {}).get("russia_common", {}),
                archive_proofs=[
                    {"source_record_id": str(k), **v}
                    for k, v in sorted(archive.items(), key=lambda x: str(x[0]))
                ],
            )
            snapshots = SnapshotService(
                session, archive_verifier=archive_verifier(archive)
            )
            snap = await snapshots.create(
                context.as_of,
                kind="reconstructed"
                if archive or saved and context.as_of < datetime.now(UTC).date()
                else "observed",
                limitations=result["limitations"],
            )
            await snapshots.add_records(snap.id, [r.id for r in rows])
            row = await session.get(Run, context.id)
            row.versions = {**row.versions, "pipeline": VERSION}
            reported_usage = [
                (item.get("response") or item.get("agent") or {}).get("usage", {})
                for item in self.outputs
            ]
            stats = {
                **{k: v for k, v in row.statistics.items() if k != AGENT_KEY},
                "stage": "finished",
                "pipeline_version": VERSION,
                "raw_record_count": len(collected.all_record_ids),
                "eligible_record_count": len(rows),
                "grounded_record_count": len(grounded_record_ids(state or {})),
                "structured_record_count": len({
                    str(ref["id"]) for candidate in result["candidates"] for ref in candidate.get("evidence", [])
                } | {
                    fact["source_record_id"] for facts in result["candidate_facts"].values()
                    for fact in [*facts["applications"], *facts["labels"]]
                }),
                "candidate_count": len(result["candidates"]),
                "event_count": len(result["events"]),
                "elapsed_seconds": round(
                    (
                        datetime.now(UTC) - (context.started_at or context.created_at)
                    ).total_seconds(),
                    3,
                ),
                "agent_candidates_done": sum(
                    j["step"] == "done" for j in (state or {}).get("jobs", [])
                ),
                "agent_candidates_interrupted": sum(
                    bool(j.get("finish_reason")) for j in (state or {}).get("jobs", [])
                ),
                "browser_disabled_reason": (state or {}).get("browser_disabled_reason"),
                "agent_candidates_analyzed": sum(
                    bool(j.get("analysis")) for j in (state or {}).get("jobs", [])
                ),
                KEY: row.statistics.get(KEY, {}),
                "agent_candidates_analyzed_russia": sum(
                    bool(j.get("russia")) for j in (state or {}).get("jobs", [])
                ),
                "agent_section_progress": {j["name"]: j.get("section_status", {}) for j in (state or {}).get("jobs", [])},
                "agent_validation": {j["name"]: j.get("section_validation", {}) for j in (state or {}).get("jobs", [])},
                "market_candidates_with_observations": sum(
                    bool(result["market_observations"].get(c["name"])) or any(
                        label.get("observations") for label in result["candidate_facts"][c["id"]]["labels"]
                    ) for c in result["candidates"]
                ),
                "russia_disease_observations": len((state or {}).get("russia_common", {}).get("observations", [])),
                "russia_disease_stage": (state or {}).get("russia_common", {}).get("step", "not_evaluated"),
                "ai_state": ai_state,
                "ai_input_count": ai_input_count,
                "ai_diagnostics": list(dict.fromkeys(
                    n for n in self.notes if n.startswith(("AI ", "Agent ", "Unstructured records were not"))
                )),
                "ai_responses_count": len(self.outputs),
                "ai_reported_requests": sum(
                    u.get("requests", 0) for u in reported_usage
                ),
                "ai_reported_input_tokens": sum(
                    u.get("input_tokens", 0) for u in reported_usage
                ),
                "ai_reported_output_tokens": sum(
                    u.get("output_tokens", 0) for u in reported_usage
                ),
                "ai_completed_count": sum(
                    item.get("response", {}).get("status") == "completed"
                    for item in self.outputs
                ),
            }
            section_states = [
                status for job in (state or {}).get("jobs", [])
                for status in job.get("section_status", {}).values()
            ]
            stats["result_coverage"] = {
                "sources": {
                    status: sum(c.get("status") == status for c in collected.coverage)
                    for status in ("completed", "partial", "unavailable", "failed")
                },
                "analysis_sections": {
                    status: section_states.count(status)
                    for status in sorted(set(section_states))
                },
                "events": len(result["events"]),
                "candidates": len(result["candidates"]),
                "source_failures": len(collected.errors),
            }
            if quality is not None:
                stats["quality"] = quality
            outcome = classify_outcome(
                events=len(result["events"]), candidates=len(result["candidates"]),
                coverage=collected.coverage, errors=collected.errors, saved=saved,
                state=state, unstructured_count=len(unstructured), ai_state=ai_state,
                analysis_expected=agent_mode and not saved,
            )
            stats["research_outcome"] = outcome
            discovery_stats = (state or {}).get("discovery") or {}
            stats["local_discovery"] = {key: discovery_stats.get(key, 0) for key in ("local_relevant", "local_checked", "local_failed", "local_remaining")}
            if discovery_stats.get("step") == "local_extract":
                stats["local_discovery"]["local_remaining"] += len(discovery_stats.get("pending", []))
            stats["event_filter_counts"] = filter_counts(context, events)
            output = RunOutput(
                snap.id,
                result,
                statistics=stats,
                errors=collected.errors,
                status="completed" if outcome["code"] in {"results_available", "no_matching_events"} else "partial",
            )
            await RunService(session, attempt_id=self.attempt.attempt_id).complete(
                context.id, output
            )
            await create_automatic_analysis(session, context, snap.id, result)
            return output


def assessment_statements(assessment, *sections):
    return "\n".join(
        claim["statement"]
        for section in sections
        for claim in (assessment or {}).get(section, [])
    )


async def create_automatic_analysis(session, run, snapshot_id, result):
    """Create reviewable drafts from frozen evidence, not invented clinical conclusions."""
    from radar.db.models import Claim, Dossier, Recommendation
    from radar.repositories.snapshots import SnapshotRepository
    from radar.schemas.recommendations import DecisionAssessment, RecommendationCreate
    from radar.schemas.studies import CohortRead
    from radar.services._common import mixed_dump
    from radar.services.decision_rules import (
        RULES_VERSION,
        commercial_decision,
        research_decision,
    )
    from radar.services.dossiers import DossierService
    from radar.services.preliminary_decisions import preliminary_commercial, preliminary_research

    service = DossierService(session)
    snapshots = SnapshotRepository(session)
    allowed = await snapshots.record_ids(snapshot_id)
    targets = [
        c
        for c in result["cohorts"]
        if c.get("kind") == "russian_target"
        and str(c.get("disease_id")) == str(run.disease_id)
    ]
    cohort = CohortRead.model_validate(targets[0]) if len(targets) == 1 else None
    for candidate in result["candidates"]:
        cid = UUID(str(candidate["id"]))
        if await service.dossiers.get_latest_version(run.id, cid):
            continue
        content = service._build_content(run.id, result, candidate, cohort)
        names = {
            canonical_text(candidate["name"]),
            *(canonical_text(a["alias"]) for a in candidate.get("aliases", [])),
        }
        priorities = result.get("candidate_priorities", [])
        if priorities and not any(
            canonical_text(p["name"]) in names for p in priorities
        ):
            continue
        analysis = next(
            (
                v
                for k, v in result.get("candidate_analyses", {}).items()
                if canonical_text(k) in names
            ),
            None,
        )
        russian = next(
            (
                value
                for key, value in result.get("russia_analyses", {}).items()
                if canonical_text(key) in names
            ),
            None,
        )
        sections = (
            "clinical",
            "safety",
            "regulatory",
            "patents",
            "technology",
            "alternatives",
            "demand",
        )
        dossier_analyses = (
            ("world_context", "radar-global-analyst", analysis),
            ("russian_alternatives", "radar-russia-analyst", russian),
        )
        for block, _, assessment in dossier_analyses:
            if assessment:
                content[block] = {
                    **(content.get(block) or {}),
                    "ai_analysis": {
                        key: {
                            f"item_{i + 1}": claim["statement"]
                            for i, claim in enumerate(assessment.get(key, []))
                        }
                        for key in sections
                        if assessment.get(key)
                    },
                }
                content["limitations"] = list(
                    dict.fromkeys(
                        content["limitations"] + assessment.get("limitations", [])
                    )
                )
        if not russian:
            content["limitations"].append(
                "Недостаточно сверенных российских источников для оценки регистрации, терапии и спроса."
            )
        dossier = await service.dossiers.add(
            Dossier(
                run_id=run.id,
                candidate_id=cid,
                disease_id=run.disease_id,
                snapshot_id=snapshot_id,
                cohort_id=cohort.id if cohort else None,
                version=1,
                status="draft",
                content=content,
            )
        )
        refs = {str(e["id"]) for e in candidate.get("evidence", []) if e.get("id")}
        for block, origin, assessment in dossier_analyses:
            for key in sections:
                for i, claim in enumerate((assessment or {}).get(key, [])):
                    evidence = claim["evidence"]
                    refs.update(str(ref["source_record_id"]) for ref in evidence)
                    session.add(
                        Claim(
                            dossier_id=dossier.id,
                            field_path=f"{block}.ai_analysis.{key}.item_{i + 1}",
                            value=claim["statement"],
                            source_record_id=UUID(evidence[0]["source_record_id"]),
                            excerpt=evidence[0]["quote"],
                            status="unverified",
                            extraction_meta={"origin": origin, "evidence": evidence},
                        )
                    )
        candidate_events = candidate.get("events") or []
        phases = ", ".join(candidate.get("phases") or []) or "не установлены"
        studies_count = len(candidate.get("study_ids") or [])
        negative = sum(e.get("signal") == "negative" for e in candidate_events)
        stopped = sum(
            e.get("kind") in {"terminated", "suspended"} for e in candidate_events
        )
        publications = sum(
            e.get("kind") in {"final_results", "interim_results"}
            for e in candidate_events
        )
        clinical_summary = (
            f"В срезе: {studies_count} исследований; фазы: {phases}; "
            f"{len(candidate_events)} событий, включая {publications} публикаций результатов. "
            f"Отрицательных сигналов: {negative}; событий остановки или приостановки: {stopped}. "
            "Публикация результатов сама по себе не подтверждает эффективность."
        )
        risk = (
            "Зафиксирован отрицательный сигнал или остановка исследования; необходимо проверить причину и сопоставимость."
            if negative or stopped
            else "Нет экспертно подтверждённого сравнительного преимущества и оценки реализуемости в России."
        )

        action = (analysis or {}).get("proposed_action") or "monitor"
        # Conditional prioritization from an explicit negative event, not absence of evidence.
        if result.get("pipeline_version") in NEGATIVE_SIGNAL_RULE_VERSIONS and negative and action == "monitor":
            action = "deprioritize"
        # Citation matching is insufficient for an actionable investment conclusion.
        if action in {"develop", "license", "manufacture"} and (
            not cohort
            or not assessment_statements(analysis, "clinical")
            or not all(
                (russian or {}).get(key)
                for key in ("regulatory", "patents", "technology", "demand")
            )
        ):
            action = "monitor"
        if action == "deprioritize" and not (negative or stopped):
            action = "monitor"
        payload = RecommendationCreate(
            dossier_id=dossier.id,
            action=action,
            conditional=True,
            rationale={
                "clinical": assessment_statements(
                    analysis, "clinical", "safety", "regulatory"
                )
                or clinical_summary,
                "russian_demand": assessment_statements(
                    russian, "demand", "alternatives", "regulatory", "clinical"
                )
                or (
                    "Целевая когорта определена; необходимо рассчитать спрос и выручку."
                    if cohort
                    else "Целевая когорта в России не подтверждена; оценка спроса пока невозможна."
                ),
                "legal": assessment_statements(russian, "patents")
                or "Патентная чистота и права не подтверждены.",
                "technology": assessment_statements(russian, "technology")
                or "Производственная осуществимость требует оценки.",
                "evidence_refs": sorted(refs),
            },
            main_risk=risk,
            reconsider_if="; ".join((analysis or {}).get("conditions", []))
            or "После проверки опубликованных конечных точек и безопасности, сравнения с доступной терапией в РФ, проверки прав и расчёта спроса.",
        )
        preliminary = preliminary_research(dossier, result, allowed)
        research = research_decision([], [], preliminary=preliminary)
        commercial = preliminary_commercial(commercial_decision([], research, None), research)
        assessment = DecisionAssessment(
            research=research, commercial=commercial,
            snapshot_id=snapshot_id, cohort_id=dossier.cohort_id,
            rules_version=RULES_VERSION, version=1, supersedes_id=None,
            author_type="rules", review_status="preliminary", reason="Первичная оценка по материалам выпуска.",
        )
        session.add(
            Recommendation(
                **mixed_dump(payload, ("rationale",)),
                assessment=assessment.model_dump(mode="json"),
                author="radar-analyst" if analysis or russian else "radar-pipeline",
            )
        )
    await session.flush()


def factory(attempt):
    return RadarPipelineExecutor(attempt)
