from copy import deepcopy
from uuid import UUID

from radar.core.exceptions.base import BusinessValidationError, ConflictError
from radar.core.exceptions.candidates import (
    CandidateNotFoundError,
    CandidateNotInRunError,
)
from radar.core.exceptions.claims import EvidenceNotInSnapshotError
from radar.core.exceptions.dossiers import (
    DossierNotFoundError,
    DossierPublishedError,
    InvalidDossierStateError,
)
from radar.core.exceptions.studies import CohortMismatchError, CohortNotFoundError
from radar.core.security.principal import CurrentUser
from radar.db.models import Claim, Cohort, Dossier
from radar.market.parameter_resolver import cohort_proposal, parameter_drafts
from radar.normalization.identifiers import canonical_text
from radar.repositories.candidates import CandidateRepository
from radar.repositories.claims import ClaimRepository
from radar.repositories.dossiers import DossierRepository
from radar.repositories.market import MarketScenarioRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.studies import StudyRepository
from radar.schemas.dossiers import (
    AlternativeRead,
    ClaimRead,
    DossierContent,
    DossierCreate,
    DossierDetail,
    DossierPatch,
    DossierRevision,
    DossierSummary,
    PatentRead,
    TargetCohortCreate,
)
from radar.schemas.studies import CohortRead

from ._common import (
    by_id,
    frozen_run,
    items,
    operation,
    page,
    paginate,
    require,
    require_valid,
    utcnow,
)
from .access import AccessService
from .frozen import project
from .recommendations import recommendation_reads
from .reviews import ReviewService


def content_value(content, path):
    value = content
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


