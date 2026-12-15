import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core.db import session_scope
from tooltrack.runs import service
from tooltrack.runs.ui.dialogs import RetestDialog, RunDialog
from tooltrack.runs.ui.tab import RunsTab

START = "2026-12-07T01:00:00Z"     # 台北 09:00
END = "2026-12-07T03:30:00Z"


class FakeIssueApi:
    """代替 Issue 模組：Run 貨模組只認得這兩個方法。"""

    def __init__(self):
        self.created = []

    def issue_choices(self, tool_id=None):
        return [(7, "#7 [T01] 舊問題")]

    def create_issue(self, tool_id, description):
        self.created.append((tool_id, description))
        return None


@pytest.fixture
def api():
    return FakeIssueApi()


@pytest.fixture
def tab(qtbot, cfg, Session, seeded, dialogs, api):
    widget = RunsTab(cfg, Session, issue_api=api)
    qtbot.addWidget(widget)
    widget.resize(1300, 800)
    widget.show()
    return widget


@pytest.fixture
def auto_dialog(monkeypatch):
    fillers = []

    def fake_run(dialog):
        if fillers:
            fillers.pop(0)(dialog)
        dialog.accept()
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(qh, "run_dialog", fake_run)
    return fillers


def test_new_run_and_retest_show_calculated_times(tab, auto_dialog):
    def fill_run(dialog):
        assert isinstance(dialog, RunDialog)
        dialog.wafer.setText("LOT1-01")
        qh.select_combo(dialog.tool, "T01")
        dialog.start.set_value(START)
        dialog.end.set_value(END)
        dialog.fail_die.setValue(5)

    def fill_retest(dialog):
        assert isinstance(dialog, RetestDialog)
        dialog.start.set_value("2026-12-07T04:00:00Z")
        dialog.end.set_value("2026-12-07T04:45:00Z")

    auto_dialog.extend([fill_run, fill_retest])
    tab.new_run()
    cells = [tab.table.item(0, c).text() for c in range(tab.table.columnCount())]
    assert cells[1:8] == ["LOT1-01", "T01", "2026-12-07", "2026-12-07 09:00", "2026-12-07 11:30",
                          "2 小時 30 分", "5"]

    tab.new_retest()
    retest = [tab.retest_table.item(0, c).text() for c in range(tab.retest_table.columnCount())]
    assert retest[:5] == ["1", "2026-12-07 12:00", "2026-12-07 12:45", "0 小時 30 分", "0 小時 45 分"]
    assert tab.table.item(0, 8).text() == "1" and tab.table.item(0, 9).text() == "0 小時 45 分"
    assert "LOT1-01" in tab.retest_box.title()


def test_unchecked_end_time_means_still_running(tab, cfg, Session, api):
    dialog = RunDialog(cfg, Session, api)
    dialog.wafer.setText("W")
    dialog.start.set_value(START)
    values = dialog.values()
    assert values["end_time"] is None and values["run_date"] is None
    assert values["start_time"] == START and values["tz"] == "Asia/Taipei"
    dialog.end.set_now()                               # 按「現在」會自動勾選
    assert dialog.values()["end_time"] is not None


def test_validation_error_is_shown(tab, cfg, Session, api, dialogs):
    dialog = RunDialog(cfg, Session, api)
    dialog.on_submit = tab._create_run
    dialog.accept()
    assert dialogs["warn"] == ["請填寫 Wafer ID"]
    assert tab.rows == []


def test_edit_keeps_values_and_filters_work(tab, cfg, Session, api, auto_dialog):
    with session_scope(Session) as s:
        service.create_run(s, wafer_id="LOT1-01", tool_id="T01", start_time=START, end_time=END, fail_die=3)
        service.create_run(s, wafer_id="LOT2-01", tool_id="T02", start_time="2026-12-08T01:00:00Z")
    tab.refresh()
    assert tab.count_label.text() == "共 2 筆"
    tab.keyword.setText("lot1")
    assert [r["wafer_id"] for r in tab.rows] == ["LOT1-01"]

    tab.table.selectRow(0)
    dialog = RunDialog(cfg, Session, api, run=tab.rows[0])
    values = dialog.values()
    assert (values["wafer_id"], values["start_time"], values["end_time"], values["fail_die"]) == (
        "LOT1-01", START, END, 3)
    assert [dialog.issue.itemText(i) for i in range(dialog.issue.count())] == ["（無）", "#7 [T01] 舊問題"]

    auto_dialog.append(lambda d: d.note.setText("重跑"))
    tab.edit_run()
    assert tab.rows[0]["note"] == "重跑"


