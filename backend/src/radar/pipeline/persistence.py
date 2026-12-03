"""Persist stable identities, but project every report only from its own evidence."""

import re
from collections import defaultdict
from datetime import UTC, datetime, time
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from radar.pipeline.logic import (
    CLINICAL,
    StudyObservation,
    bounds,
    canonical_text,
    event_key,
    in_window,
    phases,
    stable_id,
)
from radar.pipeline.reference_card import reference_card, reference_entry
from radar.pipeline.structured_facts import registry_safety
from radar.schemas.candidates import CandidateDetail
from radar.schemas.dossiers import AlternativeRead, PatentRead
from radar.schemas.events import EventRead
from radar.schemas.sources import SourceRecordSummary
from radar.schemas.studies import CohortRead, StudyRead, StudyResultRead


def registry_id(value):
    return bool(
        re.fullmatch(
            r"(?:NCT\d{8}|jRCT\d{10}|CTR\d{8}|\d{4}-\d{6}-\d{2})", value, re.IGNORECASE
        )
    )


async def link(session, model, **values):
    await session.execute(insert(model).values(**values).on_conflict_do_nothing())


async def candidate_identity(session, obs, disease_id, records, notes):
    from radar.db.models import Candidate, CandidateAlias, CandidateDisease

    name = obs.candidate.strip()
    normalized = canonical_text(name)
    cid = stable_id("candidate", normalized)
    existing = await session.get(Candidate, cid)
    if existing is None:
        matches = list(
            (
                await session.scalars(
                    select(Candidate).where(func.lower(Candidate.name) == name.lower())
                )
            ).all()
        )
        if len(matches) > 1:
            notes.append(f"Ambiguous existing candidate: {name}")
            return None
        if matches:
            cid = matches[0].id
        else:
            session.add(Candidate(id=cid, name=name, product_type=obs.product_type))
            await session.flush()
    rid = UUID(obs.record_id)
    for alias in sorted(set([name, *obs.aliases]), key=canonical_text):
        if not alias.strip():
            continue
        await link(
            session,
            CandidateAlias,
            candidate_id=cid,
            alias=alias,
            normalized_alias=canonical_text(alias),
            kind="synonym",
            source_record_id=rid,
        )
    await link(
        session,
        CandidateDisease,
        candidate_id=cid,
        disease_id=disease_id,
        source_record_id=rid,
    )
    return cid


async def study_identity(session, obs, notes):
    from radar.db.models import Study, StudyIdentifier

    sid, rid = UUID(obs.source_id), UUID(obs.record_id)
    external = obs.external_id.strip()
    ids = {x for x in [external, *obs.identifiers] if registry_id(x)}
    if len({x.upper() for x in ids if x.upper().startswith("NCT")}) > 1:
        notes.append(f"Conflicting NCT cross-references: {external}")
        ids = {external} if registry_id(external) else set()
    # Match exact registry identifier or explicit cross-reference (not a common name or sponsor alone).
    conditions = (StudyIdentifier.source_id == sid) & (
        StudyIdentifier.external_id == external
    )
    if ids:
        conditions = conditions | StudyIdentifier.external_id.in_(ids)
    matches = set(
        (
            await session.scalars(select(StudyIdentifier.study_id).where(conditions))
        ).all()
    )
    if len(matches) > 1:
        notes.append(f"Ambiguous cross-register identity: {external}")
        return None
    if matches:
        study_id = matches.pop()
    else:
        canonical = (
            sorted(ids, key=lambda x: (not x.upper().startswith("NCT"), x))[0]
            if ids
            else f"{sid}:{external}"
        )
        study_id = stable_id("study", canonical.upper())
        if await session.get(Study, study_id) is None:
            session.add(
                Study(
                    id=study_id,
                    protocol_number=obs.protocol,
                    sponsor=obs.sponsor,
                    phase=obs.phase,
                    phase_tags=obs.phase_tags,
                    design=obs.design,
                    status=obs.status,
                    countries=obs.countries,
                    enrollment=obs.enrollment,
                )
            )
            await session.flush()
    # Preserve external IDs in the source that actually asserted them; do not invent a registry's source record.
    for external_id in sorted({external, *ids}):
        await link(
            session,
            StudyIdentifier,
            study_id=study_id,
            source_id=sid,
            external_id=external_id,
            source_record_id=rid,
        )
    return study_id


