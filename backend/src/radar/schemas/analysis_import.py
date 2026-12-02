from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from radar.schemas.common import NonEmptyStr, Schema
from radar.schemas.dossiers import ClaimCreate, DossierDetail
from radar.schemas.market import MarketInputs, ScenarioKind, ScenarioRead
from radar.schemas.recommendations import RecommendationRead


class DecisionInput(Schema):
    clinical: Literal["positive_confirmed", "negative", "uncertain", "unknown"]
    rights: Literal["manufacturing_possible", "licensing_possible", "development_possible", "restricted", "unknown"]
    technology: Literal["feasible", "requires_transfer", "infeasible", "unknown"]
    demand: Literal["supported", "uncertain", "unknown"]
    clinical_basis: NonEmptyStr
    russian_demand: JsonValue = None
    legal_basis: JsonValue = None
    technology_basis: JsonValue = None
    evidence_refs: list[UUID] = Field(default_factory=list, max_length=100)
    main_risk: NonEmptyStr
    reconsider_if: NonEmptyStr


class AnalysisImport(Schema):
    request_id: UUID
    candidate_id: UUID
    cohort_id: UUID | None = None
    claims: list[ClaimCreate] = Field(default_factory=list,max_length=150)
    scenarios: dict[ScenarioKind,MarketInputs] = Field(default_factory=dict)
    decision: DecisionInput | None = None
    reason: NonEmptyStr

    @model_validator(mode="after")
    def validate_batch(self):
        if self.scenarios and (set(self.scenarios)!={"low","base","high"} or self.cohort_id is None):
            raise ValueError("All three scenarios and a Russian target cohort are required")
        if any((c.field_path == "world_context" or c.field_path.startswith("world_context.analysis_import")) for c in self.claims):
            raise ValueError("Reserved metadata path")
        return self


class AnalysisImportResult(Schema):
    dossier: DossierDetail
    scenarios: list[ScenarioRead]
    recommendation: RecommendationRead | None = None
    missing: list[str]
    replayed: bool = False
