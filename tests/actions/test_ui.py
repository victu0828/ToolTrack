"""Actions 分頁：快速新增（機台只打號碼）、貼多行、點一下完成、編輯、刪除、自訂欄位、匯出。"""

import pytest
from tooltrack.actions import service
from tooltrack.actions.ui.dialogs import ActionDialog, BatchDialog
from tooltrack.actions.ui.tab import DONE_MARK, OPEN_MARK, ActionsTab
from tooltrack.core import qt_helpers as qh
from tooltrack.core import services as core
from tooltrack.core import timeutil
from tooltrack.core.db import session_scope
from tooltrack.core.i18n import set_language


@pytest.fixture
def lookups(Session, seeded):
    """機台 T01、T02 之外再加 PRB-03；兩個分類、一個自訂欄位。"""
    with session_scope(Session) as s:
        core.add_tool(s, "PRB-03")
        daily = service.save_category(s, None, "日常", 10).id
        meeting = service.save_category(s, None, "會議追蹤", 20).id
        lot = service.save_field(s, None, "Lot", 10).id
    return {"daily": daily, "meeting": meeting, "lot": lot}


@pytest.fixture
def tab(qtbot, cfg, Session, lookups, dialogs):
    widget = ActionsTab(cfg, Session)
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


def _add(Session, content, **fields):
    with session_scope(Session) as s:
        return service.create_action(s, content=content, **fields).id


def _cells(tab, row):
    return [tab.table.item(row, c).text() for c in range(tab.table.columnCount())]


def _headers(tab):
    return [tab.table.horizontalHeaderItem(c).text() for c in range(tab.table.columnCount())]


def _stored(Session):
    with session_scope(Session) as s:
        return service.action_rows(s, view="all")


# ---------------------------------------------------------------- 快速新增

def test_quick_add_with_just_the_tool_number(tab, Session, dialogs):
    tab.quick_tool.setEditText("3")
    tab.quick_content.setText("換 O-ring")
    tab.quick_content.returnPressed.emit()                    # 打完內容按 Enter
    rows = _stored(Session)
    assert [(r["tool_id"], r["content"], r["done"]) for r in rows] == [("PRB-03", "換 O-ring", False)]
    assert tab.quick_tool.currentText() == "PRB-03"           # 號碼換成完整編號，留著給下一筆用
    assert tab.quick_content.text() == ""
    assert _cells(tab, 0)[:5] == [OPEN_MARK, "#1", "PRB-03", "", "換 O-ring"]
    assert tab.current_id() == rows[0]["id"]

    tab.quick_content.setText("確認 recipe")                  # 連續輸入：機台不用再打
    qh.select_combo(tab.quick_category, 1)
    tab.quick_add.click()
    assert [(r["tool_id"], r["category"], r["content"]) for r in _stored(Session)] == [
        ("PRB-03", "", "換 O-ring"), ("PRB-03", "日常", "確認 recipe")]
    assert dialogs["warn"] == []


def test_quick_add_without_tool(tab, Session):
    tab.quick_content.setText("週會前整理數據")
    assert tab.add_quick() is not None
    assert _stored(Session)[0]["tool_id"] == ""


def test_quick_add_problems_are_explained_and_nothing_is_saved(tab, Session, dialogs):
    tab.quick_tool.setEditText("9")
    tab.quick_content.setText("換 O-ring")
    assert tab.add_quick() is None
    assert "找不到機台：9" in dialogs["warn"][-1]
    assert tab.quick_content.text() == "換 O-ring"            # 打好的內容不會被清掉

    tab.quick_tool.setEditText("T")                           # T01 與 T02 都符合
    assert tab.add_quick() is None
    assert "T01、T02" in dialogs["warn"][-1]

    tab.quick_tool.setEditText("")
    tab.quick_content.setText("   ")
    assert tab.add_quick() is None
    assert "內容不可空白" in dialogs["warn"][-1]
    assert _stored(Session) == []


def test_enter_in_the_tool_box_moves_to_content(tab, qtbot):
    tab.activateWindow()
    tab.quick_tool.setFocus()
    tab.quick_tool.setEditText("1")
    tab.quick_tool.lineEdit().returnPressed.emit()
    assert tab.quick_content.hasFocus() or tab.focusWidget() is tab.quick_content


