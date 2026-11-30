from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, JsonValue

from .common import NonEmptyStr, Schema

Action = Literal["develop", "license", "manufacture", "monitor", "deprioritize"]


class RecommendationRationale(Schema):
    clinical: JsonValue
    russian_demand: JsonValue
    legal: JsonValue
    technology: JsonValue
    evidence_refs: list[UUID]


class RecommendationCreate(Schema):
    dossier_id: UUID
    market_scenario_id: UUID | None = None
    action: Action
    rationale: RecommendationRationale
    main_risk: NonEmptyStr
    reconsider_if: NonEmptyStr
    conditional: bool = True
    author: NonEmptyStr
    checked_at: datetime | None = None


class RecommendationRead(RecommendationCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime


RecommendationSummary = RecommendationRead
