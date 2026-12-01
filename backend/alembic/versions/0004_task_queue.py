"""Durable job attempts and leases (no new tables)."""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("runs", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("runs", sa.Column("attempt_id", sa.UUID(), nullable=True))
    for name in ("last_enqueued_at", "next_retry_at", "heartbeat_at"):
        op.add_column("runs", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("trace_id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")))
    op.create_check_constraint(op.f("ck_runs_attempt_count_nonnegative"), "runs", "attempt_count >= 0")
    op.create_index("ix_runs_queue_pending", "runs", ["status", "next_retry_at", "last_enqueued_at"])
    op.create_index("ix_runs_queue_heartbeat", "runs", ["status", "heartbeat_at"])


def downgrade():
    op.execute("LOCK TABLE runs IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM runs WHERE status IN ('pending', 'running')) THEN
        RAISE EXCEPTION 'Cannot downgrade with unfinished runs'; END IF; END $$""")
    op.drop_index("ix_runs_queue_heartbeat", table_name="runs")
    op.drop_index("ix_runs_queue_pending", table_name="runs")
    op.drop_constraint(op.f("ck_runs_attempt_count_nonnegative"), "runs", type_="check")
    for name in ("trace_id", "heartbeat_at", "next_retry_at", "last_enqueued_at", "attempt_id", "attempt_count"):
        op.drop_column("runs", name)