def test_new_action_shows_up_even_when_filters_would_hide_it(tab, Session):
    _add(Session, "已經有的", tool_id="T01")
    tab.refresh()
    qh.select_combo(tab.tool_combo, "T01")
    tab.keyword.setText("已經")
    tab.quick_tool.setEditText("2")
    tab.quick_content.setText("另一台的事")
    new_id = tab.add_quick()
    assert tab.current_id() == new_id                         # 篩選自動放開，看得到剛新增的那筆
    assert tab.tool_combo.currentData() is None and tab.keyword.text() == ""


# ---------------------------------------------------------------- 新增對話框與貼多行

def test_new_action_dialog_with_all_fields(tab, Session, auto_dialog, lookups):
    def fill(dialog):
        assert isinstance(dialog, ActionDialog) and dialog.is_new
        assert dialog.form.rowCount() == 6                    # 機台、分類、內容、負責人、期限、Lot；新增時沒有完成與時間
        dialog.tool.setEditText("03")
        qh.select_combo(dialog.category, lookups["meeting"])
        dialog.content.setPlainText("跟 Fab 確認出貨日\n並回報")
        dialog.owner.setText("Amy")
        dialog.due.set_value("2026-12-20")
        dialog.custom[lookups["lot"]].setText("L123")

    auto_dialog.append(fill)
    tab.new_button.click()
    row = _stored(Session)[0]
    assert (row["tool_id"], row["category"], row["owner"], row["due_date"]) == ("PRB-03", "會議追蹤", "Amy", "2026-12-20")
    assert row["content"] == "跟 Fab 確認出貨日\n並回報" and row["values"] == {lookups["lot"]: "L123"}
    assert _headers(tab) == ["完成", "編號", "機台", "分類", "內容", "負責人", "期限", "Lot", "建立時間", "完成時間"]
    cells = _cells(tab, 0)
    assert cells[4] == "跟 Fab 確認出貨日 並回報" and cells[7] == "L123"        # 清單上多行併成一行
    assert tab.table.item(0, 4).toolTip() == "跟 Fab 確認出貨日\n並回報"


def test_new_dialog_starts_with_the_tool_and_category_in_use(tab, Session, auto_dialog, lookups):
    seen = {}
    tab.quick_tool.setEditText("3")
    qh.select_combo(tab.quick_category, lookups["daily"])
    auto_dialog.append(lambda d: (seen.update(tool=d.tool.value(), category=d.category.currentData()),
                                  d.content.setPlainText("x")))
    tab.new_action()
    assert seen == {"tool": "PRB-03", "category": lookups["daily"]}

    tab.quick_tool.setEditText("")
    qh.select_combo(tab.quick_category, None)
    qh.select_combo(tab.tool_combo, "T02")
    auto_dialog.append(lambda d: (seen.update(tool=d.tool.value()), d.content.setPlainText("y")))
    tab.new_action()
    assert seen["tool"] == "T02"                              # 沒打機台時，帶入篩選中的機台


def test_dialog_refuses_a_bad_tool_and_stays_open(tab, Session, cfg, dialogs):
    dialog = ActionDialog(cfg, Session, parent=tab)
    dialog.on_submit = tab._create
    dialog.tool.setEditText("99")
    dialog.content.setPlainText("x")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted and "找不到機台：99" in dialogs["warn"][-1]
    assert _stored(Session) == []


def test_paste_several_lines(tab, Session, auto_dialog, dialogs, lookups):
    def fill(dialog):
        assert isinstance(dialog, BatchDialog)
        assert dialog.count.text() == "會新增 0 筆"
        dialog.tool.setEditText("1")
        qh.select_combo(dialog.category, lookups["daily"])
        dialog.text.setPlainText("- 換 O-ring\n\n• 確認 recipe\n3. 更新 SOP\n")
        assert dialog.count.text() == "會新增 3 筆" and dialog.lines() == ["換 O-ring", "確認 recipe", "更新 SOP"]
        dialog.owner.setText("Bob")
        dialog.custom[lookups["lot"]].setText("L9")

    auto_dialog.append(fill)
    tab.batch_button.click()
    rows = sorted(_stored(Session), key=lambda r: r["id"])
    assert [r["content"] for r in rows] == ["換 O-ring", "確認 recipe", "更新 SOP"]
    assert {(r["tool_id"], r["category"], r["owner"], r["values"][lookups["lot"]]) for r in rows} == {
        ("T01", "日常", "Bob", "L9")}
    assert tab.table.rowCount() == 3 and "已新增 3 筆 Action" in dialogs["info"][-1]


