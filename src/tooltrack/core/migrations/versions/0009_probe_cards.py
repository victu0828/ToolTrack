"""探針卡模組：每台機台裝哪張卡、哪些卡閒置、換卡紀錄，欄位可以自己定義

Revision ID: 0009
Revises: 0008

新增四張表：
  probe_card_fields  自訂欄位（名稱自己取，內容是文字，記在探針卡上）
  probe_cards        探針卡：卡號、目前裝在哪一台（空的 = 閒置）、備註、是否使用中
  probe_card_values  各張卡在自訂欄位填的內容
  probe_card_log     換卡紀錄：哪張卡、什麼時候、從哪一台換到哪一台
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "probe_card_fields",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "probe_cards",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("card_no", sa.Text, nullable=False, unique=True),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("note", sa.Text),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
    )
    op.create_table(
        "probe_card_values",
        sa.Column("card_id", sa.Integer, sa.ForeignKey("probe_cards.id"), primary_key=True),
        sa.Column("field_id", sa.Integer, sa.ForeignKey("probe_card_fields.id"), primary_key=True),
        sa.Column("value", sa.Text, nullable=False),
    )
    op.create_table(
        "probe_card_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("card_id", sa.Integer, sa.ForeignKey("probe_cards.id"), nullable=False),
        sa.Column("from_tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("to_tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("changed_at", sa.Text, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("ix_probe_cards_tool_id", "probe_cards", ["tool_id"])
    op.create_index("ix_probe_card_log_card_id", "probe_card_log", ["card_id"])


def downgrade() -> None:
    op.drop_table("probe_card_log")
    op.drop_table("probe_card_values")
    op.drop_table("probe_cards")
    op.drop_table("probe_card_fields")
