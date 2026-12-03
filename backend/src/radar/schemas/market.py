from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from .common import (
    Count,
    NonEmptyStr,
    NonNegativeDecimal,
    PositiveDecimal,
    ReadSchema,
    Schema,
    Share,
    Version,
)
from .dossiers import ActorReason
from .validation import validation_rule

ScenarioKind = Literal["low", "base", "high"]
CalculationMode = Literal["forecast", "evidence"]
ParameterOrigin = Literal["legacy", "source", "user_verified", "user", "expert", "ai", "derived", "price_reference"]


class ParameterEvidence(Schema):
    source_record_id: UUID | None = None
    assumption: NonEmptyStr | None = None
    date: date
    range: JsonValue
    responsible: NonEmptyStr
    unit: NonEmptyStr
    denominator: NonEmptyStr | None = None
    origin: ParameterOrigin = "legacy"
    confirmed: bool = False
    source_date: date | None = None
    geography: NonEmptyStr | None = None
    context: NonEmptyStr | None = None
    range_basis: NonEmptyStr | None = None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if self.source_record_id is None and self.assumption is None:
            raise validation_rule("PARAMETER_BASIS")
        return self


class MarketInputs(Schema):
    mode: CalculationMode = "forecast"
    population: Count
    eligibility_share: Share
    access_share: Share
    uptake_share: Share
    monthly_dropout_share: Share
    launch_year: int = Field(ge=1, le=9999)
    launch_month: int = Field(ge=1, le=12)
    daily_dose: PositiveDecimal
    package_amount: PositiveDecimal
    dose_unit: NonEmptyStr
    net_price: NonNegativeDecimal
    currency: Literal["RUB"]
    monthly_new_patients: list[Count] = Field(min_length=12, max_length=12)
    parameter_evidence: dict[str, ParameterEvidence]


class CalculateRequest(Schema):
    dossier_id: UUID
    kind: ScenarioKind
    inputs: MarketInputs
    auto_plan: bool = False


class ScenarioPlanRequest(ActorReason):
    dossier_id: UUID
    inputs: MarketInputs


class ScenarioPatch(ActorReason):
    inputs: MarketInputs
    auto_plan: bool = False


class MonthResult(Schema):
    month: int = Field(ge=1, le=12)
    opening: Count
    new: Count
    discontinued: Count
    closing: Count
    patient_days: Count
    packs: NonNegativeDecimal
    revenue: NonNegativeDecimal


class MarketResults(Schema):
    eligible: Count
    accessible: Count
    unique_patients: Count
    months: list[MonthResult] = Field(min_length=12, max_length=12)
    annual_packs: NonNegativeDecimal
    annual_revenue: NonNegativeDecimal
    assumptions: list[str]


class CalculationResult(Schema):
    formula_version: NonEmptyStr
    results: MarketResults


class ScenarioRead(ReadSchema):
    id: UUID
    cohort_id: UUID | None = None
    dossier_id: UUID
    kind: ScenarioKind
    version: Version
    inputs: MarketInputs
    formula_version: str
    results: MarketResults
    created_at: datetime


class SensitivityResult(Schema):
    parameter: NonEmptyStr
    value: NonNegativeDecimal
    annual_revenue: NonNegativeDecimal
    delta: Decimal


class ScenarioPlanResult(Schema):
    scenarios: list[ScenarioRead]
    sensitivity: list[SensitivityResult]
    limitations: list[str]
