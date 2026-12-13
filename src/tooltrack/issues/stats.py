"""狀態持續時間的計算。

實際的計算在共用核心（core/workflow_stats.py），Issue 與測試共用同一套。
"""

from ..core.workflow_stats import (  # noqa: F401
    METRICS, IssueStats, LogEntry, Segment, aggregate, build_segments, compute_stats, count_reopens,
    terminal_index,
)
