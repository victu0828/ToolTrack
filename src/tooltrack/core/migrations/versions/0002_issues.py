"""Issue 模組：issues、issue_log

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "issues",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id"), nullable=False),
        sa.Column("submodule", sa.Text),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("categories.id")),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("next_action", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.Column("closed_at", sa.Text),
    )
    op.create_table(
        "issue_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id"), nullable=False),
        sa.Column("old_status", sa.Text),
        sa.Column("new_status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("changed_at", sa.Text, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("ix_issues_tool_id", "issues", ["tool_id"])
    op.create_index("ix_issues_status", "issues", ["status"])
    op.create_index("ix_issue_log_issue_id", "issue_log", ["issue_id", "changed_at"])


def downgrade() -> None:
    op.drop_table("issue_log")
    op.drop_table("issues")
