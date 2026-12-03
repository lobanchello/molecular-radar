from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar.db.base import Base

if TYPE_CHECKING:
    from .analysis import (
        Alternative,
        Dossier,
        MarketScenario,
    )
    from .auth import User
    from .links import (
        CandidateDisease,
        CandidatePatent,
        EventRecord,
        StudyCandidate,
        StudyDisease,
    )
    from .monitoring import (
        Run,
        Source,
        SourceRecord,
    )


DISEASE_NAME_NORMALIZED = (
    "lower(btrim(regexp_replace(name_en, '[[:space:]]+', ' ', 'g')))"
)
DISEASE_SUBTYPE_NORMALIZED = (
    "lower(btrim(regexp_replace(subtype, '[[:space:]]+', ' ', 'g')))"
)


class Disease(Base):
    __tablename__ = "diseases"
    __table_args__ = (
        CheckConstraint(
            "btrim(name) <> ''",
            name="name_nonempty",
        ),
        CheckConstraint(
            "btrim(name_en) <> ''",
            name="name_en_nonempty",
        ),
        CheckConstraint(
            "jsonb_typeof(aliases) = 'array'",
            name="aliases_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(search_queries) = 'object'",
            name="search_queries_shape",
        ),
        CheckConstraint(
            "version > 0",
            name="version_positive",
        ),
        Index(
            "uq_diseases_owner_normalized_name_subtype",
            "owner_id",
            text(DISEASE_NAME_NORMALIZED),
            text(DISEASE_SUBTYPE_NORMALIZED),
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text)
    name_en: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[UUID | None] = mapped_column(
        PG_UUID, ForeignKey("users.id", ondelete="RESTRICT")
    )
    aliases: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'[]'::jsonb"),
    )
    related_terms: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    subtype: Mapped[str | None] = mapped_column(Text)
    search_queries: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        server_default=text("'{}'::jsonb"),
    )
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def visibility(self) -> str:
        return "private" if self.owner_id is not None else "shared"

    owner: Mapped[User | None] = relationship(
        back_populates="disease_profiles", lazy="raise"
    )

    cohorts: Mapped[list[Cohort]] = relationship(
        back_populates="disease",
        lazy="raise",
        passive_deletes="all",
    )
    events: Mapped[list[Event]] = relationship(
        back_populates="disease",
        lazy="raise",
        passive_deletes="all",
    )
    runs: Mapped[list[Run]] = relationship(
        back_populates="disease",
        lazy="raise",
        passive_deletes="all",
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="disease",
        lazy="raise",
        passive_deletes="all",
    )
    study_links: Mapped[list[StudyDisease]] = relationship(
        back_populates="disease",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    candidate_links: Mapped[list[CandidateDisease]] = relationship(
        back_populates="disease",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint(
            "btrim(name) <> ''",
            name="name_nonempty",
        ),
        CheckConstraint(
            "product_type IN ('small_molecule', 'biologic', 'cell', 'gene', 'other', "
            "'unknown')",
            name="product_type_values",
        ),
        CheckConstraint(
            "jsonb_typeof(targets) = 'array'",
            name="targets_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(technology) = 'object'",
            name="technology_shape",
        ),
        Index("ix_candidates_lower_name", text("lower(name)")),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text)
    product_type: Mapped[str] = mapped_column(Text)
    targets: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    mechanism_of_action: Mapped[str | None] = mapped_column(Text)
    developers: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    technology: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    products: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    classification_codes: Mapped[Any] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
    )

    aliases: Mapped[list[CandidateAlias]] = relationship(
        back_populates="candidate",
        lazy="raise",
        passive_deletes="all",
    )
    events: Mapped[list[Event]] = relationship(
        back_populates="candidate",
        lazy="raise",
        passive_deletes="all",
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="candidate",
        lazy="raise",
        passive_deletes="all",
    )
    study_links: Mapped[list[StudyCandidate]] = relationship(
        back_populates="candidate",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    disease_links: Mapped[list[CandidateDisease]] = relationship(
        back_populates="candidate",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    patent_links: Mapped[list[CandidatePatent]] = relationship(
        back_populates="candidate",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )


class CandidateAlias(Base):
    __tablename__ = "candidate_aliases"
    __table_args__ = (
        CheckConstraint(
            "btrim(alias) <> ''",
            name="alias_nonempty",
        ),
        CheckConstraint(
            "btrim(normalized_alias) <> ''",
            name="normalized_alias_nonempty",
        ),
        CheckConstraint(
            "kind IN ('inn', 'code', 'trade', 'synonym', 'other', 'local_name', "
            "'transliteration')",
            name="kind_values",
        ),
        UniqueConstraint(
            "candidate_id",
            "normalized_alias",
            "kind",
            name="uq_candidate_aliases_candidate_id_normalized_alias_kind",
        ),
        Index("ix_candidate_aliases_normalized_alias", "normalized_alias"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="RESTRICT"),
    )
    alias: Mapped[str] = mapped_column(Text)
    normalized_alias: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )

    candidate: Mapped[Candidate] = relationship(back_populates="aliases", lazy="raise")
    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="candidate_aliases", lazy="raise"
    )


