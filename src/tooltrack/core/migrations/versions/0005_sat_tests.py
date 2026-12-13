"""SAT 分頁改版：測試改成像 issue 一樣一筆一筆追蹤

Revision ID: 0005
Revises: 0004

新增四張表：
  sat_categories  測試大分類（SAT / Qualification / Verification / Test case…，可自行增改）
  sat_templates   各大分類底下預先定義的標準測試
  sat_tests       測試紀錄，一筆一個測試項目、一個結果
  sat_test_log    測試的狀態變更紀錄（時間統計的唯一資料來源）

舊的 sat_sessions / sat_items 依照「MINOR 版本只做新增」的規則保留不動，
裡面已有的項目會複製成新的測試紀錄。舊表預計在下一個 MAJOR 版本移除。
"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

ISO_FMT = "%Y-%m-%dT%H:%M:%SZ"
LEGACY_NOTE = "由舊版 SAT 表格轉入"


def upgrade() -> None:
    categories = op.create_table(
        "sat_categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "sat_templates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("sat_categories.id"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
    )
    tests = op.create_table(
        "sat_tests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tool_id", sa.Text, sa.ForeignKey("tools.tool_id"), nullable=False),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("sat_categories.id"), nullable=False),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("sat_templates.id")),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("result", sa.Text),
        sa.Column("result_note", sa.Text),
        sa.Column("next_action", sa.Text),
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id")),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.Column("closed_at", sa.Text),
    )
    log = op.create_table(
        "sat_test_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_id", sa.Integer, sa.ForeignKey("sat_tests.id"), nullable=False),
        sa.Column("old_status", sa.Text),
        sa.Column("new_status", sa.Text, nullable=False),
        sa.Column("pending_reason_id", sa.Integer, sa.ForeignKey("pending_reasons.id")),
        sa.Column("party_id", sa.Integer, sa.ForeignKey("parties.id")),
        sa.Column("changed_at", sa.Text, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("ix_sat_templates_category_id", "sat_templates", ["category_id"])
    op.create_index("ix_sat_tests_tool_id", "sat_tests", ["tool_id"])
    op.create_index("ix_sat_tests_category_id", "sat_tests", ["category_id"])
    op.create_index("ix_sat_tests_status", "sat_tests", ["status"])
    op.create_index("ix_sat_test_log_test_id", "sat_test_log", ["test_id", "changed_at"])

    op.bulk_insert(categories, [
        {"id": 1, "name": "SAT", "sort_order": 10, "is_active": 1},
        {"id": 2, "name": "Qualification", "sort_order": 20, "is_active": 1},
        {"id": 3, "name": "Verification", "sort_order": 30, "is_active": 1},
        {"id": 4, "name": "Test case", "sort_order": 40, "is_active": 1},
    ])
    _copy_legacy_items(op.get_bind(), tests, log)


def _copy_legacy_items(conn, tests, log) -> None:
    """把舊 SAT 表格的每個項目複製成一筆測試紀錄，歸在「SAT」大分類。

    有結果的項目視為已完成（Closed），沒有結果的維持 Open。
    舊資料只有日期沒有時間，開立時間以該日 00:00 UTC 記錄。
    """
    now = datetime.now(timezone.utc).replace(microsecond=0).strftime(ISO_FMT)
    rows = conn.execute(sa.text(
        "select i.item_no, i.result, i.value, i.issue_id, i.note, s.tool_id, s.sat_date "
        "from sat_items i join sat_sessions s on s.id = i.session_id order by s.sat_date, i.id"
    )).mappings().all()
    for row in rows:
        opened = min(f"{row['sat_date']}T00:00:00Z", now)
        result = row["result"] or ""
        done = bool(result)
        inserted = conn.execute(tests.insert().values(
            tool_id=row["tool_id"], category_id=1, template_id=None,
            title=row["item_no"] or "SAT", description=row["note"] or "",
            status="Closed" if done else "Open", result=result, result_note=row["value"] or "",
            next_action="", issue_id=row["issue_id"],
            created_at=opened, updated_at=now, closed_at=opened if done else None))
        test_id = inserted.inserted_primary_key[0]
        entries = [{"test_id": test_id, "old_status": None, "new_status": "Open",
                    "changed_at": opened, "note": LEGACY_NOTE, "created_at": now}]
        if done:
            entries.append({"test_id": test_id, "old_status": "Open", "new_status": "Closed",
                            "changed_at": opened, "note": f"Result: {result}", "created_at": now})
        for entry in entries:
            conn.execute(log.insert().values(**entry))


def downgrade() -> None:
    op.drop_table("sat_test_log")
    op.drop_table("sat_tests")
    op.drop_table("sat_templates")
    op.drop_table("sat_categories")