def test_empty_paste_is_refused(tab, Session, cfg, dialogs):
    dialog = BatchDialog(cfg, Session, parent=tab)
    dialog.on_submit = tab._create_many
    dialog.text.setPlainText("\n  \n")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted and "請至少貼上一行內容" in dialogs["warn"][-1]


# ---------------------------------------------------------------- 完成

def test_click_the_box_to_mark_done_and_back(tab, Session):
    first = _add(Session, "換 O-ring")
    _add(Session, "確認 recipe")
    tab.refresh()
    assert tab.table.rowCount() == 2
    tab.table.cellClicked.emit(0, 0)                          # 點第一欄的方格
    assert [r["done"] for r in sorted(_stored(Session), key=lambda r: r["id"])] == [True, False]
    assert tab.table.rowCount() == 1                          # 「未完成」的清單裡不再出現
    assert "未完成 1" in tab.count_label.text()

    qh.select_combo(tab.view_combo, service.VIEW_DONE)
    assert _cells(tab, 0)[0] == DONE_MARK and _cells(tab, 0)[-1] != ""          # 有完成時間
    tab.table.cellClicked.emit(0, 0)                          # 再點一下取消完成
    row = next(r for r in _stored(Session) if r["id"] == first)
    assert (row["done"], row["done_at"]) == (False, None)
    tab.table.cellClicked.emit(0, 4)                          # 點其他欄不會改狀態
    assert tab.table.rowCount() == 0


def test_done_button_follows_the_selection(tab, Session, dialogs):
    assert not tab.done_button.isEnabled() and not tab.edit_button.isEnabled()
    action_id = _add(Session, "換 O-ring")
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    tab.select_action(action_id)
    assert tab.done_button.isEnabled() and tab.done_button.text() == "標記完成"
    tab.done_button.click()
    tab.select_action(action_id)
    assert tab.done_button.text() == "取消完成" and _cells(tab, 0)[0] == DONE_MARK
    assert tab.table.item(0, 4).foreground().color().name().upper() == "#808080"    # 完成的顯示成灰色
    tab.done_button.click()
    assert _stored(Session)[0]["done"] is False


def test_overdue_is_highlighted(tab, Session, cfg):
    today = timeutil.today_local(cfg.timezone)
    _add(Session, "過期的", due_date=timeutil.add_days(today, -1))
    _add(Session, "今天到期", due_date=today)
    tab.refresh()
    late, due_today = tab.table.item(0, 6), tab.table.item(1, 6)
    assert late.foreground().color().name().upper() == "#C00000" and late.font().bold()
    assert late.toolTip() == "已過期限"
    assert due_today.foreground().color().name().upper() != "#C00000" and not due_today.font().bold()
    assert tab.count_label.text() == "顯示 2 筆　未完成 2　已過期限 1"


# ---------------------------------------------------------------- 編輯與刪除

