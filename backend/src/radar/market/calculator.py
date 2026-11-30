"""Deterministic annual model: calendar year of launch, daily therapy only."""

from calendar import monthrange
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

from radar.schemas.market import (
    CalculationResult,
    MarketInputs,
    MarketResults,
    MonthResult,
)

FORMULA_VERSION = "daily-v1.0-monthly-half-up"


def floor(value):
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def calculate(inputs: MarketInputs) -> CalculationResult:
    with localcontext() as ctx:
        ctx.prec = 50
        p = inputs
        eligible = floor(Decimal(p.population) * p.eligibility_share)
        accessible = floor(Decimal(eligible) * p.access_share)
        cap = floor(Decimal(accessible) * p.uptake_share)
        opening = unique = 0
        months = []
        assumptions = [
            "Calendar year of launch; zero treated patients at January start.",
            "Daily treatment only; new patients start on first day; dropout at month end; no re-entry.",
            "Fractional package equivalents; monthly revenue rounded HALF_UP to kopecks, annual revenue sums months.",
        ]
        for month, plan in enumerate(p.monthly_new_patients, 1):
            new = min(plan, cap - unique) if month >= p.launch_month else 0
            if month >= p.launch_month and new < plan:
                assumptions.append(
                    f"Month {month}: new patients capped by annual unique-patient limit."
                )
            if month < p.launch_month and plan:
                assumptions.append(f"Month {month}: pre-launch plan ignored.")
            unique += new
            discontinued = floor(Decimal(opening + new) * p.monthly_dropout_share)
            closing = opening + new - discontinued
            days = (opening + new) * monthrange(p.launch_year, month)[1]
            packs = Decimal(days) * p.daily_dose / p.package_amount
            revenue = (packs * p.net_price).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            months.append(
                MonthResult(
                    month=month,
                    opening=opening,
                    new=new,
                    discontinued=discontinued,
                    closing=closing,
                    patient_days=days,
                    packs=packs,
                    revenue=revenue,
                )
            )
            opening = closing
        return CalculationResult(
            formula_version=FORMULA_VERSION,
            results=MarketResults(
                eligible=eligible,
                accessible=accessible,
                unique_patients=unique,
                months=months,
                annual_packs=sum((m.packs for m in months), Decimal(0)),
                annual_revenue=sum((m.revenue for m in months), Decimal(0)),
                assumptions=assumptions,
            ),
        )
