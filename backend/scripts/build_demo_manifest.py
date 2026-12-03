"""Build an offline manifest from saved source responses. No network, no model calls.

Input directory layout: ctgov/NCT*.json (ClinicalTrials.gov API v2 study records),
fda/*.json (openFDA drugsfda responses), fetched_at.txt (UTC time of the download) and
the saved registry pages named in the manual-entry file.
"""
import argparse
import html
import json
import re
from copy import deepcopy
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

from radar.adapters.clinicaltrials import parse_study
from radar.adapters.fda import parse_application
from radar.pipeline.logic import digest, manual_event
from radar.schemas.sources import ImportRecord

API_METHOD = "сохранённый ответ API"
SCRUBBED_METHOD = "сохранённый ответ API, контактные данные исследователей удалены"
DEFAULT_REVIEWER = "сборка демонстрационного набора; экспертной сверки нет"


def page_text(raw):
    """Visible text of a saved page; quotes are checked against exactly this string."""
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))).strip()


def without_contacts(study):
    """Copy of a registry record without names and contacts of people.

    Site country, city, facility and status stay: the pipeline reads them.
    """
    study = deepcopy(study)
    protocol = study.get("protocolSection") or {}
    module = protocol.get("contactsLocationsModule") or {}
    module.pop("centralContacts", None)
    module.pop("overallOfficials", None)
    for location in module.get("locations") or []:
        if isinstance(location, dict):
            location.pop("contacts", None)
    party = (protocol.get("sponsorCollaboratorsModule") or {}).get("responsibleParty") or {}
    for field in ("investigatorFullName", "investigatorTitle"):
        party.pop(field, None)
    ((study.get("resultsSection") or {}).get("moreInfoModule") or {}).pop("pointOfContact", None)
    return study


def day_timestamp(value):
    """Noon UTC of a registry calendar day: the same date in UTC, Moscow and Tokyo."""
    day = date.fromisoformat(value)
    return datetime(day.year, day.month, day.day, 12, tzinfo=UTC).isoformat()


def page_dates(page):
    """Timestamps and precision of a saved page dated by calendar day."""
    published, updated = page.get("published_at"), page.get("updated_at")
    precision = dict(page.get("date_precision") or {})
    for field, stamp in (("published", "published_on"), ("updated", "updated_on")):
        if page.get(stamp):
            value = day_timestamp(page[stamp])
            published, updated = (value, updated) if field == "published" else (published, value)
            precision[field + "_at"] = "day"
            precision[field + "_raw"] = page.get(field + "_raw") or page[stamp]
    return published, updated, precision or None


def record_fields(raw):
    """Adapter output reduced to the import record format."""
    fields = {
        "external_id": raw.external_id,
        "url": raw.url,
        "title": raw.title,
        "publisher": raw.publisher,
        "content": raw.content,
        "raw_payload": raw.raw_payload,
        "published_at": raw.published_at.isoformat() if raw.published_at else None,
        "updated_at": raw.updated_at.isoformat() if raw.updated_at else None,
        "date_precision": raw.date_precision,
    }
    ImportRecord.model_validate(fields)
    return fields


def entry(disease, source, record, day, archive_url, method, reviewer, **extra):
    return {
        "disease": disease,
        "source": source,
        "public_for_ai": True,
        "record": record,
        **extra,
        "archive": {
            "available_on": day,
            "checked_on": day,
            "archive_url": archive_url,
            "reviewer": reviewer,
            "method": method,
            "sha256": digest(record),
        },
    }


def build(directory, disease, fetched_at, reviewer, manual=None, *, keep_contacts=False):
    day = fetched_at.date().isoformat()
    records, skipped = [], []
    for path in sorted((directory / "ctgov").glob("NCT*.json")):
        study = json.loads(path.read_text(encoding="utf-8-sig"))
        # Record text and hash are derived from what is actually stored, not from the full answer.
        raw = parse_study(study if keep_contacts else without_contacts(study))
        records.append(entry(
            disease, "clinicaltrials", record_fields(raw), day,
            f"https://clinicaltrials.gov/api/v2/studies/{raw.external_id}",
            API_METHOD if keep_contacts else SCRUBBED_METHOD, reviewer,
        ))
    seen = set()
    for path in sorted((directory / "fda").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data.get("results"), list):
            # A saved "not found" answer is evidence of a query, not a record.
            skipped.append(path.name)
            continue
        for row in data["results"]:
            raw = parse_application(row)
            if raw.external_id in seen:
                continue
            seen.add(raw.external_id)
            records.append(entry(
                disease, "fda", record_fields(raw), day,
                f"https://api.fda.gov/drug/drugsfda.json?search=application_number:%22{raw.external_id}%22",
                API_METHOD, reviewer,
            ))
    for page in (manual or {}).get("pages", []):
        content = page_text((directory / page["file"]).read_text(encoding="utf-8-sig"))
        published_at, updated_at, precision = page_dates(page)
        record = {
            "external_id": page["external_id"],
            "url": page["url"],
            "title": page.get("title"),
            "publisher": page.get("publisher"),
            "content": content,
            "raw_payload": None,
            "published_at": published_at,
            "updated_at": updated_at,
            "date_precision": precision,
        }
        ImportRecord.model_validate(record)
        stub = SimpleNamespace(id=page["external_id"], external_id=page["external_id"], content=content)
        for event in page.get("events", []):
            manual_event(stub, event)
        records.append(entry(
            disease, page["source"], record, day, page["url"], page["method"], reviewer,
            events=page.get("events", []),
        ))
    manifest = {
        "version": 1,
        "description": "Сохранённые ответы источников для запуска без ключей провайдеров; поиск не исчерпывающий.",
        "fetched_at": fetched_at.isoformat().replace("+00:00", "Z"),
        "records": records,
        "cohorts": [],
    }
    return manifest, skipped


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("directory", type=Path, help="directory with saved responses")
    p.add_argument("--output", type=Path, default=Path("data/demo/manifest.vdkn.json"))
    p.add_argument("--disease", default="Congenital adrenal hyperplasia")
    p.add_argument("--manual", type=Path, default=Path("data/demo/manual.vdkn.json"))
    p.add_argument("--fetched-at", help="UTC download time, ISO 8601; default: fetched_at.txt in the directory")
    p.add_argument("--reviewer", default=DEFAULT_REVIEWER)
    p.add_argument("--keep-contacts", action="store_true",
                   help="keep names and contacts of investigators in registry records")
    a = p.parse_args()
    stamp = a.fetched_at or (a.directory / "fetched_at.txt").read_text(encoding="utf-8").strip()
    fetched_at = datetime.fromisoformat(stamp)
    if fetched_at.utcoffset() is None:
        raise SystemExit("Download time must carry a UTC offset")
    manual = json.loads(a.manual.read_text(encoding="utf-8-sig")) if a.manual and a.manual.exists() else None
    manifest, skipped = build(
        a.directory, a.disease, fetched_at.astimezone(UTC), a.reviewer, manual, keep_contacts=a.keep_contacts
    )
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    counts = {}
    for item in manifest["records"]:
        counts[item["source"]] = counts.get(item["source"], 0) + 1
    print(json.dumps({"output": str(a.output), "records": counts, "without_results": skipped}, ensure_ascii=False))


if __name__ == "__main__":
    main()