def test_double_click_edits_everything(tab, Session, auto_dialog, lookups):
    action_id = _add(Session, "舊內容", tool_id="T01", owner="Amy", created_at="2026-12-01T01:00:00Z")
    tab.refresh()
    tab.select_action(action_id)

    def fill(dialog):
        assert isinstance(dialog, ActionDialog) and not dialog.is_new
        assert (dialog.tool.value(), dialog.content.toPlainText(), dialog.owner.text()) == ("T01", "舊內容", "Amy")
        assert not dialog.done_check.isChecked() and not dialog.done_at.isEnabled()
        dialog.tool.setEditText("2")
        dialog.content.setPlainText("新內容")
        dialog.owner.setText("")
        dialog.due.set_value("2026-12-25")
        dialog.custom[lookups["lot"]].setText("L5")
        dialog.done_check.setChecked(True)
        assert dialog.done_at.isEnabled()
        dialog.done_at.set_value("2026-12-03T01:00:00Z")
        dialog.created.set_value("2026-12-02T01:00:00Z")

    auto_dialog.append(fill)
    tab.table.doubleClicked.emit(tab.table.model().index(0, 4))
    row = _stored(Session)[0]
    assert (row["tool_id"], row["content"], row["owner"], row["due_date"]) == ("T02", "新內容", "", "2026-12-25")
    assert (row["done"], row["done_at"], row["created_at"]) == (True, "2026-12-03T01:00:00Z", "2026-12-02T01:00:00Z")
    assert row["values"] == {lookups["lot"]: "L5"}


def test_double_click_on_the_box_does_not_open_the_editor(tab, Session, monkeypatch):
    _add(Session, "換 O-ring")
    tab.refresh()
    tab.table.selectRow(0)
    opened = []
    monkeypatch.setattr(tab, "edit_action", lambda: opened.append(1))
    tab.table.doubleClicked.emit(tab.table.model().index(0, 0))
    assert opened == []
    tab.table.doubleClicked.emit(tab.table.model().index(0, 2))
    assert opened == [1]


def test_edit_rules_keep_the_dialog_open(tab, Session, cfg, dialogs):
    action_id = _add(Session, "換 O-ring", created_at="2026-12-02T01:00:00Z")
    tab.refresh()
    dialog = ActionDialog(cfg, Session, action=tab.rows[0], parent=tab)
    dialog.on_submit = lambda values: tab._update(action_id, values)
    dialog.done_check.setChecked(True)
    dialog.done_at.set_value("2026-12-01T01:00:00Z")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert "完成時間不可早於建立時間" in dialogs["warn"][-1] and _stored(Session)[0]["done"] is False


def test_delete_asks_first(tab, Session, monkeypatch, dialogs):
    action_id = _add(Session, "換 O-ring")
    tab.refresh()
    tab.delete_action()
    assert "請先選一筆 Action" in dialogs["info"][-1]         # 沒選就提示
    tab.select_action(action_id)
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or False)
    tab.delete_button.click()
    assert "換 O-ring" in asked[0] and len(_stored(Session)) == 1
    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    tab.delete_button.click()
    assert _stored(Session) == [] and tab.table.rowCount() == 0


def test_right_click_menu(tab, Session):
    assert [label for label, _action in tab.row_actions()] == ["新增 Action…", "貼上多行新增…"]
    action_id = _add(Session, "換 O-ring")
    tab.refresh()
    tab.select_action(action_id)
    assert [label for label, _action in tab.row_actions()] == [
        "標記完成", "編輯 Action", "刪除 Action", None, "新增 Action…", "貼上多行新增…"]


# ---------------------------------------------------------------- 篩選、自訂欄位、匯出

def test_filters_and_search(tab, Session, lookups):
    _add(Session, "換 O-ring", tool_id="T01", category_id=lookups["daily"])
    _add(Session, "確認出貨日", tool_id="T02", category_id=lookups["meeting"], owner="Amy",
         values={lookups["lot"]: "L777"})
    done = _add(Session, "做完的", tool_id="T01")
    with session_scope(Session) as s:
        service.set_done(s, done, True)
    tab.refresh()
    assert tab.table.rowCount() == 2
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    assert tab.table.rowCount() == 3
    qh.select_combo(tab.tool_combo, "T01")
    assert [_cells(tab, r)[4] for r in range(tab.table.rowCount())] == ["換 O-ring", "做完的"]
    qh.select_combo(tab.tool_combo, None)
    qh.select_combo(tab.category_combo, lookups["meeting"])
    assert tab.table.rowCount() == 1
    qh.select_combo(tab.category_combo, None)
    tab.keyword.setText("l777")
    assert [_cells(tab, r)[4] for r in range(tab.table.rowCount())] == ["確認出貨日"]
    assert tab.count_label.text().startswith("顯示 1 筆")


