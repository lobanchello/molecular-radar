"""Schema-level tests; authentication behavior is tested in the next stage."""

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from radar.db.models import AuthSession, Base, Dossier, Run, RunPermission, User


def test_user_ddl_and_case_insensitive_uniqueness():
    table = User.__table__
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    assert set(table.c.keys()) == {
        "id",
        "username",
        "password_hash",
        "role",
        "is_active",
        "created_at",
    }
    assert "role IN ('viewer', 'researcher', 'admin')" in ddl
    assert table.c.role.server_default is None
    assert "password_hash TEXT NOT NULL" in ddl
    index = next(i for i in table.indexes if i.name == "uq_users_username_lower")
    assert index.unique
    assert "lower(username)" in str(
        CreateIndex(index).compile(dialect=postgresql.dialect())
    )


def test_sessions_store_identifier_not_token():
    table = AuthSession.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "refresh_jti",
        "created_at",
        "expires_at",
        "revoked_at",
    }
    assert table.c.refresh_jti.unique
    assert table.c.revoked_at.nullable
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    assert "expires_at > created_at" in ddl
    assert "revoked_at IS NULL OR revoked_at >= created_at" in ddl


def test_private_report_keys_and_version_scope():
    assert not Run.__table__.c.owner_id.nullable
    assert not Dossier.__table__.c.run_id.nullable
    assert (
        next(iter(Run.__table__.c.owner_id.foreign_keys)).target_fullname == "users.id"
    )
    assert (
        next(iter(Dossier.__table__.c.run_id.foreign_keys)).target_fullname == "runs.id"
    )
    assert tuple(RunPermission.__table__.primary_key.columns.keys()) == (
        "run_id",
        "user_id",
    )
    constraints = [
        c for c in Dossier.__table__.constraints if isinstance(c, UniqueConstraint)
    ]
    assert any(
        tuple(c.columns.keys()) == ("run_id", "candidate_id", "version")
        for c in constraints
    )
    assert {"users", "auth_sessions", "run_permissions"} <= set(Base.metadata.tables)
