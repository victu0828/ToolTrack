"""Actions 模組：待辦事項清單，分類與欄位可以自己定義

Revision ID: 0007
Revises: 0006

新增四張表：
  action_categories  分類，可自行增改
  action_fields      自訂欄位（名稱自己取，內容是文字）
  actions            待辦事項，一筆一件事：機台、分類、內容、負責人、期限、是否完成
  action_values      各筆 action 在自訂欄位填的內容
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("action_categories", "action_fields"):
        op.create_table(
            name,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
            sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
        )
    op.create_table(
        "actions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("action_categories.id")),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("owner", sa.Text),
        sa.Column("due_date", sa.Text),
        sa.Column("done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("done_at", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
    )
    op.create_table(
        "action_values",
        sa.Column("action_id", sa.Integer, sa.ForeignKey("actions.id"), primary_key=True),
        sa.Column("field_id", sa.Integer, sa.ForeignKey("action_fields.id"), primary_key=True),
        sa.Column("value", sa.Text, nullable=False),
    )
    op.create_index("ix_actions_tool_id", "actions", ["tool_id"])
    op.create_index("ix_actions_done", "actions", ["done"])


def downgrade() -> None:
    op.drop_table("action_values")
    op.drop_table("actions")
    op.drop_table("action_fields")
    op.drop_table("action_categories")