def test_custom_fields_become_columns(tab, Session, lookups):
    _add(Session, "換 O-ring", values={lookups["lot"]: "L1"})
    tab.refresh()
    assert _headers(tab)[7] == "Lot" and _cells(tab, 0)[7] == "L1"
    first_table = tab.table

    with session_scope(Session) as s:                          # 在設定頁加一欄、把 Lot 改名並排到後面
        priority = service.save_field(s, None, "優先度", 5).id
        service.save_field(s, lookups["lot"], "Lot ID", 10)
    tab.refresh()
    assert _headers(tab) == ["完成", "編號", "機台", "分類", "內容", "負責人", "期限", "優先度", "Lot ID",
                             "建立時間", "完成時間"]
    assert _cells(tab, 0)[7:9] == ["", "L1"] and tab.table is not first_table
    tab.table.cellClicked.emit(0, 0)                           # 換過表格之後，點方格一樣有作用
    assert _stored(Session)[0]["done"] is True

    with session_scope(Session) as s:                          # 停用後這一欄消失，內容還在
        service.save_field(s, lookups["lot"], "Lot ID", 10, is_active=False)
        service.save_field(s, priority, "優先度", 5, is_active=False)
    tab.refresh()
    assert _headers(tab) == ["完成", "編號", "機台", "分類", "內容", "負責人", "期限", "建立時間", "完成時間"]
    assert _stored(Session)[0]["values"] == {lookups["lot"]: "L1"}


def test_inactive_field_still_editable_where_it_has_a_value(tab, Session, cfg, lookups):
    with_value = _add(Session, "有填 Lot", values={lookups["lot"]: "L1"})
    _add(Session, "沒填 Lot")
    with session_scope(Session) as s:
        service.save_field(s, lookups["lot"], "Lot", 10, is_active=False)
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    rows = {row["id"]: row for row in tab.rows}
    assert list(ActionDialog(cfg, Session, action=rows[with_value], parent=tab).custom) == [lookups["lot"]]
    assert list(ActionDialog(cfg, Session, parent=tab).custom) == []


def test_column_widths_are_remembered_per_field_set(tab, cfg, Session, lookups):
    tab.table.horizontalHeader().resizeSection(4, 321)
    key = f"actions.list.{lookups['lot']}"
    assert cfg.column_widths[key][4] == 321
    with session_scope(Session) as s:
        service.save_field(s, None, "優先度", 20)
    tab.refresh()                                              # 欄位組合變了：從自動欄寬開始，舊的設定留著
    assert tab.table.columnCount() == 11 and not tab.table.column_scaler.manual
    assert cfg.column_widths[key][4] == 321


def test_export_what_is_on_screen(tab, Session, tmp_path, monkeypatch, lookups):
    _add(Session, "換 O-ring", tool_id="T01", category_id=lookups["daily"], owner="Amy", due_date="2030-01-05",
         values={lookups["lot"]: "L1"}, created_at="2026-12-01T01:00:00Z")
    tab.refresh()
    asked = {}
    target = tmp_path / "actions.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: asked.update(name=name) or str(target))
    tab.export_button.click()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "完成,編號,機台,分類,內容,負責人,期限,Lot,建立時間,完成時間"
    assert lines[1] == f"{OPEN_MARK},#1,T01,日常,換 O-ring,Amy,2030-01-05,L1,2026-12-01 09:00,"
    assert asked["name"].startswith("actions_") and asked["name"].endswith(".xlsx")


def test_english_labels(qtbot, cfg, Session, lookups, dialogs):
    set_language("en")
    widget = ActionsTab(cfg, Session)
    qtbot.addWidget(widget)
    assert _headers(widget) == ["Done", "ID", "Tool", "Category", "Content", "Owner", "Due date", "Lot",
                                "Created", "Done at"]
    assert [b.text() for b in (widget.new_button, widget.batch_button, widget.edit_button, widget.done_button,
                               widget.delete_button)] == ["New action…", "Paste several lines…", "Edit action",
                                                          "Mark done", "Delete action"]
    assert widget.count_label.text() == "Showing 0   Open 0   Overdue 0"


# ---------------------------------------------------------------- 點時間欄位的標題排序

