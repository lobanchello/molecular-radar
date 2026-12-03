from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar.db.base import Base

if TYPE_CHECKING:
    from .analysis import (
        Alternative,
        Claim,
        Dossier,
        Patent,
    )
    from .auth import RunPermission, User
    from .clinical import (
        CandidateAlias,
        Disease,
        StudyIdentifier,
        StudyResult,
    )
    from .retrieval import EvidenceChunk
    from .links import (
        CandidateDisease,
        EventRecord,
        SnapshotRecord,
    )


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint(
            "btrim(name) <> ''",
            name="name_nonempty",
        ),
        CheckConstraint(
            "kind IN ('registry', 'regulator', 'publication', 'patent', 'market', "
            "'company', 'other')",
            name="kind_values",
        ),
        CheckConstraint(
            "access_method IN ('api', 'import', 'web', 'document')",
            name="access_method_values",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text, unique=True)
    base_url: Mapped[str] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    access_method: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    study_identifiers: Mapped[list[StudyIdentifier]] = relationship(
        back_populates="source",
        lazy="raise",
        passive_deletes="all",
    )
    records: Mapped[list[SourceRecord]] = relationship(
        back_populates="source",
        lazy="raise",
        passive_deletes="all",
    )
    source_runs: Mapped[list[SourceRun]] = relationship(
        back_populates="source",
        lazy="raise",
        passive_deletes="all",
    )


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(date_precision) = 'object'",
            name="date_precision_shape",
        ),
        CheckConstraint(
            "content_hash ~ '^[0-9A-Fa-f]{64}$'",
            name="content_hash_hex",
        ),
        UniqueConstraint(
            "source_id",
            "external_id",
            "content_hash",
            name="uq_source_records_source_id_external_id_content_hash",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("sources.id", ondelete="RESTRICT")
    )
    external_id: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )
    content: Mapped[str] = mapped_column(Text)
    raw_payload: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    artifact_path: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text)
    date_precision: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )

    candidate_aliases: Mapped[list[CandidateAlias]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    study_identifiers: Mapped[list[StudyIdentifier]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    study_results: Mapped[list[StudyResult]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    source: Mapped[Source] = relationship(back_populates="records", lazy="raise")
    evidence_chunks: Mapped[list[EvidenceChunk]] = relationship(
        back_populates="source_record", lazy="raise",
        passive_deletes=True, cascade="all, delete-orphan",
    )
    claims: Mapped[list[Claim]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    patents: Mapped[list[Patent]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    alternatives: Mapped[list[Alternative]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    candidate_disease_links: Mapped[list[CandidateDisease]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    snapshot_links: Mapped[list[SnapshotRecord]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )
    event_links: Mapped[list[EventRecord]] = relationship(
        back_populates="source_record",
        lazy="raise",
        passive_deletes="all",
    )


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        Index("ix_runs_queue_pending", "status", "next_retry_at", "last_enqueued_at"),
        Index("ix_runs_queue_heartbeat", "status", "heartbeat_at"),
        CheckConstraint(
            "jsonb_typeof(parameters) = 'object'",
            name="parameters_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(versions) = 'object'",
            name="versions_shape",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partial', 'failed')",
            name="status_values",
        ),
        CheckConstraint(
            "status <> 'completed' OR (result IS NOT NULL AND result <> 'null'::jsonb)",
            name="completed_result_required",
        ),
        CheckConstraint(
            "jsonb_typeof(errors) = 'array'",
            name="errors_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(statistics) = 'object'",
            name="statistics_shape",
        ),
        CheckConstraint(
            "period_start <= period_end AND period_end <= as_of",
            name="period_order",
        ),
        CheckConstraint(
            "finished_at >= started_at",
            name="time_order",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    owner_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    snapshot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("snapshots.id", ondelete="RESTRICT"),
        index=True,
    )
    disease_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="RESTRICT"),
        index=True,
    )
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    as_of: Mapped[date] = mapped_column(Date)
    parameters: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )
    versions: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )
    attempt_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    attempt_id: Mapped[UUID | None] = mapped_column(PG_UUID)
    last_enqueued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trace_id: Mapped[UUID] = mapped_column(
        PG_UUID, server_default=text("gen_random_uuid()")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    errors: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'[]'::jsonb"),
    )
    statistics: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )
    result: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))

    owner: Mapped[User] = relationship(back_populates="owned_runs", lazy="raise")
    permissions: Mapped[list[RunPermission]] = relationship(
        back_populates="run",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="run", lazy="raise", passive_deletes="all"
    )
    snapshot: Mapped[Snapshot | None] = relationship(
        back_populates="runs", lazy="raise"
    )
    disease: Mapped[Disease] = relationship(back_populates="runs", lazy="raise")
    source_runs: Mapped[list[SourceRun]] = relationship(
        back_populates="run",
        lazy="raise",
        passive_deletes="all",
    )


class SourceRun(Base):
    __tablename__ = "source_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partial', 'failed', 'unavailable')",
            name="status_values",
        ),
        CheckConstraint(
            "method IN ('api', 'import', 'web', 'document')",
            name="method_values",
        ),
        CheckConstraint(
            "records_count >= 0",
            name="records_count_nonnegative",
        ),
        CheckConstraint(
            "jsonb_typeof(details) = 'object'",
            name="details_shape",
        ),
        CheckConstraint(
            "finished_at >= started_at",
            name="time_order",
        ),
        UniqueConstraint("run_id", "source_id", name="uq_source_runs_run_id_source_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("runs.id", ondelete="RESTRICT")
    )
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("sources.id", ondelete="RESTRICT"),
        index=True,
    )
    status: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    records_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )

    run: Mapped[Run] = relationship(back_populates="source_runs", lazy="raise")
    source: Mapped[Source] = relationship(back_populates="source_runs", lazy="raise")


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('observed', 'reconstructed')",
            name="kind_values",
        ),
        CheckConstraint(
            "kind <> 'reconstructed' OR limitations IS NOT NULL",
            name="reconstruction_limitations",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    as_of: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )
    kind: Mapped[str] = mapped_column(Text)
    limitations: Mapped[str | None] = mapped_column(Text)
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    runs: Mapped[list[Run]] = relationship(
        back_populates="snapshot",
        lazy="raise",
        passive_deletes="all",
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="snapshot",
        lazy="raise",
        passive_deletes="all",
    )
    record_links: Mapped[list[SnapshotRecord]] = relationship(
        back_populates="snapshot",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