class Study(Base):
    __tablename__ = "studies"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(design) = 'object'",
            name="design_shape",
        ),
        CheckConstraint(
            "enrollment >= 0",
            name="enrollment_nonnegative",
        ),
        CheckConstraint(
            "phase_tags <@ ARRAY['I', 'II', 'III', 'IV', 'early_I', 'NA']::text[] AND "
            "array_position(phase_tags, NULL) IS NULL",
            name="phase_tags_values",
        ),
        Index("ix_studies_protocol_sponsor", "protocol_number", "sponsor"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    protocol_number: Mapped[str | None] = mapped_column(Text)
    sponsor: Mapped[str | None] = mapped_column(Text)
    phase: Mapped[str | None] = mapped_column(Text)
    phase_tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    design: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str | None] = mapped_column(Text)
    countries: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    start_date: Mapped[date | None] = mapped_column(Date)
    completion_date: Mapped[date | None] = mapped_column(Date)
    enrollment: Mapped[int | None] = mapped_column(Integer)

    identifiers: Mapped[list[StudyIdentifier]] = relationship(
        back_populates="study",
        lazy="raise",
        passive_deletes="all",
    )
    cohorts: Mapped[list[Cohort]] = relationship(
        back_populates="study",
        lazy="raise",
        passive_deletes="all",
    )
    results: Mapped[list[StudyResult]] = relationship(
        back_populates="study",
        lazy="raise",
        passive_deletes="all",
    )
    events: Mapped[list[Event]] = relationship(
        back_populates="study",
        lazy="raise",
        passive_deletes="all",
    )
    candidate_links: Mapped[list[StudyCandidate]] = relationship(
        back_populates="study",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    disease_links: Mapped[list[StudyDisease]] = relationship(
        back_populates="study",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )


class StudyIdentifier(Base):
    __tablename__ = "study_identifiers"
    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "external_id",
            name="uq_study_identifiers_source_id_external_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    study_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="RESTRICT"),
        index=True,
    )
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("sources.id", ondelete="RESTRICT")
    )
    external_id: Mapped[str] = mapped_column(Text)
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )

    study: Mapped[Study] = relationship(back_populates="identifiers", lazy="raise")
    source: Mapped[Source] = relationship(
        back_populates="study_identifiers", lazy="raise"
    )
    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="study_identifiers", lazy="raise"
    )


class Cohort(Base):
    __tablename__ = "cohorts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('study', 'russian_target')",
            name="kind_values",
        ),
        CheckConstraint(
            "btrim(name) <> ''",
            name="name_nonempty",
        ),
        CheckConstraint(
            "age_min >= 0",
            name="age_min_nonnegative",
        ),
        CheckConstraint(
            "age_max >= 0",
            name="age_max_nonnegative",
        ),
        CheckConstraint(
            "jsonb_typeof(biomarkers) = 'array'",
            name="biomarkers_shape",
        ),
        CheckConstraint(
            "jsonb_typeof(criteria) = 'object'",
            name="criteria_shape",
        ),
        CheckConstraint(
            "age_min <= age_max",
            name="age_range",
        ),
        CheckConstraint(
            "(kind = 'study' AND study_id IS NOT NULL) OR (kind = 'russian_target' AND "
            "study_id IS NULL)",
            name="study_kind",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    disease_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="RESTRICT"),
        index=True,
    )
    study_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="RESTRICT"),
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    age_min: Mapped[Decimal | None] = mapped_column(Numeric)
    age_max: Mapped[Decimal | None] = mapped_column(Numeric)
    disease_form: Mapped[str | None] = mapped_column(Text)
    prior_therapy: Mapped[str | None] = mapped_column(Text)
    biomarkers: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    criteria: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))

    disease: Mapped[Disease] = relationship(back_populates="cohorts", lazy="raise")
    study: Mapped[Study | None] = relationship(back_populates="cohorts", lazy="raise")
    results: Mapped[list[StudyResult]] = relationship(
        back_populates="cohort",
        lazy="raise",
        passive_deletes="all",
    )
    market_scenarios: Mapped[list[MarketScenario]] = relationship(
        back_populates="cohort", lazy="raise", passive_deletes="all",
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="cohort",
        lazy="raise",
        passive_deletes="all",
    )
    alternatives: Mapped[list[Alternative]] = relationship(
        back_populates="cohort",
        lazy="raise",
        passive_deletes="all",
    )


