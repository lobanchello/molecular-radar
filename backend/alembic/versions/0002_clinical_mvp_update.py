"""Extend clinical vocabulary, candidate products and study result metadata."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002"
down_revision: str = "0001"
branch_labels: str | None = None
depends_on: str | None = None

_CHECKS = (
    (
        "candidate_aliases",
        "ck_candidate_aliases_kind_values",
        "kind IN ('inn', 'code', 'trade', 'synonym', 'other')",
        "kind IN ('inn', 'code', 'trade', 'synonym', 'other', 'local_name', 'transliteration')",
    ),
    (
        "study_candidates",
        "ck_study_candidates_role_values",
        "role IN ('investigational', 'comparator', 'background')",
        "role IN ('investigational', 'comparator', 'background', 'unknown')",
    ),
    (
        "study_results",
        "ck_study_results_endpoint_type_values",
        "endpoint_type IN ('primary', 'secondary', 'safety', 'other')",
        "endpoint_type IN ('primary', 'secondary', 'safety', 'other', 'exploratory')",
    ),
)


def upgrade() -> None:
    for table, column in (
        ("diseases", "related_terms"),
        ("candidates", "products"),
        ("candidates", "classification_codes"),
    ):
        op.add_column(
            table,
            sa.Column(
                column,
                postgresql.JSONB(),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
        )
    op.add_column("study_results", sa.Column("endpoint_key", sa.Text(), nullable=True))
    op.add_column(
        "study_results",
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    for table, name, _, expanded in _CHECKS:
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, expanded)


def downgrade() -> None:
    # Keep the validation and restored checks atomic against concurrent writers.
    op.execute(
        "LOCK TABLE candidate_aliases, study_candidates, study_results "
        "IN ACCESS EXCLUSIVE MODE"
    )
    for table, name, original, _ in _CHECKS:
        op.execute(
            f"""
            DO $guard$
            BEGIN
                IF EXISTS (SELECT 1 FROM {table} WHERE NOT ({original})) THEN
                    RAISE EXCEPTION
                        'Cannot downgrade 0002: %.% rejects values in use. Migrate those rows explicitly first.',
                        '{table}', '{name}';
                END IF;
            END
            $guard$;
            """
        )
    for table, name, original, _ in reversed(_CHECKS):
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, original)
    op.drop_column("study_results", "published_at")
    op.drop_column("study_results", "endpoint_key")
    op.drop_column("candidates", "classification_codes")
    op.drop_column("candidates", "products")
    op.drop_column("diseases", "related_terms")
