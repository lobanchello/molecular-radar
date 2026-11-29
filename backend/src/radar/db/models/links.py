from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from radar.db.base import Base


class StudyCandidate(Base):
    __tablename__ = "study_candidates"
    __table_args__ = (
        CheckConstraint(
            "role IN ('investigational', 'comparator', 'background')",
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
