"""Issues 分頁的畫面測試。對話框不真的跳出來，改由測試直接填欄位再按確定。"""

import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core import services as core
from tooltrack.core import timeutil
from tooltrack.core.db import session_scope
from tooltrack.issues import service
from tooltrack.issues.ui.dialogs import IssueDialog, LogEditDialog, StatusDialog
from tooltrack.issues.ui.tab import IssuesTab

from ..conftest import FAB, R_FAB, R_OTHER, R_PARTS


def ago(hours):
    return timeutil.add_seconds(timeutil.now_iso(), -int(hours * 3600))


@pytest.fixture
def tab(qtbot, cfg, Session, seeded, dialogs):
    widget = IssuesTab(cfg, Session)
    qtbot.addWidget(widget)
    widget.resize(1300, 800)
    widget.show()
    return widget


@pytest.fixture
def auto_dialog(monkeypatch):
    """讓 run_dialog 不等人操作：先交給測試填欄位，再按確定。"""
    fillers = []

    def fake_run(dialog):
        if fillers:
            fillers.pop(0)(dialog)
        dialog.accept()
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(qh, "run_dialog", fake_run)
    return fillers


def _make(Session, **kwargs):
    with session_scope(Session) as s:
        return service.create_issue(s, **kwargs).id


def test_new_issue_through_the_dialog(tab, Session, auto_dialog):
    def fill(dialog):
        assert isinstance(dialog, IssueDialog)
        qh.select_combo(dialog.tool, "T02")
        dialog.submodule.setCurrentText("Stage")
        dialog.description.setPlainText("Encoder error")
        dialog.next_action.setText("校正")

    auto_dialog.append(fill)
    issue_id = tab.tracking.new_issue()

    assert tab.tracking.current_issue_id() == issue_id
    row = tab.tracking.rows[0]
    assert (row["tool_id"], row["status"], row["submodule"], row["next_action"]) == ("T02", "Open", "Stage", "校正")
    with session_scope(Session) as s:
        assert len(service.get_logs(s, issue_id)) == 1


def test_invalid_input_keeps_the_dialog_open(tab, cfg, Session, dialogs):
    dialog = IssueDialog(cfg, Session)
    dialog.on_submit = tab.tracking._create
    dialog.accept()                                   # 沒填問題描述
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialogs["warn"] == ["請填寫問題描述"]
    assert tab.tracking.rows == []


def test_status_dialog_shows_reason_and_party_only_when_needed(cfg, Session, seeded, qtbot):
    issue_id = _make(Session, tool_id="T01", description="x")
    with session_scope(Session) as s:
        row = service.issue_rows(s)[0]
    dialog = StatusDialog(cfg, Session, row, row["last_changed_at"])
    qtbot.addWidget(dialog)

    assert not dialog.form.isRowVisible(dialog.reason)
    assert not dialog.form.isRowVisible(dialog.party)

    qh.select_combo(dialog.status, "Pending")
    qh.select_combo(dialog.reason, R_PARTS)           # 等料：不需要選對象
    assert dialog.form.isRowVisible(dialog.reason)
    assert not dialog.form.isRowVisible(dialog.party)
    assert dialog.values()["party_id"] is None

    qh.select_combo(dialog.reason, R_FAB)             # 等客戶（Fab）：只列 Fab 的對象
    assert dialog.form.isRowVisible(dialog.party)
    assert [dialog.party.itemText(i) for i in range(dialog.party.count())] == ["Fab A"]
    # T01 的預設對象是 Fab A（類型相符），自動帶入
    assert dialog.values()["party_id"] == seeded["fab_a"]
    assert issue_id

    qh.select_combo(dialog.reason, R_OTHER)
    assert "說明必填" in dialog.hint.text()


