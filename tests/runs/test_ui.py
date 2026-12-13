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
