"""報告與資料轉移在畫面上的操作：選單、選項對話框、存檔、匯入前備份。"""

import pytest
from openpyxl import load_workbook

from tooltrack.app.main_window import MainWindow
from tooltrack.app.report import DAILY, WEEKLY
from tooltrack.app.report_dialog import ReportDialog
from tooltrack.core import qt_helpers as qh
from tooltrack.core import timeutil
from tooltrack.core.config import load_config
from tooltrack.core.db import session_scope
from tooltrack.core.i18n import set_language
from tooltrack.issues import service as issues


@pytest.fixture
def window(qtbot, cfg, Session, seeded, dialogs):
    with session_scope(Session) as s:
        issues.create_issue(s, tool_id="T01", description="漏氣")
    win = MainWindow(cfg, Session, schema_revision="0006")
    qtbot.addWidget(win)
    win.show()
    return win


def _issue_count(Session) -> int:
    with session_scope(Session) as s:
        return len(issues.issue_rows(s, view="all"))


# ---------------------------------------------------------------- 選單

def test_menus(window):
    menus = {menu.title(): [a.text() for a in menu.actions() if a.text()] for menu in
             (action.menu() for action in window.menuBar().actions())}
    assert menus["報告(&R)"] == ["匯出日報…", "匯出週報…"]
    assert "匯出資料（CSV）…" in menus["檔案(&F)"] and "匯入資料（CSV）…" in menus["檔案(&F)"]


def test_menus_in_english(qtbot, cfg, Session, seeded, dialogs):
    set_language("en")
    win = MainWindow(cfg, Session, schema_revision="0006")
    qtbot.addWidget(win)
    titles = [action.text() for action in win.menuBar().actions()]
    assert "&Reports" in titles
    assert [a.text() for a in (win.daily_action, win.weekly_action, win.export_data_action, win.import_data_action)] \
        == ["Export daily report…", "Export weekly report…", "Export data (CSV)…", "Import data (CSV)…"]


# ---------------------------------------------------------------- 選項對話框

def test_dialog_defaults_and_period(qtbot, cfg):
    dialog = ReportDialog(cfg, DAILY)
    qtbot.addWidget(dialog)
    assert dialog.options().to_dict() == {"issues": True, "runs": True, "sat": True, "events": True,
                                          "actions": True, "log": True, "idle": True}
    assert dialog.options().date == timeutil.today_local(cfg.timezone)
    dialog.date.set_value("2026-12-11")
    assert "2026-W50　2026-12-11（週五）" in dialog.period.text()
    assert "ToolTrack_Daily_2026-W50_2026-12-11.xlsx" in dialog.period.text()
    dialog.kind.setCurrentIndex(1)
    assert dialog.options().kind == WEEKLY
    assert "2026-W50　2026-12-07 ～ 2026-12-13" in dialog.period.text()
    assert "ToolTrack_Weekly_2026-W50_2026-12-07_2026-12-13.xlsx" in dialog.period.text()
    dialog.date.set_value("2027-01-01")                                  # 年初算進前一年的最後一週
    assert "2026-W53　2026-12-28 ～ 2027-01-03" in dialog.period.text()


def test_dialog_keeps_daily_and_weekly_choices_apart(qtbot, cfg):
    cfg.report_options = {"weekly": {"log": False, "idle": False}}
    dialog = ReportDialog(cfg, DAILY)
    qtbot.addWidget(dialog)
    dialog.checks["runs"].setChecked(False)
    dialog.kind.setCurrentIndex(1)                                       # 換成週報：帶出週報上次的勾選
    assert dialog.options().to_dict() == {"issues": True, "runs": True, "sat": True, "events": True,
                                          "actions": True, "log": False, "idle": False}
    dialog.kind.setCurrentIndex(0)                                       # 換回日報：剛才取消的 Runs 還在
    assert dialog.options().runs is False and dialog.options().log is True


# ---------------------------------------------------------------- 匯出報告

def test_export_daily_report_from_the_menu(window, cfg, tmp_path, monkeypatch, dialogs):
    asked = {}

    def accept(dialog):
        dialog.date.set_value("2026-12-11")
        dialog.checks["runs"].setChecked(False)
        dialog.checks["log"].setChecked(False)
        return True

    def save(parent, title, name, file_filter):
        asked.update(name=name, filter=file_filter)
        return str(tmp_path / name)

    monkeypatch.setattr(qh, "run_dialog", accept)
    monkeypatch.setattr(qh, "ask_save_file", save)
    window.daily_action.trigger()
    assert asked == {"name": "ToolTrack_Daily_2026-W50_2026-12-11.xlsx", "filter": "Excel (*.xlsx)"}
    book = load_workbook(tmp_path / asked["name"])
    assert book.sheetnames == ["總覽", "Issues", "SAT", "Events", "Actions"]
    assert "已匯出" in dialogs["info"][-1]
    saved = load_config(cfg.home).report_options                         # 下次開啟還記得
    assert saved["daily"]["runs"] is False and saved["daily"]["log"] is False and "weekly" not in saved


