"""Access notices for source hosts. Derived from the URL on read, never stored as a column."""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

DICTIONARY = Path(__file__).resolve().parents[3] / "data/dictionaries/ru_restrictions.json"
CODES = frozenset({"blocked_in_ru", "provider_unavailable_from_ru"})


@lru_cache(maxsize=8)
def load(path):
    """Domain index of one dictionary file; a missing or malformed file restricts nothing."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        entries = data.get("entries") or []
        checked = data.get("checked_on")
    except (OSError, ValueError, AttributeError):
        return {}
    index = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or entry.get("code") not in CODES or not entry.get("label"):
            continue
        value = {
            "code": entry["code"],
            "label": str(entry["label"]),
            "basis": entry.get("basis") or None,
            "basis_url": entry.get("basis_url") or None,
            "checked_on": entry.get("checked_on") or checked,
        }
        try:
            date.fromisoformat(value["checked_on"])
        except (TypeError, ValueError):
            continue
        if any(not isinstance(value[k], (str, type(None))) for k in ("basis", "basis_url")):
            continue
        for domain in entry.get("domains") or []:
            if isinstance(domain, str) and domain.strip(". ").strip():
                index.setdefault(domain.strip(". ").strip().lower(), value)
    return index


def restriction_for(url, dictionary=None):
    """Notice for the host itself or any parent domain listed in the dictionary."""
    index = load(str(dictionary or DICTIONARY))
    if not index or not isinstance(url, str):
        return None
    try:
        host = (urlsplit(url if "://" in url else "//" + url).hostname or "").rstrip(".").lower()
    except ValueError:
        return None
    labels = host.split(".") if host else []
    for start in range(len(labels)):
        found = index.get(".".join(labels[start:]))
        if found:
            return dict(found)
    return None


def annotate(value, dictionary=None):
    """Refresh notices on saved source-record summaries inside an export payload."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if isinstance(item.get("url"), str) and "content_hash" in item and "source_id" in item:
                item["ru_restriction"] = restriction_for(item["url"], dictionary)
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
        elif isinstance(item, list):
            stack.extend(v for v in item if isinstance(v, (dict, list)))
    return value
