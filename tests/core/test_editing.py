"""儲存之後還能改：更正開立時間、刪除最後一筆紀錄。Issue、測試、事件走同一套規則。"""

import pytest

from tooltrack.core.errors import ValidationError
from tooltrack.events import service as events
from tooltrack.issues import service as issues
from tooltrack.sat import service as sat

from ..conftest import R_FAB, R_PARTS

NOW = "2026-12-10T00:00:00Z"
H = 3600


def t(hours):
    day, hour = divmod(hours, 24)
    return f"2026-12-{1 + day:02d}T{hour:02d}:00:00Z"


@pytest.fixture
def issue(session, seeded):
    return issues.create_issue(session, tool_id="T01", description="Dry pump 過載", opened_at=t(5), now=NOW)


def _update(session, issue, **kwargs):
    return issues.update_issue(session, issue.id, tool_id="T01", description="Dry pump 過載", now=NOW, **kwargs)


# ---------------------------------------------------------------- 更正開立時間

def test_opened_time_can_be_corrected_when_editing(session, issue):
    _update(session, issue, opened_at=t(2))
    assert issue.created_at == t(2)
    first = issues.get_logs(session, issue.id)[0]
    assert (first.changed_at, first.created_at) == (t(2), NOW)        # 輸入時間不變
    assert issues.issue_detail(session, issue.id, now=t(6))["stats"].open_seconds == 4 * H


def test_same_or_missing_opened_time_changes_nothing(session, issue):
    _update(session, issue, opened_at=t(5))
    _update(session, issue)
    assert issue.created_at == t(5) and len(issues.get_logs(session, issue.id)) == 1


def test_opened_time_cannot_pass_the_next_record_or_the_present(session, issue):
    issues.change_status(session, issue.id, "In Progress", changed_at=t(8), now=NOW)
    with pytest.raises(ValidationError):
        _update(session, issue, opened_at=t(9))
    with pytest.raises(ValidationError):
        _update(session, issue, opened_at="2026-12-10T05:00:00Z")
    _update(session, issue, opened_at=t(8))                           # 和下一筆同時可以
    assert issue.created_at == t(8)


def test_opened_time_for_tests_and_events(session, seeded):
    test = sat.create_test(session, tool_id="T01", category_id=2, title="Leak rate", opened_at=t(5), now=NOW)
    sat.update_test(session, test.id, tool_id="T01", category_id=2, title="Leak rate", opened_at=t(1), now=NOW)
    assert (test.created_at, sat.get_logs(session, test.id)[0].changed_at) == (t(1), t(1))

    event = events.create_event(session, type_id=1, title="等 wafer", opened_at=t(5), now=NOW)
    events.update_event(session, event.id, type_id=1, title="等 wafer", opened_at=t(3), now=NOW)
    assert (event.created_at, events.get_logs(session, event.id)[0].changed_at) == (t(3), t(3))


# ---------------------------------------------------------------- 刪除最後一筆紀錄

def test_undo_restores_the_previous_status_and_pending_details(session, issue, seeded):
    issues.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                         changed_at=t(6), now=NOW)
    issues.change_status(session, issue.id, "In Progress", changed_at=t(7), now=NOW)     # 填錯了
    issues.undo_last_log(session, issue.id, now=NOW)
    assert (issue.status, issue.pending_reason_id, issue.party_id) == ("Pending", R_FAB, seeded["fab_a"])
    assert [l.new_status for l in issues.get_logs(session, issue.id)] == ["Open", "Pending"]

    issues.undo_last_log(session, issue.id, now=NOW)
    assert (issue.status, issue.pending_reason_id, issue.party_id) == ("Open", None, None)


def test_opening_record_cannot_be_deleted(session, issue):
    with pytest.raises(ValidationError):
        issues.undo_last_log(session, issue.id, now=NOW)
    assert len(issues.get_logs(session, issue.id)) == 1


