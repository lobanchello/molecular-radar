"""Users, login sessions and read-only grants for a radar run."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar.db.base import Base

if TYPE_CHECKING:
    from .clinical import Disease
    from .monitoring import Run


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("username ~ '^[A-Za-z0-9_.-]{3,64}$'", name="username_format"),
        CheckConstraint("btrim(password_hash) <> ''", name="password_hash_nonempty"),
        CheckConstraint(
            "role IN ('viewer', 'researcher', 'admin')", name="role_values"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID, primary_key=True, server_default=text("gen_random_uuid()")
    )
    username: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    # The registration schema will require an explicit viewer/researcher choice.
    # There is deliberately no implicit role default in the database.
    role: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )
    owned_runs: Mapped[list[Run]] = relationship(
        back_populates="owner", lazy="raise", passive_deletes="all"
    )
    disease_profiles: Mapped[list[Disease]] = relationship(
        back_populates="owner", lazy="raise", passive_deletes="all"
    )
    run_permissions: Mapped[list[RunPermission]] = relationship(
        back_populates="user",
        lazy="raise",
        cascade="save-update, merge, delete, delete-orphan",
        passive_deletes=True,
    )


# A database constraint, not just an application-level duplicate check.
Index("uq_users_username_lower", func.lower(User.username), unique=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="expiry_order"),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at", name="revocation_order"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID, primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Only the current token identifier is stored; never the JWT itself.
    refresh_jti: Mapped[UUID] = mapped_column(PG_UUID, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions", lazy="raise")


class RunPermission(Base):
    """Membership grants read access only; the owner is recorded on Run."""

    __tablename__ = "run_permissions"

    run_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    run: Mapped[Run] = relationship(back_populates="permissions", lazy="raise")
    user: Mapped[User] = relationship(back_populates="run_permissions", lazy="raise")