def test_default_party_is_not_used_when_type_differs(cfg, Session, seeded, qtbot):
    _make(Session, tool_id="T01", description="x")    # T01 預設對象 Fab A 是 Fab
    with session_scope(Session) as s:
        core.save_party(s, None, "聯發科二部", 2)
        row = service.issue_rows(s)[0]
    dialog = StatusDialog(cfg, Session, row)
    qtbot.addWidget(dialog)
    qh.select_combo(dialog.status, "Pending")
    qh.select_combo(dialog.reason, 3)                 # 等客戶（Fabless）
    names = [dialog.party.itemText(i) for i in range(dialog.party.count())]
    assert "Fab A" not in names and "Fabless A" in names


def test_change_status_updates_list_detail_and_timeline(tab, Session, seeded, auto_dialog):
    issue_id = _make(Session, tool_id="T01", description="Dry pump 過載", opened_at=ago(30))
    tab.refresh()
    tab.tracking.select_issue(issue_id)

    def fill(dialog):
        assert isinstance(dialog, StatusDialog)
        qh.select_combo(dialog.status, "Pending")
        qh.select_combo(dialog.reason, R_FAB)
        dialog.time.set_value(ago(10))
        dialog.note.setPlainText("等機台時間")

    auto_dialog.append(fill)
    tab.tracking.change_status()

    row = tab.tracking.rows[0]
    assert (row["status"], row["pending_reason"], row["party"]) == ("Pending", "等客戶（Fab）", "Fab A")
    detail = tab.tracking.detail
    assert "Pending" in detail.title.text() and "Fab A" in detail.title.text()
    assert detail.log_table.rowCount() == 2
    labels = [detail.stats_table.item(r, 0).text().strip() for r in range(detail.stats_table.rowCount())]
    values = [detail.stats_table.item(r, 1).text() for r in range(detail.stats_table.rowCount())]
    assert labels[:5] == ["等待處理", "處理時間", "卡住時間（合計）", "原因：等客戶（Fab）", "對象：Fab A"]
    assert values[0] == "20 小時 0 分" and values[2] == "10 小時 0 分"
    # 時間軸兩段，寬度比例約 2 : 1
    rects = detail.timeline.segment_rects()
    assert len(rects) == 2
    assert 1.8 < rects[0].width() / rects[1].width() < 2.2


def test_grouping_views_and_stale_marking(tab, Session, seeded):
    old = _make(Session, tool_id="T01", description="很久沒動", opened_at=ago(24 * 20))
    new = _make(Session, tool_id="T02", description="剛開")
    done = _make(Session, tool_id="T02", description="做完")
    with session_scope(Session) as s:
        service.change_status(s, done, "Closed")
    tracking = tab.tracking
    tracking.refresh()

    # 未關閉：依機台分組
    tops = [tracking.tree.topLevelItem(i).text(0) for i in range(tracking.tree.topLevelItemCount())]
    assert tops == ["T01（1）", "T02（1）"]
    assert "1 筆超過 7 天未更新" in tracking.count_label.text()
    stale_item = tracking.tree.topLevelItem(0).child(0)
    assert stale_item.foreground(0).color().name() == "#c62828"

    qh.select_combo(tracking.view_combo, "stale")
    assert [r["id"] for r in tracking.rows] == [old]
    qh.select_combo(tracking.view_combo, "all")
    assert {r["id"] for r in tracking.rows} == {old, new, done}
    assert tracking.group_combo.currentData() == ""
    tracking.keyword.setText("剛開")
    assert [r["id"] for r in tracking.rows] == [new]


def test_edit_log_from_detail(tab, cfg, Session, seeded, auto_dialog):
    issue_id = _make(Session, tool_id="T01", description="x", opened_at=ago(5))
    tab.refresh()
    tab.tracking.select_issue(issue_id)
    detail = tab.tracking.detail
    detail.log_table.selectRow(0)

    def fill(dialog):
        assert isinstance(dialog, LogEditDialog)
        dialog.time.set_value(ago(8))
        dialog.note.setPlainText("補正開立時間")

    auto_dialog.append(fill)
    detail.edit_log()
    with session_scope(Session) as s:
        log = service.get_logs(s, issue_id)[0]
        assert log.note == "補正開立時間"
        assert 7.9 * 3600 < timeutil.seconds_between(log.changed_at, timeutil.now_iso()) < 8.1 * 3600


