"""狀態持續時間的計算。

純計算，不碰資料庫也不碰畫面。輸入是依時間排序的 issue_log，
由相鄰兩筆的 changed_at 相減得到每一段狀態持續多久。
結果不會存回資料庫，每次都重新計算。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean, median
from typing import Iterable, Optional, Sequence

from .timeutil import seconds_between
from .statuses import CLOSED, IN_PROGRESS, MONITORING, OPEN, PENDING, TERMINAL

REOPEN_FROM_MONITORING = {OPEN, IN_PROGRESS, PENDING}
REOPEN_FROM_CLOSED = {OPEN, IN_PROGRESS, PENDING, MONITORING}


@dataclass
class LogEntry:
    new_status: str
    changed_at: str
    old_status: Optional[str] = None
    pending_reason_id: Optional[int] = None
    party_id: Optional[int] = None


@dataclass
class Segment:
    status: str
    start: str
    end: str
    seconds: int
    pending_reason_id: Optional[int] = None
    party_id: Optional[int] = None
    ongoing: bool = False


@dataclass
class IssueStats:
    open_seconds: int = 0
    in_progress_seconds: int = 0
    pending_seconds: int = 0
    monitoring_seconds: int = 0
    total_seconds: int = 0
    reopen_count: int = 0
    finished: bool = False
    pending_by_reason: dict = field(default_factory=dict)   # reason_id -> 秒
    pending_by_party: dict = field(default_factory=dict)    # party_id -> 秒


def terminal_index(logs: Sequence[LogEntry]) -> Optional[int]:
    """issue 已結束時，回傳「進入結束狀態」那一筆的位置；還沒結束回傳 None。

    結束後再補的備註不會把結束時間往後拉。
    """
    if not logs or logs[-1].new_status not in TERMINAL:
        return None
    index = len(logs) - 1
    while index > 0 and logs[index - 1].new_status in TERMINAL:
        index -= 1
    return index


def build_segments(logs: Sequence[LogEntry], now: str) -> list[Segment]:
    """把紀錄轉成一段一段的狀態區間。最後一段若還沒結束，算到 now。"""
    segments: list[Segment] = []
    ended_at = terminal_index(logs)
    if ended_at is not None:
        logs = logs[: ended_at + 1]
    for index, log in enumerate(logs):
        last = index == len(logs) - 1
        if last and ended_at is not None:
            break
        end = now if last else logs[index + 1].changed_at
        seconds = max(0, seconds_between(log.changed_at, end))
        previous = segments[-1] if segments else None
        if (previous and previous.status == log.new_status
                and previous.pending_reason_id == log.pending_reason_id
                and previous.party_id == log.party_id):
            # 只補進度、沒改狀態：併入同一段
            previous.end, previous.seconds, previous.ongoing = end, previous.seconds + seconds, last
        else:
            segments.append(Segment(log.new_status, log.changed_at, end, seconds,
                                    log.pending_reason_id, log.party_id, last))
    return segments


def count_reopens(logs: Sequence[LogEntry]) -> int:
    count = 0
    for log in logs:
        if log.old_status == MONITORING and log.new_status in REOPEN_FROM_MONITORING:
            count += 1
        elif log.old_status == CLOSED and log.new_status in REOPEN_FROM_CLOSED:
            count += 1
    return count


def compute_stats(logs: Sequence[LogEntry], now: str) -> IssueStats:
    stats = IssueStats()
    if not logs:
        return stats
    for seg in build_segments(logs, now):
        if seg.status == OPEN:
            stats.open_seconds += seg.seconds
        elif seg.status == IN_PROGRESS:
            stats.in_progress_seconds += seg.seconds
        elif seg.status == MONITORING:
            stats.monitoring_seconds += seg.seconds
        elif seg.status == PENDING:
            stats.pending_seconds += seg.seconds
            reason = stats.pending_by_reason
            reason[seg.pending_reason_id] = reason.get(seg.pending_reason_id, 0) + seg.seconds
            if seg.party_id is not None:
                party = stats.pending_by_party
                party[seg.party_id] = party.get(seg.party_id, 0) + seg.seconds
    ended_at = terminal_index(logs)
    stats.finished = ended_at is not None
    end = logs[ended_at].changed_at if stats.finished else now
    stats.total_seconds = max(0, seconds_between(logs[0].changed_at, end))
    stats.reopen_count = count_reopens(logs)
    return stats


METRICS = ["open_seconds", "in_progress_seconds", "pending_seconds", "monitoring_seconds", "total_seconds"]


def aggregate(all_stats: Iterable[IssueStats]) -> dict:
    """多個 issue 的彙總：各指標的平均與中位數、Pending 依原因與對象的總時數。"""
    items = list(all_stats)
    result = {
        "count": len(items),
        "metrics": {},
        "pending_by_reason": {},   # reason_id -> (總秒數, issue 數)
        "pending_by_party": {},    # party_id -> (總秒數, issue 數)
        "reopen_total": sum(s.reopen_count for s in items),
    }
    for name in METRICS:
        values = [getattr(s, name) for s in items]
        result["metrics"][name] = (mean(values), median(values)) if values else (None, None)
    for key, attr in (("pending_by_reason", "pending_by_reason"), ("pending_by_party", "pending_by_party")):
        totals: dict = {}
        for s in items:
            for ident, seconds in getattr(s, attr).items():
                total, count = totals.get(ident, (0, 0))
                totals[ident] = (total + seconds, count + 1)
        result[key] = totals
    return result
