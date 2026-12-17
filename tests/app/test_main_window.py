"""主視窗：三個分頁、版本號、可縮放、設定頁、模組之間的串接。"""

import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QHeaderView

from tooltrack import __version__
from tooltrack.app.main_window import MainWindow
from tooltrack.app.settings import SettingsDialog
from tooltrack.core import qt_helpers as qh
from tooltrack.core import services as core
from tooltrack.core.config import load_config
from tooltrack.core.db import session_scope
from tooltrack.runs import service as runs

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def window(qtbot, cfg, Session, seeded, dialogs):
    win = MainWindow(cfg, Session, schema_revision="0004")
    qtbot.addWidget(win)
    win.show()
    return win


# ---------------------------------------------------------------- 版本號

def test_version_is_semantic_and_shown_in_title_and_about(window):
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert window.windowTitle() == f"ToolTrack v{__version__}"
    about = window.about_text()
    assert f"v{__version__}" in about and "資料庫結構版本：0004" in about


def test_version_is_defined_in_one_place_only():
    pattern = re.compile(r"""__version__\s*=\s*["']\d""")
    owners = [p.relative_to(ROOT).as_posix() for p in (ROOT / "src").rglob("*.py")
              if pattern.search(p.read_text(encoding="utf-8"))]
    assert owners == ["src/tooltrack/version.py"]
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in pyproject and "tooltrack.version.__version__" in pyproject
    assert not re.search(r'^version\s*=\s*"', pyproject, flags=re.M)
    assert __version__ in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 骨架與縮放

def test_module_tabs(window):
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == [
        "Issues 問題紀錄", "Runs 量產追蹤", "SAT 測試", "Events 事件", "Actions 待辦",
        "Probe Card 探針卡"]
    for index in range(window.tabs.count()):
        window.tabs.setCurrentIndex(index)            # 切換分頁會重新整理，不應出錯


def test_window_can_be_resized_freely(window, qtbot):
    assert window.minimumWidth() <= 640 and window.maximumWidth() > 5000
    for size in ((700, 450), (1900, 1000)):
        window.resize(*size)
        qtbot.wait(20)
        assert (window.width(), window.height()) == size


def test_columns_grow_and_shrink_with_the_window(window, qtbot):
    window.tabs.setCurrentIndex(1)
    table = window.runs_tab.table
    header = table.horizontalHeader()

    def widths():
        return [header.sectionSize(i) for i in range(header.count())]

    window.resize(1000, 700)
    qtbot.wait(20)
    narrow = widths()
    window.resize(1800, 700)
    qtbot.wait(20)
    wide = widths()
    assert all(w > n for w, n in zip(wide, narrow))           # 每一欄都跟著變寬
    assert abs(sum(wide) - table.viewport().width()) <= 2     # 剛好填滿，沒有水平捲軸
    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive   # 仍可手動拖曳


def _runs_table(window, qtbot, width=1200):
    window.tabs.setCurrentIndex(1)
    window.resize(width, 700)
    qtbot.wait(20)
    table = window.runs_tab.table
    return table, table.horizontalHeader(), table.column_scaler


def test_dragging_one_column_leaves_the_others_alone(window, qtbot):
    """和 Excel 一樣：只有被拖的那一欄改變，超出就出現水平捲軸。"""
    table, header, scaler = _runs_table(window, qtbot)
    before = scaler.widths()
    assert not scaler.manual and table.horizontalScrollBar().maximum() == 0

    header.resizeSection(1, before[1] + 150)                  # 使用者把 Wafer ID 欄拉寬
    qtbot.wait(30)                                            # 捲軸出現會觸發版面重排，等它跑完

    after = scaler.widths()
    assert after[1] == before[1] + 150
    assert after[:1] + after[2:] == before[:1] + before[2:]   # 其他欄完全沒動
    assert scaler.manual
    assert table.horizontalScrollBar().maximum() > 0

    header.resizeSection(3, before[3] - 20)                   # 再把另一欄拉窄，一樣只動那一欄
    qtbot.wait(30)
    final = scaler.widths()
    assert final[3] == before[3] - 20 and final[1] == after[1] and final[5] == before[5]


