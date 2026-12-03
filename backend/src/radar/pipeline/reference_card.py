"""Candidate card values from the team molecule dictionary. Reference text, not verified evidence."""

import re

from radar.normalization.identifiers import canonical_text

FOUND = "Найдено"
TYPES = (
    ("малая молекула", "small_molecule"),
    ("генная терапия", "gene"),
    ("клеточная терапия", "cell"),
    ("моноклональное антитело", "biologic"),
)


def reference_entry(name, molecules):
    """Dictionary entry whose own name is the candidate name; aliases alone do not qualify."""
    key = canonical_text(name)
    matches = [m for m in molecules if canonical_text(m["name"]) == key]
    return matches[0] if len(matches) == 1 else None


def reference_card(entry, metadata=None):
    """Only rows marked exactly as found; rows with reservations are left for the reviewer."""
    card, used = {}, []
    for row in entry.get("reference") or []:
        if not isinstance(row, dict) or row.get("Статус") != FOUND:
            continue
        field, value = str(row.get("Поле") or ""), str(row.get("Значение") or "").strip()
        parts = {p.strip().casefold() for p in re.split(r",| и ", field)}
        if not value or value == "—":
            continue
        segments = [s.strip() for s in value.split(";") if s.strip()]
        if "тип" in parts:
            kind = next((code for text, code in TYPES if text in segments[0].casefold()), None)
            if kind and "product_type" not in card:
                card["product_type"] = kind
                used.append(field)
            segments = segments[1:] if len(parts) > 1 else []
        rest = "; ".join(segments)
        if "мишень" in parts and rest and "targets" not in card:
            card["targets"] = [segments[0].split(":")[0].strip()]
            used.append(field)
        if "механизм" in parts and rest and "mechanism_of_action" not in card:
            card["mechanism_of_action"] = rest
            used.append(field)
        if parts == {"разработчик"} and "developers" not in card:
            card["developers"] = [segments[0]]
            used.append(field)
        if parts & {"форма", "формы"} and "dosage_form" not in card:
            card["dosage_form"] = value
            used.append(field)
    if not card:
        return {}
    metadata = metadata or {}
    technology = {
        "reference": {
            "source": "team_reference",
            "status": "requires_review",
            "verification": metadata.get("verification"),
            "document": metadata.get("document"),
            "revision": metadata.get("revision"),
            "checked_date": metadata.get("checked_date"),
            "rows": list(dict.fromkeys(used)),
        }
    }
    if "dosage_form" in card:
        technology["dosage_form"] = card.pop("dosage_form")
    return {**card, "technology": technology}
