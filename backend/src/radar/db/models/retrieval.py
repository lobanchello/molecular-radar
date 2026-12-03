"""Immutable source chunk vectors; access always goes through an authorized corpus."""
from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import UserDefinedType
from typing import TYPE_CHECKING
from uuid import UUID

from radar.db.base import Base

if TYPE_CHECKING:
    from .monitoring import SourceRecord


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions=1024):
        self.dimensions = dimensions

    def get_col_spec(self, **kw):
        return f"vector({self.dimensions})"


ischema_names.setdefault("vector", Vector)


class EvidenceChunk(Base):
    __tablename__ = "evidence_chunks"

    source_record_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("source_records.id", ondelete="CASCADE"), primary_key=True
    )
    start_offset: Mapped[int] = mapped_column(Integer, primary_key=True)
    end_offset: Mapped[int] = mapped_column(Integer, primary_key=True)
    model: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[str] = mapped_column(Vector(1024), nullable=False)

    source_record: Mapped["SourceRecord"] = relationship(
        back_populates="evidence_chunks", lazy="raise",
    )