def test_manual_widths_stay_fixed_when_the_window_is_resized(window, qtbot):
    table, header, scaler = _runs_table(window, qtbot)
    header.resizeSection(1, header.sectionSize(1) + 80)
    fixed = scaler.widths()
    for width in (1700, 900):
        window.resize(width, 700)
        qtbot.wait(20)
        assert scaler.widths() == fixed


def test_adjusted_widths_are_remembered_per_table(window, cfg, Session, qtbot):
    table, header, scaler = _runs_table(window, qtbot)
    header.resizeSection(1, 333)
    widths = scaler.widths()
    window.close()

    saved = load_config(cfg.home)
    assert saved.column_widths == {"runs.list": widths}       # 只記有調整過的那張表
    again = MainWindow(saved, Session)
    qtbot.addWidget(again)
    again.show()
    assert again.runs_tab.table.column_scaler.widths() == widths
    assert again.runs_tab.table.column_scaler.manual
    assert not again.runs_tab.retest_table.column_scaler.manual


def test_reset_goes_back_to_automatic_widths(window, cfg, qtbot):
    table, header, scaler = _runs_table(window, qtbot)
    header.resizeSection(1, 500)
    assert "runs.list" in cfg.column_widths

    scaler.reset()                                            # 標題列右鍵 →「恢復自動欄寬」
    qtbot.wait(30)
    assert not scaler.manual and "runs.list" not in cfg.column_widths
    assert abs(sum(scaler.widths()) - table.viewport().width()) <= 2
    narrow = scaler.widths()
    window.resize(1700, 700)
    qtbot.wait(20)
    assert all(w > n for w, n in zip(scaler.widths(), narrow))


def test_window_size_is_remembered(window, cfg, Session, qtbot):
    window.resize(777, 555)      # 測試環境的虛擬螢幕只有 800 寬
    window.close()
    saved = load_config(cfg.home)
    assert saved.window_geometry
    again = MainWindow(saved, Session)
    qtbot.addWidget(again)
    assert (again.width(), again.height()) == (777, 555)


# ---------------------------------------------------------------- 模組串接

def test_run_can_open_an_issue_through_the_issue_module(window, Session, monkeypatch):
    with session_scope(Session) as s:
        run_id = runs.create_run(s, wafer_id="LOT9-01", tool_id="T01", start_time="2026-12-07T01:00:00Z",
                                 fail_die=4).id
    monkeypatch.setattr(qh, "run_dialog", lambda dialog: (dialog.accept(), True)[1])
    window.tabs.setCurrentIndex(1)
    window.runs_tab.select_run(run_id)
    window.runs_tab.open_issue()

    row = window.runs_tab.rows[0]
    assert row["issue_id"] is not None
    window.tabs.setCurrentIndex(0)
    issue = next(r for r in window.issues_tab.tracking.rows if r["id"] == row["issue_id"])
    assert (issue["tool_id"], issue["description"]) == ("T01", "Wafer LOT9-01 跑貨異常，Fail die 4")


def test_modules_do_not_import_each_other():
    """Issue / Run 貨 / SAT / 事件 / Actions 五個模組只能依賴共用核心，不能互相匯入。"""
    modules = ["issues", "runs", "sat", "events", "actions", "probecards"]
    for name in modules:
        others = [m for m in modules if m != name]
        for path in (ROOT / "src" / "tooltrack" / name).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for other in others:
                assert not re.search(rf"^\s*(from|import)\s+[.\w]*\b{other}\b", text, flags=re.M), (
                    f"{path.name} imports {other}")


# ---------------------------------------------------------------- 設定與備份

def test_manual_backup(window, cfg, dialogs):
    window.backup_now()
    files = list(cfg.resolved_backup_dir().glob("*_manual.db"))
    assert len(files) == 1 and str(files[0]) in dialogs["info"][0]