@pytest.fixture
def three(tab, Session):
    """a：期限 12-20、最早建立、最早更動；b：期限 12-18、最晚建立、最近更動；c：沒有期限。"""
    with session_scope(Session) as s:
        ids = [service.create_action(s, content=text, due_date=due, created_at=created, now=now).id
               for text, due, created, now in (
                   ("a", "2030-12-20", "2026-12-01T01:00:00Z", "2026-12-10T00:00:00Z"),
                   ("b", "2030-12-18", "2026-12-03T01:00:00Z", "2026-12-12T00:00:00Z"),
                   ("c", None, "2026-12-02T01:00:00Z", "2026-12-11T00:00:00Z"))]
    tab.refresh()
    return ids


def _contents(tab):
    return [tab.table.item(row, 4).text() for row in range(tab.table.rowCount())]


def _click(tab, column):
    tab.table.horizontalHeader().sectionClicked.emit(column)


def test_actions_start_in_last_changed_order(tab, three):
    assert _contents(tab) == ["b", "c", "a"] and tab.sort_label.text() == "排序：最後更動時間"


def test_three_sort_modes_on_due_created_and_done(tab, three, cfg, lookups):
    assert _headers(tab)[6:] == ["期限", "Lot", "建立時間", "完成時間"]
    _click(tab, 6)                                            # 期限 升序，沒有期限的排最後
    assert _contents(tab) == ["b", "a", "c"] and tab.sort_label.text() == "排序：期限 升序"
    _click(tab, 6)
    assert _contents(tab) == ["a", "b", "c"] and tab.sort_label.text() == "排序：期限 降序"
    _click(tab, 6)
    assert _contents(tab) == ["b", "c", "a"] and tab.sort_label.text() == "排序：最後更動時間"
    _click(tab, 8)                                            # 建立時間（前面多了一個自訂欄位 Lot）
    assert _contents(tab) == ["a", "c", "b"] and cfg.sort_orders == {"actions.list": ["created_at", "asc"]}
    _click(tab, 7)                                            # 自訂欄位 Lot：都沒填，全部依最後更動時間
    assert _contents(tab) == ["b", "c", "a"] and tab.sort_label.text() == "排序：Lot 升序"
    assert cfg.sort_orders == {"actions.list": [f"field:{lookups['lot']}", "asc"]}
    assert sorted(tab.sorter.name_at) == list(range(tab.table.columnCount()))           # 每一欄都可以點


def test_other_action_columns_sort_by_what_they_mean(tab, Session, lookups):
    with session_scope(Session) as s:
        ids = [service.create_action(s, content=text, tool_id=tool, owner=owner, category_id=category,
                                     values={lookups["lot"]: lot}, now=now).id
               for text, tool, owner, category, lot, now in (
                   ("x", "T02", "bob", lookups["daily"], "L10", "2026-12-10T00:00:00Z"),
                   ("y", "PRB-03", "Amy", lookups["meeting"], "L9", "2026-12-11T00:00:00Z"),
                   ("z", "T01", "", None, "", "2026-12-12T00:00:00Z"))]
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    assert _contents(tab) == ["z", "y", "x"]
    _click(tab, 2)                                            # 機台
    assert _contents(tab) == ["y", "z", "x"]
    _click(tab, 5)                                            # 負責人：不分大小寫，沒填的排最後
    assert _contents(tab) == ["y", "x", "z"]
    _click(tab, 5)
    assert _contents(tab) == ["x", "y", "z"]
    _click(tab, 7)                                            # 自訂欄位 Lot：L9 在 L10 前面
    assert _contents(tab) == ["y", "x", "z"] and tab.sort_label.text() == "排序：Lot 升序"
    _click(tab, 3)                                            # 分類
    assert _contents(tab) == ["x", "y", "z"]
    _click(tab, 4)                                            # 內容
    _click(tab, 4)
    assert _contents(tab) == ["z", "y", "x"]
    _click(tab, 1)                                            # 編號
    assert _contents(tab) == ["x", "y", "z"]

    with session_scope(Session) as s:
        service.set_done(s, ids[1], True, now="2026-12-13T00:00:00Z")
    tab.refresh()
    _click(tab, 0)                                            # 完成：升序是未完成的在前
    assert _contents(tab) == ["z", "x", "y"] and tab.sort_label.text() == "排序：完成 升序"
    assert {row["content"]: row["done"] for row in _stored(Session)} == {"x": False, "y": True, "z": False}
    _click(tab, 0)                                            # 點標題只排序，不會動到完成狀態
    assert _contents(tab) == ["y", "z", "x"]
    assert {row["content"]: row["done"] for row in _stored(Session)} == {"x": False, "y": True, "z": False}