def raw_results(row, study_id, cohort_id):
    from radar.pipeline.logic import parse_date

    payload = row.raw_payload
    if not isinstance(payload, dict) or "protocolSection" not in payload:
        return []
    status = payload["protocolSection"].get("statusModule", {})
    posted, precision = parse_date(
        status.get("resultsFirstPostDateStruct", {}).get("date")
    )
    if not posted:
        return []
    published = datetime.combine(bounds(posted, precision)[1], time.max, tzinfo=UTC)
    measures = (
        (payload.get("resultsSection") or {})
        .get("outcomeMeasuresModule", {})
        .get("outcomeMeasures", [])
    )
    result = []
    for mi, m in enumerate(measures):
        endpoint = m.get("title")
        arm_names = {x.get("id"): x.get("title") for x in m.get("groups", [])}
        if not endpoint:
            continue
        types = {
            "PRIMARY": "primary",
            "SECONDARY": "secondary",
            "OTHER_PRE_SPECIFIED": "other",
            "POST_HOC": "exploratory",
        }
        kind = types.get(m.get("type"), "other")
        units = m.get("unitOfMeasure")
        for ci, klass in enumerate(m.get("classes", [])):
            for ki, category in enumerate(klass.get("categories", [])):
                for vi, v in enumerate(category.get("measurements", [])):
                    arm = arm_names.get(v.get("groupId"))
                    if not arm:
                        continue
                    number = None
                    try:
                        n = Decimal(str(v.get("value")))
                        if n.is_finite() and units:
                            number = n
                    except (InvalidOperation, ValueError):
                        pass
                    if number is None:
                        # Keep missing or non-numeric result as source text, not zero.
                        pass
                    denominator = None
                    denoms = (
                        category.get("denoms", [])
                        or klass.get("denoms", [])
                        or m.get("denoms", [])
                    )
                    for d in denoms:
                        for count in d.get("counts", []):
                            if (
                                count.get("groupId") == v.get("groupId")
                                and str(count.get("value", "")).isdigit()
                            ):
                                denominator = int(count["value"])
                                break
                        if denominator is not None:
                            break
                    result.append(
                        StudyResultRead(
                            id=stable_id("result", study_id, row.id, mi, ci, ki, vi),
                            study_id=study_id,
                            cohort_id=cohort_id,
                            source_record_id=row.id,
                            endpoint=endpoint,
                            endpoint_type=kind,
                            endpoint_key=None,
                            published_at=published,
                            followup=m.get("timeFrame"),
                            arm=arm,
                            sample_size=denominator,
                            value=number,
                            unit=units,
                            statistics={
                                "measurement": v,
                                "class": klass.get("title"),
                                "category": category.get("title"),
                                "parameter_type": m.get("paramType"),
                                "comparisons": [
                                    a for a in m.get("analyses", [])
                                    if v.get("groupId") in a.get("groupIds", [])
                                ],
                                "dispersion_type": m.get("dispersionType"),
                                "denominator_label": next(
                                    (d.get("units") for d in denoms), None
                                ),
                            },
                        )
                    )
    return result


def dump(model):
    return model.model_dump(mode="json")


