from radar.core.exceptions.base import (
    BusinessValidationError,
    ServiceUnavailableError,
    VersionConflictError,
)
from radar.core.exceptions.claims import EvidenceNotInSnapshotError
from radar.core.exceptions.dossiers import DossierNotFoundError, DossierPublishedError
from radar.core.exceptions.market import ScenarioNotFoundError
from radar.core.exceptions.recommendations import (
    RecommendationNotFoundError,
    ScenarioDossierMismatchError,
)
from radar.core.security.principal import CurrentUser
from radar.db.models import Recommendation
from radar.repositories.dossiers import DossierRepository
from radar.repositories.market import MarketScenarioRepository
from radar.repositories.recommendations import RecommendationRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.recommendations import (
    DecisionAssessment,
    DecisionRevisionCreate,
    RecommendationCreate,
    RecommendationRationale,
    RecommendationRead,
)

from ._common import frozen_run, mixed_dump, operation, require, require_valid, utcnow
from .access import AccessService
from .decision_rules import (
    COMMERCIAL_BASIS,
    COMMERCIAL_FACTORS,
    RESEARCH_CONTEXT,
    RESEARCH_OUTCOME,
    RULES_VERSION,
    active_evidence,
    commercial_decision,
    commercial_stale,
    research_decision,
)

from .preliminary_decisions import preliminary_commercial, preliminary_research

COMPATIBLE_ACTION = {
    "consider_development": "develop",
    "consider_licensing": "license",
    "consider_manufacturing": "manufacture",
}


async def recommendation_reads(market, dossier, rows):
    latest = (
        await market.latest_by_kind(dossier.id)
        if any(row.assessment for row in rows)
        else {}
    )
    current = {
        kind: scenario.id
        for kind, scenario in latest.items()
        if scenario.cohort_id and scenario.cohort_id == dossier.cohort_id
    }
    result = []
    for row in rows:
        rec = RecommendationRead.model_validate(row)
        rec.commercial_stale = commercial_stale(
            rec.assessment,
            rec.market_scenario_id,
            dossier.cohort_id,
            current,
        )
        result.append(rec)
    return result


