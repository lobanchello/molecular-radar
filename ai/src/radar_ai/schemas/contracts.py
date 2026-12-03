from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Short = Annotated[str, Field(min_length=1, max_length=500)]
Text = Annotated[str, Field(min_length=1, max_length=12000)]
Operation = Literal[
    "relevance", "extract", "resolve", "analyze", "verify", "dossier", "recommendations"
]
ToolName = Literal[
    "search_clinical_trials",
    "get_clinical_trial",
    "search_publications",
    "get_publication",
    "search_regulatory_actions",
    "get_molecule_identifiers",
    "get_evidence",
    "search_collected_records",
    "lookup_disease_dictionary",
    "lookup_molecule_aliases",
    "convert_biomarker_units",
]


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Evidence(DTO):
    source_record_id: UUID
    text: Text
    locator: Short
    fetched_at: AwareDatetime
    published_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None


class Reference(DTO):
    source_record_id: UUID
    quote: Annotated[str, Field(min_length=1, max_length=1500)]
    locator: Short


class Usage(DTO):
    requests: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)

    @property
    def tokens(self):
        return self.input_tokens + self.output_tokens

    def plus(self, other):
        return Usage(
            **{k: getattr(self, k) + getattr(other, k) for k in type(self).model_fields}
        )


class Context(DTO):
    run_id: UUID
    attempt_id: UUID
    trace_id: UUID
    contract_version: Literal["1"] = "1"
    disease: Short
    period_start: date
    period_end: date
    as_of: date
    countries: list[Literal["US", "JP", "CN"]] = Field(
        default_factory=list, max_length=3
    )
    replay: bool = False
    allowed_tools: list[ToolName] = Field(default_factory=list, max_length=11)

    @model_validator(mode="after")
    def dates(self):
        if not self.period_start <= self.period_end <= self.as_of:
            raise ValueError("Invalid period")
        return self


class Request(DTO):
    context: Context
    evidence: list[Evidence] = Field(max_length=32)
    task: Short
    # Trusted worker supplies cumulative ledger; never sent to LLM.
    used: Usage = Field(default_factory=Usage)


class Claim(DTO):
    statement: Short
    evidence: list[Reference] = Field(min_length=1, max_length=6)
    requires_review: bool


class Event(DTO):
    candidate_name: Short
    study_external_id: Short | None
    kind: Literal[
        "protocol_published",
        "recruitment_started",
        "first_human_data",
        "target_study_started",
        "interim_results",
        "final_results",
        "suspended",
        "terminated",
        "application_submitted",
        "application_accepted",
        "approved",
        "indication_added",
        "rejected",
        "withdrawn",
        "administrative_update",
    ]
    event_date: date | None
    publication_date: date | None
    date_precision: Literal["day", "month", "year", "unknown"]
    country: Literal["US", "JP", "CN"] | None
    phase: Short | None
    signal: Literal["positive", "negative", "neutral", "unknown"]
    summary: Short
    evidence: list[Reference] = Field(min_length=1, max_length=6)
    requires_review: bool

    @model_validator(mode="after")
    def date_shape(self):
        if (self.event_date is None) != (self.date_precision == "unknown"):
            raise ValueError("Date precision mismatch")
        if (
            self.event_date
            and self.date_precision == "month"
            and self.event_date.day != 1
        ):
            raise ValueError("Month precision uses first day")
        if (
            self.event_date
            and self.date_precision == "year"
            and (self.event_date.month, self.event_date.day) != (1, 1)
        ):
            raise ValueError("Year precision uses Jan 1")
        return self


class Candidate(DTO):
    name: Short
    aliases: list[Short] = Field(max_length=12)
    role: Literal["investigational", "comparator", "background", "unknown"]
    product_type: Literal[
        "small_molecule", "biologic", "cell", "gene", "other", "unknown"
    ]
    evidence: list[Reference] = Field(min_length=1, max_length=6)


class ClinicalFact(DTO):
    candidate_name: Short
    study_external_id: Short | None
    endpoint: Short
    endpoint_type: Literal["primary", "secondary", "exploratory", "safety", "other"]
    arm: Short
    followup: Short | None
    value: Short | None
    unit: Short | None
    sample_size: int | None = Field(ge=0)
    statistics: Short | None
    evidence: list[Reference] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def unit_required(self):
        if self.value is not None and not self.unit:
            raise ValueError("Unit required")
        return self


class Result(DTO):
    limitations: list[Short] = Field(max_length=12)


class RelevanceItem(DTO):
    source_record_id: UUID
    relevance: Literal["target", "incidental", "uncertain"]
    reason: Short
    evidence: list[Reference] = Field(min_length=1, max_length=3)


class Relevance(Result):
    items: list[RelevanceItem] = Field(max_length=32)


class Extraction(Result):
    candidates: list[Candidate] = Field(max_length=12)
    events: list[Event] = Field(max_length=20)
    clinical_facts: list[ClinicalFact] = Field(max_length=20)


