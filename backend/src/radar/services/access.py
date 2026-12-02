"""Object authorization; no administrator bypass of private reports."""

import logging

from sqlalchemy import select

from radar.core.exceptions.auth import ForbiddenError
from radar.core.exceptions.base import BusinessValidationError, NotFoundError
from radar.core.security.principal import CurrentUser
from radar.db.models import (
    Claim,
    Dossier,
    MarketScenario,
    Recommendation,
    Run,
    RunPermission,
    Snapshot,
    SourceRecord,
)
from radar.repositories.access_scope import readable_record_ids, readable_snapshot_ids
from radar.repositories.permissions import PermissionRepository
from radar.repositories.users import UserRepository
from radar.schemas.permissions import PermissionRead

from ._common import operation

logger = logging.getLogger(__name__)


def hide_resource(user: CurrentUser, resource: str, reason: str):
    logger.info(
        "access_denied user_id=%s resource=%s reason=%s", user.id, resource, reason
    )
    raise NotFoundError()


def require_admin(user: CurrentUser):
    if user.role != "admin":
        hide_resource(user, "admin_route", "role")


def require_researcher(user: CurrentUser):
    if user.role not in {"researcher", "admin"}:
        raise ForbiddenError()


class AccessService:
    def __init__(self, session):
        self.session = session
        self.permissions = PermissionRepository(session)
        self.users = UserRepository(session)

    async def require_run_read(self, run_id, user: CurrentUser):
        # Read-only grants never imply authority to mutate or delegate.
        run = await self.session.get(Run, run_id)
        if run is None:
            raise NotFoundError()
        if (
            run.owner_id != user.id
            and await self.session.get(RunPermission, (run_id, user.id)) is None
        ):
            hide_resource(user, "run", "not_shared")
        return run

    async def require_run_owner(self, run_id, user: CurrentUser):
        run = await self.require_run_read(run_id, user)
        if run.owner_id != user.id:
            logger.info(
                "access_denied user_id=%s resource=run reason=read_only", user.id
            )
            raise ForbiddenError()
        return run

    async def require_run_write(self, run_id, user: CurrentUser):
        run = await self.require_run_owner(run_id, user)
        require_researcher(user)
        return run

    async def require_dossier_read(self, dossier_id, user: CurrentUser):
        dossier = await self.session.get(Dossier, dossier_id)
        if dossier is None:
            raise NotFoundError()
        await self.require_run_read(dossier.run_id, user)
        return dossier

    async def require_dossier_write(self, dossier_id, user: CurrentUser):
        dossier = await self.session.get(Dossier, dossier_id)
        if dossier is None:
            raise NotFoundError()
        await self.require_run_write(dossier.run_id, user)
        return dossier

    async def require_child(self, model, entity_id, user: CurrentUser, *, write=False):
        row = await self.session.get(model, entity_id)
        if row is None:
            raise NotFoundError()
        guard = self.require_dossier_write if write else self.require_dossier_read
        await guard(row.dossier_id, user)
        return row

    async def require_claim_read(self, claim_id, user):
        return await self.require_child(Claim, claim_id, user)

    async def require_claim_write(self, claim_id, user):
        return await self.require_child(Claim, claim_id, user, write=True)

    async def require_scenario_read(self, scenario_id, user):
        return await self.require_child(MarketScenario, scenario_id, user)

    async def require_scenario_write(self, scenario_id, user):
        return await self.require_child(MarketScenario, scenario_id, user, write=True)

    async def require_recommendation_read(self, recommendation_id, user):
        return await self.require_child(Recommendation, recommendation_id, user)

    async def require_snapshot_read(
        self, snapshot_id, user: CurrentUser, *, owned=False
    ):
        if await self.session.get(Snapshot, snapshot_id) is None:
            raise NotFoundError()
        stmt = select(Snapshot.id).where(
            Snapshot.id == snapshot_id,
            Snapshot.id.in_(readable_snapshot_ids(user.id, owned=owned)),
        )
        if await self.session.scalar(stmt) is None:
            hide_resource(user, "snapshot", "not_in_scope")

    async def require_record_read(self, record_id, user: CurrentUser):
        if await self.session.get(SourceRecord, record_id) is None:
            raise NotFoundError()
        if (
            await self.session.scalar(
                select(SourceRecord.id).where(
                    SourceRecord.id == record_id,
                    SourceRecord.id.in_(readable_record_ids(user.id)),
                )
            )
            is None
        ):
            hide_resource(user, "source_record", "not_in_scope")

    async def require_export(self, payload, user: CurrentUser):
        if payload.resource_type == "run":
            await self.require_run_read(payload.resource_id, user)
        elif payload.resource_type == "dossier":
            await self.require_dossier_read(payload.resource_id, user)
        elif payload.resource_type == "market_scenario":
            await self.require_scenario_read(payload.resource_id, user)
        else:
            raise ForbiddenError()

    @operation
    async def list_permissions(self, run_id, current_user: CurrentUser):
        await self.require_run_owner(run_id, current_user)
        return [
            PermissionRead(
                run_id=row.run_id,
                user_id=row.user_id,
                username=username,
                granted_at=row.granted_at,
            )
            for row, username in await self.permissions.list_for_run(run_id)
        ]

    @operation
    async def grant(self, run_id, username, current_user: CurrentUser):
        await self.require_run_owner(run_id, current_user)
        await self.session.scalar(
            select(Run.id).where(Run.id == run_id).with_for_update()
        )
        user = await self.users.get_by_username(username)
        if user is None or not user.is_active:
            raise NotFoundError()
        if user.id == current_user.id:
            raise BusinessValidationError("Owner already has access.")
        row = await self.permissions.grant(run_id, user.id)
        return PermissionRead(
            run_id=row.run_id,
            user_id=row.user_id,
            username=user.username,
            granted_at=row.granted_at,
        )

    @operation
    async def revoke(self, run_id, user_id, current_user: CurrentUser):
        await self.require_run_owner(run_id, current_user)
        await self.session.scalar(
            select(Run.id).where(Run.id == run_id).with_for_update()
        )
        if user_id == current_user.id:
            raise BusinessValidationError("Cannot revoke ownership.")
        await self.permissions.revoke(run_id, user_id)
