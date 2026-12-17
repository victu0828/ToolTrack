"""儲存之後還能改：按鈕名稱、雙擊、右鍵選單、開立時間、刪除最後一筆紀錄。"""

import pytest

from tooltrack.app.main_window import MainWindow
from tooltrack.core import qt_helpers as qh
from tooltrack.core import timeutil
from tooltrack.core.db import session_scope
from tooltrack.events import service as events
from tooltrack.events.ui.dialogs import EventDialog
from tooltrack.issues import service as issues
from tooltrack.issues.ui.dialogs import IssueDialog
from tooltrack.runs import service as runs
from tooltrack.sat import service as sat
from tooltrack.sat.ui.dialogs import TestDialog


def ago(hours):
    return timeutil.add_seconds(timeutil.now_iso(), -int(hours * 3600))


@pytest.fixture
def window(qtbot, cfg, Session, seeded, dialogs):
    with session_scope(Session) as s:
        issue = issues.create_issue(s, tool_id="T01", description="Dry pump 過載", opened_at=ago(10)).id
        test = sat.create_test(s, tool_id="T01", category_id=2, title="Leak rate", opened_at=ago(10)).id
        event = events.create_event(s, type_id=2, title="PRB-03 move-in", opened_at=ago(10)).id
        run = runs.create_run(s, wafer_id="LOT1-01", tool_id="T01", start_time=ago(5), end_time=ago(4)).id
        runs.add_retest(s, run, retest_start=ago(3))
    win = MainWindow(cfg, Session, "0006")
    qtbot.addWidget(win)
    win.show()
    win.ids = {"issue": issue, "test": test, "event": event, "run": run}
    return win


@pytest.fixture
def opened(monkeypatch):
    """記下開過哪些對話框，並自動按確定（可先交給測試填欄位）。"""
    class Opened(list):
        fillers: list = []

    seen, fillers = Opened(), []

    def fake_run(dialog):
        seen.append(dialog)
        if fillers:
            fillers.pop(0)(dialog)
        dialog.accept()
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(qh, "run_dialog", fake_run)
    seen.fillers = fillers
    return seen


def _trackings(window):
    return [(window.issues_tab.tracking, window.ids["issue"]), (window.sat_tab.tracking, window.ids["test"]),
            (window.events_tab.tracking, window.ids["event"])]


def _labels(actions):
    return [label for label, _action in actions]


# ---------------------------------------------------------------- 按鈕名稱

def test_buttons_say_what_they_do(window):
    assert [t.edit_button.text() for t, _id in _trackings(window)] == ["編輯內容"] * 3
    assert [t.status_button.text() for t, _id in _trackings(window)] == [
        "更新狀態／進度", "更新狀態／結果", "更新狀態／階段"]
    assert [t.detail.edit_log_button.text() for t, _id in _trackings(window)] == ["編輯這筆紀錄"] * 3
    assert [t.detail.delete_log_button.text() for t, _id in _trackings(window)] == ["刪除這筆紀錄"] * 3
    r = window.runs_tab
    assert [b.text() for b in (r.edit_button, r.delete_button, r.retest_edit, r.retest_delete)] == [
        "編輯跑貨", "刪除跑貨", "編輯重測", "刪除重測"]


# ---------------------------------------------------------------- 雙擊與右鍵

def test_double_click_opens_the_edit_dialog(window, opened):
    for tracking, item_id, kind in [(*_trackings(window)[0], IssueDialog), (*_trackings(window)[1], TestDialog),
                                    (*_trackings(window)[2], EventDialog)]:
        tracking.refresh()
        assert tracking.select_item(item_id)
        tracking.tree.itemDoubleClicked.emit(tracking.tree.currentItem(), 0)
        assert isinstance(opened[-1], kind) and not opened[-1].is_new
    assert len(opened) == 3


def test_double_click_on_a_group_heading_opens_nothing(window, opened):
    tracking = window.issues_tab.tracking
    heading = tracking.tree.topLevelItem(0)                    # 依機台分組的標題列
    assert heading.data(0, qh.ID_ROLE) is None
    tracking.tree.itemDoubleClicked.emit(heading, 0)
    assert opened == []


