"""Reviewable economic drafts, not automatically approved Russian market inputs."""
import re
from decimal import Decimal, InvalidOperation


def cohort_proposal(candidate, result):
    ids = set(map(str, candidate.get("study_ids", [])))
    studies = [s for s in result.get("studies", []) if str(s["id"]) in ids]
    cohorts = {str(c["study_id"]): c for c in result.get("cohorts", [])
               if c.get("kind") == "study"}
    # Prefer a study with actual results and phase III; no assumptions about age or indication.
    observed = {str(r["study_id"]) for r in result.get("study_results", [])}
    studies.sort(key=lambda s: (str(s["id"]) not in observed,
                                "III" not in (s.get("phase_tags") or []), str(s["id"])))
    for study in studies:
        c = cohorts.get(str(study["id"]), {})
        criteria = c.get("criteria") or {}
        eligibility = criteria.get("eligibility") or {}
        if not isinstance(eligibility, dict) or not criteria.get("source_record_id"):
            continue
        text = eligibility.get("eligibilityCriteria")
        if not isinstance(text, str) or not text.strip():
            continue
        def years(value):
            match = re.fullmatch(r"(\d+(?:\.\d+)?) Years?", str(value or ""), re.I)
            return match[1] if match else None
        return {
            "name": f"Черновик когорты РФ — {candidate['name']}",
            "study_id": str(study["id"]),
            "study_label": c.get("name"),
            "source_record_id": str(criteria["source_record_id"]),
            "eligibility_text": text[:12000],
            "age_min": years(eligibility.get("minimumAge")),
            "age_max": years(eligibility.get("maximumAge")),
            "status": "unverified",
            "limitations": ["Критерии исследовательской популяции, не утверждённые критерии РФ.",
                            "Численность и применимость к российскому рынку требуют экспертной оценки."],
        }
    return None


def proposed_dose_inputs(observations):
    """Only unambiguous product-specific continuous daily dose and package quantity.

    No automatic extrapolation of population, foreign price or shares. An expert
    must accept applicability, date, and source before persisting a market scenario.
    """
    options = {"daily_dose": [], "package_amount": []}
    for item in observations:
        key = item.get("key")
        if key not in options or item.get("observation_scope") == "disease":
            continue
        unit = str(item.get("unit", "")).casefold().replace(" ", "")
        if key == "daily_dose":
            match = re.fullmatch(r"(mg|мг|mcg|мкг|g|г)/(day|день|сутки|сут|d)", unit)
        else:
            match = re.fullmatch(r"(mg|мг|mcg|мкг|g|г)(?:/pack|/упаковка)?", unit)
        if not match:
            continue
        try:
            token = re.sub(r"[ \u00a0\u202f]", "", str(item.get("value", ""))).replace(",", ".")
            # Ambiguous thousands/decimal commas are not resolved automatically.
            if "," in str(item.get("value", "")) and len(str(item["value"]).split(",")[-1]) == 3:
                continue
            value = Decimal(token)
            if not value.is_finite() or value <= 0 or not item.get("evidence"):
                continue
        except (InvalidOperation, ValueError):
            continue
        unit = {"мг": "mg", "мкг": "mcg", "г": "g"}.get(match[1], match[1])
        options[key].append((value, unit, item))
    selected = {}
    for key, items in options.items():
        if len({(v, u) for v, u, _ in items}) != 1:
            continue
        value, unit, item = items[0]
        selected[key] = {"value": format(value, "f"), "dose_unit": unit,
                         "unit": unit + ("/day" if key == "daily_dose" else ""),
                         "source_record_id": item["evidence"][0]["source_record_id"],
                         "quote": item["evidence"][0]["quote"], "scope": item["scope"],
                         "status": "unverified"}
    if len({item["dose_unit"] for item in selected.values()}) > 1:
        return {}
    return selected
