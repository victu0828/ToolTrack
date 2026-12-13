"""狀態定義。Issue 與測試（SAT 分頁）共用同一組狀態。"""

OPEN = "Open"
IN_PROGRESS = "In Progress"
PENDING = "Pending"
MONITORING = "Monitoring"
CLOSED = "Closed"
CANCELLED = "Cancelled"

STATUSES = [OPEN, IN_PROGRESS, PENDING, MONITORING, CLOSED, CANCELLED]
TERMINAL = {CLOSED, CANCELLED}