def test_right_click_menus_list_every_action(window):
    issue_view, sat_view, event_view = [t for t, _id in _trackings(window)]
    for tracking, item_id in _trackings(window):
        tracking.select_item(item_id)
    assert _labels(issue_view.tree.context_actions()) == [
        "編輯內容", "更新狀態／進度", "刪除 Issue", None, "新增 Issue"]
    assert _labels(sat_view.tree.context_actions()) == [
        "編輯內容", "更新狀態／結果", "為這筆測試開 Issue", "刪除測試", None, "新增測試"]
    assert _labels(event_view.tree.context_actions()) == [
        "編輯內容", "更新狀態／階段", "刪除事件", None, "新增事件"]
    assert [v.delete_button.text() for v in (issue_view, sat_view, event_view)] == ["刪除 Issue", "刪除測試", "刪除事件"]

    issue_view.tree.setCurrentItem(None)
    assert _labels(issue_view.tree.context_actions()) == ["新增 Issue"]

    detail = issue_view.detail
    issue_view.select_item(window.ids["issue"])
    detail.log_table.selectRow(0)
    assert _labels(detail.log_table.context_actions()) == ["編輯這筆紀錄"]       # 只有開立紀錄時不能刪


def test_right_click_menus_on_runs(window):
    r = window.runs_tab
    assert _labels(r.table.context_actions()) == ["新增跑貨"]
    assert r.retest_table.context_actions() == []
    r.select_run(window.ids["run"])
    assert _labels(r.table.context_actions()) == ["編輯跑貨", "新增重測", "由這片開 Issue", "刪除跑貨", None, "新增跑貨"]
    assert _labels(r.retest_table.context_actions()) == ["新增重測"]
    r.retest_table.selectRow(0)
    assert _labels(r.retest_table.context_actions()) == ["編輯重測", "刪除重測", None, "新增重測"]


# ---------------------------------------------------------------- 編輯內容

def test_saved_content_can_be_edited_in_every_tab(window, Session, opened):
    """四個分頁已經存好的資料，都能再打開來改。"""
    issue_view, sat_view, event_view = [t for t, _id in _trackings(window)]

    opened.fillers.append(lambda d: (d.description.setPlainText("Dry pump 過載（已換新）"),
                                     d.submodule.setCurrentText("Pump")))
    issue_view.select_item(window.ids["issue"])
    issue_view.edit_item()
    assert (issue_view.rows[0]["description"], issue_view.rows[0]["submodule"]) == ("Dry pump 過載（已換新）", "Pump")

    opened.fillers.append(lambda d: d.description.setPlainText("改成量 20 分鐘"))
    sat_view.select_item(window.ids["test"])
    sat_view.edit_item()
    assert sat_view.rows[0]["description"] == "改成量 20 分鐘"

    opened.fillers.append(lambda d: d.title_edit.setText("PRB-03 move-in（改期）"))
    event_view.select_item(window.ids["event"])
    event_view.edit_item()
    assert event_view.rows[0]["title"] == "PRB-03 move-in（改期）"

    r = window.runs_tab
    window.tabs.setCurrentIndex(1)
    r.select_run(window.ids["run"])
    opened.fillers.append(lambda d: d.fail_die.setValue(42))
    r.edit_run()
    assert r.rows[0]["fail_die"] == 42
    r.select_run(window.ids["run"])
    r.retest_table.selectRow(0)
    opened.fillers.append(lambda d: d.note.setText("換 probe card"))
    r.edit_retest()
    assert r.retests[0]["note"] == "換 probe card"
    assert len(opened) == 5


def test_edit_dialog_shows_and_corrects_the_opened_time(window, cfg, Session, opened):
    tracking = window.issues_tab.tracking
    tracking.select_item(window.ids["issue"])
    before = tracking.rows[0]["created_at"]

    dialog = IssueDialog(cfg, Session, issue=tracking.rows[0])
    assert dialog.values()["opened_at"] == before            # 編輯時帶出原本的開立時間

    earlier = timeutil.add_seconds(before, -6 * 3600)
    opened.fillers.append(lambda d: d.opened.set_value(earlier))
    tracking.edit_item()
    assert tracking.rows[0]["created_at"] == earlier
    assert "16 小時" in tracking.detail.stats_table.item(0, 1).text()       # 等待處理跟著變長


def test_edit_without_touching_the_time_leaves_the_log_alone(window, Session, opened):
    for tracking, item_id in _trackings(window):
        tracking.select_item(item_id)
        before = tracking.rows[0]["created_at"]
        tracking.edit_item()                                  # 直接按確定
        assert tracking.rows[0]["created_at"] == before
        assert tracking.detail.log_table.rowCount() == 1


# ---------------------------------------------------------------- 編輯紀錄：狀態也能改

def _history(Session, issue_id, seeded):
    """Open → In Progress → Pending（等料）→ Closed。"""
    with session_scope(Session) as s:
        issues.change_status(s, issue_id, "In Progress", changed_at=ago(8))
        issues.change_status(s, issue_id, "Pending", pending_reason_id=1, changed_at=ago(6))
        issues.change_status(s, issue_id, "Closed", changed_at=ago(2))


