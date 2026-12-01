from radar.core.exceptions.base import ServiceUnavailableError
from radar.core.exceptions.claims import EvidenceNotInSnapshotError
from radar.core.exceptions.dossiers import DossierNotFoundError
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
from radar.schemas.recommendations import RecommendationCreate, RecommendationRead

from ._common import mixed_dump, operation, page, require, require_valid
from .access import AccessService


class RecommendationService:
    def __init__(self, session):
        self.session = session
        self.recommendations = RecommendationRepository(session)
        self.dossiers = DossierRepository(session)
        self.market = MarketScenarioRepository(session)
        self.snapshots = SnapshotRepository(session)

    async def _validate_scenario(self, dossier, scenario_id):
        if scenario_id is not None:
            row = require(
                await self.market.get_by_id(scenario_id), ScenarioNotFoundError
            )
            if row.dossier_id != dossier.id:
                raise ScenarioDossierMismatchError()

    async def _collect_evidence(self, dossier, refs):
        for rid in refs:
            if not await self.snapshots.contains_record(dossier.snapshot_id, rid):
                raise EvidenceNotInSnapshotError()

    @operation
    async def create(self, payload: RecommendationCreate, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_write(
            payload.dossier_id, current_user
        )
        dossier = require(
            await self.dossiers.get_by_id(payload.dossier_id), DossierNotFoundError
        )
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
                    **mixed_dump(payload, ("rationale",)), author=current_user.username
                )
            )
        )

    @operation
    async def get_by_id(self, recommendation_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_recommendation_read(
            recommendation_id, current_user
        )
        return RecommendationRead.model_validate(
            require(
                await self.recommendations.get_by_id(recommendation_id),
                RecommendationNotFoundError,
            )
        )

    @operation
    async def list(
        self, dossier_id, action=None, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        rows, total = await self.recommendations.list_by_dossier(
            dossier_id=dossier_id, action=action, limit=limit, offset=offset
        )
        return page(RecommendationRead, rows, total, limit, offset)

    async def generate(self, *args, **kwargs):
        raise ServiceUnavailableError(
            "Automatic recommendations require approved criteria; use expert create()."
        )