async def build_release(
    session,
    run,
    rows,
    study_obs,
    event_obs,
    manifest,
    notes,
    *,
    annotations=None,
    molecules=(),
    reference_meta=None,
):
    from radar.db.models import (
        Cohort,
        Event,
        EventRecord,
        StudyCandidate,
        StudyDisease,
        StudyResult,
    )

    # One short identity transaction; no external I/O, no cross-run live content in frozen projection.
    await session.execute(text("SELECT pg_advisory_xact_lock(724190115)"))
    records = {str(r.id): r for r in rows}
    evidence = {
        rid: dump(SourceRecordSummary.model_validate(r)) for rid, r in records.items()
    }
    disease_id = run.disease_id
    by_name = {}
    candidates = {}
    studies = {}
    study_lookup = {}
    candidate_studies = defaultdict(set)
    candidate_records = defaultdict(set)
    study_results = {}
    safety = {}
    cohorts = {}
    event_rows = {}
    event_extras = {}
    event_signals = defaultdict(set)
    target_keys = {}
    selected_countries = set(run.parameters["countries"])
    kinds = set(run.parameters["event_kinds"])

    async def ensure_candidate(obs):
        key = canonical_text(obs.candidate)
        cid = by_name.get(key)
        if cid is None:
            cid = await candidate_identity(session, obs, disease_id, records, notes)
            if cid is None:
                return None
            by_name[key] = cid
        c = candidates.setdefault(
            cid,
            {
                "id": cid,
                "name": obs.candidate,
                "product_type": obs.product_type,
                "aliases": {},
                "phases": set(),
            },
        )
        for alias in [obs.candidate, *obs.aliases]:
            if alias.strip():
                c["aliases"].setdefault(
                    canonical_text(alias),
                    {"alias": alias, "kind": "synonym", "language": None},
                )
        if obs.phase:
            c["phases"].add(obs.phase)
        if c["product_type"] == "unknown":
            c["product_type"] = obs.product_type
        candidate_records[cid].add(obs.record_id)
        return cid

    async def ensure_study(obs, cid):
        skey = (obs.source_id, obs.external_id)
        sid = study_lookup.get(skey)
        if sid is None:
            sid = await study_identity(session, obs, notes)
            if sid is None:
                return None
            study_lookup[skey] = sid
        await link(
            session,
            StudyCandidate,
            study_id=sid,
            candidate_id=cid,
            role="investigational",
        )
        await link(session, StudyDisease, study_id=sid, disease_id=disease_id)
        candidate_studies[cid].add(sid)
        # Prefer registry's richer structured observation, never live DB values.
        s = studies.setdefault(
            sid,
            {
                "id": sid,
                "protocol_number": obs.protocol,
                "sponsor": obs.sponsor,
                "phase": obs.phase,
                "phase_tags": obs.phase_tags,
                "design": obs.design or None,
                "status": obs.status,
                "countries": obs.countries,
                "enrollment": obs.enrollment,
                "identifiers": {},
                "candidates": {},
                "disease_ids": [disease_id],
            },
        )
        if obs.status and s["status"] and s["status"] != obs.status:
            notes.append(f"Registry status conflict: {obs.external_id}")
            s["design"] = {**(s["design"] or {}), "status_conflict": True}
        if obs.design and not s["design"]:
            s["design"] = obs.design
        s["countries"] = sorted(set(s["countries"] or []) | set(obs.countries))
        s["candidates"][cid] = {"candidate_id": cid, "role": "investigational"}
        for external in sorted(
            {obs.external_id, *(x for x in obs.identifiers if registry_id(x))}
        ):
            s["identifiers"][(obs.source_id, external)] = {
                "source_id": obs.source_id,
                "external_id": external,
                "source_record_id": obs.record_id,
            }
        return sid

    # Do not let existing global candidates or studies add records to a user's report.
    for obs in sorted(
        study_obs,
        key=lambda x: (x.external_id, x.record_id, canonical_text(x.candidate)),
    ):
        cid = await ensure_candidate(obs)
        if cid is None:
            continue
        sid = await ensure_study(obs, cid)
        if sid is None:
            continue
        row = records[obs.record_id]
        if obs.design:
            cohort_id = stable_id("study-cohort", sid, disease_id)
            criteria = {
                "eligibility": obs.design.get("registry_eligibility", {}),
                "source_record_id": obs.record_id,
            }
            c = CohortRead(
                id=cohort_id,
                disease_id=disease_id,
                study_id=sid,
                kind="study",
                name=f"{obs.external_id} study population",
                criteria=criteria,
            )
            if await session.get(Cohort, cohort_id) is None:
                session.add(Cohort(**c.model_dump()))
                await session.flush()
            cohorts[cohort_id] = dump(c)
            safety[sid] = registry_safety(row, sid, run.as_of)
            for r in raw_results(row, sid, cohort_id):
                if r.published_at and r.published_at.date() > run.as_of:
                    continue
                if await session.get(StudyResult, r.id) is None:
                    session.add(StudyResult(**r.model_dump()))
                study_results[r.id] = dump(r)
            await session.flush()

    for e in sorted(
        event_obs,
        key=lambda x: (
            x.date or run.as_of,
            x.kind,
            x.record_id,
            canonical_text(x.candidate),
        ),
    ):
        include, uncertain = in_window(
            e.date,
            e.precision,
            e.publication,
            run.period_start,
            run.period_end,
            run.as_of,
        )
        if (
            not include
            or e.kind not in kinds
            or (e.country and e.country not in selected_countries)
        ):
            continue
        if e.country is None:
            notes.append(
                "Some events have unknown jurisdiction and are not country coverage"
            )
        cid = await ensure_candidate(e)
        if cid is None:
            continue
        sid = None
        if e.study_external_id:
            row = records[e.record_id]
            # Match known study within this release; otherwise create a sparse, explicit observation.
            phase, tags = phases(e.phase)
            obs = StudyObservation(
                e.record_id,
                str(row.source_id),
                e.study_external_id,
                e.candidate,
                e.aliases,
                e.product_type,
                phase,
                tags,
                [e.country] if e.country else [],
            )
            sid = await ensure_study(obs, cid)
            if sid is None:
                continue
        elif e.kind in CLINICAL:
            notes.append("Clinical event missing unambiguous study identifier")
            continue
        fp = event_key(e, cid, sid, disease_id)
        eid = stable_id("event", fp)
        existing = await session.scalar(select(Event).where(Event.fingerprint == fp))
        if existing:
            eid = existing.id
        else:
            session.add(
                Event(
                    id=eid,
                    candidate_id=cid,
                    study_id=sid,
                    disease_id=disease_id,
                    kind=e.kind,
                    country=e.country,
                    event_date=e.date,
                    date_precision=e.precision,
                    publication_date=e.publication,
                    summary=e.summary,
                    signal=e.signal,
                    fingerprint=fp,
                )
            )
            await session.flush()
        await link(
            session, EventRecord, event_id=eid, source_record_id=UUID(e.record_id)
        )
        v = event_rows.setdefault(
            eid,
            {
                "id": eid,
                "candidate_id": cid,
                "study_id": sid,
                "disease_id": disease_id,
                "kind": e.kind,
                "country": e.country,
                "event_date": e.date,
                "date_precision": e.precision,
                "publication_date": e.publication,
                "summary": e.summary,
                "signal": e.signal,
                "evidence": {},
                "boundary_uncertain": uncertain,
            },
        )
        if e.signal != "unknown":
            event_signals[eid].add(e.signal)
        if len(event_signals[eid]) > 1:
            v["signal"] = "unknown"
            notes.append(f"Conflicting clinical signals: {eid}")
        elif event_signals[eid]:
            v["signal"] = next(iter(event_signals[eid]))
        if e.publication and (
            v["publication_date"] is None or e.publication < v["publication_date"]
        ):
            v["publication_date"] = e.publication
        v["evidence"][e.record_id] = evidence[e.record_id]
        event_extras.setdefault(eid, []).append(
            {
                "source_record_id": e.record_id,
                "quote": e.quote,
                "summary": e.summary,
                "signal": e.signal,
                "requires_review": True,
                "scope": e.scope,
                "phase": e.phase,
                "phase_scope": "early"
                if set(phases(e.phase)[1]) & {"early_I", "I", "II"}
                else "followup_or_regulatory",
            }
        )

    event_list = []
    for eid, v in event_rows.items():
        item = dump(
            EventRead.model_validate({**v, "evidence": list(v["evidence"].values())})
        )
        event_list.append(item)
    selected = {UUID(e["candidate_id"]) for e in event_list}
    selected_studies = (
        set().union(*(candidate_studies[cid] for cid in selected))
        if selected
        else set()
    )
    # Include other candidates only as roles in study if present in release; no dangling candidate IDs.
    study_list = []
    for sid, s in studies.items():
        if sid not in selected_studies:
            continue
        study_list.append(
            dump(
                StudyRead.model_validate(
                    {
                        **s,
                        "identifiers": list(s["identifiers"].values()),
                        "candidates": [
                            v for cid, v in s["candidates"].items() if cid in selected
                        ],
                    }
                )
            )
        )
    candidate_list = []
    candidate_references = []
    events_by_candidate = defaultdict(list)
    for x in event_list:
        events_by_candidate[UUID(x["candidate_id"])].append(
            {k: v for k, v in x.items() if k in EventRead.model_fields}
        )
    for cid, c in candidates.items():
        if cid not in selected:
            continue
        ev = events_by_candidate[cid]
        # Card text comes from the team dictionary only for an exact name match and stays unverified.
        entry = reference_entry(c["name"], molecules)
        card = reference_card(entry, reference_meta) if entry else {}
        if card.get("product_type") and c["product_type"] != "unknown":
            card.pop("product_type")
        if card:
            candidate_references.append(
                {
                    "candidate_id": str(cid),
                    "source": "team_reference",
                    "status": "requires_review",
                    "fields": sorted(k for k in card if k != "technology"),
                }
            )
        candidate_list.append(
            dump(
                CandidateDetail.model_validate(
                    {
                        **c,
                        **card,
                        "aliases": list(c["aliases"].values()),
                        "phases": sorted(c["phases"]),
                        "event_count": len(ev),
                        "latest_event_date": max(
                            (x["event_date"] for x in ev if x["event_date"]),
                            default=None,
                        ),
                        "disease_ids": [disease_id],
                        "study_ids": sorted(candidate_studies[cid], key=str),
                        "evidence": [
                            evidence[rid] for rid in sorted(candidate_records[cid])
                        ],
                        "events": ev,
                    }
                )
            )
        )
    # Expert-approved/assumption target cohort comes from explicit operator manifest only.
    for entry in manifest.get("cohorts", []):
        if entry.get("disease") != run.parameters["disease_dictionary"]["name_en"]:
            continue
        if not entry.get("responsible") or not entry.get("basis"):
            raise ValueError("Cohort provenance required")
        if (
            entry.get("available_on") is None
            or entry["available_on"] > run.as_of.isoformat()
        ):
            continue
        content = entry["cohort"]
        cid = stable_id(
            "russian-target", disease_id, entry["key"], entry["available_on"]
        )
        dto = CohortRead.model_validate(
            {
                **content,
                "id": cid,
                "kind": "russian_target",
                "disease_id": disease_id,
                "study_id": None,
                "criteria": {
                    **(content.get("criteria") or {}),
                    "basis": entry["basis"],
                    "responsible": entry["responsible"],
                    "status": "assumption",
                },
            }
        )
        if await session.get(Cohort, cid) is None:
            session.add(Cohort(**dto.model_dump()))
            await session.flush()
        cohorts[cid] = dump(dto)
        target_keys[entry["key"]] = cid
    patents, alternatives = await expert_rows(
        session, run, annotations or {}, records, by_name, selected, target_keys, notes
    )
    proposals = duplicate_proposals(candidate_list, study_list, molecules)
    result = {
        "candidates": sorted(candidate_list, key=lambda x: x["name"].casefold()),
        "events": sorted(event_list, key=lambda x: (x["event_date"] or "", x["id"])),
        "studies": sorted(study_list, key=lambda x: x["id"]),
        "cohorts": sorted(
            [
                v
                for v in cohorts.values()
                if v["kind"] == "russian_target"
                or UUID(v["study_id"]) in selected_studies
            ],
            key=lambda x: x["id"],
        ),
        "study_results": sorted(
            [
                v
                for v in study_results.values()
                if UUID(v["study_id"]) in selected_studies
            ],
            key=lambda x: x["id"],
        ),
        "study_safety": [item for sid in sorted(selected_studies, key=str) for item in safety.get(sid, [])],
        "patents": patents,
        "alternatives": alternatives,
        "record_ids": sorted(records),
        "duplicate_proposals": proposals,
        "event_observations": [
            {"event_id": str(eid), "items": items}
            for eid, items in sorted(event_extras.items(), key=lambda x: str(x[0]))
        ],
        "candidate_references": sorted(candidate_references, key=lambda x: x["candidate_id"]),
        "candidate_assessments": [
            {
                "candidate_id": c["id"],
                "verification_status": "unverified",
                "patent_status": "needs_review",
            }
            for c in candidate_list
        ],
    }
    return result


