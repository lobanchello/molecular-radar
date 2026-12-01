from uuid import NAMESPACE_URL, uuid5

from radar.core.exceptions.auth import ForbiddenError
from radar.core.exceptions.base import NotFoundError
from radar.core.exceptions.reviews import (
    DuplicateResolutionConflictError,
    InvalidDuplicateResolutionError,
)
from radar.core.exceptions.runs import RunNotFoundError
from radar.core.security.principal import CurrentUser
from radar.db.models import ReviewHistory
from radar.repositories.reviews import ReviewRepository
from radar.repositories.runs import RunRepository
from radar.schemas.reviews import DuplicateProposal, DuplicateResolution, ReviewEntry

from ._common import (
    frozen_run,
    items,
    operation,
    page,
    paginate,
    require,
    require_valid,
)
from .access import AccessService


class ReviewService:
    def __init__(self, session):
        self.session = session
        self.reviews = ReviewRepository(session)
        self.runs = RunRepository(session)

    @operation
    async def record(
        self,
        *,
        entity_type,
        entity_id,
        operation,
        actor,
        reason,
        dossier_id=None,
        before=None,
        after=None,
    ):
        require_valid(
            bool(actor.strip()) and bool(reason.strip()),
            "Actor and reason are required.",
        )
        require_valid(
            operation in {"edit", "verify", "merge", "unmerge", "reject"},
            "Invalid review operation.",
        )
        return ReviewEntry.model_validate(
            await self.reviews.add(
                ReviewHistory(
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation=operation,
                    actor=actor,
                    reason=reason,
                    dossier_id=dossier_id,
                    before=before,
                    after=after,
                )
            )
        )

    @operation
    async def get_by_id(self, review_id, *, current_user: CurrentUser):
        row = require(await self.reviews.get_by_id(review_id), NotFoundError)
        if row.dossier_id is None:
            raise ForbiddenError()
        await AccessService(self.session).require_dossier_read(
            row.dossier_id, current_user
        )
        return ReviewEntry.model_validate(row)

    @operation
    async def list(
        self,
        dossier_id=None,
        entity_type=None,
        entity_id=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        if dossier_id is not None:
            await AccessService(self.session).require_dossier_read(
                dossier_id, current_user
            )
        rows, total = await self.reviews.list(
            dossier_id=dossier_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
            offset=offset,
            user_id=current_user.id,
        )
        return page(ReviewEntry, rows, total, limit, offset)

    @operation
    async def list_by_entity(
        self, entity_type, entity_id, *, current_user: CurrentUser
    ):
        rows = await self.reviews.list_by_entity(entity_type, entity_id)
        visible = []
        for row in rows:
            if row.dossier_id is None:
                continue
            try:
                await AccessService(self.session).require_dossier_read(
                    row.dossier_id, current_user
                )
            except ForbiddenError:
                continue
            visible.append(ReviewEntry.model_validate(row))
        return visible

    @operation
    async def list_by_dossier(self, dossier_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        return [
            ReviewEntry.model_validate(x)
            for x in await self.reviews.list_by_dossier(dossier_id)
        ]

    def _proposal_uuid(self, run_id, proposal_id):
        return uuid5(NAMESPACE_URL, f"radar:{run_id}:{proposal_id}")

    @operation
    async def list_duplicate_proposals(
        self, run_id, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, result = await frozen_run(self.session, run_id)
        rows = []
        for p in items(result, "duplicate_proposals"):
            history = await self.reviews.list_by_entity(
                "duplicate_proposal", self._proposal_uuid(run_id, p["proposal_id"])
            )
            ordered = sorted(history, key=lambda x: (x.created_at, x.id))
            status = (
                ordered[-1].after.get("status", "pending") if ordered else "pending"
            )
            rows.append({**p, "run_id": str(run_id), "status": status})
        return paginate(
            DuplicateProposal,
            sorted(rows, key=lambda x: x["proposal_id"]),
            limit,
            offset,
        )

    @operation
    async def resolve_duplicate(
        self, payload: DuplicateResolution, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_run_write(
            payload.run_id, current_user
        )
        if payload.decision != "reject":
            raise InvalidDuplicateResolutionError(
                "Reversible merge/unmerge is not implemented in MVP."
            )
        row = require(await self.runs.get_by_id(payload.run_id), RunNotFoundError)
        await self.session.refresh(row, with_for_update=True)
        _, result = await frozen_run(self.session, payload.run_id)
        proposal = next(
            (
                x
                for x in items(result, "duplicate_proposals")
                if x["proposal_id"] == payload.proposal_id
            ),
            None,
        )
        if proposal is None:
            raise InvalidDuplicateResolutionError("Unknown proposal.")
        entity_id = self._proposal_uuid(payload.run_id, payload.proposal_id)
        if await self.reviews.list_by_entity("duplicate_proposal", entity_id):
            raise DuplicateResolutionConflictError()
        return await self.record(
            entity_type="duplicate_proposal",
            entity_id=entity_id,
            operation="reject",
            actor=current_user.username,
            reason=payload.reason,
            before={**proposal, "status": "pending"},
            after={**proposal, "status": "rejected"},
        )

    async def revert_merge(self, *args, **kwargs):
        raise InvalidDuplicateResolutionError(
            "Reversible merge/unmerge is not implemented in MVP."
        )