def test_undo_keeps_closed_at_consistent(session, issue):
    issues.change_status(session, issue.id, "Closed", changed_at=t(6), now=NOW)
    issues.add_note(session, issue.id, "結案補充", changed_at=t(7), now=NOW)
    issues.change_status(session, issue.id, "In Progress", note="重開", changed_at=t(8), now=NOW)
    assert issue.closed_at is None

    issues.undo_last_log(session, issue.id, now=NOW)                   # 取消重開：回到 Closed
    assert (issue.status, issue.closed_at) == ("Closed", t(6))         # 結案時間是當初進入 Closed 的時間
    issues.undo_last_log(session, issue.id, now=NOW)                   # 刪掉結案後的補充
    assert (issue.status, issue.closed_at) == ("Closed", t(6))
    issues.undo_last_log(session, issue.id, now=NOW)                   # 取消結案
    assert (issue.status, issue.closed_at) == ("Open", None)


def test_statistics_follow_the_remaining_records(session, issue):
    issues.change_status(session, issue.id, "In Progress", changed_at=t(6), now=NOW)
    issues.change_status(session, issue.id, "Pending", pending_reason_id=R_PARTS, changed_at=t(8), now=NOW)
    issues.undo_last_log(session, issue.id, now=NOW)
    stats = issues.issue_detail(session, issue.id, now=t(10))["stats"]
    assert (stats.open_seconds, stats.in_progress_seconds, stats.pending_seconds) == (H, 4 * H, 0)


def test_undo_for_tests_keeps_the_result(session, seeded):
    test = sat.create_test(session, tool_id="T01", category_id=2, title="Leak rate", opened_at=t(0), now=NOW)
    sat.change_status(session, test.id, "In Progress", changed_at=t(1), now=NOW)
    sat.change_status(session, test.id, "Closed", result="Pass", changed_at=t(2), now=NOW)
    sat.undo_last_log(session, test.id, now=NOW)
    assert (test.status, test.closed_at, test.result) == ("In Progress", None, "Pass")   # 結果沒記在紀錄裡，不退回


def test_undo_for_events_restores_the_stage(session, seeded):
    stages = {s.name: s.id for s in events.list_stages(session, 2)}
    event = events.create_event(session, type_id=2, title="PRB-03 move-in", stage_id=stages["規劃"],
                                opened_at=t(0), now=NOW)
    events.change_status(session, event.id, "In Progress", stage_id=stages["到廠"], changed_at=t(1), now=NOW)
    events.change_status(session, event.id, "In Progress", stage_id=stages["交機"], changed_at=t(2), now=NOW)
    events.undo_last_log(session, event.id, now=NOW)
    assert (event.status, event.stage_id) == ("In Progress", stages["到廠"])
    assert events.get_detail(session, event.id, now=t(4))["stage_times"] == [("規劃", H), ("到廠", 3 * H)]
    events.undo_last_log(session, event.id, now=NOW)
    assert (event.status, event.stage_id) == ("Open", stages["規劃"])


def test_undo_after_a_type_change_does_not_bring_back_a_foreign_stage(session, seeded):
    stages = {s.name: s.id for s in events.list_stages(session, 2)}
    event = events.create_event(session, type_id=2, title="x", stage_id=stages["規劃"], opened_at=t(0), now=NOW)
    events.update_event(session, event.id, type_id=5, title="x", now=NOW)     # 換類型：階段清空並留一筆紀錄
    events.undo_last_log(session, event.id, now=NOW)                          # 刪掉那筆紀錄
    assert (event.type_id, event.stage_id) == (5, None)                       # 類型沒有退回，舊類型的階段不能帶回來


# ---------------------------------------------------------------- 更正紀錄的狀態

