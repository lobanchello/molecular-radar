"""Scenario calculation from explicit ranges; never invent missing market data."""

from decimal import Decimal, InvalidOperation

from radar.market.calculator import calculate, floor
from radar.schemas.market import MarketInputs, ParameterEvidence

DIRECTIONS = {
    "population": 1,
    "eligibility_share": 1,
    "access_share": 1,
    "uptake_share": 1,
    "monthly_dropout_share": -1,
    "net_price": 1,
    "daily_dose": 1,
    "launch_year": -1,
    "launch_month": -1,
}
INTEGER = {"population", "launch_year", "launch_month"}


def annual_to_monthly_dropout(annual):
    annual = Decimal(str(annual))
    if not annual.is_finite() or not 0 <= annual <= 1:
        raise ValueError("Annual dropout must be a fraction from zero to one")
    if annual == 1:
        return Decimal(1)
    return 1 - (1 - annual) ** (Decimal(1) / 12)


def uniform_plan(inputs):
    eligible = floor(Decimal(inputs.population) * inputs.eligibility_share)
    accessible = floor(Decimal(eligible) * inputs.access_share)
    cap = floor(Decimal(accessible) * inputs.uptake_share)
    count = 13 - inputs.launch_month
    quotient, remainder = divmod(cap, count)
    return [0] * (inputs.launch_month - 1) + [
        quotient + int(i < remainder) for i in range(count)
    ]


def _bounds(evidence, base):
    raw = evidence.range
    if isinstance(raw, dict) and {"min", "max"} <= raw.keys():
        values = raw["min"], raw["max"]
    elif isinstance(raw, list) and len(raw) == 2:
        values = raw
    else:
        return Decimal(str(base)), Decimal(str(base))
    try:
        low, high = (Decimal(str(value)) for value in values)
        if (
            not low.is_finite()
            or not high.is_finite()
            or not low <= Decimal(str(base)) <= high
        ):
            raise ValueError
        return low, high
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Invalid scenario range") from exc


def with_uniform_plan(inputs):
    evidence = dict(inputs.parameter_evidence)
    original = evidence.get("monthly_new_patients") or evidence["uptake_share"]
    evidence["monthly_new_patients"] = ParameterEvidence(
        date=original.date,
        unit="patients/month",
        responsible=original.responsible,
        range="Derived from explicit population, access, uptake and launch month",
        origin="derived",
        geography="RU",
        assumption="Uniform initiation after launch; remainder assigned to earliest months; no re-entry.",
    )
    return MarketInputs.model_validate(
        {
            **inputs.model_dump(),
            "monthly_new_patients": uniform_plan(inputs),
            "parameter_evidence": evidence,
        }
    )


def build_scenarios(base):
    result = {}
    for kind in ("low", "base", "high"):
        data = base.model_dump()
        for key, direction in DIRECTIONS.items():
            value = getattr(base, key)
            bounds = _bounds(base.parameter_evidence[key], value)
            if kind != "base":
                value = bounds[int((kind == "high") == (direction > 0))]
            if key in INTEGER:
                if Decimal(value) != Decimal(value).to_integral_value():
                    raise ValueError(f"{key} must be integral")
                value = int(value)
            data[key] = value
        result[kind] = with_uniform_plan(MarketInputs.model_validate(data))
    return result


def sensitivity(base):
    """One variable at a time; illustrative +/-20%, fixed other inputs."""
    reference = calculate(base).results.annual_revenue
    result = []
    for key in (
        "population",
        "net_price",
        "access_share",
        "uptake_share",
        "daily_dose",
        "monthly_dropout_share",
    ):
        for factor in (Decimal("0.8"), Decimal("1.2")):
            value = getattr(base, key) * factor
            if key.endswith("_share"):
                value = min(Decimal(1), value)
            if key == "population":
                value = floor(value)
            changed = with_uniform_plan(
                MarketInputs.model_validate({**base.model_dump(), key: value})
            )
            revenue = calculate(changed).results.annual_revenue
            result.append(
                {
                    "parameter": key,
                    "value": str(value),
                    "annual_revenue": str(revenue),
                    "delta": str(revenue - reference),
                }
            )
    if base.launch_month < 12:
        changed = with_uniform_plan(
            MarketInputs.model_validate(
                {
                    **base.model_dump(),
                    "launch_month": base.launch_month + 1,
                }
            )
        )
        revenue = calculate(changed).results.annual_revenue
        result.append(
            {
                "parameter": "launch_month",
                "value": str(changed.launch_month),
                "annual_revenue": str(revenue),
                "delta": str(revenue - reference),
            }
        )
    return sorted(result, key=lambda item: -abs(Decimal(item["delta"])))
