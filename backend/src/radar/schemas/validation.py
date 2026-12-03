"""Public validation rules. Context is limited to declared numeric parameters."""

from pydantic_core import PydanticCustomError

RULE_MESSAGES: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "DISEASE_TERM_BASIS": (
        "A verified disease term requires an evidence source.",
        ("source_url",),
        (),
    ),
    "COHORT_BASIS": ("A source or assumption is required.", ("assumption",), ()),
    "POPULATION_BASIS": (
        "A population source or assumption is required.",
        ("population_assumption",),
        (),
    ),
    "AGE_ORDER": ("Minimum age must not exceed maximum age.", ("age_min",), ()),
    "POPULATION_REQUIRED": (
        "Enter a base population before providing bounds.",
        ("population",),
        (),
    ),
    "POPULATION_BOUNDS_REQUIRED": (
        "Provide bounds for the base population.",
        ("population_min",),
        (),
    ),
    "POPULATION_MIN_ORDER": (
        "Lower range bound exceeds base population.",
        ("population_min",),
        ("lower", "base"),
    ),
    "POPULATION_MAX_ORDER": (
        "Upper range bound is below base population.",
        ("population_max",),
        (),
    ),
    "PERIOD_ORDER": ("Start date must not follow end date.", ("period_start",), ()),
    "SNAPSHOT_DATE_ORDER": (
        "Snapshot date must be on or after the end date.",
        ("as_of",),
        (),
    ),
    "SNAPSHOT_DATE_FUTURE": (
        "Snapshot date must not be in the future.",
        ("as_of",),
        (),
    ),
    "PARAMETER_BASIS": ("A source or assumption is required.", ("assumption",), ()),
    "CLAIM_QUOTE": ("A quote is required for verification.", ("excerpt",), ()),
    "CLAIM_SOURCE": (
        "A source is required for verification.",
        ("source_record_id",),
        (),
    ),
    "CLAIM_VALUE": ("A value is required for verification.", ("value",), ()),
}


def validation_rule(code: str, **parameters: int) -> PydanticCustomError:
    return PydanticCustomError(code, RULE_MESSAGES[code][0], parameters)
