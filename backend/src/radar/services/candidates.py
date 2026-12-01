import re
from copy import deepcopy

from radar.core.exceptions.candidates import (
    CandidateNotFoundError,
    CandidateNotInRunError,
)
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.security.principal import CurrentUser
from radar.db.models import Candidate, CandidateAlias
from radar.repositories.candidates import CandidateRepository
from radar.repositories.diseases import DiseaseRepository
from radar.schemas.candidates import (
    CandidateDetail,
    CandidateSummary,
    DrugClassificationCode,
    DrugProduct,
)

from ._common import (
    by_id,
    check_records,
    evidence_ids,
    frozen_run,
    items,
    normalize_text,
    operation,
    paginate,
    require,
    require_valid,
)
from .access import AccessService
from .frozen import project


class CandidateService:
    def __init__(self, session):
        self.session = session
        self.candidates = CandidateRepository(session)
        self.diseases = DiseaseRepository(session)

    @operation
    async def get_by_id(self, candidate_id, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, result = await frozen_run(self.session, run_id)
        return CandidateDetail.model_validate(
            by_id(items(result, "candidates"), candidate_id, CandidateNotInRunError)
        )

    @operation
    async def list(
        self,
        run_id,
        q=None,
        product_type=None,
        phase=None,
        limit=20,
        offset=0,
        *,
        study_status=None,
        has_results=None,
        age_min=None,
        age_max=None,
        verification_status=None,
        action=None,
        patent_status=None,
        current_user: CurrentUser,
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        from .radar_filters import candidate_matches

        _, result = await frozen_run(self.session, run_id)
        rows = []
        for row in items(result, "candidates"):
            if product_type and row["product_type"] != product_type:
                continue
            if not candidate_matches(
                result,
                row,
                phase=phase,
                study_status=study_status,
                has_results=has_results,
                age_min=age_min,
                age_max=age_max,
                verification_status=verification_status,
                action=action,
                patent_status=patent_status,
            ):
                continue
            names = (
                [row["name"]]
                + [x["alias"] for x in row["aliases"]]
                + [x["name"] for x in row.get("products", [])]
            )
            if q and (not any(normalize_text(q) in normalize_text(x) for x in names)):
                continue
            rows.append(project(CandidateSummary, row))
        rows.sort(key=lambda x: (x["name"].casefold(), str(x["id"])))
        return paginate(CandidateSummary, rows, limit, offset)

    def _normalize_alias(self, value):
        return re.sub(r"[\s\-‐‑–—]+", "", value.casefold())

    async def _validate_product_references(self, products, codes):
        products = [
            DrugProduct.model_validate(x).model_dump(mode="json") for x in products
        ]
        codes = [
            DrugClassificationCode.model_validate(x).model_dump(mode="json")
            for x in codes
        ]
        keys = {x["key"] for x in products}
        require_valid(len(keys) == len(products), "Duplicate product key.")
        require_valid(
            len(
                {
                    (x["system"], x["code"], x["jurisdiction"], x["product_key"])
                    for x in codes
                }
            )
            == len(codes),
            "Duplicate classification code.",
        )
        require_valid(
            all(x["product_key"] is None or x["product_key"] in keys for x in codes),
            "Unknown product key.",
        )
        await check_records(self.session, evidence_ids([products, codes]))
        return products, codes

    @operation
    async def create(self, values):
        values = dict(values)
        require_valid(
            bool(values.get("name", "").strip())
            and values.get("product_type")
            in {"small_molecule", "biologic", "cell", "gene", "other", "unknown"},
            "Invalid candidate.",
        )
        require_valid(
            set(values)
            <= {
                "name",
                "product_type",
                "targets",
                "mechanism_of_action",
                "developers",
                "technology",
                "products",
                "classification_codes",
            },
            "Invalid candidate fields.",
        )
        (
            values["products"],
            values["classification_codes"],
        ) = await self._validate_product_references(
            values.get("products", []), values.get("classification_codes", [])
        )
        row = await self.candidates.add(Candidate(**values))
        await self.add_alias(row.id, row.name, "synonym")
        await self._index_products(row.id, values["products"])
        return row

    @operation
    async def update(self, candidate_id, values):
        row = require(
            await self.candidates.get_for_update(candidate_id), CandidateNotFoundError
        )
        values = dict(values)
        products, codes = await self._validate_product_references(
            values.get("products", row.products),
            values.get("classification_codes", row.classification_codes),
        )
        require_valid(
            {x["key"] for x in row.products} <= {x["key"] for x in products},
            "Existing product keys cannot be removed.",
        )
        if "products" in values:
            values["products"] = products
        if "classification_codes" in values:
            values["classification_codes"] = codes
        if not values:
            return row
        updated = require(
            await self.candidates.update(candidate_id, values), CandidateNotFoundError
        )
        if "products" in values:
            await self._index_products(candidate_id, products)
        if "name" in values:
            await self.add_alias(candidate_id, updated.name, "synonym")
        return updated

    @operation
    async def resolve(self, name, developer=None):
        # Return proposals, not automatic merges. A confirmed code/developer pair can be accepted by caller after evidence review.
        rows = await self.candidates.find_by_alias(self._normalize_alias(name))
        if developer:
            rows = [
                r
                for r in rows
                if any(
                    normalize_text(x) == normalize_text(developer)
                    for x in (r.developers or [])
                )
            ]
        return rows

    @operation
    async def add_alias(
        self, candidate_id, alias, kind, language=None, source_record_id=None
    ):
        require(
            await self.candidates.get_for_update(candidate_id), CandidateNotFoundError
        )
        require_valid(
            bool(alias.strip())
            and kind
            in {
                "inn",
                "code",
                "trade",
                "synonym",
                "other",
                "local_name",
                "transliteration",
            },
            "Invalid alias.",
        )
        await check_records(self.session, [source_record_id])
        normalized = self._normalize_alias(alias)
        for existing in await self.candidates.list_aliases(candidate_id):
            if existing.normalized_alias == normalized and existing.kind == kind:
                return existing
        return await self.candidates.add_alias(
            CandidateAlias(
                candidate_id=candidate_id,
                alias=alias,
                normalized_alias=normalized,
                kind=kind,
                language=language,
                source_record_id=source_record_id,
            )
        )

    async def _index_products(self, candidate_id, products):
        from uuid import UUID

        for product in products:
            if product.get("verified"):
                rid = (
                    UUID(product["source_record_id"])
                    if product.get("source_record_id")
                    else None
                )
                for name in [product["name"], *product.get("aliases", [])]:
                    await self.add_alias(
                        candidate_id, name, "trade", source_record_id=rid
                    )

    @operation
    async def upsert_product(self, candidate_id, product: DrugProduct):
        row = require(
            await self.candidates.get_for_update(candidate_id), CandidateNotFoundError
        )
        product = DrugProduct.model_validate(product)
        value = product.model_dump(mode="json")
        products = [x for x in deepcopy(row.products) if x["key"] != product.key] + [
            value
        ]
        return await self.update(candidate_id, {"products": products})

    @operation
    async def add_classification_code(self, candidate_id, code: DrugClassificationCode):
        row = require(
            await self.candidates.get_for_update(candidate_id), CandidateNotFoundError
        )
        value = DrugClassificationCode.model_validate(code).model_dump(mode="json")
        keys = ("system", "code", "jurisdiction", "product_key")
        codes = [
            x
            for x in row.classification_codes
            if tuple(x.get(k) for k in keys) != tuple(value[k] for k in keys)
        ] + [value]
        return await self.update(candidate_id, {"classification_codes": codes})

    @operation
    async def link_disease(self, candidate_id, disease_id, source_record_id=None):
        require(await self.candidates.get_by_id(candidate_id), CandidateNotFoundError)
        require(await self.diseases.get_by_id(disease_id), DiseaseNotFoundError)
        await check_records(self.session, [source_record_id])
        await self.candidates.link_disease(candidate_id, disease_id, source_record_id)