@pytest.fixture
def history(session, issue, seeded):
    """Open(5) → In Progress(6) → Pending 等料(8) → Closed(12)。"""
    issues.change_status(session, issue.id, "In Progress", changed_at=t(6), now=NOW)
    issues.change_status(session, issue.id, "Pending", pending_reason_id=R_PARTS, changed_at=t(8), now=NOW)
    issues.change_status(session, issue.id, "Closed", changed_at=t(12), now=NOW)
    return issues.get_logs(session, issue.id)


def _chain(session, issue):
    return [(l.old_status, l.new_status) for l in issues.get_logs(session, issue.id)]


def test_status_of_a_middle_record_can_be_corrected(session, issue, history):
    issues.edit_log(session, history[2].id, new_status="Monitoring", now=NOW)
    assert _chain(session, issue) == [(None, "Open"), ("Open", "In Progress"), ("In Progress", "Monitoring"),
                                      ("Monitoring", "Closed")]          # 下一筆的原狀態跟著更新
    assert (history[2].pending_reason_id, history[2].party_id) == (None, None)
    assert (issue.status, issue.closed_at) == ("Closed", t(12))          # 目前狀態看最後一筆，沒變
    stats = issues.issue_detail(session, issue.id, now=NOW)["stats"]
    assert (stats.pending_seconds, stats.monitoring_seconds) == (0, 4 * H)


def test_pending_reason_and_party_of_a_record_can_be_corrected(session, issue, history, seeded):
    issues.edit_log(session, history[2].id, new_status="Pending", pending_reason_id=R_FAB,
                    party_id=seeded["fab_a"], now=NOW)
    assert (history[2].pending_reason_id, history[2].party_id) == (R_FAB, seeded["fab_a"])
    stats = issues.issue_detail(session, issue.id, now=NOW)["stats"]
    assert stats.pending_by_reason == {R_FAB: 4 * H} and stats.pending_by_party == {seeded["fab_a"]: 4 * H}


def test_record_edits_follow_the_same_pending_rules(session, issue, history, seeded):
    with pytest.raises(ValidationError):   # Pending 要有原因
        issues.edit_log(session, history[1].id, new_status="Pending", now=NOW)
    with pytest.raises(ValidationError):   # 有連結類型的原因要選對象
        issues.edit_log(session, history[1].id, new_status="Pending", pending_reason_id=R_FAB, now=NOW)
    with pytest.raises(ValidationError):   # 對象類型要相符
        issues.edit_log(session, history[1].id, new_status="Pending", pending_reason_id=R_FAB,
                        party_id=seeded["fabless_a"], now=NOW)
    with pytest.raises(ValidationError):   # 「其他」要有說明
        issues.edit_log(session, history[1].id, new_status="Pending", pending_reason_id=6, now=NOW)
    with pytest.raises(ValidationError):
        issues.edit_log(session, history[1].id, new_status="Done", now=NOW)
    issues.edit_log(session, history[1].id, new_status="Pending", pending_reason_id=6, note="等停電結束", now=NOW)
    assert (history[1].new_status, history[1].pending_reason_id) == ("Pending", 6)


def test_editing_the_last_record_changes_the_current_state(session, issue, history, seeded):
    issues.edit_log(session, history[3].id, new_status="Pending", pending_reason_id=R_FAB,
                    party_id=seeded["fab_a"], now=NOW)
    assert (issue.status, issue.pending_reason_id, issue.party_id, issue.closed_at) == (
        "Pending", R_FAB, seeded["fab_a"], None)
    issues.edit_log(session, history[3].id, new_status="Closed", now=NOW)
    assert (issue.status, issue.pending_reason_id, issue.closed_at) == ("Closed", None, t(12))


def test_time_and_note_only_edits_leave_the_status_alone(session, issue, history):
    issues.edit_log(session, history[2].id, changed_at=t(9), note="訂料", now=NOW)
    assert (history[2].new_status, history[2].pending_reason_id, history[2].changed_at, history[2].note) == (
        "Pending", R_PARTS, t(9), "訂料")
    issues.edit_log(session, history[3].id, changed_at=t(13), now=NOW)
    assert issue.closed_at == t(13)                                      # 結案時間跟著那筆紀錄走