class RecommendationService:
    def __init__(self, session):
        self.session = session
        self.recommendations = RecommendationRepository(session)
        self.dossiers = DossierRepository(session)
        self.market = MarketScenarioRepository(session)
        self.snapshots = SnapshotRepository(session)

    async def _writable_dossier(self, dossier_id, user):
        await AccessService(self.session).require_dossier_write(dossier_id, user)
        dossier = require(
            await self.dossiers.get_for_update(dossier_id), DossierNotFoundError
        )
        if dossier.status == "published":
            raise DossierPublishedError()
        return dossier

    async def _validate_scenario(self, dossier, scenario_id):
        if scenario_id is None:
            return None
        row = require(await self.market.get_by_id(scenario_id), ScenarioNotFoundError)
        if row.dossier_id != dossier.id:
            raise ScenarioDossierMismatchError()
        return row

    async def _collect_evidence(self, dossier, refs):
        for rid in refs:
            if not await self.snapshots.contains_record(dossier.snapshot_id, rid):
                raise EvidenceNotInSnapshotError()

    async def _decision_claims(self, dossier):
        relevant = {
            RESEARCH_OUTCOME,
            RESEARCH_CONTEXT,
            COMMERCIAL_BASIS,
            *COMMERCIAL_FACTORS,
        }
        claims = [claim for claim in dossier.claims if claim.field_path in relevant]
        references = {
            claim.source_record_id
            for claim in claims
            if claim.source_record_id and claim.status == "verified"
        }
        records = {
            record.id: record
            for record in await SourceRecordRepository(self.session).get_by_ids(
                list(references)
            )
        }
        return [
            claim
            for claim in claims
            if claim.status != "verified"
            or (
                (record := records.get(claim.source_record_id))
                and claim.excerpt
                and claim.excerpt in record.content
            )
        ]

    @operation
    async def create(self, payload: RecommendationCreate, *, current_user: CurrentUser):
        dossier = await self._writable_dossier(payload.dossier_id, current_user)
        await self._validate_scenario(dossier, payload.market_scenario_id)
        await self._collect_evidence(dossier, payload.rationale.evidence_refs)
        if not payload.conditional:
            require_valid(
                bool(payload.rationale.legal) and bool(payload.rationale.evidence_refs),
                "Unconditional recommendation requires legal evidence.",
            )
        return RecommendationRead.model_validate(
            await self.recommendations.add(
                Recommendation(
                    **mixed_dump(payload, ("rationale",), exclude={"checked_at"}),
                    author=current_user.username,
                )
            )
        )

    @operation
    async def revise(
        self, payload: DecisionRevisionCreate, *, current_user: CurrentUser
    ):
        dossier = await self._writable_dossier(payload.dossier_id, current_user)
        latest = await self.recommendations.latest_assessment(dossier.id)
        if (latest.id if latest else None) != payload.expected_recommendation_id:
            raise VersionConflictError(code="DECISION_VERSION_CONFLICT")
        if dossier.cohort_id != payload.expected_cohort_id:
            raise VersionConflictError(code="DECISION_COHORT_CONFLICT")
        scenario = await self._validate_scenario(dossier, payload.market_scenario_id)
        latest_scenarios = await self.market.latest_by_kind(dossier.id)
        current_scenarios = {
            kind: row
            for kind, row in latest_scenarios.items()
            if row.cohort_id and row.cohort_id == dossier.cohort_id
        }
        if scenario and (
            scenario.kind not in current_scenarios
            or current_scenarios[scenario.kind].id != scenario.id
        ):
            raise VersionConflictError(code="DECISION_SCENARIO_CONFLICT")
        if scenario is None and current_scenarios:
            raise VersionConflictError(code="DECISION_SCENARIO_REQUIRED")
        require_valid(
            payload.expert
            or not (payload.commercial_option or payload.prioritize_research),
            "Expert review is required to select a decision.",
        )
        await self.session.refresh(dossier, attribute_names=["claims"])
        previous = (
            DecisionAssessment.model_validate(latest.assessment) if latest else None
        )
        keep_priority = bool(
            not payload.expert
            and previous
            and previous.research.action == "prioritize_research"
        )
        active_refs = active_evidence(dossier)
        claims = await self._decision_claims(dossier)
        _, frozen = await frozen_run(self.session, dossier.run_id)
        possible_refs = {
            str(r["id"]) for e in frozen.get("events", [])
            for r in e.get("evidence", []) if r.get("id")
        } | {
            str(r["source_record_id"]) for r in frozen.get("study_results", [])
            if r.get("source_record_id")
        } | {
            str(o["source_record_id"]) for s in frozen.get("studies", [])
            for o in (s.get("design") or {}).get("status_observations", [])
            if o.get("source_record_id")
        }
        from uuid import UUID

        allowed = [
            ref for ref in possible_refs
            if await self.snapshots.contains_record(dossier.snapshot_id, UUID(ref))
        ]
        preliminary = preliminary_research(dossier, frozen, allowed)
        research = research_decision(
            claims, active_refs, prioritize=payload.prioritize_research or keep_priority,
            preliminary=preliminary,
        )
        commercial = preliminary_commercial(
            commercial_decision(claims, research, scenario, option=payload.commercial_option),
            research,
        )
        for rejected, path in (
            (
                payload.prioritize_research
                and research.action != "prioritize_research",
                "prioritize_research",
            ),
            (
                payload.commercial_option
                and commercial.action != payload.commercial_option,
                "commercial_option",
            ),
        ):
            if rejected:
                raise BusinessValidationError(
                    "The selected option requires verified evidence.",
                    details={
                        "fields": [
                            {"field": ["body", path], "code": "DECISION_BASIS_REQUIRED"}
                        ]
                    },
                )
        refs = sorted(set(research.evidence_refs + commercial.evidence_refs), key=str)
        await self._collect_evidence(dossier, refs)
        review_status = "expert_reviewed" if payload.expert else "preliminary"
        research_review_status = (
            "preliminary" if preliminary is not None and research == preliminary else review_status
        )
        if not payload.expert and previous and research == previous.research:
            research_review_status = (
                previous.research_review_status or previous.review_status
            )
        assessment = DecisionAssessment(
            research=research,
            commercial=commercial,
            snapshot_id=dossier.snapshot_id,
            cohort_id=dossier.cohort_id,
            scenario_kind=scenario.kind if scenario else None,
            scenario_version=scenario.version if scenario else None,
            rules_version=RULES_VERSION,
            version=latest.assessment["version"] + 1 if latest else 1,
            supersedes_id=latest.id if latest else None,
            reason=payload.reason,
            author_type="expert" if payload.expert else "rules",
            review_status=review_status,
            research_review_status=research_review_status,
            commercial_review_status=review_status,
        )
        row = await self.recommendations.add(
            Recommendation(
                dossier_id=dossier.id,
                market_scenario_id=scenario.id if scenario else None,
                assessment=assessment.model_dump(mode="json"),
                action=COMPATIBLE_ACTION.get(commercial.action, "monitor"),
                rationale=RecommendationRationale(
                    clinical=research.rationale,
                    russian_demand=commercial.rationale,
                    legal=None,
                    technology=None,
                    evidence_refs=refs,
                ).model_dump(mode="json"),
                conditional=True,
                main_risk=commercial.main_risk,
                reconsider_if=commercial.reconsider_if,
                author=current_user.username,
                checked_at=utcnow() if payload.expert else None,
            )
        )
        return RecommendationRead.model_validate(row)

    @operation
    async def get_by_id(self, recommendation_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_recommendation_read(
            recommendation_id, current_user
        )
        row = require(
            await self.recommendations.get_by_id(recommendation_id),
            RecommendationNotFoundError,
        )
        dossier = require(
            await self.dossiers.get_by_id(row.dossier_id), DossierNotFoundError
        )
        return (await recommendation_reads(self.market, dossier, [row]))[0]

    @operation
    async def list(
        self, dossier_id, action=None, limit=20, offset=0, *, current_user: CurrentUser
    ):
        dossier = await AccessService(self.session).require_dossier_read(
            dossier_id, current_user
        )
        rows, total = await self.recommendations.list_by_dossier(
            dossier_id=dossier_id, action=action, limit=limit, offset=offset
        )
        return {
            "items": await recommendation_reads(self.market, dossier, rows),
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    async def generate(self, *args, **kwargs):
        raise ServiceUnavailableError(
            "Automatic recommendations require approved criteria; use expert create()."
        )
