"""Reviewable economic drafts backed by frozen evidence."""

import re
from decimal import Decimal

from radar.pipeline.numeric_evidence import decimal_value


def years(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?) Years?", str(value or ""), re.IGNORECASE)
    return match[1] if match else None


def cohort_proposal(candidate, result):
    ids = set(map(str, candidate.get("study_ids", [])))
    studies = [s for s in result.get("studies", []) if str(s["id"]) in ids]
    cohorts = {
        str(c["study_id"]): c
        for c in result.get("cohorts", [])
        if c.get("kind") == "study"
    }
    observed = {str(r["study_id"]) for r in result.get("study_results", [])}
    studies.sort(
        key=lambda s: (
            str(s["id"]) not in observed,
            "III" not in (s.get("phase_tags") or []),
            str(s["id"]),
        )
    )
    for study in studies:
        c = cohorts.get(str(study["id"]), {})
        criteria = c.get("criteria") or {}
        identifiers = study.get("identifiers") or []
        design = study.get("design") or {}
        eligibility = criteria.get("eligibility") or design.get("registry_eligibility")
        source_id = criteria.get("source_record_id") or next(
            (
                item["source_record_id"]
                for item in identifiers
                if item.get("source_record_id")
            ),
            None,
        )
        if not source_id or not isinstance(eligibility, dict):
            continue
        text = str(eligibility.get("eligibilityCriteria") or "").strip()
        minimum, maximum = (
            years(eligibility.get("minimumAge")),
            years(eligibility.get("maximumAge")),
        )
        if not text and minimum is None and maximum is None:
            continue
        study_label = c.get("name") or next(
            (i.get("external_id") for i in identifiers if i.get("external_id")), None
        )
        parts = re.split(
            r"\bExclusion Criteria\s*:", text, maxsplit=1, flags=re.IGNORECASE
        )
        inclusion, exclusion = (parts + [""])[:2]
        conditions = design.get("registry_conditions") or []
        return {
            "name": f"Черновик когорты РФ — {candidate['name']}",
            "study_id": str(study["id"]),
            "study_label": study_label,
            "source_record_id": str(source_id),
            "eligibility_text": text,
            "inclusion_text": re.sub(
                r"^\s*Inclusion Criteria\s*:", "", inclusion, flags=re.IGNORECASE
            ).strip(),
            "exclusion_text": exclusion.strip(),
            "condition": conditions[0] if len(conditions) == 1 else None,
            "age_min": minimum,
            "age_max": maximum,
            "territory": "Россия",
            "status": "unverified",
            "limitations": [
                "Критерии исследовательской популяции требуют адаптации к России.",
                "Размер исследовательской выборки не служит оценкой численности рынка.",
            ],
        }
    return None


MASS_UNITS = {"мг": "mg", "мкг": "mcg", "µg": "mcg", "μg": "mcg", "ug": "mcg", "г": "g"}
NATIONAL_SCOPE = re.compile(r"\b(?:росси[ияй]\w*|рф|russia[n]?)\b", re.IGNORECASE)
UNSAFE_POPULATION = re.compile(
    r"новорожд|birth|incidence|prevalence|заболеваем|на\s+\d|per\s+\d|%|"
    r"выборк|участник|trial|sample|респондент|регион|област|по данным .*центра",
    re.IGNORECASE,
)


def parameter_draft(item):
    key = item.get("key")
    refs = item.get("evidence") or []
    if not refs:
        return None
    raw_unit = str(item.get("unit", "")).casefold().replace(" ", "")
    country = item.get("country")
    observation_scope = item.get("observation_scope")
    scope = item.get("scope", "")
    value = decimal_value(str(item.get("value", "")))
    if value is None or value < 0:
        return None
    dose_unit = None
    if key in {"daily_dose", "package_amount"} and observation_scope != "disease":
        accepted = (
            r"(mg|мг|mcg|мкг|ug|[µμ]g|g|г)/(day|день|сутки|сут|d)"
            if key == "daily_dose"
            else r"(mg|мг|mcg|мкг|ug|[µμ]g|g|г)(?:/pack|/упаковка)?"
        )
        match = re.fullmatch(accepted, raw_unit)
        if not match or value <= 0:
            return None
        dose_unit = MASS_UNITS.get(match[1], match[1])
        unit = dose_unit + ("/day" if key == "daily_dose" else "")
    elif key == "population" and country == "RU" and observation_scope == "disease":
        # A count in a study, a regional sample, or a newborn prevalence isn't a national count.
        if (
            raw_unit
            not in {
                "чел",
                "чел.",
                "patients",
                "patient",
                "people",
                "пациент",
                "пациенты",
                "пациентов",
            }
            or value != value.to_integral_value()
        ):
            return None
        text = scope + " " + str(item.get("denominator") or "") + " " + refs[0]["quote"]
        if not NATIONAL_SCOPE.search(refs[0]["quote"]) or UNSAFE_POPULATION.search(
            text
        ):
            return None
        unit = "чел."
    else:
        return None
    return {
        "value": format(value, "f"),
        "dose_unit": dose_unit,
        "unit": unit,
        "source_record_id": refs[0]["source_record_id"],
        "quote": refs[0]["quote"],
        "scope": scope,
        "date": item.get("date"),
        "observed_date": item.get("observed_date"),
        "country": country,
        "denominator": item.get("denominator"),
        "status": "unverified",
        "origin": item.get("origin", "source"),
    }


def parameter_drafts(observations):
    options = {}
    for item in observations:
        if draft := parameter_draft(item):
            options.setdefault(item["key"], []).append(draft)
    selected = {}
    for key, items in options.items():
        # Preserve competing products, populations and doses as choices, not as defaults.
        distinct = {
            (Decimal(d["value"]), d["unit"], d["country"], d["scope"]) for d in items
        }
        if len(distinct) == 1:
            selected[key] = items[0]
    if len({d["dose_unit"] for d in selected.values() if d["dose_unit"]}) > 1:
        selected.pop("daily_dose", None)
        selected.pop("package_amount", None)
    return selected


def proposed_dose_inputs(observations):
    """Compatibility for callers needing dose and package proposals alone."""
    return parameter_drafts(
        item
        for item in observations
        if item.get("key") in {"daily_dose", "package_amount"}
    )
