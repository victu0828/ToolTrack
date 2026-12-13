"""事件模組：不分機台的整體事件（量產準備、Move-in、pre-SAT、SAT…）

Revision ID: 0006
Revises: 0005

新增四張表：
  event_types   事件類型，可自行增改
  event_stages  各類型自己的階段清單（例如 Move-in：規劃 → 到廠 → 安裝 → …）
  events        事件，一筆一件事。狀態流程與 issue 相同，另有可自訂的階段
  event_log     事件的狀態與階段變更紀錄（時間統計的唯一資料來源）
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    types = op.create_table(
        "event_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    stages = op.create_table(
        "event_stages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("type_id", sa.Integer, sa.ForeignKey("event_types.id"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("type_id", sa.Integer, sa.ForeignKey("event_types.id"), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("stage_id", sa.Integer, sa.ForeignKey("event_stages.id")),
        sa.Column("related_party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id")),
        sa.Column("target_date", sa.Text),
        sa.Column("next_action", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.Column("closed_at", sa.Text),
    )
    op.create_table(
        "event_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id"), nullable=False),
        sa.Column("old_status", sa.Text),
        sa.Column("new_status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("stage_id", sa.Integer, sa.ForeignKey("event_stages.id")),
        sa.Column("changed_at", sa.Text, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("ix_event_stages_type_id", "event_stages", ["type_id"])
    op.create_index("ix_events_type_id", "events", ["type_id"])
    op.create_index("ix_events_status", "events", ["status"])
    op.create_index("ix_events_tool_id", "events", ["tool_id"])
    op.create_index("ix_event_log_event_id", "event_log", ["event_id", "changed_at"])

    op.bulk_insert(types, [
        {"id": 1, "name": "量產準備", "sort_order": 10, "is_active": 1},
        {"id": 2, "name": "Move-in", "sort_order": 20, "is_active": 1},
        {"id": 3, "name": "pre-SAT", "sort_order": 30, "is_active": 1},
        {"id": 4, "name": "SAT", "sort_order": 40, "is_active": 1},
        {"id": 5, "name": "其他", "sort_order": 50, "is_active": 1},
    ])
    op.bulk_insert(stages, [
        {"type_id": 2, "name": name, "sort_order": (index + 1) * 10, "is_active": 1}
        for index, name in enumerate(["規劃", "到廠", "安裝", "pre-SAT", "SAT", "交機"])
    ])


def downgrade() -> None:
    op.drop_table("event_log")
    op.drop_table("events")
    op.drop_table("event_stages")
    op.drop_table("event_types")
