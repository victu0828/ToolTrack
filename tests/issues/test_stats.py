"""狀態持續時間統計：一律由 issue_log 的 changed_at 計算。"""

import pytest
from sqlalchemy import inspect

from tooltrack.issues import service
from tooltrack.issues.stats import LogEntry, aggregate, build_segments, compute_stats

from ..conftest import R_FAB, R_PARTS

H = 3600


def t(hours):
    """2026-12-01 00:00 UTC 之後第幾個小時。"""
    day, hour = divmod(hours, 24)
    return f"2026-12-{1 + day:02d}T{hour:02d}:00:00Z"


def entries(*steps):
    """steps：(第幾小時, 新狀態, 原因 id, 對象 id)"""
    result, previous = [], None
    for step in steps:
        hour, status, *rest = step
        reason = rest[0] if rest else None
        party = rest[1] if len(rest) > 1 else None
        result.append(LogEntry(status, t(hour), previous, reason, party))
        previous = status
    return result


def test_each_state_is_measured_between_neighbouring_logs():
    logs = entries((0, "Open"), (2, "In Progress"), (5, "Monitoring"), (29, "Closed"))
    stats = compute_stats(logs, now=t(100))
    assert stats.open_seconds == 2 * H
    assert stats.in_progress_seconds == 3 * H
    assert stats.monitoring_seconds == 24 * H
    assert stats.pending_seconds == 0
    assert stats.total_seconds == 29 * H
    assert stats.finished and stats.reopen_count == 0


def test_repeated_states_accumulate_and_pending_splits_by_reason_and_party():
    logs = entries((0, "Open"), (1, "In Progress"), (2, "Pending", 1), (5, "In Progress"),
                   (6, "Pending", 2, 10), (10, "Pending", 1), (11, "In Progress"), (12, "Closed"))
    stats = compute_stats(logs, now=t(100))
    assert stats.in_progress_seconds == 3 * H            # 1 + 1 + 1
    assert stats.pending_seconds == 8 * H                # 3 + 4 + 1
    assert stats.pending_by_reason == {1: 4 * H, 2: 4 * H}
    assert stats.pending_by_party == {10: 4 * H}


def test_current_state_is_counted_up_to_now():
    logs = entries((0, "Open"), (2, "Pending", 1))
    stats = compute_stats(logs, now=t(10))
    assert stats.pending_seconds == 8 * H
    assert stats.total_seconds == 10 * H
    assert not stats.finished
    assert build_segments(logs, t(10))[-1].ongoing


def test_total_ends_at_cancelled_too():
    stats = compute_stats(entries((0, "Open"), (4, "Cancelled")), now=t(100))
    assert (stats.total_seconds, stats.open_seconds, stats.finished) == (4 * H, 4 * H, True)


def test_note_after_closing_does_not_extend_total():
    logs = entries((0, "Open"), (4, "Closed"), (50, "Closed"))
    assert compute_stats(logs, now=t(100)).total_seconds == 4 * H


def test_progress_notes_merge_into_one_segment():
    logs = entries((0, "Open"), (1, "In Progress"), (2, "In Progress"), (3, "In Progress"), (4, "Closed"))
    segments = build_segments(logs, t(100))
    assert [(s.status, s.seconds) for s in segments] == [("Open", H), ("In Progress", 3 * H)]


def test_reopen_count():
    logs = entries((0, "Open"), (1, "In Progress"), (2, "Monitoring"), (3, "In Progress"),   # 重開 1
                   (4, "Monitoring"), (5, "Closed"), (6, "In Progress"),                     # 重開 2
                   (7, "Closed"), (8, "Monitoring"),                                         # 重開 3
                   (9, "Closed"), (10, "Cancelled"))
    stats = compute_stats(logs, now=t(100))
    assert stats.reopen_count == 3
    # 關閉期間不算在任何一類，但算在總時程
    assert stats.total_seconds == 9 * H


def test_empty_log():
    assert compute_stats([], now=t(1)).total_seconds == 0
    assert build_segments([], t(1)) == []


