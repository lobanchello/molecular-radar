"""Bounded worker-side dispatch for the AI tool protocol.

The caller owns the AttemptContext, registry, collected IDs, and snapshot lifecycle.
Public source records only; manually imported material requires explicit approval.
"""

import json
from datetime import UTC, datetime
from decimal import InvalidOperation
from pathlib import Path
from uuid import UUID

from radar.adapters.errors import RecordNotFound, UnsupportedOperation
from radar.adapters.schemas import SearchQuery
from radar.core.exceptions.tasks import PermanentError, TemporaryError
from radar.normalization.biomarkers import convert
from radar.pipeline.collection_stage import _store
from radar.pipeline.collector import collect_query, observed_at
from radar.repositories.source_records import SourceRecordRepository
from radar.repositories.sources import SourceRepository

EXTERNAL = {
    "search_clinical_trials": "clinicaltrials",
    "get_clinical_trial": "clinicaltrials",
    "search_publications": "pubmed",
    "get_publication": "pubmed",
    "search_regulatory_actions": "fda",
    "get_molecule_identifiers": "pubchem",
}
PUBLIC = frozenset(EXTERNAL.values())


def evidence_fragment(row, *, start=0, size=2400):
    end = min(start + size, len(row.content))
    return {
        "source_record_id": str(row.id),
        "locator": f"content[{start}:{end}]",
        "text": row.content[start:end],
        "fetched_at": row.fetched_at.isoformat(),
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class AIToolExecutor:
    def __init__(
        self,
        attempt,
        registry,
        collected,
        *,
        approved_manual_ids=(),
        allowed_tools=(),
        max_calls=8,
    ):
        self.attempt = attempt
        self.registry = registry
        self.collected = collected
        self.approved_manual_ids = set(approved_manual_ids)
        self.allowed_tools = frozenset(allowed_tools)
        self.max_calls = max_calls
        self.calls = 0
        self.journal = []

    async def sources(self):
        selected = [UUID(str(x)) for x in self.attempt.run.parameters["source_ids"]]
        async with self.attempt.transaction() as session:
            rows = await SourceRepository(session).get_by_ids(selected)
            return {
                r.name: r.id
                for r in rows
                if r.enabled and r.name in PUBLIC and r.access_method == "api"
            }

    async def evidence(self, ids, *, query=None, limit=5):
        ids = set(ids) & self.collected.eligible_record_ids
        sources = set((await self.sources()).values())
        async with self.attempt.transaction() as session:
            rows = await SourceRecordRepository(session).get_by_ids(
                sorted(ids, key=str)
            )
            out = []
            for row in sorted(rows, key=lambda x: str(x.id)):
                if (
                    row.source_id not in sources
                    and row.id not in self.approved_manual_ids
                ):
                    continue
                if not observed_at(row, self.attempt.run.as_of):
                    continue
                if query:
                    ix = row.content.casefold().find(query.casefold())
                    if ix < 0:
                        continue
                    # Case folding can change offsets; excerpt remains exact content.
                    start = max(0, ix - 400)
                    start = min(start, max(0, len(row.content) - 1))
                else:
                    start = 0
                out.append(evidence_fragment(row, start=start))
                if len(out) >= limit:
                    break
            return out

    async def __call__(self, call):
        self.calls += 1
        name, args = call["name"], call["arguments"]

        def result(status, evidence=(), note=""):
            return {
                "id": call["id"],
                "status": status,
                "evidence": list(evidence),
                "note": note[:1000],
            }

        if self.calls > self.max_calls or name not in self.allowed_tools:
            reply = result("denied", note="Tool not permitted or budget exhausted")
        else:
            try:
                if name in EXTERNAL:
                    reply = await self.external(call, result)
                elif name == "get_evidence":
                    fragments = await self.evidence(
                        [UUID(args["external_id"])], limit=1
                    )
                    reply = (
                        result("ok", fragments)
                        if fragments
                        else result(
                            "denied", note="Evidence not in current authorized corpus"
                        )
                    )
                elif name == "search_collected_records":
                    fragments = await self.evidence(
                        self.collected.eligible_record_ids,
                        query=args["query"],
                        limit=min(5, max(1, int(args.get("limit", 3)))),
                    )
                    reply = (
                        result("ok", fragments)
                        if fragments
                        else result(
                            "no_matches",
                            note="Only collected, authorized evidence searched",
                        )
                    )
                elif name == "lookup_disease_dictionary":
                    dictionary = self.attempt.run.parameters["disease_dictionary"]
                    note = json.dumps(
                        {
                            "name_en": dictionary["name_en"],
                            "terms": [
                                x["name"]
                                for x in dictionary.get("aliases", [])
                                if x.get("language") == "en"
                            ],
                        },
                        ensure_ascii=False,
                    )
                    reply = result(
                        "ok",
                        note="Search vocabulary only, not clinical evidence: " + note,
                    )
                elif name == "lookup_molecule_aliases":
                    # Do not expose the reference outcomes/golden dataset as evidence.
                    file = (
                        Path(__file__).resolve().parents[3]
                        / "data"
                        / "dictionaries"
                        / "molecules.json"
                    )
                    entries = json.loads(file.read_text(encoding="utf-8"))["molecules"]
                    term = args["name"].casefold()
                    names = []
                    for entry in entries:
                        if term in {
                            x.casefold() for x in [entry["name"], *entry["aliases"]]
                        }:
                            names.append(
                                {"name": entry["name"], "aliases": entry["aliases"]}
                            )
                    reply = result(
                        "ok" if names else "no_matches",
                        note="Unverified search vocabulary only: "
                        + json.dumps(names, ensure_ascii=False),
                    )
                elif name == "convert_biomarker_units":
                    value = convert(
                        args["biomarker"],
                        args["value"],
                        args["from_unit"],
                        args["to_unit"],
                    )
                    reply = result(
                        "ok",
                        note=f"Deterministic conversion: {value} {args['to_unit']}; not an independent clinical observation",
                    )
                else:
                    reply = result("denied")
            except RecordNotFound as exc:
                reply = result(
                    "no_matches"
                    if getattr(exc, "confirmed_empty", False)
                    else "unavailable"
                )
            except (TemporaryError, PermanentError, UnsupportedOperation):
                reply = result("unavailable", note="Source operation did not complete")
            except (ValueError, KeyError, InvalidOperation):
                reply = result("denied", note="Invalid tool arguments")
        self.journal.append(
            {
                "name": name,
                "arguments": args,
                "status": reply["status"],
                "record_ids": [e["source_record_id"] for e in reply["evidence"]],
                "checked_at": datetime.now(UTC).isoformat(),
            }
        )
        return reply

    async def external(self, call, result):
        run = self.attempt.run
        if run.snapshot_id is not None or run.as_of < datetime.now(UTC).date():
            return result(
                "denied",
                note="Live search not allowed for historical/replayed snapshot",
            )
        key = EXTERNAL[call["name"]]
        sid = (await self.sources()).get(key)
        if sid is None:
            return result("denied", note="Source not selected or disabled")
        adapter = self.registry.get(key)
        args = call["arguments"]

        async def store(records):
            if any(r.source_key != key for r in records):
                raise ValueError("Adapter source mismatch")
            page = await _store(self.attempt, sid, records)
            self.collected.all_record_ids.update(page.record_ids)
            self.collected.eligible_record_ids.update(page.eligible_ids)
            return page

        if call["name"] in {"get_clinical_trial", "get_publication"}:
            row = await adapter.fetch(args["external_id"])
            page = await store((row,))
            fragments = await self.evidence(page.eligible_ids, limit=1)
            return (
                result("ok", fragments)
                if fragments
                else result("unavailable", note="Not eligible for cutoff")
            )
        term = args.get("query", args.get("name", "")).strip()
        limit = min(5, max(1, int(args.get("limit", 3))))
        query = SearchQuery(
            source_key=key,
            disease_id=run.disease_id,
            period_start=run.period_start,
            period_end=run.period_end,
            as_of=run.as_of,
            expression=term,
            molecule_terms=(term,) if key in {"fda", "pubchem"} else (),
            countries=tuple(run.parameters.get("countries", ())),
            purpose="agent",
            page_size=limit,
            limit=limit,
        )
        out = await collect_query(adapter, query, store, max_pages=2)
        fragments = await self.evidence(out.eligible_ids, limit=limit)
        if fragments:
            return result(
                "ok",
                fragments,
                "Complete bounded search"
                if out.complete
                else "Partial search; more results or errors may exist",
            )
        return result(
            "no_matches" if out.complete and not out.record_ids else "unavailable",
            note="No eligible evidence from bounded search",
        )
