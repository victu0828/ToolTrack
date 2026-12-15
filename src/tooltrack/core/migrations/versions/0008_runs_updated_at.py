"""跑貨紀錄記下最後更動時間，清單才能把最近改過的排在最前面

Revision ID: 0008
Revises: 0007

runs 多一欄 updated_at（新增、修改跑貨，或增刪改它的重測紀錄時更新）。
既有的資料沒有這個資訊，先填入結束時間；還沒結束的填開始時間。
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("updated_at", sa.Text))
    op.execute("UPDATE runs SET updated_at = COALESCE(end_time, start_time)")


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("updated_at")