def test_delete_and_open_issue(tab, Session, api):
    with session_scope(Session) as s:
        run_id = service.create_run(s, wafer_id="LOT1-01", tool_id="T01", start_time=START, fail_die=9).id
    tab.refresh()
    tab.select_run(run_id)

    tab.open_issue()                                   # 交給 Issue 模組開立
    assert api.created == [("T01", "Wafer LOT1-01 跑貨異常，Fail die 9")]

    tab.delete_run()                                   # 確認對話框在測試中一律回答「是」
    assert tab.rows == []


def test_export_uses_what_is_on_screen(tab, Session, tmp_path, monkeypatch):
    with session_scope(Session) as s:
        service.create_run(s, wafer_id="LOT1-01", tool_id="T01", start_time=START, end_time=END)
    tab.refresh()
    target = tmp_path / "runs.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    tab.export()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("編號,Wafer ID,機台,日期")
    assert "LOT1-01,T01,2026-12-07,2026-12-07 09:00,2026-12-07 11:30,2 小時 30 分" in lines[1]


# ---------------------------------------------------------------- 點時間欄位的標題排序

@pytest.fixture
def three_runs(tab, Session):
    """W-A 2 小時、W-B 8 小時、W-C 還沒跑完；W-A 最後才被改過（加了重測）。"""
    with session_scope(Session) as s:
        a = service.create_run(s, wafer_id="W-A", tool_id="T01", start_time="2026-12-07T01:00:00Z",
                               end_time="2026-12-07T03:00:00Z", now="2026-12-07T04:00:00Z").id
        service.create_run(s, wafer_id="W-B", tool_id="T01", start_time="2026-12-08T01:00:00Z",
                           end_time="2026-12-08T09:00:00Z", now="2026-12-08T10:00:00Z")
        service.create_run(s, wafer_id="W-C", tool_id="T02", start_time="2026-12-09T01:00:00Z",
                           now="2026-12-09T02:00:00Z")
        service.add_retest(s, a, retest_start="2026-12-07T04:00:00Z", retest_end="2026-12-07T05:00:00Z",
                           now="2026-12-10T00:00:00Z")
    tab.refresh()
    return a


def _wafers(tab):
    return [tab.table.item(row, 1).text() for row in range(tab.table.rowCount())]


def _click(tab, column):
    tab.table.horizontalHeader().sectionClicked.emit(column)


def test_runs_start_in_last_changed_order(tab, three_runs):
    assert _wafers(tab) == ["W-A", "W-C", "W-B"]              # 最近改過的在最前面
    assert tab.sort_label.text() == "排序：最後更動時間" and tab.count_label.text() == "共 3 筆"


def test_clicking_a_time_header_goes_ascending_descending_and_back(tab, three_runs, cfg):
    _click(tab, 4)                                            # 「開始」
    assert _wafers(tab) == ["W-A", "W-B", "W-C"] and tab.sort_label.text() == "排序：開始 升序"
    assert cfg.sort_orders == {"runs.list": ["start_time", "asc"]}
    _click(tab, 4)
    assert _wafers(tab) == ["W-C", "W-B", "W-A"] and tab.sort_label.text() == "排序：開始 降序"
    _click(tab, 4)
    assert _wafers(tab) == ["W-A", "W-C", "W-B"] and tab.sort_label.text() == "排序：最後更動時間"
    assert cfg.sort_orders == {}


def test_every_time_related_column_can_be_sorted(tab, three_runs):
    assert sorted(tab.sorter.name_at) == list(range(tab.table.columnCount()))           # 每一欄都可以點
    _click(tab, 5)                                            # 「結束」：還沒結束的排最後
    assert _wafers(tab) == ["W-A", "W-B", "W-C"]
    _click(tab, 5)
    assert _wafers(tab) == ["W-B", "W-A", "W-C"]
    _click(tab, 6)                                            # 「跑貨時間」照長短排，不是照文字
    assert _wafers(tab) == ["W-A", "W-B", "W-C"] and tab.sort_label.text() == "排序：跑貨時間 升序"
    _click(tab, 6)
    assert _wafers(tab) == ["W-B", "W-A", "W-C"]
    _click(tab, 9)                                            # 「重測時間合計」：只有 W-A 有重測
    assert _wafers(tab)[0] == "W-A"
    _click(tab, 3)                                            # 「日期」
    assert _wafers(tab) == ["W-A", "W-B", "W-C"]
    assert tab.sort_label.text() == "排序：日期 升序"