class DossierService:
    def __init__(self, session):
        self.session = session
        self.dossiers = DossierRepository(session)
        self.claims = ClaimRepository(session)
        self.candidates = CandidateRepository(session)
        self.studies = StudyRepository(session)
        self.reviews = ReviewService(session)

    async def _read(self, row):
        # Avoid stale loaded relationships: explicitly refresh collection attributes.
        await self.session.refresh(row, attribute_names=["claims", "recommendations"])
        return DossierDetail(
            **DossierSummary.model_validate(row).model_dump(),
            content=DossierContent.model_validate(row.content),
            claims=[
                ClaimRead.model_validate(x)
                for x in sorted(row.claims, key=lambda x: x.id)
            ],
            recommendations=await recommendation_reads(
                MarketScenarioRepository(self.session), row,
                sorted(row.recommendations, key=lambda x: (x.created_at, x.id), reverse=True),
            ),
        )

    @operation
    async def get_by_id(self, dossier_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        return await self._read(
            require(await self.dossiers.get_by_id(dossier_id), DossierNotFoundError)
        )

    @operation
    async def list(
        self,
        candidate_id=None,
        disease_id=None,
        snapshot_id=None,
        status=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
        run_id=None,
    ):
        if run_id is not None:
            await AccessService(self.session).require_run_read(run_id, current_user)
        if snapshot_id is not None:
            await AccessService(self.session).require_snapshot_read(
                snapshot_id, current_user
            )
        rows, total = await self.dossiers.list(
            candidate_id=candidate_id,
            disease_id=disease_id,
            snapshot_id=snapshot_id,
            status=status,
            limit=limit,
            offset=offset,
            user_id=current_user.id,
            run_id=run_id,
        )
        return page(DossierSummary, rows, total, limit, offset)

    async def _validate_cohort(self, cohort_id, disease_id, *, run_id: UUID):
        if cohort_id is None:
            return None
        _, result = await frozen_run(self.session, run_id)
        row = CohortRead.model_validate(
            by_id(items(result, "cohorts"), cohort_id, CohortNotFoundError)
        )
        if row.disease_id != disease_id or row.kind != "russian_target":
            raise CohortMismatchError()
        return row

    def _build_content(self, run_id, result, candidate, cohort=None):
        cid = str(candidate["id"])
        studies = [
            x
            for x in items(result, "studies")
            if any(str(y["candidate_id"]) == cid for y in x["candidates"])
        ]
        ids = {str(x["id"]) for x in studies}
        patents = [
            project(PatentRead, x)
            for x in items(result, "patents")
            if cid in list(map(str, x.get("candidate_ids", [])))
        ]
        alternatives = [
            x
            for x in items(result, "alternatives")
            if cohort is not None and str(x["cohort_id"]) == str(cohort.id)
        ]
        facts = (result.get("candidate_facts") or {}).get(cid) or {}
        labels = facts.get("labels", [])
        names = {canonical_text(candidate["name"]), *(canonical_text(a["alias"]) for a in candidate.get("aliases", []))}
        observations = next(
            (v for k, v in (result.get("market_observations") or {}).items() if canonical_text(k) in names), []
        )
        shared = result.get("russia_disease_evidence") or {}
        observations = [*observations, *(item for label in labels for item in label.get("observations", [])),
                        *shared.get("observations", [])]
        draft = cohort_proposal(candidate, result) if cohort is None else None
        market = {"items": alternatives} if alternatives else {}
        if observations or draft or shared.get("assessment"):
            market.update(market_observations=observations, target_cohort_draft=draft,
                          disease_level_assessment=shared.get("assessment"),
                          parameter_drafts=parameter_drafts(observations))
        passport = {**candidate}
        if labels:
            passport["label_products"] = labels
        if facts.get("applications"):
            passport["regulatory_applications"] = facts["applications"]
        return DossierContent(
            run_id=run_id,
            passport=passport,
            target_cohort=CohortRead.model_validate(cohort).model_dump(mode="json")
            if cohort
            else None,
            clinical_evidence={
                "studies": studies,
                "safety": [x for x in items(result, "study_safety") if str(x["study_id"]) in ids],
                "results": [
                    x
                    for x in items(result, "study_results")
                    if str(x["study_id"]) in ids
                ],
            },
            comparability=None,
            russian_alternatives=market or None,
            patent_assessment={"items": patents} if patents else None,
            technology=candidate.get("technology"),
            world_context=None,
            limitations=list(result.get("limitations", []))
            + ["Missing blocks require expert evidence; absence is not zero."],
        ).model_dump(mode="json")

    @operation
    async def create(self, payload: DossierCreate, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_write(
            payload.run_id, current_user
        )
        run, result = await frozen_run(self.session, payload.run_id)
        require_valid(run.disease_id == payload.disease_id, "Run disease mismatch.")
        candidate = by_id(
            items(result, "candidates"), payload.candidate_id, CandidateNotInRunError
        )
        require(
            await self.candidates.get_for_update(payload.candidate_id),
            CandidateNotFoundError,
        )
        cohort = await self._validate_cohort(
            payload.cohort_id, payload.disease_id, run_id=payload.run_id
        )
        latest = await self.dossiers.get_latest_version(run.id, payload.candidate_id)
        row = await self.dossiers.add(
            Dossier(
                run_id=run.id,
                candidate_id=payload.candidate_id,
                disease_id=payload.disease_id,
                cohort_id=payload.cohort_id,
                snapshot_id=run.snapshot_id,
                version=latest.version + 1 if latest else 1,
                status="draft",
                content=self._build_content(payload.run_id, result, candidate, cohort),
            )
        )
        return await self._read(row)

    async def _validate_publication(self, row, content):
        await self.session.refresh(row, attribute_names=["claims"])
        verified = [c for c in row.claims if c.status == "verified"]
        require_valid(bool(verified), "Publication requires verified evidence.")
        require_valid(
            not any(c.status in {"unverified", "conflicting"} for c in row.claims),
            "Resolve unverified/conflicting claims first.",
        )
        for c in verified:
            require_valid(
                content_value(content, c.field_path) == c.value,
                "Verified claim conflicts with dossier content.",
            )
        # Conservative MVP: every populated substantive block needs a verified claim at its root or a descendant.
        for key in (
            "passport",
            "target_cohort",
            "clinical_evidence",
            "comparability",
            "russian_alternatives",
            "patent_assessment",
            "technology",
            "world_context",
        ):
            if content.get(key) is not None:
                require_valid(
                    any(
                        c.field_path == key or c.field_path.startswith(key + ".")
                        for c in verified
                    ),
                    f"Missing verified evidence for {key}.",
                )

    @operation
    async def update(
        self, dossier_id, payload: DossierPatch, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_write(
            dossier_id, current_user
        )
        row = require(
            await self.dossiers.get_for_update(dossier_id), DossierNotFoundError
        )
        if row.status == "published":
            raise DossierPublishedError()
        before = DossierSummary.model_validate(row).model_dump(mode="json")
        before["content"] = deepcopy(row.content)
        values = {}
        status = payload.status or row.status
        if payload.content is not None or payload.limitations is not None:
            content = payload.content.model_dump(mode="json") if payload.content is not None else deepcopy(row.content)
            if payload.limitations is not None:
                content["limitations"] = payload.limitations
            require_valid(
                str(content["run_id"]) == str(row.run_id), "Dossier run cannot change."
            )
            await self.session.refresh(row, attribute_names=["claims"])
            for c in row.claims:
                if c.status == "verified":
                    require_valid(
                        content_value(content, c.field_path) == c.value,
                        "Edit conflicts with verified claim.",
                    )
            if content != row.content:
                values["content"] = content
        if "cohort_id" in payload.model_fields_set:
            cohort = await self._validate_cohort(
                payload.cohort_id, row.disease_id, run_id=row.run_id
            )
            if payload.cohort_id != row.cohort_id:
                content = deepcopy(values.get("content", row.content))
                content["target_cohort"] = (
                    CohortRead.model_validate(cohort).model_dump(mode="json")
                    if cohort
                    else None
                )
                await self.session.refresh(row, attribute_names=["claims"])
                require_valid(
                    all(
                        c.status != "verified"
                        or content_value(content, c.field_path) == c.value
                        for c in row.claims
                    ),
                    "Cohort change conflicts with verified claim.",
                )
                values.update(cohort_id=payload.cohort_id, content=content)
        if values:
            require_valid(
                payload.status in {None, "draft"},
                "Edit and review/publish must be separate operations.",
            )
            values.update(status="draft", reviewed_at=None, reviewed_by=None)
        elif status != row.status:
            if (row.status, status) not in {
                ("draft", "reviewed"),
                ("reviewed", "published"),
            }:
                raise InvalidDossierStateError()
            if status == "published":
                await self._validate_publication(row, row.content)
            values.update(
                status=status, reviewed_at=utcnow(), reviewed_by=current_user.username
            )
        if values:
            row = require(
                await self.dossiers.update(dossier_id, values), DossierPublishedError
            )
            after = DossierSummary.model_validate(row).model_dump(mode="json")
            after["content"] = deepcopy(row.content)
            await self.reviews.record(
                entity_type="dossier",
                entity_id=row.id,
                dossier_id=row.id,
                operation="edit",
                actor=current_user.username,
                reason=payload.reason,
                before=before,
                after=after,
            )
        return await self._read(row)

    @operation
    async def create_target_cohort(
        self, dossier_id, payload: TargetCohortCreate, *, current_user: CurrentUser
    ) -> DossierDetail:
        await AccessService(self.session).require_dossier_write(
            dossier_id, current_user
        )
        row = require(
            await self.dossiers.get_for_update(dossier_id), DossierNotFoundError
        )
        if row.status == "published":
            raise DossierPublishedError()
        if payload.expected_cohort_id != row.cohort_id:
            raise ConflictError("Target cohort changed. Load the current dossier.")
        if payload.assessment_date > utcnow().date():
            raise BusinessValidationError(
                "Assessment date is in the future.",
                details={"fields": [{"field": ["body", "assessment_date"], "code": "ASSESSMENT_DATE_FUTURE"}]},
            )
        snapshots = SnapshotRepository(self.session)
        for record_id in {payload.source_record_id, payload.population_source_record_id} - {None}:
            if not await snapshots.contains_record(row.snapshot_id, record_id):
                raise EvidenceNotInSnapshotError()
        before = DossierSummary.model_validate(row).model_dump(mode="json")
        before["content"] = deepcopy(row.content)
        criteria = payload.model_dump(
            mode="json",
            include={
                "source_record_id", "assessment_date", "line_of_therapy", "severity", "territory",
                "inclusion", "exclusion", "population", "population_min", "population_max",
                "assumption", "population_source_record_id", "population_assumption",
            },
            exclude_unset=True,
        )
        criteria.update(
            snapshot_id=str(row.snapshot_id),
            candidate_id=str(row.candidate_id),
            responsible=current_user.username,
            status="expert_assumption" if payload.assumption else "evidence_supplied",
        )
        cohort = Cohort(
            disease_id=row.disease_id,
            kind="russian_target",
            name=payload.name,
            disease_form=payload.disease_form,
            age_min=payload.age_min,
            age_max=payload.age_max,
            prior_therapy=payload.line_of_therapy,
            criteria=criteria,
        )
        self.session.add(cohort)
        await self.session.flush()
        content = deepcopy(row.content)
        content["target_cohort"] = CohortRead.model_validate(cohort).model_dump(
            mode="json"
        )
        if row.cohort_id is not None:
            content["limitations"] = list(
                dict.fromkeys(
                    [
                        *content["limitations"],
                        "Russian cohort revised. Revalidate applicability of earlier alternative and market assessments.",
                    ]
                )
            )
        await self.session.refresh(row, attribute_names=["claims"])
        require_valid(
            all(
                claim.status != "verified"
                or content_value(content, claim.field_path) == claim.value
                for claim in row.claims
            ),
            "Cohort change conflicts with verified claim.",
        )
        row = require(
            await self.dossiers.update(
                dossier_id,
                {
                    "cohort_id": cohort.id,
                    "content": content,
                    "status": "draft",
                    "reviewed_at": None,
                    "reviewed_by": None,
                },
            ),
            DossierPublishedError,
        )
        after = DossierSummary.model_validate(row).model_dump(mode="json")
        after["content"] = deepcopy(row.content)
        await self.reviews.record(
            entity_type="dossier",
            entity_id=row.id,
            dossier_id=row.id,
            operation="edit",
            actor=current_user.username,
            reason=payload.reason,
            before=before,
            after=after,
        )
        return await self._read(row)

    @operation
    async def create_revision(
        self, dossier_id, payload: DossierRevision, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_write(
            dossier_id, current_user
        )
        old = require(await self.dossiers.get_by_id(dossier_id), DossierNotFoundError)
        require(
            await self.candidates.get_for_update(old.candidate_id),
            CandidateNotFoundError,
        )
        old = require(
            await self.dossiers.get_for_update(dossier_id), DossierNotFoundError
        )
        latest = await self.dossiers.get_latest_version(old.run_id, old.candidate_id)
        row = await self.dossiers.add(
            Dossier(
                run_id=old.run_id,
                candidate_id=old.candidate_id,
                disease_id=old.disease_id,
                cohort_id=old.cohort_id,
                snapshot_id=old.snapshot_id,
                version=latest.version + 1,
                status="draft",
                content=deepcopy(old.content),
            )
        )
        await self.session.refresh(old, attribute_names=["claims"])
        for claim in old.claims:
            data = ClaimRead.model_validate(claim).model_dump(
                exclude={"id", "dossier_id"}
            )
            await self.claims.add(Claim(dossier_id=row.id, **data))
        await self.reviews.record(
            entity_type="dossier",
            entity_id=row.id,
            dossier_id=row.id,
            operation="edit",
            actor=current_user.username,
            reason=payload.reason,
            before={"revision_of": str(old.id)},
            after={"version": row.version},
        )
        return await self._read(row)

    @operation
    async def list_revisions(self, dossier_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        row = require(await self.dossiers.get_by_id(dossier_id), DossierNotFoundError)
        return [
            DossierSummary.model_validate(x)
            for x in await self.dossiers.list_versions(row.run_id, row.candidate_id)
        ]

    async def review(self, dossier_id, reason, *, current_user: CurrentUser):
        return await self.update(
            dossier_id,
            DossierPatch(status="reviewed", reason=reason),
            current_user=current_user,
        )

    async def publish(self, dossier_id, reason, *, current_user: CurrentUser):
        return await self.update(
            dossier_id,
            DossierPatch(status="published", reason=reason),
            current_user=current_user,
        )

    @operation
    async def list_patents(
        self, candidate_id, run_id, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        return paginate(
            PatentRead,
            TargetCohortCreate,
            [
                project(PatentRead, x)
                for x in items(r, "patents")
                if str(candidate_id) in list(map(str, x.get("candidate_ids", [])))
            ],
            limit,
            offset,
        )

    @operation
    async def list_alternatives(
        self, dossier_id, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        row = require(await self.dossiers.get_by_id(dossier_id), DossierNotFoundError)
        _, r = await frozen_run(self.session, UUID(row.content["run_id"]))
        return paginate(
            AlternativeRead,
            [
                project(AlternativeRead, x)
                for x in items(r, "alternatives")
                if row.cohort_id is not None
                and str(x["cohort_id"]) == str(row.cohort_id)
            ],
            limit,
            offset,
        )
