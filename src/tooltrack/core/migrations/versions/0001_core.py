"""共用表與預設資料

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    party_types = op.create_table(
        "party_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "parties",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("type_id", sa.Integer, sa.ForeignKey("party_types.id"), nullable=False),
        sa.Column("region", sa.Text),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    pending_reasons = op.create_table(
        "pending_reasons",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
        sa.Column("party_type_id", sa.Integer, sa.ForeignKey("party_types.id")),
        sa.Column("requires_note", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_table(
        "tools",
        sa.Column("tool_id", sa.Text, primary_key=True),
        sa.Column("note", sa.Text),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("parties.id")),
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("categories.id")),
    )
    op.create_index("ix_parties_type_id", "parties", ["type_id"])
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"])

    op.bulk_insert(party_types, [
        {"id": 1, "name": "Fab", "sort_order": 10, "is_active": 1},
        {"id": 2, "name": "Fabless", "sort_order": 20, "is_active": 1},
        {"id": 3, "name": "ATE", "sort_order": 30, "is_active": 1},
        {"id": 4, "name": "原廠", "sort_order": 40, "is_active": 1},
    ])
    op.bulk_insert(pending_reasons, [
        {"id": 1, "name": "等料", "sort_order": 10, "is_active": 1, "party_type_id": None, "requires_note": 0},
        {"id": 2, "name": "等客戶（Fab）", "sort_order": 20, "is_active": 1, "party_type_id": 1, "requires_note": 0},
        {"id": 3, "name": "等客戶（Fabless）", "sort_order": 30, "is_active": 1, "party_type_id": 2, "requires_note": 0},
        {"id": 4, "name": "等 ATE 廠商", "sort_order": 40, "is_active": 1, "party_type_id": 3, "requires_note": 0},
        {"id": 5, "name": "等原廠", "sort_order": 50, "is_active": 1, "party_type_id": 4, "requires_note": 0},
        {"id": 6, "name": "其他", "sort_order": 60, "is_active": 1, "party_type_id": None, "requires_note": 1},
    ])


def downgrade() -> None:
    op.drop_table("categories")
    op.drop_table("tools")
    op.drop_table("pending_reasons")
    op.drop_table("parties")
    op.drop_table("party_types")