class ResolutionItem(DTO):
    left: Short
    right: Short
    relation: Literal["same", "different", "uncertain"]
    reason: Short
    evidence: list[Reference] = Field(min_length=1, max_length=6)


class Resolution(Result):
    proposals: list[ResolutionItem] = Field(max_length=12)


class Analysis(Result):
    claims: list[Claim] = Field(max_length=12)
    conflicts: list[Claim] = Field(max_length=8)


class VerificationItem(DTO):
    statement: Short
    verdict: Literal["supported", "contradicted", "insufficient"]
    evidence: list[Reference] = Field(max_length=6)
    reason: Short

    @model_validator(mode="after")
    def require_proof(self):
        if self.verdict != "insufficient" and not self.evidence:
            raise ValueError("Evidence required")
        return self


class Verification(Result):
    items: list[VerificationItem] = Field(max_length=12)


class Dossier(Result):
    candidate_name: Short
    clinical: list[Claim] = Field(max_length=8)
    safety: list[Claim] = Field(max_length=8)
    patents: list[Claim] = Field(max_length=8)
    technology: list[Claim] = Field(max_length=8)
    alternatives: list[Claim] = Field(max_length=8)


class Recommendation(Result):
    candidate_name: Short
    proposed_action: (
        Literal["develop", "license", "manufacture", "monitor", "deprioritize"] | None
    )
    rationale: list[Claim] = Field(max_length=8)
    assumptions: list[Short] = Field(max_length=8)
    conditions: list[Short] = Field(max_length=8)


class CandidateAnalysis(Result):
    candidate_name: Short
    clinical: list[Claim] = Field(max_length=3)
    safety: list[Claim] = Field(max_length=2)
    regulatory: list[Claim] = Field(max_length=2)
    patents: list[Claim] = Field(max_length=2)
    technology: list[Claim] = Field(max_length=2)
    alternatives: list[Claim] = Field(max_length=2)
    demand: list[Claim] = Field(max_length=2)
    proposed_action: Literal["develop", "license", "manufacture", "monitor", "deprioritize"] | None
    main_risk: Short
    conditions: list[Short] = Field(max_length=4)


SectionName = Literal["clinical", "safety", "regulatory", "patents", "technology", "alternatives", "demand"]


class SectionClaim(DTO):
    section: SectionName
    statement: Short
    evidence: list[Reference] = Field(min_length=1, max_length=2)
    requires_review: bool = True


class CandidateSection(DTO):
    candidate_name: Short
    claims: list[SectionClaim] = Field(default_factory=list, max_length=3)
    limitations: list[Short] = Field(default_factory=list, max_length=4)


class MarketObservation(DTO):
    key: Literal[
        "population", "prevalence", "incidence", "eligibility_share",
        "access_share", "uptake_share", "annual_dropout_share",
        "daily_dose", "package_amount", "net_price", "price_reference",
        "launch_year", "launch_month", "age_structure", "treatment_duration", "procurement_volume",
    ]
    value: Short
    unit: Short
    denominator: Short | None
    scope: Short
    country: Literal["RU", "US", "JP", "CN", "other", "unknown"]
    evidence: list[Reference] = Field(min_length=1, max_length=2)


class MarketEvidence(Result):
    candidate_name: Short
    observations: list[MarketObservation] = Field(max_length=8)


class EmbeddingRequest(DTO):
    context: Context
    task: Short
    evidence: list[Evidence] = Field(max_length=8)
    used: Usage = Field(default_factory=Usage)


OUTPUTS = {
    "candidate_section": CandidateSection,
    "market_evidence": MarketEvidence,
    "candidate_analysis": CandidateAnalysis,
    "relevance": Relevance,
    "extract": Extraction,
    "resolve": Resolution,
    "analyze": Analysis,
    "verify": Verification,
    "dossier": Dossier,
    "recommendations": Recommendation,
}


class ResearchRequest(DTO):
    mode: Literal["search", "agent"] | None = None
    context: Context
    task: Short
    domains: list[Short] = Field(default_factory=list, max_length=20)
    used: Usage = Field(default_factory=Usage)


class ToolCall(DTO):
    id: Short
    name: ToolName
    arguments: dict[str, str | int]


class ToolResult(DTO):
    id: Short
    status: Literal["ok", "unavailable", "denied", "no_matches"]
    evidence: list[Evidence] = Field(default_factory=list, max_length=8)
    # Only public, non-secret summary; not evidence itself.
    note: Annotated[str, Field(max_length=1000)] = ""


class StepRequest(Request):
    state: Annotated[str, Field(max_length=180000)] | None = None
    tool_results: list[ToolResult] = Field(default_factory=list, max_length=8)


class Reply(DTO):
    status: Literal["completed", "partial", "needs_tools"]
    model: str
    prompt_version: str
    usage: Usage
    result: dict | None = None
    limitations: list[str] = Field(default_factory=list)
    calls: list[ToolCall] = Field(default_factory=list)
    state: str | None = None
    # True when the result was served from the in-process cache at zero usage.
    cached: bool = False
