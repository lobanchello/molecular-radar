"""Scope disease profiles to their owners and validate existing login data."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

NAME = "lower(btrim(regexp_replace(name_en, '[[:space:]]+', ' ', 'g')))"
SUBTYPE = "lower(btrim(regexp_replace(subtype, '[[:space:]]+', ' ', 'g')))"


def upgrade():
    op.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
    op.execute("""
        DO $preflight$
        BEGIN
            IF EXISTS (SELECT 1 FROM users WHERE username !~ '^[A-Za-z0-9_.-]{3,64}$') THEN
                RAISE EXCEPTION 'Invalid legacy usernames exist. Run the login audit and agree corrections with account owners before retrying.';
            END IF;
            IF EXISTS (
                SELECT 1 FROM users GROUP BY lower(username) HAVING count(*) > 1
            ) THEN
                RAISE EXCEPTION 'Case-insensitive legacy username conflicts exist. Resolve them explicitly before retrying.';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conrelid = 'users'::regclass AND conname = 'ck_users_username_format'
            ) THEN
                ALTER TABLE users ADD CONSTRAINT ck_users_username_format
                    CHECK (username ~ '^[A-Za-z0-9_.-]{3,64}$');
            END IF;
        END
        $preflight$;
        """)
    op.execute(
        f"""
        DO $preflight$
        BEGIN
            IF EXISTS (SELECT 1 FROM diseases GROUP BY {NAME}, {SUBTYPE} HAVING count(*) > 1) THEN
                RAISE EXCEPTION 'Legacy diseases collide after normalization. Review them before retrying; no profiles were merged.';
            END IF;
        END
        $preflight$;
        """
    )
    op.add_column("diseases", sa.Column("owner_id", postgresql.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_diseases_owner_id_users"),
        "diseases",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "uq_diseases_owner_normalized_name_subtype",
        "diseases",
        ["owner_id", sa.text(NAME), sa.text(SUBTYPE)],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint("uq_diseases_name_en_subtype", "diseases", type_="unique")


def downgrade():
    op.execute("""
        LOCK TABLE diseases IN ACCESS EXCLUSIVE MODE;
        """)
    op.execute("""
        DO $preflight$
        BEGIN
            IF EXISTS (SELECT 1 FROM diseases WHERE owner_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Private disease profiles exist. Downgrade would expose them; preserve or explicitly resolve them first.';
            END IF;
        END
        $preflight$;
        """)
    op.create_unique_constraint(
        "uq_diseases_name_en_subtype",
        "diseases",
        ["name_en", "subtype"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_index("uq_diseases_owner_normalized_name_subtype", table_name="diseases")
    op.drop_constraint(
        op.f("fk_diseases_owner_id_users"), "diseases", type_="foreignkey"
    )
    op.drop_column("diseases", "owner_id")
