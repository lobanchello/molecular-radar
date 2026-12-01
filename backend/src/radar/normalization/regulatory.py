"""Submission observations, not national approvals inferred from text."""

from radar.adapters.errors import SourceProtocolError
from radar.adapters.schemas import RawSourceRecord, conservative_date


def normalize_fda(record: RawSourceRecord):
    if record.source_key != "fda" or not isinstance(record.raw_payload, dict):
        raise SourceProtocolError("Wrong regulatory record")
    data = record.raw_payload
    result = []
    for sub in data.get("submissions", []):
        raw = sub.get("submission_status_date")
        iso = (
            f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
            if isinstance(raw, str) and len(raw) == 8 and raw.isdigit()
            else raw
        )
        dt, precision = conservative_date(iso)
        result.append(
            {
                "application_number": record.external_id,
                "country": "US",
                "submission_number": sub.get("submission_number"),
                "submission_type": sub.get("submission_type"),
                "raw_status": sub.get("submission_status"),
                "action_date": dt.date().isoformat()
                if dt and precision == "day"
                else None,
                "date_precision": precision,
                "raw_date": raw,
                "submission": sub,
                "requires_review": True,
            }
        )
    return result
