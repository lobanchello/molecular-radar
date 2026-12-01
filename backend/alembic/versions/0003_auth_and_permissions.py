"""Add users, login sessions, private runs and read-only run grants.

This revision deliberately refuses to assign existing reports to an arbitrary
owner. A database containing old reports needs a reviewed ownership backfill
before applying this strict migration. Nothing is deleted or made public.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str = "0002"
branch_labels: str | None = None
depends_on: str | None = None

_OLD_DOSSIER_UQ = "uq_dossiers_candidate_id_disease_id_snapshot_id_version"
_NEW_DOSSIER_UQ = "uq_dossiers_run_id_candidate_id_version"


def upgrade() -> None:
    # Also works when generating offline SQL. PostgreSQL transactional DDL
    # makes the guard and following schema changes a single migration.
    op.execute("LOCK TABLE runs, dossiers IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM runs) OR EXISTS (SELECT 1 FROM dossiers) THEN
                RAISE EXCEPTION
                    'Cannot upgrade 0003: existing reports need an explicit ownership backfill. No data has been changed.';
            END IF;
        END
        $guard$;
        """
    )
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("username ~ '^[A-Za-z0-9_.-]{3,64}$'", name=op.f("ck_users_username_format")),
        sa.CheckConstraint("btrim(password_hash) <> ''", name=op.f("ck_users_password_hash_nonempty")),
        sa.CheckConstraint("role IN ('viewer', 'researcher', 'admin')", name=op.f("ck_users_role_values")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index("uq_users_username_lower", "users", [sa.text("lower(username)")], unique=True)
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("refresh_jti", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_auth_sessions_expiry_order")),
        sa.CheckConstraint("revoked_at IS NULL OR revoked_at >= created_at", name=op.f("ck_auth_sessions_revocation_order")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE", name=op.f("fk_auth_sessions_user_id_users")),
        sa.UniqueConstraint("refresh_jti", name=op.f("uq_auth_sessions_refresh_jti")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
    )
    op.create_index(op.f("ix_auth_sessions_user_id"), "auth_sessions", ["user_id"])
    op.create_index(op.f("ix_auth_sessions_expires_at"), "auth_sessions", ["expires_at"])

    op.add_column("runs", sa.Column("owner_id", sa.UUID(), nullable=False))
    op.create_foreign_key(op.f("fk_runs_owner_id_users"), "runs", "users", ["owner_id"], ["id"], ondelete="RESTRICT")
    op.create_index(op.f("ix_runs_owner_id"), "runs", ["owner_id"])

    op.create_table(
        "run_permissions",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE", name=op.f("fk_run_permissions_run_id_runs")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE", name=op.f("fk_run_permissions_user_id_users")),
        sa.PrimaryKeyConstraint("run_id", "user_id", name=op.f("pk_run_permissions")),
    )
    op.create_index(op.f("ix_run_permissions_user_id"), "run_permissions", ["user_id"])

    op.add_column("dossiers", sa.Column("run_id", sa.UUID(), nullable=False))
    op.create_foreign_key(op.f("fk_dossiers_run_id_runs"), "dossiers", "runs", ["run_id"], ["id"], ondelete="RESTRICT")
    op.create_index(op.f("ix_dossiers_run_id"), "dossiers", ["run_id"])
    # The previous unique key was also the only index starting with candidate_id.
    op.create_index(op.f("ix_dossiers_candidate_id"), "dossiers", ["candidate_id"])
    op.drop_constraint(op.f(_OLD_DOSSIER_UQ), "dossiers", type_="unique")
    op.create_unique_constraint(op.f(_NEW_DOSSIER_UQ), "dossiers", ["run_id", "candidate_id", "version"])


def downgrade() -> None:
    # Never silently discard passwords, permissions or ownership information.
    op.execute("LOCK TABLE users, auth_sessions, run_permissions, runs, dossiers IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM users)
                OR EXISTS (SELECT 1 FROM auth_sessions)
                OR EXISTS (SELECT 1 FROM run_permissions)
                OR EXISTS (SELECT 1 FROM runs)
                OR EXISTS (SELECT 1 FROM dossiers) THEN
                RAISE EXCEPTION
                    'Cannot downgrade 0003: auth or report data exists. Use an explicitly reviewed migration or restore a backup.';
            END IF;
        END
        $guard$;
        """
    )
    op.drop_constraint(op.f(_NEW_DOSSIER_UQ), "dossiers", type_="unique")
    op.create_unique_constraint(op.f(_OLD_DOSSIER_UQ), "dossiers", ["candidate_id", "disease_id", "snapshot_id", "version"])
    op.drop_index(op.f("ix_dossiers_candidate_id"), table_name="dossiers")
    op.drop_index(op.f("ix_dossiers_run_id"), table_name="dossiers")
    op.drop_constraint(op.f("fk_dossiers_run_id_runs"), "dossiers", type_="foreignkey")
    op.drop_column("dossiers", "run_id")
    op.drop_index(op.f("ix_run_permissions_user_id"), table_name="run_permissions")
    op.drop_table("run_permissions")
    op.drop_index(op.f("ix_runs_owner_id"), table_name="runs")
    op.drop_constraint(op.f("fk_runs_owner_id_users"), "runs", type_="foreignkey")
    op.drop_column("runs", "owner_id")
    op.drop_index(op.f("ix_auth_sessions_expires_at"), table_name="auth_sessions")
    op.drop_index(op.f("ix_auth_sessions_user_id"), table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_index("uq_users_username_lower", table_name="users")
    op.drop_table("users")