def test_stats_page_and_export(tab, cfg, Session, seeded, tmp_path, monkeypatch):
    issue_id = _make(Session, tool_id="T01", description="x", submodule="Pump", opened_at=ago(12))
    with session_scope(Session) as s:
        service.change_status(s, issue_id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                              changed_at=ago(10))
        service.change_status(s, issue_id, "Closed", changed_at=ago(4))
    tab.pages.setCurrentIndex(1)
    stats = tab.stats
    assert "共 1 筆" in stats.summary.text()
    assert stats.metric_table.item(2, 0).text() == "卡住時間（合計）"
    assert stats.metric_table.item(2, 1).text() == "6 小時 0 分"
    assert stats.reason_table.item(0, 0).text() == "等客戶（Fab）"
    assert [stats.party_table.item(0, c).text() for c in range(2)] == ["Fab A", "Fab"]

    target = tmp_path / "stats.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    stats.export()
    text = target.read_text(encoding="utf-8-sig")
    assert "卡住時間（合計）,6.0,6.0,1" in text and "Fab A,6.0,Fab,1" in text
    assert FAB == 1


def test_other_modules_can_open_issues_through_the_tab(tab, auto_dialog):
    auto_dialog.append(lambda dialog: None)           # 內容已預先填好，直接確定
    issue_id = tab.create_issue("T02", "Wafer W-1 跑貨異常")
    assert tab.issue_choices() == [(issue_id, f"#{issue_id} [T02] Wafer W-1 跑貨異常")]


# ---------------------------------------------------------------- 點時間欄位的標題排序

@pytest.fixture
def three(tab, Session):
    """A 最早開立、最近才換狀態；B 最晚開立；C 介於中間。"""
    with session_scope(Session) as s:
        a = service.create_issue(s, tool_id="T01", description="A", opened_at="2026-12-01T01:00:00Z",
                                 now="2026-12-01T02:00:00Z").id
        b = service.create_issue(s, tool_id="T02", description="B", opened_at="2026-12-03T01:00:00Z",
                                 now="2026-12-03T02:00:00Z").id
        c = service.create_issue(s, tool_id="T01", description="C", opened_at="2026-12-02T01:00:00Z",
                                 now="2026-12-02T02:00:00Z").id
        service.change_status(s, a, "In Progress", changed_at="2026-12-04T01:00:00Z", now="2026-12-04T02:00:00Z")
    qh.select_combo(tab.tracking.group_combo, "")             # 不分組
    return {"a": a, "b": b, "c": c}


def _descriptions(tracking):
    tree = tracking.tree
    return [tree.topLevelItem(i).text(7) for i in range(tree.topLevelItemCount())]


def test_issue_list_starts_in_last_changed_order(tab, three):
    tracking = tab.tracking
    assert _descriptions(tracking) == ["A", "B", "C"]         # A 最近換過狀態，排最前面
    assert tracking.sort_label.text() == "排序：最後更動時間"
    assert sorted(tracking.sorter.name_at) == list(range(len(tracking.headers)))        # 每一欄都可以點