def test_sorting_by_a_custom_field_survives_field_changes(tab, three, Session, cfg, lookups):
    with session_scope(Session) as s:
        service.update_action(s, three[0], content="a", values={lookups["lot"]: "L2"}, now="2026-12-13T00:00:00Z")
        service.update_action(s, three[2], content="c", values={lookups["lot"]: "L1"}, now="2026-12-14T00:00:00Z")
    tab.refresh()
    _click(tab, 7)
    assert _contents(tab) == ["c", "a", "b"]
    with session_scope(Session) as s:
        service.save_field(s, None, "優先度", 5)              # 新欄位排在 Lot 前面，Lot 往後移一欄
    tab.refresh()
    assert _headers(tab)[7:9] == ["優先度", "Lot ▲"] and _contents(tab) == ["c", "a", "b"]
    with session_scope(Session) as s:
        service.save_field(s, lookups["lot"], "Lot", 10, is_active=False)
    tab.refresh()                                             # 排序用的欄位被停用：回到最後更動時間
    assert tab.sort_label.text() == "排序：最後更動時間" and _contents(tab) == ["c", "a", "b"]


def test_done_time_sorting(tab, three, Session):
    with session_scope(Session) as s:
        service.set_done(s, three[0], True, done_at="2026-12-05T01:00:00Z")
        service.set_done(s, three[2], True, done_at="2026-12-04T01:00:00Z")
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    _click(tab, 9)                                            # 完成時間 升序：還沒完成的 b 排最後
    assert _contents(tab) == ["c", "a", "b"] and tab.sort_label.text() == "排序：完成時間 升序"
    _click(tab, 9)
    assert _contents(tab) == ["a", "c", "b"]


def test_clicking_the_box_still_hits_the_right_row_after_sorting(tab, three, Session):
    _click(tab, 8)
    _click(tab, 8)                                            # 建立時間 降序：b、c、a
    assert _contents(tab) == ["b", "c", "a"]
    tab.table.cellClicked.emit(2, 0)                          # 點第三列的方格：完成的是 a
    done = {row["content"]: row["done"] for row in _stored(Session)}
    assert done == {"a": True, "b": False, "c": False}
    assert _contents(tab) == ["b", "c"]
    late = tab.table.item(0, 6)
    assert late.text() == "2030-12-18"                        # 期限等欄位仍對到同一筆


def test_sort_survives_custom_field_changes_and_restart(tab, three, Session, cfg, qtbot, lookups):
    _click(tab, 8)                                            # 建立時間 升序
    with session_scope(Session) as s:
        service.save_field(s, None, "優先度", 20)             # 多一個自訂欄位，建立時間往後移一欄
    tab.refresh()
    assert _headers(tab)[9] == "建立時間 ▲" and _contents(tab) == ["a", "c", "b"]      # 箭頭跟著換到新位置
    assert tab.sort_label.text() == "排序：建立時間 升序"
    _click(tab, 9)
    assert _contents(tab) == ["b", "c", "a"]

    again = ActionsTab(cfg, Session)                          # 重新開啟程式
    qtbot.addWidget(again)
    assert _contents(again) == ["b", "c", "a"] and again.sort_label.text() == "排序：建立時間 降序"


def test_export_follows_the_order_on_screen(tab, three, tmp_path, monkeypatch):
    _click(tab, 6)
    target = tmp_path / "actions.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    tab.export_button.click()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("完成,編號,機台,分類,內容,負責人,期限,")       # 標題沒有多出排序符號
    assert [line.split(",")[4] for line in lines[1:]] == ["b", "a", "c"]
