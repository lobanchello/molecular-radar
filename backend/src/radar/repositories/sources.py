from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Source
from radar.repositories.base import BaseRepository


class SourceRepository(BaseRepository[Source]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Source)

    async def get_by_ids(
        self,
        source_ids: Sequence[UUID],
    ) -> list[Source]:
        if not source_ids:
            return []

        statement = select(Source).where(Source.id.in_(source_ids))

        result = await self.session.scalars(statement)
        return list(result.all())

    async def list(
        self,
        country: str | None = None,
        kind: str | None = None,
        enabled: bool | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Source], int]:
        statement = select(Source)

        if country is not None:
            statement = statement.where(Source.country == country)

        if kind is not None:
            statement = statement.where(Source.kind == kind)

        if enabled is not None:
            statement = statement.where(Source.enabled == enabled)

        statement = statement.order_by(
            Source.name,
            Source.id,
        )

        return await self._paginate(
            statement,
            limit,
            offset,
        )

    async def get_by_name(
        self,
        name: str,
    ) -> Source | None:
        statement = select(Source).where(Source.name == name)

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        data: dict[str, Any],
    ) -> Source:
        allowed_fields = {
            "name",
            "base_url",
            "country",
            "kind",
            "access_method",
            "enabled",
        }

        required_fields = {
            "name",
            "base_url",
            "kind",
            "access_method",
        }

        invalid_fields = data.keys() - allowed_fields
        missing_fields = required_fields - data.keys()

        if invalid_fields:
            raise ValueError(f"Invalid fields: {sorted(invalid_fields)}")

        if missing_fields:
            raise ValueError(f"Missing fields: {sorted(missing_fields)}")

        statement = insert(Source).values(**data)

        update_values = {key: statement.excluded[key] for key in data if key != "name"}

        statement = (
            statement.on_conflict_do_update(
                index_elements=[Source.name],
                set_=update_values,
            )
            .returning(Source)
            .execution_options(populate_existing=True)
        )

        result = await self.session.execute(statement)
        return result.scalar_one()
