"""Persistent vector cache for public, versioned evidence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from radar.db.models.retrieval import Vector

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    # Extension installation is an explicit admin operation (Compose vector-init).
    op.create_table(
        "evidence_chunks",
        sa.Column("source_record_id", postgresql.UUID(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_record_id"], ["source_records.id"], ondelete="CASCADE",
            name=op.f("fk_evidence_chunks_source_record_id_source_records"),
        ),
        sa.PrimaryKeyConstraint(
            "source_record_id", "start_offset", "end_offset", "model",
            name=op.f("pk_evidence_chunks"),
        ),
    )


def downgrade():
    op.drop_table("evidence_chunks")