def duplicate_proposals(candidates, studies, molecules):
    from itertools import combinations

    from radar.normalization.identifiers import match_aliases

    proposals = []

    def add(kind, a, b, reasons):
        left, right = sorted([a["id"], b["id"]])
        proposals.append(
            {
                "proposal_id": str(stable_id("proposal", kind, left, right)),
                "entity_type": kind,
                "left_id": left,
                "right_id": right,
                "reasons": reasons,
            }
        )

    # Normalize every candidate once; the pairwise pass then only intersects sets.
    aliases = {c["id"]: {canonical_text(x["alias"]) for x in c["aliases"]} for c in candidates}
    hints = {c["id"]: set(match_aliases(c["name"], molecules)) for c in candidates}
    for a, b in combinations(candidates, 2):
        if aliases[a["id"]] & aliases[b["id"]] or hints[a["id"]] & hints[b["id"]]:
            add(
                "candidate",
                a,
                b,
                ["Shared alias/dictionary hint; confirm identity from primary sources"],
            )
    for a, b in combinations(studies, 2):
        if (
            a.get("protocol_number")
            and b.get("protocol_number")
            and a.get("sponsor")
            and b.get("sponsor")
            and canonical_text(a["protocol_number"])
            == canonical_text(b["protocol_number"])
            and canonical_text(a["sponsor"]) == canonical_text(b["sponsor"])
        ):
            add(
                "study",
                a,
                b,
                ["Same protocol and sponsor; confirm cross-reference before merging"],
            )
    return sorted(proposals, key=lambda x: x["proposal_id"])


