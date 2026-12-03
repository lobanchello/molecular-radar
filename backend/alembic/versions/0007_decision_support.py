"""Add optional assessment provenance to 3.4 records."""

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("recommendations", Column("assessment", JSONB(none_as_null=True)))
    op.add_column("market_scenarios", Column("cohort_id", UUID()))
    op.create_index(
        op.f("ix_market_scenarios_cohort_id"), "market_scenarios", ["cohort_id"]
    )
    op.create_foreign_key(
        "fk_market_scenarios_cohort_id_cohorts",
        "market_scenarios",
        "cohorts",
        ["cohort_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade():
    op.drop_constraint(
        "fk_market_scenarios_cohort_id_cohorts", "market_scenarios", type_="foreignkey"
    )
    op.drop_index(op.f("ix_market_scenarios_cohort_id"), table_name="market_scenarios")
    op.drop_column("market_scenarios", "cohort_id")
    op.drop_column("recommendations", "assessment")