def test_export_weekly_report(window, tmp_path, monkeypatch):
    seen = {}

    def accept(dialog):
        seen["kind"] = dialog.options().kind
        dialog.date.set_value("2026-12-09")
        return True

    monkeypatch.setattr(qh, "run_dialog", accept)
    monkeypatch.setattr(qh, "ask_save_file", lambda parent, title, name, flt: str(tmp_path / name))
    path = window.export_report(WEEKLY)
    assert seen["kind"] == WEEKLY
    assert path.endswith("ToolTrack_Weekly_2026-W50_2026-12-07_2026-12-13.xlsx")
    assert load_workbook(path)["總覽"]["A1"].value == "ToolTrack 週報"


def test_cancelling_writes_nothing(window, tmp_path, monkeypatch, dialogs):
    monkeypatch.setattr(qh, "run_dialog", lambda dialog: False)
    assert window.export_report(DAILY) is None
    monkeypatch.setattr(qh, "run_dialog", lambda dialog: True)
    monkeypatch.setattr(qh, "ask_save_file", lambda *args: "")
    assert window.export_report(DAILY) is None
    assert list(tmp_path.glob("*.xlsx")) == [] and dialogs["info"] == []


def test_unwritable_location_is_reported(window, tmp_path, monkeypatch, dialogs):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(qh, "run_dialog", lambda dialog: True)
    monkeypatch.setattr(qh, "ask_save_file", lambda *args: str(blocker / "report.xlsx"))
    assert window.export_report(DAILY) is None
    assert "無法寫入檔案" in dialogs["error"][-1]


# ---------------------------------------------------------------- 資料匯出與匯入

def test_export_and_import_data(window, Session, cfg, tmp_path, monkeypatch, dialogs):
    asked = {}

    def save(parent, title, name, file_filter):
        asked.update(name=name, filter=file_filter)
        return str(tmp_path / "data.csv")

    monkeypatch.setattr(qh, "ask_save_file", save)
    path = window.export_data()
    today = timeutil.today_local(cfg.timezone)
    assert asked == {"name": f"ToolTrack_data_{timeutil.iso_week_label(today)}_{today}.csv", "filter": "CSV (*.csv)"}
    assert path == str(tmp_path / "data.csv") and "匯入資料（CSV）" in dialogs["info"][-1]

    with session_scope(Session) as s:
        issues.create_issue(s, tool_id="T02", description="匯出之後才加的")
    window.tabs.widget(0).refresh()
    assert _issue_count(Session) == 2 and len(window.tabs.widget(0).tracking.rows) == 2

    monkeypatch.setattr(qh, "ask_open_file", lambda parent, title, flt: path)
    assert window.import_data() is True
    assert _issue_count(Session) == 1                                    # 回到匯出當時的內容
    backups = list(cfg.resolved_backup_dir().glob("*pre-import*.db"))
    assert len(backups) == 1 and backups[0].name in dialogs["info"][-1]  # 匯入前先備份
    assert len(window.tabs.widget(0).tracking.rows) == 1          # 畫面跟著更新


def test_import_asks_first(window, Session, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(qh, "ask_save_file", lambda *args: str(tmp_path / "data.csv"))
    path = window.export_data()
    with session_scope(Session) as s:
        issues.create_issue(s, tool_id="T02", description="之後加的")
    monkeypatch.setattr(qh, "ask_open_file", lambda parent, title, flt: path)
    monkeypatch.setattr(qh, "confirm", lambda parent, text: False)
    assert window.import_data() is False
    assert _issue_count(Session) == 2
    assert list(cfg.resolved_backup_dir().glob("*pre-import*")) == []
    monkeypatch.setattr(qh, "ask_open_file", lambda parent, title, flt: "")
    assert window.import_data() is False


def test_importing_a_wrong_file_changes_nothing(window, Session, tmp_path, monkeypatch, dialogs):
    wrong = tmp_path / "issues.csv"
    wrong.write_text("編號,機台\n#1,T01\n", encoding="utf-8-sig")
    monkeypatch.setattr(qh, "ask_open_file", lambda parent, title, flt: str(wrong))
    assert window.import_data() is False
    assert "這不是 ToolTrack 匯出的資料檔" in dialogs["warn"][-1] and "資料庫沒有被更動" in dialogs["warn"][-1]
    assert _issue_count(Session) == 1


def test_importing_from_another_schema_version_is_refused(window, Session, tmp_path, monkeypatch, dialogs):
    monkeypatch.setattr(qh, "ask_save_file", lambda *args: str(tmp_path / "data.csv"))
    path = window.export_data()
    text = (tmp_path / "data.csv").read_text(encoding="utf-8-sig").replace("#schema,0006", "#schema,0005")
    (tmp_path / "data.csv").write_text(text, encoding="utf-8-sig")
    with session_scope(Session) as s:
        issues.create_issue(s, tool_id="T02", description="之後加的")
    monkeypatch.setattr(qh, "ask_open_file", lambda parent, title, flt: path)
    assert window.import_data() is False
    assert "0005" in dialogs["warn"][-1] and _issue_count(Session) == 2