async def expert_rows(
    session, run, annotations, records, by_name, selected, target_keys, notes
):
    from radar.db.models import Alternative, CandidatePatent, Patent

    patents = {}
    alternatives = {}
    for rid, entry in annotations.items():
        row = records[str(rid)]
        for p in entry.get("patents", []):
            name = p["candidate"]
            cid = by_name.get(canonical_text(name))
            if cid not in selected:
                continue
            if not p.get("quote") or p["quote"] not in row.content:
                raise ValueError("Patent excerpt missing from source")
            values = {
                k: v
                for k, v in p["value"].items()
                if k not in {"id", "source_record_id", "relevance"}
            }
            if (
                values.get("checked_at")
                and datetime.fromisoformat(values["checked_at"]).date() > run.as_of
            ):
                continue
            old = await session.scalar(
                select(Patent).where(
                    Patent.territory == values["territory"],
                    Patent.number == values["number"],
                )
            )
            pid = (
                old.id
                if old
                else stable_id("patent", values["territory"], values["number"])
            )
            dto = PatentRead.model_validate(
                {
                    **values,
                    "id": pid,
                    "source_record_id": rid,
                    "relevance": p.get("relevance"),
                }
            )
            if old is None:
                data = dto.model_dump(exclude={"relevance"})
                if data.get("scope") is not None and not isinstance(data["scope"], str):
                    raise ValueError("Patent scope must be text")
                session.add(Patent(**data))
                await session.flush()
            await link(
                session,
                CandidatePatent,
                candidate_id=cid,
                patent_id=pid,
                relevance=p.get("relevance")
                if isinstance(p.get("relevance"), str)
                else None,
            )
            item = patents.setdefault(
                pid,
                {
                    **dump(dto),
                    "candidate_ids": [],
                    "verification_status": "unverified",
                    "quote": p["quote"],
                },
            )
            if str(cid) not in item["candidate_ids"]:
                item["candidate_ids"].append(str(cid))
            if item.get("status") != dto.status:
                item["status"] = None
                notes.append(f"Patent status conflict: {dto.number}")
        for a in entry.get("alternatives", []):
            cohort = target_keys.get(a["cohort_key"])
            if not cohort:
                continue
            if not a.get("quote") or a["quote"] not in row.content:
                raise ValueError("Alternative excerpt missing")
            values = {
                k: v
                for k, v in a["value"].items()
                if k not in {"id", "cohort_id", "source_record_id"}
            }
            aid = stable_id(
                "alternative", cohort, canonical_text(values["name"]), row.id
            )
            dto = AlternativeRead.model_validate(
                {**values, "id": aid, "cohort_id": cohort, "source_record_id": rid}
            )
            if dto.price_date and dto.price_date > run.as_of:
                continue
            if dto.price is not None and (
                not dto.currency or not dto.package or not dto.price_date
            ):
                raise ValueError("Alternative price requires unit, package and date")
            if await session.get(Alternative, aid) is None:
                data = dto.model_dump()
                for key in ("regimen", "guideline_status", "access", "package"):
                    if data.get(key) is not None and not isinstance(data[key], str):
                        raise ValueError("Alternative text fields must be strings")
                if data.get("registration") is not None and not isinstance(
                    data["registration"], dict
                ):
                    raise ValueError("Registration must be an object")
                session.add(Alternative(**data))
                await session.flush()
            alternatives[aid] = {
                **dump(dto),
                "verification_status": "unverified",
                "quote": a["quote"],
            }
    return sorted(patents.values(), key=lambda x: x["id"]), sorted(
        alternatives.values(), key=lambda x: x["id"]
    )
