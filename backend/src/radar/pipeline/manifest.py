"""Trusted local operator manifests. Never accept archive proofs from public API input."""

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from urllib.parse import urlsplit

from radar.pipeline.logic import digest
from radar.schemas.sources import ImportRecord, ImportRequest


def load_manifest(path):
    if not path:
        return {"records": [], "cohorts": []}
    p = Path(path).resolve()
    if p.stat().st_size > 32_000_000:
        raise ValueError("Manifest too large")
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    if data.get("version") != 1 or not isinstance(data.get("records"), list):
        raise ValueError("Unsupported manifest")
    if len(data["records"]) > 5000:
        raise ValueError("Manifest record limit")
    return data


def check_proof(entry, as_of):
    """Explicit operator attestation of an exact archived record, not automatic web verification."""
    proof = entry.get("archive")
    if not proof:
        return False
    try:
        available = date.fromisoformat(proof["available_on"])
        checked = date.fromisoformat(proof["checked_on"])
        url = urlsplit(proof["archive_url"])
        reviewed = str(proof["reviewer"]).strip()
        record = ImportRecord.model_validate(entry["record"])
        cutoff = datetime.combine(as_of, time.max, tzinfo=UTC)
        return (
            available <= as_of
            and available <= checked <= datetime.now(UTC).date()
            and bool(reviewed)
            and bool(proof["method"].strip())
            and url.scheme == "https"
            and bool(url.hostname)
            and not url.username
            and proof["sha256"] == digest(entry["record"])
            and all(
                x is None or (x.utcoffset() is not None and x <= cutoff)
                for x in (record.published_at, record.updated_at)
            )
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


async def import_manifest(attempt, manifest, sources):
    from radar.pipeline.collector import observed_at
    from radar.repositories.source_records import SourceRecordRepository
    from radar.services.imports import ImportService

    run = attempt.run
    disease = run.parameters["disease_dictionary"]["name_en"]
    ids, archive, annotations = {}, {}, {}
    for entry in manifest["records"]:
        if entry.get("disease") != disease or entry.get("source") not in sources:
            continue
        sid = sources[entry["source"]]
        dto = ImportRecord.model_validate(entry["record"])
        if not dto.content.strip():
            raise ValueError("Empty source")
        if any(
            v is not None and v.utcoffset() is None
            for v in (dto.published_at, dto.updated_at)
        ):
            raise ValueError("Timestamp must be aware")
        async with attempt.transaction() as session:
            result = await ImportService(session)._import_records_internal(
                ImportRequest(source_id=sid, records=[dto])
            )
            records = await SourceRecordRepository(session).get_by_ids(
                result.record_ids
            )
            for row in records:
                if observed_at(row, run.as_of):
                    ids.setdefault(entry["source"], set()).add(row.id)
                elif check_proof(entry, run.as_of):
                    ids.setdefault(entry["source"], set()).add(row.id)
                    archive[row.id] = {
                        **entry["archive"],
                        "content_hash": row.content_hash,
                    }
                else:
                    continue
                if row.id in annotations and annotations[row.id] != entry:
                    raise ValueError(
                        "Conflicting annotations for identical source version"
                    )
                annotations[row.id] = entry
    return ids, archive, annotations


def archive_verifier(approved):
    def verify(record, as_of):
        item = approved.get(record.id)
        return bool(
            item
            and item["content_hash"] == record.content_hash
            and date.fromisoformat(item["available_on"]) <= as_of
        )

    return verify