class StudyResult(Base):
    __tablename__ = "study_results"
    __table_args__ = (
        CheckConstraint(
            "endpoint_type IN ('primary', 'secondary', 'safety', 'other', 'exploratory')",
            name="endpoint_type_values",
        ),
        CheckConstraint(
            "sample_size >= 0",
            name="sample_size_nonnegative",
        ),
        CheckConstraint(
            "jsonb_typeof(statistics) = 'object'",
            name="statistics_shape",
        ),
        CheckConstraint(
            "value IS NULL OR unit IS NOT NULL",
            name="value_unit",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    study_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="RESTRICT"),
        index=True,
    )
    cohort_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("cohorts.id", ondelete="RESTRICT"),
        index=True,
    )
    source_record_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )
    endpoint: Mapped[str] = mapped_column(Text)
    endpoint_key: Mapped[str | None] = mapped_column(Text)
    endpoint_type: Mapped[str] = mapped_column(Text)
    followup: Mapped[str | None] = mapped_column(Text)
    arm: Mapped[str] = mapped_column(Text)
    sample_size: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[Decimal | None] = mapped_column(Numeric)
    unit: Mapped[str | None] = mapped_column(Text)
    statistics: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    study: Mapped[Study] = relationship(back_populates="results", lazy="raise")
    cohort: Mapped[Cohort | None] = relationship(back_populates="results", lazy="raise")
    source_record: Mapped[SourceRecord] = relationship(
        back_populates="study_results", lazy="raise"
    )


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('protocol_published', 'recruitment_started', 'first_human_data', "
            "'target_study_started', 'interim_results', 'final_results', 'suspended', "
            "'terminated', 'application_submitted', 'application_accepted', 'approved', "
            "'indication_added', 'rejected', 'withdrawn', 'administrative_update')",
            name="kind_values",
        ),
        CheckConstraint(
            "kind NOT IN ('application_submitted', 'application_accepted', 'approved', "
            "'indication_added', 'rejected', 'withdrawn') "
            "OR (country IS NOT NULL AND disease_id IS NOT NULL)",
            name="registration_context",
        ),
        CheckConstraint(
            "kind NOT IN ('protocol_published', 'recruitment_started', 'first_human_data', "
            "'target_study_started', 'interim_results', 'final_results', 'suspended', 'terminated') "
            "OR study_id IS NOT NULL",
            name="clinical_context",
        ),
        CheckConstraint(
            "date_precision IN ('day', 'month', 'year', 'unknown')",
            name="date_precision_values",
        ),
        CheckConstraint(
            "signal IN ('positive', 'negative', 'neutral', 'unknown')",
            name="signal_values",
        ),
        Index("ix_events_date_kind", "event_date", "kind"),
        Index("ix_events_candidate_date", "candidate_id", "event_date"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID,
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="RESTRICT"),
    )
    study_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="RESTRICT"),
        index=True,
    )
    disease_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="RESTRICT"),
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    event_date: Mapped[date | None] = mapped_column(Date)
    date_precision: Mapped[str] = mapped_column(Text)
    publication_date: Mapped[date | None] = mapped_column(Date)
    summary: Mapped[str | None] = mapped_column(Text)
    signal: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    fingerprint: Mapped[str] = mapped_column(Text, unique=True)

    candidate: Mapped[Candidate] = relationship(back_populates="events", lazy="raise")
    study: Mapped[Study | None] = relationship(back_populates="events", lazy="raise")
    disease: Mapped[Disease | None] = relationship(
        back_populates="events", lazy="raise"
    )
    record_links: Mapped[list[EventRecord]] = relationship(
        back_populates="event",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