def test_aggregate_mean_and_median():
    a = compute_stats(entries((0, "Open"), (1, "Closed")), t(100))
    b = compute_stats(entries((0, "Open"), (2, "Closed")), t(100))
    c = compute_stats(entries((0, "Open"), (12, "Closed")), t(100))
    result = aggregate([a, b, c])
    mean_s, median_s = result["metrics"]["open_seconds"]
    assert (mean_s, median_s) == (5 * H, 2 * H)          # 中位數不被極端值拉歪
    assert result["count"] == 3
    assert aggregate([])["metrics"]["total_seconds"] == (None, None)


# ---------------------------------------------------------------- 從資料庫算

@pytest.fixture
def data(session, seeded):
    now = t(200)
    a = service.create_issue(session, tool_id="T01", description="A", category_id=seeded["leaf"],
                             submodule="Pump", opened_at=t(0), now=now)
    service.change_status(session, a.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                          changed_at=t(2), now=now)
    service.change_status(session, a.id, "In Progress", changed_at=t(12), now=now)
    service.change_status(session, a.id, "Closed", changed_at=t(14), now=now)

    b = service.create_issue(session, tool_id="T02", description="B", category_id=seeded["motion"],
                             opened_at=t(24), now=now)
    service.change_status(session, b.id, "Pending", pending_reason_id=R_PARTS, changed_at=t(25), now=now)
    service.change_status(session, b.id, "Closed", changed_at=t(28), now=now)

    c = service.create_issue(session, tool_id="T02", description="誤報", opened_at=t(30), now=now)
    service.change_status(session, c.id, "Cancelled", changed_at=t(31), now=now)
    return a, b, c, now


def test_issue_detail_reads_everything_from_the_log(session, data, seeded):
    a, _b, _c, now = data
    detail = service.issue_detail(session, a.id, now=now)
    stats = detail["stats"]
    assert (stats.open_seconds, stats.pending_seconds, stats.in_progress_seconds) == (2 * H, 10 * H, 2 * H)
    assert stats.pending_by_party == {seeded["fab_a"]: 10 * H}
    assert stats.total_seconds == 14 * H
    assert [s.status for s in detail["segments"]] == ["Open", "Pending", "In Progress"]
    assert [l["new_status"] for l in detail["logs"]] == ["Open", "Pending", "In Progress", "Closed"]
    assert detail["logs"][1]["party"] == "Fab A"


def test_aggregate_excludes_cancelled_and_ranks_pending(session, data):
    *_, now = data
    result = service.aggregate_stats(session, now=now)
    assert result["count"] == 2
    metrics = {name: (mean, median) for name, mean, median in result["metrics"]}
    assert metrics["pending_seconds"] == (6.5 * H, 6.5 * H)
    assert result["pending_by_reason"] == [("等客戶（Fab）", 10 * H, 1), ("等料", 3 * H, 1)]
    assert result["pending_by_party"] == [("Fab A", "Fab", 10 * H, 1)]
    assert [row["id"] for row in result["per_issue"]] == [data[0].id, data[1].id]


def test_aggregate_filters(session, data, seeded):
    a, b, _c, now = data
    assert service.aggregate_stats(session, tool_id="T01", now=now)["count"] == 1
    # 選上層分類會包含底下的子分類
    by_category = service.aggregate_stats(session, category_id=seeded["vacuum"], now=now)
    assert [row["id"] for row in by_category["per_issue"]] == [a.id]
    assert service.aggregate_stats(session, submodule="Pump", now=now)["count"] == 1
    later = service.aggregate_stats(session, date_from=t(24), date_to=t(48), now=now)
    assert [row["id"] for row in later["per_issue"]] == [b.id]


def test_no_statistics_are_stored_in_the_database(engine):
    """統計只能即時計算：資料庫裡不該有任何存放秒數或時數的欄位。"""
    inspector = inspect(engine)
    for table in ("issues", "issue_log"):
        names = {col["name"] for col in inspector.get_columns(table)}
        assert not any(word in name for name in names for word in ("seconds", "duration", "hours")), table
