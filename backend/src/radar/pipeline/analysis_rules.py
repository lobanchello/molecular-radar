"""Explainable conditional recommendations and a non-ranking comparability matrix."""

from itertools import combinations

RULES_VERSION = "conditional-rules-1"


def comparability(studies):
    fields = ("population", "control", "background_therapy", "endpoint", "followup")
    rows = []
    for study in studies:
        d = study.get("design") or {}
        outcomes = d.get("registry_outcomes") or {}
        primary = outcomes.get("primaryOutcomes", [])
        arms = d.get("registry_arms", [])
        rows.append(
            {
                "study_id": str(study["id"]),
                "identifiers": [x["external_id"] for x in study["identifiers"]],
                "population": (d.get("registry_eligibility") or {}).get(
                    "eligibilityCriteria"
                ),
                "control": [a.get("type") for a in arms] or None,
                "background_therapy": None,  # no inference from experimental arms
                "endpoint": [x.get("measure") for x in primary] or None,
                "followup": [x.get("timeFrame") for x in primary] or None,
            }
        )
    pairs = []
    for a, b in combinations(rows, 2):
        diffs = {
            k: "missing"
            if a[k] in (None, [], "") or b[k] in (None, [], "")
            else "different"
            if a[k] != b[k]
            else "same_reported"
            for k in fields
        }
        pairs.append(
            {
                "left_id": a["study_id"],
                "right_id": b["study_id"],
                "fields": diffs,
                "direct_comparison": "not_established",
            }
        )
    return {
        "studies": rows,
        "pairs": pairs,
        "expert_conclusion": None,
        "status": "unverified",
        "limitations": [
            "Exact reported fields are not proof of clinical comparability. Expert review is mandatory; no numerical ranking."
        ],
    }


def recommend(*, clinical, rights, technology, demand):
    """Draft decision rules; manager must approve final action. Never claim freedom to operate."""
    if clinical == "negative":
        return (
            "deprioritize",
            "Negative relevant clinical result; reassess only if new credible evidence changes the conclusion.",
        )
    if clinical != "positive_confirmed":
        return (
            "monitor",
            "Confirm clinical relevance and controlled evidence before a product decision.",
        )
    if demand != "supported":
        return (
            "monitor",
            "Russian target population, access and commercial assumptions require confirmation.",
        )
    if rights == "manufacturing_possible" and technology == "feasible":
        return (
            "manufacture",
            "Investigate manufacturing; legal due diligence and technology transfer remain conditions.",
        )
    if rights == "licensing_possible" and technology in {
        "feasible",
        "requires_transfer",
    }:
        return (
            "license",
            "Investigate licensing and territorial rights; confirm partner and technology transfer.",
        )
    if rights == "development_possible" and technology == "feasible":
        return (
            "develop",
            "Investigate own development subject to IP, preclinical and clinical feasibility.",
        )
    return (
        "monitor",
        "Legal status or technology is not established; investigate production first, then licensing.",
    )


def demo_arithmetic():
    # Educational slide, separate from the monthly model and any real market assumptions.
    from decimal import Decimal

    patients = int(1000 * Decimal("0.60") * Decimal("0.20"))
    return {
        "patients": patients,
        "packs": patients * 6,
        "revenue": patients * 6 * 40000,
    }
