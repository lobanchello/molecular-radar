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

    @staticmethod
    def visible_to(user_id: UUID):
        return or_(Disease.owner_id.is_(None), Disease.owner_id == user_id)

    async def get_visible(self, disease_id: UUID, user_id: UUID) -> Disease | None:
        return await self.session.scalar(
            select(Disease).where(Disease.id == disease_id, self.visible_to(user_id))
        )

    async def lock_catalog(self) -> None:
        # Serialize cross-scope checks, including publishing into the shared catalog.
        await self.session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext("radar.disease_catalog")))
        )

    async def list(
        self,
        q: str | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
    ) -> tuple[list[Disease], int]:
        statement = select(Disease)
        if user_id is not None:
            statement = statement.where(self.visible_to(user_id))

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
        *,
        owner_id: UUID | None = None,
        exclude_id: UUID | None = None,
    ) -> Disease | None:
        def normalize(value):
            return func.lower(
                func.btrim(func.regexp_replace(value, "[[:space:]]+", " ", "g"))
            )

        statement = select(Disease).where(
            normalize(Disease.name_en) == normalize(name_en),
            normalize(Disease.subtype) == normalize(subtype)
            if subtype is not None
            else Disease.subtype.is_(None),
            self.visible_to(owner_id)
            if owner_id is not None
            else Disease.owner_id.is_(None),
        )
        if exclude_id is not None:
            statement = statement.where(Disease.id != exclude_id)

        return await self.session.scalar(statement.limit(1))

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
