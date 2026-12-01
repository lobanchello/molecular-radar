from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from radar.db.models import RunPermission, User


class PermissionRepository:
    def __init__(self, session):
        self.session = session

    async def list_for_run(self, run_id: UUID):
        stmt = (
            select(RunPermission, User.username)
            .join(User, RunPermission.user_id == User.id)
            .where(RunPermission.run_id == run_id)
            .order_by(User.username, User.id)
        )
        return (await self.session.execute(stmt)).all()

    async def grant(self, run_id: UUID, user_id: UUID):
        stmt = (
            insert(RunPermission)
            .values(run_id=run_id, user_id=user_id)
            .on_conflict_do_nothing(
                index_elements=[RunPermission.run_id, RunPermission.user_id]
            )
            .returning(RunPermission)
        )
        row = (await self.session.scalars(stmt)).one_or_none()
        if row is None:
            row = await self.session.get(RunPermission, (run_id, user_id))
        return row

    async def revoke(self, run_id: UUID, user_id: UUID):
        await self.session.execute(
            delete(RunPermission).where(
                RunPermission.run_id == run_id, RunPermission.user_id == user_id
            )
        )
