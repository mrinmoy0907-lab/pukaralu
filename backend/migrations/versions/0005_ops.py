"""operations: documents (alerts, tasks, cases, sources, rules, layouts ...) and time series

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

J = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "ops_docs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(40), nullable=False, index=True),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("data", J, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("site_id", "kind", "key", name="uq_ops_doc"),
    )
    op.create_table(
        "ops_series",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("t", sa.Float, nullable=False),
        sa.Column("data", J, nullable=False),
    )
    op.create_index("ix_ops_series_site_day_t", "ops_series", ["site_id", "day", "t"])


def downgrade() -> None:
    op.drop_table("ops_series")
    op.drop_table("ops_docs")
