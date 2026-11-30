from typing import Any
from uuid import UUID

from sqlalchemy import column, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Disease
from radar.repositories.base import BaseRepository


class DiseaseRepository(BaseRepository[Disease]):
    UPDATABLE_FIELDS = frozenset(
        {
            "name",
            "name_en",
            "subtype",
            "aliases",
            "related_terms",
            "search_queries",
            "checked_at",
        }
    )

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Disease)

    async def list(
        self,
        q: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Disease], int]:
        statement = select(Disease)

        if q and q.strip():
            escaped = (
                q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped}%"

            aliases = (
                func.jsonb_array_elements(Disease.aliases)
                .table_valued(column("value", JSONB))
                .render_derived(name="disease_alias")
            )

            alias_exists = (
                select(1)
                .select_from(aliases)
                .where(aliases.c.value["name"].astext.ilike(pattern, escape="\\"))
                .correlate(Disease)
                .exists()
            )

            statement = statement.where(
                or_(
                    Disease.name.ilike(pattern, escape="\\"),
                    Disease.name_en.ilike(pattern, escape="\\"),
                    Disease.subtype.ilike(pattern, escape="\\"),
                    alias_exists,
                )
            )

        statement = statement.order_by(
            Disease.name,
            Disease.id,
        )

        return await self._paginate(
            statement,
            limit,
            offset,
        )

    async def get_by_name_and_subtype(
        self,
        name_en: str,
        subtype: str | None,
    ) -> Disease | None:
        statement = select(Disease).where(
            Disease.name_en == name_en,
            Disease.subtype == subtype,
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def update(
        self,
        disease_id: UUID,
        expected_version: int,
        values: dict[str, Any],
    ) -> Disease | None:
        if not values:
            raise ValueError("No fields to update.")

        invalid_fields = values.keys() - self.UPDATABLE_FIELDS

        if invalid_fields:
            raise ValueError(f"Invalid update fields: {sorted(invalid_fields)}")

        statement = (
            update(Disease)
            .where(
                Disease.id == disease_id,
                Disease.version == expected_version,
            )
            .values(
                **values,
                version=Disease.version + 1,
            )
            .returning(Disease)
            .execution_options(populate_existing=True)
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()
