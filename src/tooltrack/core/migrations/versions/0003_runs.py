"""Run 貨模組：runs、retests

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("wafer_id", sa.Text, nullable=False),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("run_date", sa.Text, nullable=False),
        sa.Column("start_time", sa.Text, nullable=False),
        sa.Column("end_time", sa.Text),
        sa.Column("fail_die", sa.Integer, nullable=False, server_default="0"),
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id")),
        sa.Column("note", sa.Text),
    )
    op.create_table(
        "retests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("retest_start", sa.Text, nullable=False),
        sa.Column("retest_end", sa.Text),
        sa.Column("note", sa.Text),
    )
    op.create_index("ix_runs_tool_id", "runs", ["tool_id"])
    op.create_index("ix_runs_run_date", "runs", ["run_date"])
    op.create_index("ix_retests_run_id", "retests", ["run_id"])


def downgrade() -> None:
    op.drop_table("retests")
    op.drop_table("runs")
