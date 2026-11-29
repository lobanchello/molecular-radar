from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from radar.db.base import Base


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


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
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
