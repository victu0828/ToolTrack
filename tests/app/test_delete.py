"""刪除：Issue、SAT 測試、事件都可以整筆刪除，連同它們的狀態紀錄；連結到它的其他資料只解除連結。"""

import pytest
from sqlalchemy import func, select

from tooltrack.app.main_window import MainWindow
from tooltrack.core import qt_helpers as qh
from tooltrack.core.db import session_scope
from tooltrack.core.errors import ValidationError
from tooltrack.events import service as events
from tooltrack.events.models import Event, EventLog
from tooltrack.issues import service as issues
from tooltrack.issues.models import Issue, IssueLog
from tooltrack.runs import service as runs
from tooltrack.runs.models import Run
from tooltrack.sat import service as sat
from tooltrack.sat.models import SatTest, SatTestLog

from ..conftest import R_FAB

T1, T2, T3 = "2026-12-10T01:00:00Z", "2026-12-11T01:00:00Z", "2026-12-12T01:00:00Z"
NOW = "2026-12-15T01:00:00Z"


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


@pytest.fixture
def data(session, seeded):
    """兩筆 issue（第一筆有三筆紀錄、被一片跑貨與一筆 SAT 連結）、兩筆 SAT、兩筆事件。"""
    first = issues.create_issue(session, tool_id="T01", description="Dry pump 過載", opened_at=T1, now=NOW)
    issues.change_status(session, first.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                         changed_at=T2, now=NOW)
    issues.change_status(session, first.id, "In Progress", changed_at=T3, now=NOW)
    other = issues.create_issue(session, tool_id="T02", description="另一筆", opened_at=T1, now=NOW)
    run = runs.create_run(session, wafer_id="W-1", tool_id="T01", start_time=T1, end_time=T2, issue_id=first.id)
    free_run = runs.create_run(session, wafer_id="W-2", tool_id="T01", start_time=T1, issue_id=other.id)
    test = sat.create_test(session, tool_id="T01", category_id=2, title="Leak rate", opened_at=T1, now=NOW)
    sat.link_issue(session, test.id, first.id)
    sat.change_status(session, test.id, "In Progress", changed_at=T2, now=NOW)
    other_test = sat.create_test(session, tool_id="T02", category_id=2, title="Repeatability", opened_at=T1, now=NOW)
    event = events.create_event(session, type_id=2, title="move-in", opened_at=T1, now=NOW)
    events.change_status(session, event.id, "In Progress", changed_at=T2, now=NOW)
    other_event = events.create_event(session, type_id=1, title="等 Wafer", opened_at=T1, now=NOW)
    session.commit()
    return {"issue": first.id, "other_issue": other.id, "run": run.id, "free_run": free_run.id, "test": test.id,
            "other_test": other_test.id, "event": event.id, "other_event": other_event.id}


# ---------------------------------------------------------------- 規則

def test_delete_issue_with_its_records_and_unlink_the_rest(session, data):
    assert issues.delete_usage(session, data["issue"]) == {"logs": 3, "links": 2}
    assert issues.delete_issue(session, data["issue"]) == {"logs": 3, "links": 2}
    session.commit()
    assert [i.id for i in session.scalars(select(Issue))] == [data["other_issue"]]
    assert {log.issue_id for log in session.scalars(select(IssueLog))} == {data["other_issue"]}   # 別筆的紀錄還在
    assert session.get(Run, data["run"]).issue_id is None                      # 跑貨還在，只是不再連結
    assert session.get(Run, data["run"]).wafer_id == "W-1"
    assert session.get(SatTest, data["test"]).issue_id is None                 # SAT 也是
    assert session.get(Run, data["free_run"]).issue_id == data["other_issue"]  # 連到別筆 issue 的不受影響
    assert [row["id"] for row in issues.issue_rows(session, view="all")] == [data["other_issue"]]
    assert runs.run_rows(session)[0]["issue_id"] in (None, data["other_issue"])


def test_delete_sat_test_and_event(session, data):
    assert sat.delete_usage(session, data["test"]) == {"logs": 2, "links": 0}
    sat.delete_test(session, data["test"])
    assert [t.id for t in session.scalars(select(SatTest))] == [data["other_test"]]
    assert count(session, SatTestLog) == 1
    assert session.get(Issue, data["issue"]) is not None                       # 它連結的 issue 不會被刪

    assert events.delete_usage(session, data["event"]) == {"logs": 2, "links": 0}
    events.delete_event(session, data["event"])
    assert [e.id for e in session.scalars(select(Event))] == [data["other_event"]]
    assert count(session, EventLog) == 1


