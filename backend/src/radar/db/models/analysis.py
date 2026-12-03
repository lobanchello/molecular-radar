from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar.db.base import Base

if TYPE_CHECKING:
    from .clinical import (
        Candidate,
        Cohort,
        Disease,
    )
    from .links import (
        CandidatePatent,
    )
    from .monitoring import (
        Run,
        Snapshot,
        SourceRecord,
    )


class Dossier(Base):
    __tablename__ = "dossiers"
    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="version_positive",
        ),
        CheckConstraint(
            "status IN ('draft', 'reviewed', 'published')",
            name="status_values",
        ),
        CheckConstraint(
            "jsonb_typeof(content) = 'object'",
            name="content_shape",
        ),
        CheckConstraint(
            "status = 'draft' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="review_details",
        ),
        UniqueConstraint(
            "run_id",
            "candidate_id",
            "version",
            name="uq_dossiers_run_id_candidate_id_version",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("runs.id", ondelete="RESTRICT"), index=True
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="RESTRICT"),
        index=True,
    )
    disease_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="RESTRICT"),
        index=True,
    )
    cohort_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("cohorts.id", ondelete="RESTRICT"),
        index=True,
    )
    snapshot_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("snapshots.id", ondelete="RESTRICT"),
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    content: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )
    reviewed_by: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    run: Mapped[Run] = relationship(back_populates="dossiers", lazy="raise")
    candidate: Mapped[Candidate] = relationship(back_populates="dossiers", lazy="raise")
    disease: Mapped[Disease] = relationship(back_populates="dossiers", lazy="raise")
    cohort: Mapped[Cohort | None] = relationship(
        back_populates="dossiers", lazy="raise"
    )
    snapshot: Mapped[Snapshot] = relationship(back_populates="dossiers", lazy="raise")
    claims: Mapped[list[Claim]] = relationship(
        back_populates="dossier",
        lazy="raise",
        passive_deletes="all",
    )
    market_scenarios: Mapped[list[MarketScenario]] = relationship(
        back_populates="dossier",
        lazy="raise",
        passive_deletes="all",
    )
    recommendations: Mapped[list[Recommendation]] = relationship(
        back_populates="dossier",
        lazy="raise",
        passive_deletes="all",
    )
    review_history: Mapped[list[ReviewHistory]] = relationship(
        back_populates="dossier",
        lazy="raise",
        passive_deletes="all",
    )


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(
            "status IN ('unverified', 'verified', 'not_found', 'conflicting', "
            "'not_applicable', 'assumption')",
            name="status_values",
        ),
        CheckConstraint(
            "jsonb_typeof(extraction_meta) = 'object'",
            name="extraction_meta_shape",
        ),
        CheckConstraint(
            "status <> 'verified' OR (value IS NOT NULL AND value <> 'null'::jsonb AND "
            "source_record_id IS NOT NULL AND excerpt IS NOT NULL AND reviewed_by IS NOT "
            "NULL AND reviewed_at IS NOT NULL)",
            name="verified_evidence",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    dossier_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("dossiers.id", ondelete="RESTRICT"),
        index=True,
    )
    field_path: Mapped[str] = mapped_column(Text)
    value: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )
    excerpt: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'unverified'"))
    reviewed_by: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extraction_meta: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))

    dossier: Mapped[Dossier] = relationship(back_populates="claims", lazy="raise")
    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="claims", lazy="raise"
    )


class Patent(Base):
    __tablename__ = "patents"
    __table_args__ = (
        UniqueConstraint("territory", "number", name="uq_patents_territory_number"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    number: Mapped[str] = mapped_column(Text)
    family: Mapped[str | None] = mapped_column(Text)
    territory: Mapped[str] = mapped_column(Text)
    holder: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    filed_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scope: Mapped[str | None] = mapped_column(Text)
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )

    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="patents", lazy="raise"
    )
    candidate_links: Mapped[list[CandidatePatent]] = relationship(
        back_populates="patent",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )


