from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import JsonValue, model_validator

from .common import NonEmptyStr, ReadSchema
from .dossiers import ActorReason


class ReviewEntry(ReadSchema):
    id: UUID
    dossier_id: UUID | None = None
    entity_type: str
    entity_id: UUID
    operation: Literal["edit", "verify", "merge", "unmerge", "reject"]
    before: JsonValue = None
    after: JsonValue = None
    reason: str
    actor: str
    created_at: datetime


class DuplicateProposal(ReadSchema):
    proposal_id: NonEmptyStr
    run_id: UUID
    entity_type: Literal["candidate", "study"]
    left_id: UUID
    right_id: UUID
    reasons: list[str]
    status: Literal["pending", "merged", "rejected", "unmerged"]


class DuplicateResolution(ActorReason):
    run_id: UUID
    proposal_id: NonEmptyStr
    decision: Literal["merge", "reject", "unmerge"]
    canonical_id: UUID | None = None

    @model_validator(mode="after")
    def validate_resolution(self) -> Self:
        if self.decision == "merge" and self.canonical_id is None:
            raise ValueError("canonical_id required for merge")
        return self