def test_deleting_something_that_is_gone(session, data):
    issues.delete_issue(session, data["issue"])
    with pytest.raises(ValidationError, match="找不到這筆 issue"):
        issues.delete_issue(session, data["issue"])
    with pytest.raises(ValidationError, match="找不到這筆測試"):
        sat.delete_test(session, 999)
    with pytest.raises(ValidationError, match="找不到這筆事件"):
        events.delete_usage(session, 999)


def test_ids_are_not_reused_in_a_confusing_way(session, data):
    """刪掉之後再新增，舊的跑貨不會突然連到新的 issue。"""
    issues.delete_issue(session, data["issue"])
    session.commit()
    new = issues.create_issue(session, tool_id="T01", description="新的", now=NOW)
    assert session.get(Run, data["run"]).issue_id is None and new.id != data["other_issue"]


# ---------------------------------------------------------------- 畫面

@pytest.fixture
def window(qtbot, cfg, Session, data, dialogs):
    win = MainWindow(cfg, Session, "0009")
    qtbot.addWidget(win)
    win.show()
    for tab in (win.issues_tab, win.sat_tab, win.events_tab):
        qh.select_combo(tab.tracking.view_combo, "all")
    return win


def ids(tracking):
    return sorted(row["id"] for row in tracking.rows)


def test_delete_issue_button_explains_and_then_deletes(window, data, Session, monkeypatch):
    tracking = window.issues_tab.tracking
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or False)
    tracking.select_item(data["issue"])
    tracking.delete_button.click()
    assert "刪除 Issue" in asked[0] and f"#{data['issue']}" in asked[0] and "Dry pump 過載" in asked[0]
    assert "3 筆狀態紀錄會一起刪除" in asked[0] and "另外有 2 筆其他資料連結到它" in asked[0]
    assert ids(tracking) == [data["issue"], data["other_issue"]]               # 按「否」：什麼都沒刪

    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    tracking.delete_button.click()
    assert ids(tracking) == [data["other_issue"]]
    assert tracking.current_item_id() != data["issue"]
    with session_scope(Session) as s:
        assert s.get(Issue, data["issue"]) is None and s.get(Run, data["run"]).issue_id is None

    window.tabs.setCurrentIndex(1)                                             # 跑貨清單上，那片的 Issue 欄變成空的
    cells = {window.runs_tab.table.item(r, 1).text(): window.runs_tab.table.item(r, 10).text()
             for r in range(window.runs_tab.table.rowCount())}
    assert cells == {"W-1": "", "W-2": f"#{data['other_issue']}"}


def test_delete_without_links_does_not_mention_them(window, data, monkeypatch):
    tracking = window.issues_tab.tracking
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or True)
    tracking.select_item(data["other_issue"])
    with session_scope(window.Session) as s:
        runs.link_issue(s, data["free_run"], None)
    tracking.delete_current()
    assert "1 筆狀態紀錄會一起刪除" in asked[0] and "連結到它" not in asked[0]
    assert ids(tracking) == [data["issue"]]


def test_delete_sat_test_and_event_from_their_tabs(window, data, Session, monkeypatch):
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or True)
    sat_view, event_view = window.sat_tab.tracking, window.events_tab.tracking
    sat_view.select_item(data["test"])
    sat_view.delete_button.click()
    assert "刪除測試" in asked[0] and "Leak rate" in asked[0] and "2 筆狀態紀錄" in asked[0]
    assert ids(sat_view) == [data["other_test"]]

    event_view.select_item(data["event"])
    dict(event_view.context_actions())["刪除事件"]()                             # 從右鍵選單
    assert "刪除事件" in asked[1] and "move-in" in asked[1]
    assert ids(event_view) == [data["other_event"]]
    with session_scope(Session) as s:
        assert s.get(SatTest, data["test"]) is None and s.get(Event, data["event"]) is None
        assert s.get(Issue, data["issue"]) is not None


def test_delete_needs_a_selection(window, data, dialogs):
    tracking = window.issues_tab.tracking
    tracking.tree.setCurrentItem(None)
    tracking.delete_button.click()
    assert "請先選一筆 issue" in dialogs["info"][-1] and len(tracking.rows) == 2


def test_detail_panel_clears_after_delete(window, data):
    tracking = window.issues_tab.tracking
    tracking.select_item(data["issue"])
    assert tracking.detail.log_table.rowCount() == 3
    tracking.delete_current()                                                   # dialogs 固定回答「是」
    assert tracking.detail.item_id != data["issue"]
    tracking.tree.setCurrentItem(None)
    assert tracking.detail.log_table.rowCount() == 0
