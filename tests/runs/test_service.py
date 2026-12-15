import pytest
from sqlalchemy import select

from tooltrack.core.errors import ValidationError
from tooltrack.runs import service
from tooltrack.runs.models import Retest

H = 3600
START = "2026-12-07T01:00:00Z"
END = "2026-12-07T03:30:00Z"


@pytest.fixture
def run(session, seeded):
    return service.create_run(session, wafer_id="W-001", tool_id="T01", start_time=START,
                              end_time=END, fail_die=12)


def test_run_date_follows_start_time_in_the_configured_zone(session, seeded):
    # UTC 17:00 在台北是隔天 01:00，在東京是隔天 02:00
    late = service.create_run(session, wafer_id="W-9", tool_id="T01", start_time="2026-12-07T17:00:00Z")
    assert late.run_date == "2026-12-08"
    early = service.create_run(session, wafer_id="W-8", tool_id="T01", start_time="2026-12-07T14:30:00Z",
                               tz="Asia/Taipei")
    tokyo = service.create_run(session, wafer_id="W-8", tool_id="T01", start_time="2026-12-07T15:30:00Z",
                               tz="Asia/Tokyo")
    assert (early.run_date, tokyo.run_date) == ("2026-12-07", "2026-12-08")


def test_run_date_can_be_set_by_hand(session, seeded):
    run = service.create_run(session, wafer_id="W-1", tool_id="T01", start_time=START, run_date="2026-12-06")
    assert run.run_date == "2026-12-06"
    with pytest.raises(ValidationError):
        service.create_run(session, wafer_id="W-1", tool_id="T01", start_time=START, run_date="12/06")


def test_run_validation(session, seeded):
    with pytest.raises(ValidationError):
        service.create_run(session, wafer_id=" ", tool_id="T01", start_time=START)
    with pytest.raises(ValidationError):
        service.create_run(session, wafer_id="W", tool_id="", start_time=START)
    with pytest.raises(ValidationError):
        service.create_run(session, wafer_id="W", tool_id="T01", start_time=END, end_time=START)
    with pytest.raises(ValidationError):
        service.create_run(session, wafer_id="W", tool_id="T01", start_time=START, fail_die=-1)


def test_run_time_is_end_minus_start(session, run):
    row = service.run_rows(session)[0]
    assert row["run_seconds"] == 2.5 * H
    assert (row["fail_die"], row["retest_count"], row["retest_total_seconds"]) == (12, 0, None)


def test_unfinished_run_has_no_run_time(session, seeded):
    service.create_run(session, wafer_id="W-2", tool_id="T01", start_time=START)
    assert service.run_rows(session)[0]["run_seconds"] is None


def test_retest_wait_and_duration(session, run):
    service.add_retest(session, run.id, retest_start="2026-12-07T04:00:00Z", retest_end="2026-12-07T05:00:00Z")
    service.add_retest(session, run.id, retest_start="2026-12-07T07:00:00Z", retest_end="2026-12-07T07:30:00Z")
    service.add_retest(session, run.id, retest_start="2026-12-07T08:00:00Z")
    rows = service.retest_rows(session, run.id)
    assert [r["index"] for r in rows] == [1, 2, 3]
    # 第一次等的是跑貨結束，之後等的是上一次重測結束
    assert [r["wait_seconds"] for r in rows] == [0.5 * H, 2 * H, 0.5 * H]
    assert [r["retest_seconds"] for r in rows] == [H, 0.5 * H, None]
    summary = service.run_rows(session)[0]
    assert (summary["retest_count"], summary["retest_total_seconds"]) == (3, 1.5 * H)


def test_retest_validation(session, run):
    with pytest.raises(ValidationError):   # 早於跑貨結束
        service.add_retest(session, run.id, retest_start="2026-12-07T03:00:00Z")
    with pytest.raises(ValidationError):   # 結束早於開始
        service.add_retest(session, run.id, retest_start="2026-12-07T05:00:00Z", retest_end="2026-12-07T04:00:00Z")
    retest = service.add_retest(session, run.id, retest_start="2026-12-07T04:00:00Z")
    service.update_retest(session, retest.id, retest_start="2026-12-07T04:10:00Z",
                          retest_end="2026-12-07T04:40:00Z", note="換 probe card")
    assert service.retest_rows(session, run.id)[0]["retest_seconds"] == 0.5 * H
    with pytest.raises(ValidationError):   # 跑貨結束不可晚於第一次重測
        service.update_run(session, run.id, wafer_id="W-001", tool_id="T01", start_time=START,
                           end_time="2026-12-07T04:30:00Z")