def test_settings_pages_edit_lookup_tables(window, cfg, Session, qtbot, monkeypatch):
    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    assert [dialog.pages.tabText(i) for i in range(dialog.pages.count())] == [
        "一般", "機台", "分類樹", "對象類型", "往來對象", "Pending 原因", "測試大分類", "測試範本", "事件類型", "事件階段",
        "Action 分類", "Action 自訂欄位", "探針卡自訂欄位"]
    assert dialog.reasons.table.rowCount() == 6

    def fake_run(record_dialog):
        record_dialog.widgets["name"].setText("等代理商")
        qh.select_combo(record_dialog.widgets["party_type_id"], 4)
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", fake_run)
    dialog.reasons.add()
    assert dialog.reasons.table.rowCount() == 7
    with session_scope(Session) as s:
        added = core.list_pending_reasons(s)[-1]
        assert (added.name, added.party_type_id, added.is_active) == ("等代理商", 4, 1)

    def add_tool(record_dialog):
        record_dialog.widgets["id"].setText("T99")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add_tool)
    dialog.tools.add()
    dialog.tools.table.selectRow(2)
    dialog.tools.delete()
    with session_scope(Session) as s:
        assert [t.tool_id for t in core.list_tools(s)] == ["T01", "T02"]


def test_category_tree_page(window, cfg, Session, seeded, qtbot, monkeypatch):
    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    page = dialog.categories
    page.reload(select=seeded["pump"])
    monkeypatch.setattr(qh, "ask_text", lambda parent, title, label, text="": "Turbo pump error")
    page.add(top=False)
    with session_scope(Session) as s:
        paths = core.category_paths(s)
    assert "Vacuum / Pump / Turbo pump error" in paths.values()
    assert page.tree.currentItem().text(0) == "Turbo pump error"


def test_general_settings_are_saved(window, cfg, Session, qtbot, dialogs):
    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    page = dialog.general
    page.timezone.setCurrentText("Asia/Tokyo")
    page.stale_days.setValue(3)
    page.backup_keep.setValue(5)
    assert page.save()
    saved = load_config(cfg.home)
    assert (saved.timezone, saved.stale_days, saved.backup_keep) == ("Asia/Tokyo", 3, 5)
    assert not page.restart_needed

    page.timezone.setCurrentText("Mars/Olympus")
    assert not page.save()
    assert load_config(cfg.home).timezone == "Asia/Tokyo"

    qh.select_combo(page.language, "en")
    page.timezone.setCurrentText("Asia/Taipei")
    assert page.save() and page.restart_needed
    assert load_config(cfg.home).language == "en"


