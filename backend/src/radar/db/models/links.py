from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar.db.base import Base

if TYPE_CHECKING:
    from .analysis import (
        Patent,
    )
    from .clinical import (
        Candidate,
        Disease,
        Event,
        Study,
    )
    from .monitoring import (
        Snapshot,
        SourceRecord,
    )


class StudyCandidate(Base):
    __tablename__ = "study_candidates"
    __table_args__ = (
        CheckConstraint(
            "role IN ('investigational', 'comparator', 'background', 'unknown')",
            name="role_values",
        ),
    )

    study_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    role: Mapped[str] = mapped_column(Text, primary_key=True)

    study: Mapped[Study] = relationship(back_populates="candidate_links", lazy="raise")
    candidate: Mapped[Candidate] = relationship(
        back_populates="study_links", lazy="raise"
    )


class StudyDisease(Base):
    __tablename__ = "study_diseases"

    study_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("studies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    disease_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )

    study: Mapped[Study] = relationship(back_populates="disease_links", lazy="raise")
    disease: Mapped[Disease] = relationship(back_populates="study_links", lazy="raise")


class CandidateDisease(Base):
    __tablename__ = "candidate_diseases"

    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="CASCADE"),
        primary_key=True,
    )
    disease_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("diseases.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    source_record_id: Mapped[UUID | None] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        index=True,
    )

    candidate: Mapped[Candidate] = relationship(
        back_populates="disease_links", lazy="raise"
    )
    disease: Mapped[Disease] = relationship(
        back_populates="candidate_links", lazy="raise"
    )
    source_record: Mapped[SourceRecord | None] = relationship(
        back_populates="candidate_disease_links", lazy="raise"
    )


class CandidatePatent(Base):
    __tablename__ = "candidate_patents"

    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("candidates.id", ondelete="CASCADE"),
        primary_key=True,
    )
    patent_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("patents.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    relevance: Mapped[str | None] = mapped_column(Text)

    candidate: Mapped[Candidate] = relationship(
        back_populates="patent_links", lazy="raise"
    )
    patent: Mapped[Patent] = relationship(
        back_populates="candidate_links", lazy="raise"
    )


class SnapshotRecord(Base):
    __tablename__ = "snapshot_records"

    snapshot_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        primary_key=True,
    )
    source_record_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )

    snapshot: Mapped[Snapshot] = relationship(
        back_populates="record_links", lazy="raise"
    )
    source_record: Mapped[SourceRecord] = relationship(
        back_populates="snapshot_links", lazy="raise"
    )


class EventRecord(Base):
    __tablename__ = "event_records"

    event_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
    )
    source_record_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("source_records.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )

    event: Mapped[Event] = relationship(back_populates="record_links", lazy="raise")
    source_record: Mapped[SourceRecord] = relationship(
        back_populates="event_links", lazy="raise"
    )
