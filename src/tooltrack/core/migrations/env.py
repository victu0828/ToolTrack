"""Alembic 執行環境。連線由程式傳入（見 core/startup.py）。"""

from alembic import context

config = context.config
connection = config.attributes.get("connection")

if connection is None:
    raise RuntimeError("migrations must be run through tooltrack.core.startup")

context.configure(connection=connection, target_metadata=None, render_as_batch=True)

with context.begin_transaction():
    context.run_migrations()