def test_issue_headers_cycle_through_the_three_modes(tab, three, cfg):
    tracking, header = tab.tracking, tab.tracking.tree.header()
    header.sectionClicked.emit(9)                             # 開立時間
    assert _descriptions(tracking) == ["A", "C", "B"] and tracking.sort_label.text() == "排序：開立時間 升序"
    header.sectionClicked.emit(9)
    assert _descriptions(tracking) == ["B", "C", "A"] and cfg.sort_orders == {"issues.list": ["created_at", "desc"]}
    header.sectionClicked.emit(9)
    assert _descriptions(tracking) == ["A", "B", "C"] and cfg.sort_orders == {}
    header.sectionClicked.emit(10)                            # 最後紀錄
    assert _descriptions(tracking) == ["C", "B", "A"] and tracking.sort_label.text() == "排序：最後紀錄 升序"
    header.sectionClicked.emit(7)                             # 問題描述：換一欄，從升序開始
    assert _descriptions(tracking) == ["A", "B", "C"] and tracking.sort_label.text() == "排序：問題描述 升序"
    assert tracking.tree.headerItem().text(7) == "問題描述 ▲" and tracking.tree.headerItem().text(10) == "最後紀錄"


def test_issue_columns_sort_by_what_they_mean(tab, three, Session):
    tracking, header = tab.tracking, tab.tracking.tree.header()
    header.sectionClicked.emit(1)                             # 機台：T01 的兩筆在一起，最近改過的 A 在前
    assert _descriptions(tracking) == ["A", "C", "B"]
    header.sectionClicked.emit(1)
    assert _descriptions(tracking) == ["B", "A", "C"]         # 降序：T02 在前，T01 裡面仍是最近改過的在前
    header.sectionClicked.emit(2)                             # 狀態：照流程 Open → In Progress，不是照字母
    assert _descriptions(tracking) == ["B", "C", "A"] and tracking.sort_label.text() == "排序：狀態 升序"
    header.sectionClicked.emit(2)
    assert _descriptions(tracking) == ["A", "B", "C"]
    header.sectionClicked.emit(0)                             # 編號
    assert _descriptions(tracking) == ["A", "B", "C"]
    header.sectionClicked.emit(0)
    assert _descriptions(tracking) == ["C", "B", "A"]

    with session_scope(Session) as s:                         # 下一步：有填的在前，沒填的排最後
        service.update_issue(s, three["b"], tool_id="T02", description="B", next_action="step 10")
        service.update_issue(s, three["c"], tool_id="T01", description="C", next_action="Step 2")
    tracking.refresh()
    header.sectionClicked.emit(8)
    assert _descriptions(tracking) == ["C", "B", "A"]         # Step 2 在 step 10 前面；A 沒填排最後
    header.sectionClicked.emit(8)
    assert _descriptions(tracking) == ["B", "C", "A"]


def test_ids_sort_as_numbers(tab, Session):
    with session_scope(Session) as s:
        for n in range(11):
            service.create_issue(s, tool_id="T01", description=f"issue {n + 1}")
    qh.select_combo(tab.tracking.group_combo, "")
    tab.tracking.tree.header().sectionClicked.emit(0)
    tree = tab.tracking.tree
    numbers = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert numbers == [f"#{n}" for n in range(1, 12)]         # #2 在 #10 前面


def test_sorting_applies_inside_each_group_and_keeps_the_selection(tab, three):
    tracking = tab.tracking
    tracking.select_item(three["c"])
    qh.select_combo(tracking.group_combo, "tool_id")
    tracking.tree.header().sectionClicked.emit(9)
    tracking.tree.header().sectionClicked.emit(9)             # 開立時間 降序
    groups = {tracking.tree.topLevelItem(i).text(0): [tracking.tree.topLevelItem(i).child(j).text(7)
              for j in range(tracking.tree.topLevelItem(i).childCount())]
              for i in range(tracking.tree.topLevelItemCount())}
    assert groups == {"T01（2）": ["C", "A"], "T02（1）": ["B"]}
    assert tracking.current_item_id() == three["c"]           # 重新排序後，選取的還是同一筆


def test_editing_an_issue_brings_it_to_the_top(tab, three, Session):
    with session_scope(Session) as s:
        service.update_issue(s, three["c"], tool_id="T01", description="C", next_action="等料")
    tab.tracking.refresh()
    assert _descriptions(tab.tracking) == ["C", "A", "B"]
