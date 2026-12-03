from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, JsonValue

from .common import NonEmptyStr, Schema

Action = Literal["develop", "license", "manufacture", "monitor", "deprioritize"]
ResearchAction = Literal[
    "prioritize_research",
    "continue_research",
    "monitor",
    "deprioritize",
    "insufficient_evidence",
]
ReviewStatus = Literal["preliminary", "expert_reviewed"]
CommercialOption = Literal[
    "consider_development", "consider_licensing", "consider_manufacturing"
]
CommercialAction = Literal[
    "consider_development",
    "consider_licensing",
    "consider_manufacturing",
    "defer",
    "insufficient_data",
]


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
    checked_at: datetime | None = None


class DecisionBasis(Schema):
    rationale: NonEmptyStr
    factors: list[NonEmptyStr] = Field(default_factory=list)
    limitations: list[NonEmptyStr] = Field(default_factory=list)
    evidence_refs: list[UUID] = Field(default_factory=list)
    next_step: NonEmptyStr
    main_risk: NonEmptyStr
    reconsider_if: NonEmptyStr


class ResearchDecision(DecisionBasis):
    action: ResearchAction


class CommercialDecision(DecisionBasis):
    action: CommercialAction


class DecisionAssessment(Schema):
    research: ResearchDecision
    commercial: CommercialDecision
    snapshot_id: UUID
    cohort_id: UUID | None
    scenario_kind: Literal["low", "base", "high"] | None = None
    scenario_version: int | None = None
    rules_version: NonEmptyStr
    version: int = Field(ge=1)
    supersedes_id: UUID | None
    reason: NonEmptyStr
    author_type: Literal["rules", "expert"]
    review_status: ReviewStatus
    research_review_status: ReviewStatus | None = None
    commercial_review_status: ReviewStatus | None = None


class DecisionRevisionCreate(Schema):
    dossier_id: UUID
    expected_recommendation_id: UUID | None
    expected_cohort_id: UUID | None
    market_scenario_id: UUID | None = None
    reason: NonEmptyStr
    expert: bool = False
    prioritize_research: bool = False
    commercial_option: CommercialOption | None = None


class RecommendationRead(RecommendationCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    author: NonEmptyStr
    assessment: DecisionAssessment | None = None
    commercial_stale: bool = False


RecommendationSummary = RecommendationRead