class Alternative(Base):
    __tablename__ = "alternatives"
    __table_args__ = (
        CheckConstraint(
            "btrim(name) <> ''",
            name="name_nonempty",
        ),
        CheckConstraint(
            "jsonb_typeof(registration) = 'object'",
            name="registration_shape",
        ),
        CheckConstraint(
            "price >= 0",
            name="price_nonnegative",
        ),
        CheckConstraint(
            "price IS NULL OR (currency IS NOT NULL AND package IS NOT NULL AND price_date "
            "IS NOT NULL)",
            name="price_details",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    cohort_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("cohorts.id", ondelete="RESTRICT"),
        index=True,
    )
    name: Mapped[str] = mapped_column(Text)
    regimen: Mapped[str | None] = mapped_column(Text)
    registration: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    guideline_status: Mapped[str | None] = mapped_column(Text)
    access: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(Text)
    package: Mapped[str | None] = mapped_column(Text)
    price_date: Mapped[date | None] = mapped_column(Date)
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )

    cohort: Mapped[Cohort] = relationship(back_populates="alternatives", lazy="raise")
    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="alternatives", lazy="raise"
    )


class MarketScenario(Base):
    __tablename__ = "market_scenarios"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('low', 'base', 'high')",
            name="kind_values",
        ),
        CheckConstraint(
            "version > 0",
            name="version_positive",
        ),
        CheckConstraint(
            "jsonb_typeof(inputs) = 'object'",
            name="inputs_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(results) = 'object'",
            name="results_shape",
        ),
        UniqueConstraint(
            "dossier_id",
            "kind",
            "version",
            name="uq_market_scenarios_dossier_id_kind_version",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    dossier_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("dossiers.id", ondelete="RESTRICT"),
    )
    cohort_id: Mapped[UUID | None] = mapped_column(
        PG_UUID, ForeignKey("cohorts.id", ondelete="RESTRICT"), index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    inputs: Mapped[Any] = mapped_column(JSONB(none_as_null=True))
    formula_version: Mapped[str] = mapped_column(Text)
    results: Mapped[Any] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )

    dossier: Mapped[Dossier] = relationship(
        back_populates="market_scenarios", lazy="raise"
    )
    cohort: Mapped[Cohort | None] = relationship(back_populates="market_scenarios", lazy="raise")
    recommendations: Mapped[list[Recommendation]] = relationship(
        back_populates="market_scenario",
        lazy="raise",
        passive_deletes="all",
    )


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        CheckConstraint(
            "action IN ('develop', 'license', 'manufacture', 'monitor', 'deprioritize')",
            name="action_values",
        ),
        CheckConstraint(
            "jsonb_typeof(rationale) = 'object'",
            name="rationale_shape",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    dossier_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("dossiers.id", ondelete="RESTRICT"),
        index=True,
    )
    market_scenario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("market_scenarios.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(Text)
    rationale: Mapped[Any] = mapped_column(JSONB(none_as_null=True))
    assessment: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    main_risk: Mapped[str] = mapped_column(Text)
    reconsider_if: Mapped[str] = mapped_column(Text)
    conditional: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    author: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )

    dossier: Mapped[Dossier] = relationship(
        back_populates="recommendations", lazy="raise"
    )
    market_scenario: Mapped[MarketScenario | None] = relationship(
        back_populates="recommendations", lazy="raise"
    )


class ReviewHistory(Base):
    __tablename__ = "review_history"
    __table_args__ = (
        CheckConstraint(
            "operation IN ('edit', 'verify', 'merge', 'unmerge', 'reject')",
            name="operation_values",
        ),
        CheckConstraint(
            "jsonb_typeof(before) = 'object'",
            name="before_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(after) = 'object'",
            name="after_shape",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    dossier_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("dossiers.id", ondelete="RESTRICT"),
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID)
    operation: Mapped[str] = mapped_column(Text)
    before: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    after: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )

    dossier: Mapped[Dossier | None] = relationship(
        back_populates="review_history", lazy="raise"
    )
