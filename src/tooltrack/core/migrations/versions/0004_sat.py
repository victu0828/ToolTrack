"""SAT 模組：sat_sessions、sat_items

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sat_sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id"), nullable=False),
        sa.Column("sat_date", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("note", sa.Text),
    )
    op.create_table(
        "sat_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("sat_sessions.id"), nullable=False),
        sa.Column("item_no", sa.Text),
        sa.Column("result", sa.Text),
        sa.Column("value", sa.Text),
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id")),
        sa.Column("note", sa.Text),
    )
    op.create_index("ix_sat_sessions_tool_id", "sat_sessions", ["tool_id"])
    op.create_index("ix_sat_items_session_id", "sat_items", ["session_id"])


def downgrade() -> None:
    op.drop_table("sat_items")
    op.drop_table("sat_sessions")