def test_update_and_link_issue(session, run, seeded):
    from tooltrack.issues import service as issues

    issue = issues.create_issue(session, tool_id="T01", description="這片異常")
    service.link_issue(session, run.id, issue.id)
    service.update_run(session, run.id, wafer_id="W-001A", tool_id="T02", start_time=START, end_time=END,
                       fail_die=3, issue_id=issue.id, note="重跑")
    row = service.run_rows(session)[0]
    assert (row["wafer_id"], row["tool_id"], row["fail_die"], row["issue_id"], row["note"]) == (
        "W-001A", "T02", 3, issue.id, "重跑")


def test_delete_run_removes_its_retests(session, run):
    service.add_retest(session, run.id, retest_start="2026-12-07T04:00:00Z")
    retest = service.add_retest(session, run.id, retest_start="2026-12-07T05:00:00Z")
    service.delete_retest(session, retest.id)
    assert len(service.retest_rows(session, run.id)) == 1
    service.delete_run(session, run.id)
    assert service.run_rows(session) == []
    assert session.scalars(select(Retest)).all() == []


def test_filters(session, seeded):
    service.create_run(session, wafer_id="LOT1-01", tool_id="T01", start_time="2026-12-05T01:00:00Z")
    service.create_run(session, wafer_id="LOT1-02", tool_id="T02", start_time="2026-12-06T01:00:00Z")
    service.create_run(session, wafer_id="LOT2-01", tool_id="T02", start_time="2026-12-07T01:00:00Z")
    assert [r["wafer_id"] for r in service.run_rows(session)] == ["LOT2-01", "LOT1-02", "LOT1-01"]
    assert [r["wafer_id"] for r in service.run_rows(session, tool_id="T02")] == ["LOT2-01", "LOT1-02"]
    assert [r["wafer_id"] for r in service.run_rows(session, date_from="2026-12-06", date_to="2026-12-06")] == ["LOT1-02"]
    assert [r["wafer_id"] for r in service.run_rows(session, keyword="lot1")] == ["LOT1-02", "LOT1-01"]


# ---------------------------------------------------------------- 最後更動時間

def test_runs_remember_when_they_were_last_changed(session, seeded):
    run = service.create_run(session, wafer_id="W-1", tool_id="T01", start_time=START, end_time=END,
                             now="2026-12-07T04:00:00Z")
    assert run.updated_at == "2026-12-07T04:00:00Z"
    service.update_run(session, run.id, wafer_id="W-1", tool_id="T01", start_time=START, end_time=END,
                       fail_die=3, now="2026-12-08T00:00:00Z")
    assert run.updated_at == "2026-12-08T00:00:00Z"
    service.link_issue(session, run.id, None, now="2026-12-09T00:00:00Z")
    assert run.updated_at == "2026-12-09T00:00:00Z"
    # 重測紀錄的增、改、刪，也算這片跑貨的更動
    retest = service.add_retest(session, run.id, retest_start="2026-12-07T04:00:00Z", now="2026-12-10T00:00:00Z")
    assert run.updated_at == "2026-12-10T00:00:00Z"
    service.update_retest(session, retest.id, retest_start="2026-12-07T05:00:00Z", now="2026-12-11T00:00:00Z")
    assert run.updated_at == "2026-12-11T00:00:00Z"
    service.delete_retest(session, retest.id, now="2026-12-12T00:00:00Z")
    assert run.updated_at == "2026-12-12T00:00:00Z"
    assert service.run_rows(session)[0]["updated_at"] == "2026-12-12T00:00:00Z"


def test_time_is_filled_in_without_being_given(session, seeded):
    run = service.create_run(session, wafer_id="W-1", tool_id="T01", start_time=START)
    assert run.updated_at and run.updated_at.endswith("Z")


def test_old_runs_without_a_change_time_fall_back_to_end_or_start(session, seeded):
    finished = service.create_run(session, wafer_id="W-1", tool_id="T01", start_time=START, end_time=END)
    running = service.create_run(session, wafer_id="W-2", tool_id="T01", start_time=START)
    finished.updated_at = running.updated_at = None            # 模擬不是由這個版本寫入的資料
    session.flush()
    rows = {row["wafer_id"]: row for row in service.run_rows(session)}
    assert rows["W-1"]["updated_at"] == END and rows["W-2"]["updated_at"] == START
