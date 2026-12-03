from copy import deepcopy

from radar.core.exceptions.claims import (
    ClaimNotFoundError,
    ClaimVerificationError,
    EvidenceNotInSnapshotError,
)
from radar.core.exceptions.dossiers import DossierNotFoundError, DossierPublishedError
from radar.core.security.principal import CurrentUser
from radar.db.models import Claim
from radar.repositories.claims import ClaimRepository
from radar.repositories.dossiers import DossierRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.dossiers import ClaimCreate, ClaimPatch, ClaimRead, DossierContent

from ._common import check_records, operation, page, require, require_valid, utcnow
from .access import AccessService
from .dossiers import content_value
from .reviews import ReviewService


class ClaimService:
    def __init__(self, session):
        self.session = session
        self.claims = ClaimRepository(session)
        self.dossiers = DossierRepository(session)
        self.snapshots = SnapshotRepository(session)
        self.reviews = ReviewService(session)

    async def _lock_dossier(self, dossier_id):
        row = require(
            await self.dossiers.get_for_update(dossier_id), DossierNotFoundError
        )
        if row.status == "published":
            raise DossierPublishedError()
        return row

    async def _validate_evidence(self, dossier, data, *, check_quote=False):
        path = data.get("field_path")
        parts = path.split(".") if path else []
        require_valid(
            bool(parts)
            and all(parts)
            and parts[0] in DossierContent.model_fields
            and parts[0] not in {"run_id", "limitations"},
            "Invalid claim path.",
        )
        rid = data.get("source_record_id")
        if rid is not None:
            await check_records(self.session, [rid])
            if not await self.snapshots.contains_record(dossier.snapshot_id, rid):
                raise EvidenceNotInSnapshotError()
        if data["status"] == "verified":
            for key, code, present in (
                ("source_record_id", "CLAIM_SOURCE", bool(rid)),
                ("excerpt", "CLAIM_QUOTE", bool(data.get("excerpt"))),
                ("value", "CLAIM_VALUE", data.get("value") not in (None, "", [], {})),
            ):
                if not present:
                    raise ClaimVerificationError(details={"fields": [{"field": ["body", key], "code": code}]})
            if not data.get("reviewed_by") or not data.get("reviewed_at"):
                raise ClaimVerificationError()
            if check_quote:
                record = await SourceRecordRepository(self.session).get_by_id(rid)
                if data["excerpt"] not in record.content:
                    raise ClaimVerificationError(details={"fields": [{"field": ["body", "excerpt"], "code": "QUOTE_MISMATCH"}]})

    async def _sync_dossier_content(self, dossier, claim):
        # Only accepted verified assertions change canonical content. Conflicts are rejected, not silently overwritten.
        if claim.status != "verified":
            if dossier.status == "reviewed":
                await self.dossiers.update(
                    dossier.id,
                    {"status": "draft", "reviewed_by": None, "reviewed_at": None},
                )
            return
        content = deepcopy(dossier.content)
        parts = claim.field_path.split(".")
        require_valid(
            all(parts)
            and parts[0] in DossierContent.model_fields
            and parts[0] not in {"run_id", "limitations"},
            "Invalid claim path.",
        )
        peers = await self.claims.list_by_field_path(dossier.id, claim.field_path)
        require_valid(
            not any(
                x.id != claim.id and x.status == "verified" and x.value != claim.value
                for x in peers
            ),
            "Conflicting verified claim; resolve existing evidence first.",
        )
        target = content
        for key in parts[:-1]:
            if target.get(key) is None:
                target[key] = {}
            require_valid(
                isinstance(target[key], dict),
                "Claim path must address an object field.",
            )
            target = target[key]
        target[parts[-1]] = claim.value
        # Protect verified parent and child paths as well.
        await self.session.refresh(dossier, attribute_names=["claims"])
        require_valid(
            all(
                c.id == claim.id
                or c.status != "verified"
                or content_value(content, c.field_path) == c.value
                for c in dossier.claims
            ),
            "Claim conflicts with another verified path.",
        )
        normalized = DossierContent.model_validate(content).model_dump(mode="json")
        await self.dossiers.update(
            dossier.id,
            {
                "content": normalized,
                "status": "draft",
                "reviewed_by": None,
                "reviewed_at": None,
            },
        )

    @operation
    async def get_by_id(self, claim_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_claim_read(claim_id, current_user)
        return ClaimRead.model_validate(
            require(await self.claims.get_by_id(claim_id), ClaimNotFoundError)
        )

    @operation
    async def list_by_dossier(
        self, dossier_id, status=None, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        require(await self.dossiers.get_by_id(dossier_id), DossierNotFoundError)
        rows, total = await self.claims.list_by_dossier(
            dossier_id=dossier_id, status=status, limit=limit, offset=offset
        )
        return page(ClaimRead, rows, total, limit, offset)

    @operation
    async def create(
        self, dossier_id, payload: ClaimCreate, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_write(
            dossier_id, current_user
        )
        dossier = await self._lock_dossier(dossier_id)
        data = payload.model_dump(exclude={"actor", "reason"})
        if data["status"] == "verified":
            data.update(reviewed_by=current_user.username, reviewed_at=utcnow())
        await self._validate_evidence(dossier, data, check_quote=True)
        row = await self.claims.add(Claim(dossier_id=dossier_id, **data))
        await self._sync_dossier_content(dossier, row)
        dto = ClaimRead.model_validate(row)
        await self.reviews.record(
            entity_type="claim",
            entity_id=row.id,
            dossier_id=dossier.id,
            operation="verify" if row.status == "verified" else "edit",
            actor=current_user.username,
            reason=payload.reason,
            after=dto.model_dump(mode="json"),
        )
        return dto

    @operation
    async def update(self, claim_id, payload: ClaimPatch, *, current_user: CurrentUser):
        await AccessService(self.session).require_claim_write(claim_id, current_user)
        row = require(await self.claims.get_by_id(claim_id), ClaimNotFoundError)
        dossier = await self._lock_dossier(row.dossier_id)
        row = require(await self.claims.get_for_update(claim_id), ClaimNotFoundError)
        before = ClaimRead.model_validate(row)
        values = payload.model_dump(exclude_unset=True, exclude={"actor", "reason"})
        changed = any(
            k in values and values[k] != getattr(row, k)
            for k in ("value", "source_record_id", "excerpt")
        )
        if (
            changed
            and row.status == "verified"
            and (values.get("status") != "verified")
        ):
            values["status"] = "unverified"
        status = values.get("status", row.status)
        if status == "verified" and values.get("status") == "verified":
            values.update(reviewed_by=current_user.username, reviewed_at=utcnow())
        elif status != "verified":
            values.update(reviewed_by=None, reviewed_at=None)
        await self._validate_evidence(
            dossier, {**before.model_dump(), **values}, check_quote=values.get("status") == "verified"
        )
        row = require(await self.claims.update(claim_id, values), ClaimNotFoundError)
        await self._sync_dossier_content(dossier, row)
        dto = ClaimRead.model_validate(row)
        await self.reviews.record(
            entity_type="claim",
            entity_id=row.id,
            dossier_id=dossier.id,
            operation="verify" if values.get("status") == "verified" else "edit",
            actor=current_user.username,
            reason=payload.reason,
            before=before.model_dump(mode="json"),
            after=dto.model_dump(mode="json"),
        )
        return dto

    async def verify(self, claim_id, reason, *, current_user: CurrentUser):
        return await self.update(
            claim_id,
            ClaimPatch(status="verified", reason=reason),
            current_user=current_user,
        )

    @operation
    async def list_history(
        self, claim_id, limit=20, offset=0, *, current_user: CurrentUser
    ):
        row = await AccessService(self.session).require_claim_read(
            claim_id, current_user
        )
        return await self.reviews.list(
            dossier_id=row.dossier_id,
            entity_type="claim",
            entity_id=claim_id,
            limit=limit,
            offset=offset,
            current_user=current_user,
        )