def test_real_mouse_drag_on_the_issue_list_header(window, cfg, Session, qtbot):
    """用真的滑鼠事件拖 Issues 清單的欄位邊線：拖曳過程中與放開後，其他欄都不能變。"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from tooltrack.issues import service as issues

    with session_scope(Session) as s:
        for index in range(3):
            issues.create_issue(s, tool_id="T01", description=f"issue {index}")
    window.resize(1300, 700)
    window.issues_tab.refresh()
    qtbot.wait(30)
    tree = window.issues_tab.tracking.tree
    header, scaler = tree.header(), tree.column_scaler
    before = scaler.widths()

    column = 3                                                # 「Pending 原因」欄
    edge = header.sectionViewportPosition(column) + before[column]
    y = header.height() // 2
    area = header.viewport()
    QTest.mouseMove(area, QPoint(edge - 1, y))
    QTest.mousePress(area, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(edge - 1, y))
    during = []
    for step in (20, 45, 70, 90):                             # 分幾步往右拖 90 像素
        QTest.mouseMove(area, QPoint(edge - 1 + step, y), 10)
        qtbot.wait(10)
        during.append(scaler.widths())
    QTest.mouseRelease(area, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(edge + 89, y))
    qtbot.wait(30)

    after = scaler.widths()
    assert after[column] == before[column] + 90
    for widths in during + [after]:
        assert widths[:column] + widths[column + 1:] == before[:column] + before[column + 1:]
    assert cfg.column_widths["issues.list"] == after


def test_test_categories_and_templates_are_maintained_in_settings(window, cfg, Session, qtbot, monkeypatch):
    from tooltrack.sat import service as sat

    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    assert dialog.sat_categories.table.rowCount() == 4         # SAT / Qualification / Verification / Test case

    def add_category(record_dialog):
        record_dialog.widgets["name"].setText("客戶指定")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add_category)
    dialog.sat_categories.add()
    with session_scope(Session) as s:
        mine = sat.list_categories(s)[-1]                      # 新增的預設排在最後
        assert (mine.name, mine.is_active) == ("客戶指定", 1)

    def add_template(record_dialog):
        qh.select_combo(record_dialog.widgets["category_id"], mine.id)
        record_dialog.widgets["name"].setText("Soak test")
        record_dialog.widgets["description"].setPlainText("連續跑 48 小時\n每 4 小時記錄一次")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add_template)
    dialog.pages.setCurrentWidget(dialog.sat_templates)
    dialog.sat_templates.add()
    assert dialog.sat_templates.table.item(0, 0).text() == "Soak test"
    assert dialog.sat_templates.table.item(0, 1).text() == "客戶指定"
    with session_scope(Session) as s:
        template = sat.list_templates(s, mine.id)[0]
        assert template.description == "連續跑 48 小時\n每 4 小時記錄一次"

    # 設定完回到 SAT 分頁，新增測試時就選得到
    from tooltrack.sat.ui.dialogs import TestDialog
    new_test = TestDialog(cfg, Session)
    qtbot.addWidget(new_test)
    qh.select_combo(new_test.category, mine.id)
    qh.select_combo(new_test.template, template.id)
    assert new_test.title_edit.text() == "Soak test"


def test_sat_tab_opens_issues_through_the_issue_module(window, Session, monkeypatch):
    from tooltrack.sat import service as sat

    with session_scope(Session) as s:
        test_id = sat.create_test(s, tool_id="T02", category_id=2, title="Leak rate").id
        sat.change_status(s, test_id, "In Progress", result="Fail")
    monkeypatch.setattr(qh, "run_dialog", lambda dialog: (dialog.accept(), True)[1])
    window.tabs.setCurrentIndex(2)
    tracking = window.sat_tab.tracking
    tracking.select_item(test_id)
    tracking.open_issue()

    row = tracking.rows[0]
    assert row["issue_id"] is not None
    window.tabs.setCurrentIndex(0)
    issue = next(r for r in window.issues_tab.tracking.rows if r["id"] == row["issue_id"])
    assert (issue["tool_id"], issue["description"]) == ("T02", "[Qualification] Leak rate\n結果：Fail")


def test_event_types_and_stages_are_maintained_in_settings(window, cfg, Session, qtbot, monkeypatch):
    from tooltrack.events import service as events
    from tooltrack.events.ui.dialogs import EventDialog

    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    assert dialog.event_types.table.rowCount() == 5            # 量產準備 / Move-in / pre-SAT / SAT / 其他
    assert dialog.event_stages.table.rowCount() == 6           # Move-in 的預設階段

    def add_type(record_dialog):
        record_dialog.widgets["name"].setText("客戶稽核")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add_type)
    dialog.event_types.add()
    with session_scope(Session) as s:
        mine = events.list_types(s)[-1]                        # 新增的預設排在最後
        assert (mine.name, mine.is_active) == ("客戶稽核", 1)

    def add_stage(record_dialog):
        qh.select_combo(record_dialog.widgets["type_id"], mine.id)
        record_dialog.widgets["name"].setText("準備文件")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add_stage)
    dialog.pages.setCurrentWidget(dialog.event_stages)
    dialog.event_stages.add()
    with session_scope(Session) as s:
        assert [x.name for x in events.list_stages(s, mine.id)] == ["準備文件"]

    # 設定完回到 Events 分頁，新增事件時就選得到
    new_event = EventDialog(cfg, Session)
    qtbot.addWidget(new_event)
    qh.select_combo(new_event.type, mine.id)
    assert [new_event.stage.itemText(i) for i in range(new_event.stage.count())] == ["（未設定）", "準備文件"]


def test_events_tab_is_part_of_the_window(window, Session):
    from tooltrack.events import service as events

    with session_scope(Session) as s:
        event_id = events.create_event(s, type_id=1, title="等 Fab 前段 wafer 準備量產").id
    window.tabs.setCurrentIndex(3)                             # 切到 Events 分頁會重新整理
    tracking = window.events_tab.tracking
    assert [r["id"] for r in tracking.rows] == [event_id]
    assert tracking.select_item(event_id)
    assert "等 Fab 前段 wafer 準備量產" in tracking.detail.title.text()


# ---------------------------------------------------------------- Actions 分頁與它的設定

def test_action_categories_and_fields_are_managed_in_settings(window, cfg, Session, qtbot, monkeypatch, dialogs):
    from tooltrack.actions import service as actions

    dialog = SettingsDialog(cfg, Session, window)
    qtbot.addWidget(dialog)
    assert dialog.action_categories.table.rowCount() == 0 and dialog.action_fields.table.rowCount() == 0

    names = iter(["Lot", "優先度", "lot"])

    def add(record_dialog):
        record_dialog.widgets["name"].setText(next(names))
        record_dialog.accept()
        return record_dialog.result() == record_dialog.DialogCode.Accepted

    monkeypatch.setattr(qh, "run_dialog", add)
    dialog.action_fields.add()
    dialog.action_fields.add()
    dialog.action_fields.add()                                   # 同名（不分大小寫）會被擋下
    assert "已經有同名的項目：Lot" in dialogs["warn"][-1]
    assert [dialog.action_fields.table.item(r, 0).text() for r in range(2)] == ["Lot", "優先度"]
    assert [dialog.action_fields.table.item(r, 1).text() for r in range(2)] == ["10", "20"]     # 排序自動往後排

    def rename(record_dialog):
        record_dialog.widgets["name"].setText("日常")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", rename)
    dialog.action_categories.add()
    with session_scope(Session) as s:
        assert [c.name for c in actions.list_categories(s)] == ["日常"]
        assert [f.name for f in actions.list_fields(s)] == ["Lot", "優先度"]

    def deactivate(record_dialog):
        record_dialog.widgets["is_active"].setChecked(False)
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", deactivate)
    dialog.action_fields.table.selectRow(0)
    dialog.action_fields.edit()
    with session_scope(Session) as s:
        assert [f.name for f in actions.list_fields(s, active_only=True)] == ["優先度"]


def test_actions_tab_picks_up_settings_changes(window, Session):
    from tooltrack.actions import service as actions

    tab = window.actions_tab
    assert window.tabs.widget(4) is tab
    assert tab.table.columnCount() == 9 and tab.quick_category.count() == 1
    with session_scope(Session) as s:
        actions.save_category(s, None, "日常")
        actions.save_field(s, None, "Lot")
        core.add_tool(s, "PRB-07")
    window.tabs.setCurrentIndex(4)                               # 切到分頁時重新整理
    assert tab.table.columnCount() == 10 and tab.table.horizontalHeaderItem(7).text() == "Lot"
    assert tab.quick_category.count() == 2
    tab.quick_tool.setEditText("7")
    assert tab.quick_tool.value() == "PRB-07"


# ---------------------------------------------------------------- 每張清單都能點時間欄位排序

def test_every_column_of_every_list_can_be_sorted(window, cfg, Session):
    """五個分頁的清單，標題列的每一欄都可以點，三下回到最後更動時間，而且不會出錯。"""
    from tooltrack.actions import service as actions
    from tooltrack.events import service as events
    from tooltrack.issues import service as issues
    from tooltrack.sat import service as sat

    with session_scope(Session) as s:                            # 每張清單放兩筆，欄位有填有沒填
        for n in (1, 2):
            issues.create_issue(s, tool_id="T01", description=f"issue {n}")
            runs.create_run(s, wafer_id=f"W{n}", tool_id="T01", start_time=f"2026-12-0{n}T01:00:00Z",
                            end_time="2026-12-09T01:00:00Z" if n == 1 else None)
            sat.create_test(s, tool_id="T01", category_id=1, title=f"case {n}")
            events.create_event(s, type_id=1, title=f"event {n}", target_date="2026-12-20" if n == 1 else None)
            actions.create_action(s, content=f"todo {n}", owner="Amy" if n == 1 else "")
        actions.save_field(s, None, "Lot")

    lists = []
    for index in (0, 2, 3):
        tracking = window.tabs.widget(index).tracking
        tracking.refresh()
        qh.select_combo(tracking.group_combo, "")
        lists.append((tracking.key, tracking.tree.header(), tracking.sorter, len(tracking.headers),
                      lambda t=tracking: t.tree.topLevelItemCount(), tracking.sort_label))
    for key, tab in (("runs", window.runs_tab), ("actions", window.actions_tab)):
        tab.refresh()
        lists.append((key, tab.table.horizontalHeader(), tab.sorter, tab.table.columnCount(),
                      lambda t=tab: t.table.rowCount(), tab.sort_label))

    for key, _header, sorter, count, rows, label in lists:
        header = sorter.header                                   # Actions 的表格會跟著自訂欄位換新
        assert sorted(sorter.name_at) == list(range(count)), key
        assert len(set(sorter.name_at.values())) == count, key   # 每一欄有自己的名稱，記住排法時不會混淆
        for column in range(count):
            title = sorter.titles[column]
            header.sectionClicked.emit(column)
            assert label.text() == f"排序：{title} 升序" and rows() == 2, (key, title)
            header.sectionClicked.emit(column)
            assert label.text() == f"排序：{title} 降序" and rows() == 2, (key, title)
            header.sectionClicked.emit(column)
            assert label.text() == "排序：最後更動時間" and rows() == 2, (key, title)
        header.sectionClicked.emit(0)
    assert set(cfg.sort_orders) == {"issues.list", "sat.list", "events.list", "runs.list", "actions.list"}


# ---------------------------------------------------------------- Probe Card 分頁與它的設定

def test_probe_card_tab_and_its_custom_fields(window, cfg, Session, qtbot, monkeypatch, dialogs):
    from PySide6.QtWidgets import QApplication

    from tooltrack.probecards import service as probecards

    tab = window.probe_tab
    assert window.tabs.widget(5) is tab
    assert [tab.tool_table.item(r, 0).text() for r in range(tab.tool_table.rowCount())] == ["T01", "T02"]
    assert tab.tool_table.columnCount() == 4 and tab.idle_label.text() == "閒置探針卡 0 張"

    dialog = SettingsDialog(cfg, Session, window)                # 在設定頁加一個自訂欄位
    qtbot.addWidget(dialog)

    def add(record_dialog):
        record_dialog.widgets["name"].setText("型號")
        record_dialog.accept()
        return True

    monkeypatch.setattr(qh, "run_dialog", add)
    dialog.probe_card_fields.add()
    dialog.probe_card_fields.add()                               # 同名會被擋下
    assert "已經有同名的項目：型號" in dialogs["warn"][-1]
    with session_scope(Session) as s:
        field = probecards.list_fields(s)[0]
        assert field.name == "型號"
        probecards.create_card(s, card_no="PC-01", values={field.id: "V93K"})
        core.add_tool(s, "T03")                                  # 新機台會自動多一列

    window.tabs.setCurrentIndex(5)                               # 切到分頁時重新整理
    assert [tab.tool_table.horizontalHeaderItem(c).text() for c in range(5)] == [
        "機台", "探針卡", "型號", "裝上時間", "備註"]
    assert tab.tool_table.rowCount() == 3 and tab.idle_label.text() == "閒置探針卡 1 張：PC-01"
    tab.tool_table.item(2, 1).setText("pc-01")                   # 在 T03 那一列直接打卡號
    QApplication.processEvents()
    assert [tab.tool_table.item(2, c).text() for c in range(3)] == ["T03", "PC-01", "V93K"]
    assert tab.idle_label.text() == "閒置探針卡 0 張"


def test_probe_card_tables_sort_on_every_column(window, Session):
    from tooltrack.probecards import service as probecards

    with session_scope(Session) as s:
        probecards.save_field(s, None, "型號")
        first = probecards.create_card(s, card_no="PC-01")
        probecards.create_card(s, card_no="PC-02")
        probecards.mount(s, "T01", first.id)
    tab = window.probe_tab
    tab.refresh()
    for sorter, label, base, rows in ((tab.tool_sorter, tab.tool_sort_label, "排序：機台編號", 2),
                                      (tab.card_sorter, tab.card_sort_label, "排序：探針卡號", 1)):
        count = sorter.header.count()
        assert sorted(sorter.name_at) == list(range(count)) and len(set(sorter.name_at.values())) == count
        for column in range(count):
            title = sorter.titles[column]
            sorter.header.sectionClicked.emit(column)
            assert label.text() == f"排序：{title} 升序"
            sorter.header.sectionClicked.emit(column)
            assert label.text() == f"排序：{title} 降序"
            sorter.header.sectionClicked.emit(column)
            assert label.text() == base
    assert tab.tool_table.rowCount() == 2 and tab.card_table.rowCount() == 1