def test_any_record_but_the_first_can_be_deleted(session, issue, history):
    with pytest.raises(ValidationError):
        issues.delete_log(session, history[0].id, now=NOW)
    issues.delete_log(session, history[2].id, now=NOW)                   # 刪掉中間的 Pending
    assert _chain(session, issue) == [(None, "Open"), ("Open", "In Progress"), ("In Progress", "Closed")]
    stats = issues.issue_detail(session, issue.id, now=NOW)["stats"]
    assert (stats.in_progress_seconds, stats.pending_seconds, stats.total_seconds) == (6 * H, 0, 7 * H)
    issues.delete_log(session, history[3].id, now=NOW)                   # 刪掉最後的 Closed
    assert (issue.status, issue.closed_at) == ("In Progress", None)


def test_test_cannot_end_up_closed_without_a_result(session, seeded):
    test = sat.create_test(session, tool_id="T01", category_id=2, title="Leak rate", opened_at=t(0), now=NOW)
    sat.change_status(session, test.id, "In Progress", changed_at=t(1), now=NOW)
    session.commit()
    log = sat.get_logs(session, test.id)[-1]
    with pytest.raises(ValidationError):
        sat.edit_log(session, log.id, new_status="Closed", now=NOW)
    session.rollback()                                   # 畫面上的每個動作失敗時都會整個取消
    assert (test.status, sat.get_logs(session, test.id)[-1].new_status) == ("In Progress", "In Progress")
    sat.change_status(session, test.id, "In Progress", result="Pass", changed_at=t(2), now=NOW)
    sat.edit_log(session, sat.get_logs(session, test.id)[-1].id, new_status="Closed", now=NOW)
    assert (test.status, test.closed_at, test.result) == ("Closed", t(2), "Pass")


def test_event_record_stage_can_be_corrected(session, seeded):
    stages = {s.name: s.id for s in events.list_stages(session, 2)}
    event = events.create_event(session, type_id=2, title="PRB-03 move-in", stage_id=stages["規劃"],
                                opened_at=t(0), now=NOW)
    events.change_status(session, event.id, "In Progress", stage_id=stages["到廠"], changed_at=t(2), now=NOW)
    events.change_status(session, event.id, "In Progress", stage_id=stages["安裝"], changed_at=t(5), now=NOW)
    first, second, third = events.get_logs(session, event.id)

    events.edit_log(session, second.id, stage_id=stages["pre-SAT"], now=NOW)          # 中間那筆：只影響階段時間
    assert (second.stage_id, event.stage_id) == (stages["pre-SAT"], stages["安裝"])
    assert events.get_detail(session, event.id, now=t(6))["stage_times"] == [
        ("規劃", 2 * H), ("pre-SAT", 3 * H), ("安裝", H)]
    detail = events.get_detail(session, event.id, now=t(6))
    assert [(l["stage_id"], l["stage"]) for l in detail["logs"]] == [
        (stages["規劃"], "規劃"), (stages["pre-SAT"], "pre-SAT"), (stages["安裝"], "安裝")]

    events.edit_log(session, third.id, new_status="Monitoring", stage_id=None, now=NOW)   # 最後一筆：事件跟著變
    assert (event.status, event.stage_id) == ("Monitoring", None)
    events.edit_log(session, third.id, note="只改說明", now=NOW)                           # 沒給階段：不動
    assert third.stage_id is None

    other = events.save_stage(session, None, 1, "試產", 10)
    with pytest.raises(ValidationError):                                                   # 別的類型的階段
        events.edit_log(session, second.id, stage_id=other.id, now=NOW)

    events.delete_log(session, third.id, now=NOW)
    assert (event.status, event.stage_id) == ("In Progress", stages["pre-SAT"])