def test_other_run_columns_sort_by_what_they_mean(tab, three_runs, Session):
    _click(tab, 1)                                            # Wafer ID
    assert _wafers(tab) == ["W-A", "W-B", "W-C"] and tab.sort_label.text() == "排序：Wafer ID 升序"
    _click(tab, 1)
    assert _wafers(tab) == ["W-C", "W-B", "W-A"]
    _click(tab, 2)                                            # 機台：同一台裡面，最近改過的在前
    assert _wafers(tab) == ["W-A", "W-B", "W-C"]
    _click(tab, 2)
    assert _wafers(tab) == ["W-C", "W-A", "W-B"]
    _click(tab, 8)                                            # 重測次數：0 次也是有值的，排在 1 次前面
    assert _wafers(tab) == ["W-C", "W-B", "W-A"]
    _click(tab, 8)
    assert _wafers(tab) == ["W-A", "W-C", "W-B"]
    _click(tab, 0)                                            # 編號
    assert _wafers(tab) == ["W-A", "W-B", "W-C"]
    _click(tab, 10)                                           # Issue：都沒有連結，全部當成沒有值，依最後更動時間
    assert _wafers(tab) == ["W-A", "W-C", "W-B"]

    with session_scope(Session) as s:
        rows = {row["wafer_id"]: row for row in service.run_rows(s)}
        for wafer, die, note in (("W-A", 12, ""), ("W-B", 3, "recheck 10"), ("W-C", 3, "Recheck 2")):
            row = rows[wafer]
            service.update_run(s, row["id"], wafer_id=wafer, tool_id=row["tool_id"], start_time=row["start_time"],
                               end_time=row["end_time"], fail_die=die, note=note,
                               now={"W-A": "2026-12-11T00:00:00Z", "W-B": "2026-12-12T00:00:00Z",
                                    "W-C": "2026-12-13T00:00:00Z"}[wafer])
    tab.refresh()
    _click(tab, 7)                                            # Fail die 當數字比：3 在 12 前面，同樣是 3 的看誰最近改過
    assert _wafers(tab) == ["W-C", "W-B", "W-A"]
    _click(tab, 7)
    assert _wafers(tab) == ["W-A", "W-C", "W-B"]
    _click(tab, 11)                                           # 備註：不分大小寫、數字當數字，沒寫的排最後
    assert _wafers(tab) == ["W-C", "W-B", "W-A"]


def test_selection_and_retests_follow_the_run_after_sorting(tab, three_runs):
    tab.table.selectRow(0)                                    # W-A
    assert tab.retest_table.rowCount() == 1
    _click(tab, 4)
    _click(tab, 4)                                            # 降序：W-A 跑到最後一列
    assert _wafers(tab) == ["W-C", "W-B", "W-A"]
    assert qh.selected_id(tab.table) == three_runs and tab.table.currentRow() == 2
    assert tab.retest_table.rowCount() == 1 and "W-A" in tab.retest_box.title()


def test_sort_choice_is_remembered_for_next_time(tab, three_runs, qtbot, cfg, Session, api):
    _click(tab, 4)
    _click(tab, 4)
    again = RunsTab(cfg, Session, issue_api=api)              # 重新開啟程式
    qtbot.addWidget(again)
    assert _wafers(again) == ["W-C", "W-B", "W-A"] and again.sort_label.text() == "排序：開始 降序"


def test_editing_a_run_brings_it_to_the_top(tab, three_runs, Session):
    with session_scope(Session) as s:
        row = next(r for r in service.run_rows(s) if r["wafer_id"] == "W-B")
        service.update_run(s, row["id"], wafer_id="W-B", tool_id="T01", start_time=row["start_time"],
                           end_time=row["end_time"], fail_die=9)
    tab.refresh()
    assert _wafers(tab) == ["W-B", "W-A", "W-C"]
