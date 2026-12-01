"""Preserve evidence text without claiming access to full-text publications."""

import re

from radar.adapters.errors import SourceProtocolError


def normalize_publication(record):
    if record.source_key != "pubmed" or not isinstance(record.raw_payload, dict):
        raise SourceProtocolError("Wrong publication record")
    return {
        "pmid": record.external_id,
        "doi": record.raw_payload.get("doi"),
        "title": record.title,
        "abstract": record.raw_payload.get("abstract"),
        "trial_ids_mentioned": sorted(
            set(re.findall(r"\bNCT\d{8}\b", record.content, re.IGNORECASE))
        ),
        "full_text_available": None,
        "source_url": record.url,
        "published_at": record.published_at.isoformat()
        if record.published_at
        else None,
        "date_precision": record.date_precision,
    }