def _log_cells(detail, row):
    return [detail.log_table.item(row, c).text() for c in range(1, 5)]       # 原狀態、新狀態、原因、對象


def test_record_dialog_offers_status_reason_party_time_and_note(window, cfg, Session, seeded):
    from tooltrack.core.workflow_widgets import LogEditDialog

    _history(Session, window.ids["issue"], seeded)
    tracking = window.issues_tab.tracking
    qh.select_combo(tracking.view_combo, "all")
    tracking.select_item(window.ids["issue"])
    detail = tracking.detail
    log = detail._logs[2]                                      # In Progress → Pending（等料）

    dialog = LogEditDialog(cfg, Session, detail._item, log)
    assert dialog.windowTitle().startswith("編輯紀錄")
    assert dialog.status.currentData() == "Pending" and dialog.reason.currentText() == "等料"
    assert dialog.values()["changed_at"] == log["changed_at"]
    assert dialog.form.isRowVisible(dialog.reason) and not dialog.form.isRowVisible(dialog.party)

    qh.select_combo(dialog.reason, 2)                          # 改成等客戶（Fab）：要選對象
    assert dialog.form.isRowVisible(dialog.party)
    assert dialog.values()["party_id"] == seeded["fab_a"]       # 機台預設對象照樣帶入
    qh.select_combo(dialog.status, "Monitoring")               # 改成別的狀態：原因與對象收起來
    assert not dialog.form.isRowVisible(dialog.reason)
    values = dialog.values()
    assert (values["new_status"], values["pending_reason_id"], values["party_id"]) == ("Monitoring", None, None)


def test_editing_a_middle_record_updates_the_chain_and_statistics(window, Session, seeded, opened):
    _history(Session, window.ids["issue"], seeded)
    tracking = window.issues_tab.tracking
    qh.select_combo(tracking.view_combo, "all")
    tracking.select_item(window.ids["issue"])
    detail = tracking.detail
    assert _log_cells(detail, 2) == ["In Progress", "Pending", "等料", ""]

    def fill(dialog):                                          # 其實那時候是在等客戶，不是等料
        qh.select_combo(dialog.reason, 2)
        qh.select_combo(dialog.party, seeded["fab_a"])
        dialog.note.setPlainText("等機台時間")

    opened.fillers.append(fill)
    detail.log_table.selectRow(2)
    detail.edit_log()
    assert _log_cells(detail, 2) == ["In Progress", "Pending", "等客戶（Fab）", "Fab A"]
    lines = {detail.stats_table.item(r, 0).text().strip(): detail.stats_table.item(r, 1).text()
             for r in range(detail.stats_table.rowCount())}
    assert lines["原因：等客戶（Fab）"] == "4 小時 0 分" and "原因：等料" not in lines
    assert tracking.rows[0]["status"] == "Closed"              # 改的是中間那筆，目前狀態不變

    opened.fillers.append(lambda d: qh.select_combo(d.status, "Monitoring"))   # 把 Pending 那筆改成 Monitoring
    detail.log_table.selectRow(2)
    detail.edit_log()
    assert _log_cells(detail, 2) == ["In Progress", "Monitoring", "", ""]
    assert _log_cells(detail, 3)[:2] == ["Monitoring", "Closed"]              # 下一筆的原狀態跟著變


def test_editing_the_last_record_changes_the_current_status(window, Session, seeded, opened):
    _history(Session, window.ids["issue"], seeded)
    tracking = window.issues_tab.tracking
    qh.select_combo(tracking.view_combo, "all")
    tracking.select_item(window.ids["issue"])
    detail = tracking.detail

    opened.fillers.append(lambda d: qh.select_combo(d.status, "Monitoring"))   # 最後一筆其實不是 Closed
    detail.log_table.selectRow(3)
    detail.edit_log()
    row = tracking.rows[0]
    assert (row["status"], row["closed_at"]) == ("Monitoring", None)
    assert "Monitoring" in detail.title.text()


def test_invalid_record_edit_is_refused(window, Session, seeded, opened, dialogs):
    _history(Session, window.ids["issue"], seeded)
    tracking = window.issues_tab.tracking
    qh.select_combo(tracking.view_combo, "all")
    tracking.select_item(window.ids["issue"])
    detail = tracking.detail

    opened.fillers.append(lambda d: d.time.set_value(ago(1)))  # 比下一筆（Closed，2 小時前）還晚
    detail.log_table.selectRow(2)
    detail.edit_log()
    assert dialogs["warn"] == ["時間不可晚於下一筆紀錄"]
    assert _log_cells(detail, 2) == ["In Progress", "Pending", "等料", ""]


