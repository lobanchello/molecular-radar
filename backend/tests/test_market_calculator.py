from decimal import Decimal

from radar.market.calculator import calculate
from radar.schemas.market import MarketInputs


def inputs(**updates):
    data = dict(
        population=100,
        eligibility_share="0.5",
        access_share="0.8",
        uptake_share="0.5",
        monthly_dropout_share="0.25",
        launch_year=2028,
        launch_month=2,
        daily_dose="2",
        package_amount="10",
        dose_unit="mg",
        net_price="100.00",
        currency="RUB",
        monthly_new_patients=[10] * 12,
        parameter_evidence={},
    )
    return MarketInputs(**(data | updates))


def test_calendar_and_limit():
    r = calculate(inputs()).results
    assert (r.eligible, r.accessible, r.unique_patients) == (50, 40, 20)
    jan, feb, mar = r.months[:3]
    assert (jan.new, jan.patient_days, jan.revenue) == (0, 0, 0)
    assert (feb.new, feb.discontinued, feb.closing, feb.patient_days) == (10, 2, 8, 290)
    assert feb.packs == 58 and feb.revenue == 5800
    assert (mar.opening, mar.new, mar.discontinued, mar.closing) == (8, 10, 4, 14)
    assert sum(m.new for m in r.months) == 20
    assert all(m.new == 0 for m in r.months[3:])
    assert r.annual_revenue == sum(m.revenue for m in r.months)


def test_price_does_not_change_consumption():
    a = calculate(inputs()).results
    b = calculate(inputs(net_price="200")).results
    assert a.annual_packs == b.annual_packs
    assert b.annual_revenue == 2 * a.annual_revenue


def test_zero_access():
    r = calculate(inputs(access_share="0")).results
    assert r.unique_patients == r.annual_packs == r.annual_revenue == 0


def test_shift_launch_changes_demand():
    assert (
        calculate(inputs(launch_month=12)).results.annual_packs
        < calculate(inputs()).results.annual_packs
    )


def test_no_reentry_after_dropout():
    r = calculate(inputs(monthly_dropout_share="1")).results
    assert r.unique_patients == 20 and all(m.closing == 0 for m in r.months)
    assert all(m.new == 0 for m in r.months[3:])


def test_rounding_and_determinism():
    p = inputs(daily_dose="1", package_amount="3", net_price="0.01")
    a = calculate(p)
    b = calculate(p)
    assert a.model_dump(mode="json") == b.model_dump(mode="json")
    assert a.results.months[1].revenue == Decimal("0.97")
