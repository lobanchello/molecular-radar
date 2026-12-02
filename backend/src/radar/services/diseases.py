from sqlalchemy.exc import IntegrityError

from radar.core.exceptions.diseases import (
    DiseaseAlreadyExistsError,
    DiseaseNotFoundError,
    DiseaseVersionConflictError,
)
from radar.core.security.principal import CurrentUser
from radar.db.models import Disease
from radar.repositories.diseases import DiseaseRepository
from radar.schemas.diseases import (
    DiseaseCreate,
    DiseasePublish,
    DiseaseRead,
    DiseaseUpdate,
)

from ._common import (
    check_records,
    evidence_ids,
    mixed_dump,
    normalize_text,
    operation,
    page,
    require,
    require_valid,
)
from .access import AccessService, require_admin, require_researcher


class DiseaseService:
    def __init__(self, session, adapter_keys=None):
        self.session = session
        self.diseases = DiseaseRepository(session)
        self.adapter_keys = None if adapter_keys is None else set(adapter_keys)

    @operation
    async def get_by_id(self, disease_id, *, current_user: CurrentUser):
        return DiseaseRead.model_validate(
            require(
                await self.diseases.get_visible(disease_id, current_user.id),
                DiseaseNotFoundError,
            )
        )

    @operation
    async def list(self, q=None, limit=20, offset=0, *, current_user: CurrentUser):
        rows, total = await self.diseases.list(
            q=q, limit=limit, offset=offset, user_id=current_user.id
        )
        return page(DiseaseRead, rows, total, limit, offset)

    def _normalize_terms(self, terms, keys):
        unique = {}
        for term in terms:
            term = dict(term, name=" ".join(term["name"].split()))
            key = tuple(normalize_text(str(term.get(k) or "")) for k in keys)
            if key in unique:
                previous = unique[key]
                # Prefer verified evidence; never erase an ambiguity flag.
                selected = (
                    term
                    if term.get("verified") and not previous.get("verified")
                    else previous
                )
                unique[key] = dict(
                    selected,
                    requires_review=bool(
                        previous.get("requires_review") or term.get("requires_review")
                    ),
                )
            else:
                unique[key] = term
        return list(unique.values())

    def _normalize_aliases(self, terms):
        return self._normalize_terms(terms, ("name", "language"))

    def _normalize_related_terms(self, terms):
        return self._normalize_terms(terms, ("name", "language", "kind", "relation"))

    def _validate_search_queries(self, queries):
        if self.adapter_keys is not None:
            require_valid(
                set(queries) <= self.adapter_keys, "Unknown source adapter key."
            )
        return {
            key: list(dict.fromkeys(q.strip() for q in values))
            for key, values in queries.items()
        }

    async def _validate_evidence(self, values, user):
        ids = evidence_ids(values)
        if user.role == "admin":
            await check_records(self.session, ids)
        else:
            access = AccessService(self.session)
            for record_id in ids:
                await access.require_record_read(record_id, user)

    async def _prepare(self, payload, user, **kwargs):
        values = mixed_dump(
            payload, ("aliases", "related_terms", "search_queries"), **kwargs
        )
        # Full nested objects, even when the outer PATCH uses exclude_unset.
        for key in ("aliases", "related_terms"):
            if key in values:
                values[key] = [x.model_dump(mode="json") for x in getattr(payload, key)]
        for key, fn in [
            ("aliases", self._normalize_aliases),
            ("related_terms", self._normalize_related_terms),
            ("search_queries", self._validate_search_queries),
        ]:
            if key in values:
                values[key] = fn(values[key])
        for key in ("name", "name_en", "subtype"):
            if values.get(key):
                values[key] = " ".join(values[key].split())
        await self._validate_evidence(values, user)
        return values

    async def _unique(self, name, subtype, owner_id, entity_id=None):
        other = await self.diseases.get_by_name_and_subtype(
            name, subtype, owner_id=owner_id, exclude_id=entity_id
        )
        if other is not None:
            raise DiseaseAlreadyExistsError()

    @operation
    async def create(
        self, payload: DiseaseCreate, *, current_user: CurrentUser, private=False
    ):
        require_researcher(current_user)
        owner_id = current_user.id if private or current_user.role != "admin" else None
        data = await self._prepare(payload, current_user)
        await self.diseases.lock_catalog()
        await self._unique(data["name_en"], data["subtype"], owner_id)
        try:
            async with self.session.begin_nested():
                obj = await self.diseases.add(Disease(**data, owner_id=owner_id))
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise DiseaseAlreadyExistsError() from exc
            raise
        return DiseaseRead.model_validate(obj)

    @operation
    async def update(
        self, disease_id, payload: DiseaseUpdate, *, current_user: CurrentUser
    ):
        await self.diseases.lock_catalog()
        row = require(
            await self.diseases.get_visible(disease_id, current_user.id),
            DiseaseNotFoundError,
        )
        if row.owner_id is None:
            require_admin(current_user)
        else:
            require_researcher(current_user)
        await self.session.refresh(row, with_for_update=True)
        if row.version != payload.expected_version:
            raise DiseaseVersionConflictError()
        values = await self._prepare(
            payload, current_user, exclude_unset=True, exclude={"expected_version"}
        )
        baseline = mixed_dump(
            DiseaseRead.model_validate(row),
            ("aliases", "related_terms", "search_queries"),
            exclude={"id", "version", "visibility"},
        )
        baseline["aliases"] = self._normalize_aliases(baseline["aliases"])
        baseline["related_terms"] = self._normalize_related_terms(
            baseline["related_terms"]
        )
        values = {k: v for k, v in values.items() if baseline[k] != v}
        if not values:
            return DiseaseRead.model_validate(row)
        await self._unique(
            values.get("name_en", row.name_en),
            values.get("subtype", row.subtype),
            row.owner_id,
            row.id,
        )
        try:
            async with self.session.begin_nested():
                updated = await self.diseases.update(
                    disease_id, payload.expected_version, values
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise DiseaseAlreadyExistsError() from exc
            raise
        if updated is None:
            raise DiseaseVersionConflictError()
        return DiseaseRead.model_validate(updated)

    @operation
    async def publish(
        self, disease_id, payload: DiseasePublish, *, current_user: CurrentUser
    ):
        require_admin(current_user)
        await self.diseases.lock_catalog()
        row = require(await self.diseases.get_by_id(disease_id), DiseaseNotFoundError)
        await self.session.refresh(row, with_for_update=True)
        if row.version != payload.expected_version:
            raise DiseaseVersionConflictError()
        if row.owner_id is not None:
            await self._unique(row.name_en, row.subtype, None, row.id)
            row.owner_id = None
            row.version += 1
            await self.session.flush()
        return DiseaseRead.model_validate(row)