def test_event_record_dialog_can_change_the_stage(window, cfg, Session, opened):
    from tooltrack.events.ui.dialogs import EventLogEditDialog

    with session_scope(Session) as s:
        stages = {x.name: x.id for x in events.list_stages(s, 2)}
        events.change_status(s, window.ids["event"], "In Progress", stage_id=stages["到廠"], changed_at=ago(6))
        events.change_status(s, window.ids["event"], "In Progress", stage_id=stages["安裝"], changed_at=ago(2))
    tracking = window.events_tab.tracking
    tracking.refresh()
    tracking.select_item(window.ids["event"])
    detail = tracking.detail
    assert [detail.log_table.item(r, 5).text() for r in range(3)] == ["", "到廠", "安裝"]

    def fill(dialog):                                          # 第二筆其實是進到「規劃」
        assert isinstance(dialog, EventLogEditDialog)
        assert dialog.stage_combo.currentText() == "到廠"
        qh.select_combo(dialog.stage_combo, stages["規劃"])

    opened.fillers.append(fill)
    detail.log_table.selectRow(1)
    detail.edit_log()
    assert [detail.log_table.item(r, 5).text() for r in range(3)] == ["", "規劃", "安裝"]
    lines = {detail.stats_table.item(r, 0).text().strip(): detail.stats_table.item(r, 1).text()
             for r in range(detail.stats_table.rowCount())}
    assert lines["階段：規劃"] == "4 小時 0 分" and "階段：到廠" not in lines
    assert tracking.rows[0]["stage"] == "安裝"                 # 目前的階段看最後一筆

    opened.fillers.append(lambda d: qh.select_combo(d.stage_combo, stages["交機"]))
    detail.log_table.selectRow(2)
    detail.edit_log()
    assert tracking.rows[0]["stage"] == "交機"                 # 改最後一筆，目前的階段跟著變


# ---------------------------------------------------------------- 刪除紀錄

def test_any_record_but_the_opening_one_can_be_deleted(window, Session, seeded, dialogs):
    tracking = window.issues_tab.tracking
    detail = tracking.detail
    tracking.select_item(window.ids["issue"])
    assert not detail.delete_log_button.isEnabled()            # 只有開立紀錄

    _history(Session, window.ids["issue"], seeded)
    tracking.refresh()
    qh.select_combo(tracking.view_combo, "all")
    tracking.select_item(window.ids["issue"])
    assert detail.delete_log_button.isEnabled() and detail.log_table.rowCount() == 4

    detail.log_table.selectRow(0)
    detail.delete_log()
    assert dialogs["info"] == ["開立紀錄不能單獨刪除。要把整筆刪掉，請用清單上方的刪除按鈕。"] and detail.log_table.rowCount() == 4
    assert _labels(detail.log_table.context_actions()) == ["編輯這筆紀錄"]

    detail.log_table.selectRow(2)                              # 刪掉中間的 Pending（確認一律回答「是」）
    assert _labels(detail.log_table.context_actions()) == ["編輯這筆紀錄", "刪除這筆紀錄"]
    detail.delete_log()
    assert detail.log_table.rowCount() == 3
    assert [_log_cells(detail, r)[:2] for r in range(3)] == [["", "Open"], ["Open", "In Progress"],
                                                             ["In Progress", "Closed"]]
    assert tracking.rows[0]["status"] == "Closed"

    detail.log_table.selectRow(2)                              # 刪掉最後一筆：狀態退回上一筆
    detail.delete_log()
    assert (tracking.rows[0]["status"], tracking.rows[0]["closed_at"]) == ("In Progress", None)


def test_delete_asks_first_and_can_be_declined(window, Session, monkeypatch):
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: (asked.append(text), False)[1])
    tracking = window.sat_tab.tracking
    with session_scope(Session) as s:
        sat.change_status(s, window.ids["test"], "In Progress", result="Fail", changed_at=ago(2))
    tracking.refresh()
    tracking.select_item(window.ids["test"])
    tracking.detail.log_table.selectRow(1)
    tracking.detail.delete_log()
    assert len(asked) == 1
    assert "Open → In Progress" in asked[0] and "無法復原" in asked[0]
    assert "測試的結果不會跟著改變" in asked[0]               # 測試多一句提醒
    assert tracking.rows[0]["status"] == "In Progress"        # 回答「否」就不動
