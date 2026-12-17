"""Probe Card 分頁：機台那一列直接填卡號、閒置清單、換卡紀錄、自訂欄位。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from tooltrack.core import qt_helpers as qh
from tooltrack.core import services as core
from tooltrack.core.db import session_scope
from tooltrack.core.i18n import set_language
from tooltrack.probecards import service
from tooltrack.probecards.ui.dialogs import CardDialog, LogDialog, MountDialog, UnmountDialog
from tooltrack.probecards.ui.tab import ProbeCardTab

T1, T2, T3 = "2026-12-10T01:00:00Z", "2026-12-11T01:00:00Z", "2026-12-12T01:00:00Z"


@pytest.fixture
def cards(Session, seeded):
    """機台 T01、T02；探針卡 PC-01、PC-02、PC-10 都閒置；一個自訂欄位「型號」。"""
    with session_scope(Session) as s:
        model = service.save_field(s, None, "型號", 10).id
        made = {no: service.create_card(s, card_no=no, now=T1).id for no in ("PC-01", "PC-02", "PC-10")}
        service.update_card(s, made["PC-02"], card_no="PC-02", values={model: "V93K"}, now=T1)
    return {**made, "model": model}


@pytest.fixture
def tab(qtbot, cfg, Session, cards, dialogs):
    widget = ProbeCardTab(cfg, Session)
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


def table(widget):
    return [[widget.item(r, c).text() for c in range(widget.columnCount())] for r in range(widget.rowCount())]


def headers(widget):
    return [widget.horizontalHeaderItem(c).text() for c in range(widget.columnCount())]


def type_card(tab, tool_id, text):
    """在機台那一列的「探針卡」格子打字，然後按 Enter。"""
    row = [r["tool_id"] for r in tab.tools].index(tool_id)
    tab.tool_table.item(row, 1).setText(text)
    QApplication.processEvents()


def where(Session):
    with session_scope(Session) as s:
        return {row["tool_id"]: row["card_no"] for row in service.tool_rows(s)}


def idle(Session):
    with session_scope(Session) as s:
        return service.idle_card_numbers(s)


def mount(Session, tool, card_id, when=T2):
    with session_scope(Session) as s:
        service.mount(s, tool, card_id, changed_at=when, now="2026-12-15T00:00:00Z")


# ---------------------------------------------------------------- 一開始的畫面

def test_layout(tab):
    assert tab.idle_label.text() == "閒置探針卡 3 張：PC-01、PC-02、PC-10"
    assert headers(tab.tool_table) == ["機台", "探針卡", "型號", "裝上時間", "備註"]
    assert table(tab.tool_table) == [["T01", "", "", "", ""], ["T02", "", "", "", ""]]     # 每台機台一列
    assert headers(tab.card_table) == ["探針卡", "位置", "型號", "自何時起", "備註"]
    assert [row[:3] for row in table(tab.card_table)] == [
        ["PC-01", "閒置", ""], ["PC-02", "閒置", "V93K"], ["PC-10", "閒置", ""]]
    assert tab.log_box.title() == "全部換卡紀錄（0 筆）"
    assert tab.tool_sort_label.text() == "排序：機台編號" and tab.card_sort_label.text() == "排序：探針卡號"
    assert not tab.mount_button.isEnabled() and not tab.unmount_button.isEnabled()


def test_only_the_card_cell_can_be_typed_in(tab):
    flags = [bool(tab.tool_table.item(0, c).flags() & Qt.ItemFlag.ItemIsEditable)
             for c in range(tab.tool_table.columnCount())]
    assert flags == [False, True, False, False, False]
    assert not tab.card_table.item(0, 0).flags() & Qt.ItemFlag.ItemIsEditable or \
        tab.card_table.editTriggers() == tab.card_table.EditTrigger.NoEditTriggers


# ---------------------------------------------------------------- 在機台那一列直接打卡號

def test_typing_a_card_number_mounts_it(tab, Session, dialogs):
    type_card(tab, "T01", " pc-02 ")                          # 大小寫與空白不影響
    assert where(Session) == {"T01": "PC-02", "T02": ""}
    row = table(tab.tool_table)[0]
    assert row[:3] == ["T01", "PC-02", "V93K"] and row[3] != ""               # 自訂欄位跟著卡顯示，並記下裝上時間
    assert tab.idle_label.text() == "閒置探針卡 2 張：PC-01、PC-10"
    assert [r[0] for r in table(tab.card_table)] == ["PC-01", "PC-10"]        # 閒置清單少了它
    assert tab.current_tool_id() == "T01" and tab.log_box.title() == "T01 的換卡紀錄（1 筆）"
    assert table(tab.log_table)[0][1:5] == ["PC-02", "裝上", "", "T01"]
    assert dialogs["warn"] == []


def test_typing_another_number_swaps_and_clearing_removes(tab, Session):
    type_card(tab, "T01", "PC-02")
    type_card(tab, "T01", "PC-10")                            # 換卡：原本那張自動變閒置
    assert where(Session)["T01"] == "PC-10" and idle(Session) == ["PC-01", "PC-02"]
    assert [row[1:3] for row in table(tab.log_table)][:2] == [["PC-10", "裝上"], ["PC-02", "卸下"]]
    type_card(tab, "T01", "")                                 # 清空：卸下
    assert where(Session)["T01"] == "" and idle(Session) == ["PC-01", "PC-02", "PC-10"]
    assert tab.idle_label.text() == "閒置探針卡 3 張：PC-01、PC-02、PC-10"
    assert tab.log_box.title() == "T01 的換卡紀錄（4 筆）"


def test_typing_the_same_number_changes_nothing(tab, Session):
    type_card(tab, "T01", "PC-02")
    type_card(tab, "T01", "pc-02")
    with session_scope(Session) as s:
        assert len(service.history(s)) == 1
    assert table(tab.tool_table)[0][1] == "PC-02"             # 畫面顯示的是正式的卡號寫法


def test_unknown_number_asks_before_creating_the_card(tab, Session, monkeypatch, dialogs):
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or False)
    type_card(tab, "T02", "PC-77")
    assert "還沒有探針卡 PC-77 的資料" in asked[0] and "T02" in asked[0]
    assert where(Session)["T02"] == "" and table(tab.tool_table)[1][1] == ""  # 不新增：格子恢復原狀
    with session_scope(Session) as s:
        assert service.find_card(s, "PC-77") is None

    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    type_card(tab, "T02", "PC-77")
    assert where(Session)["T02"] == "PC-77" and table(tab.tool_table)[1][1] == "PC-77"


def test_card_already_on_another_tool_moves_over(tab, Session):
    type_card(tab, "T01", "PC-01")
    type_card(tab, "T02", "PC-01")                            # 同一張卡打在另一台：直接換過去
    assert where(Session) == {"T01": "", "T02": "PC-01"}
    assert table(tab.log_table)[0][1:5] == ["PC-01", "換機台", "T01", "T02"]


def test_refused_input_is_explained_and_reverted(tab, Session, cards, dialogs):
    with session_scope(Session) as s:
        service.update_card(s, cards["PC-10"], card_no="PC-10", is_active=False)
    tab.refresh()
    type_card(tab, "T01", "PC-10")
    assert "探針卡 PC-10 已停用，不能裝上機台" in dialogs["warn"][-1]
    assert where(Session)["T01"] == "" and table(tab.tool_table)[0][1] == ""


# ---------------------------------------------------------------- 用按鈕裝上、卸下

def test_mount_dialog_lists_idle_cards_first(tab, Session, cards, auto_dialog):
    mount(Session, "T02", cards["PC-01"])
    tab.refresh()
    tab.select_tool("T01")
    seen = {}

    def fill(dialog):
        assert isinstance(dialog, MountDialog)
        seen["choices"] = [dialog.card.itemText(i) for i in range(dialog.card.count())]
        dialog.card.setCurrentIndex(0)                        # PC-02
        dialog.when.set_value(T3)
        dialog.note.setText("量產用")

    auto_dialog.append(fill)
    tab.mount_button.click()
    assert seen["choices"] == ["PC-02", "PC-10", "PC-01（目前在 T02）"]
    assert where(Session) == {"T01": "PC-02", "T02": "PC-01"}
    assert table(tab.log_table)[0] == ["2026-12-12 09:00", "PC-02", "裝上", "", "T01", "量產用"]


def test_mount_dialog_can_take_a_card_from_another_tool_or_a_typed_number(tab, Session, cards, auto_dialog, dialogs):
    mount(Session, "T02", cards["PC-01"])
    tab.refresh()
    tab.select_tool("T01")
    auto_dialog.append(lambda d: d.card.setCurrentIndex(d.card.findText("PC-01（目前在 T02）")))
    tab.mount_card()
    assert where(Session) == {"T01": "PC-01", "T02": ""}

    tab.select_tool("T02")
    auto_dialog.append(lambda d: d.card.setEditText("pc-new"))      # 沒建過的卡號：確認後新增並裝上
    tab.mount_card()
    assert where(Session)["T02"] == "pc-new"


def test_mount_dialog_rules(tab, Session, cfg, dialogs):
    tab.select_tool("T01")
    dialog = MountDialog(cfg, "T01", "", [], tab)
    dialog.on_submit = lambda values: tab._mount(tab._tool("T01"), values)
    dialog.accept()                                           # 什麼都沒選
    assert dialog.result() != dialog.DialogCode.Accepted and "請選一張探針卡" in dialogs["warn"][-1]
    dialog.card.setEditText("PC-01")
    dialog.when.set_value("2099-01-01T00:00:00Z")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted and where(Session)["T01"] == ""


def test_unmount_button(tab, Session, cards, auto_dialog, dialogs):
    mount(Session, "T01", cards["PC-01"])
    tab.refresh()
    tab.select_tool("T02")
    assert tab.mount_button.isEnabled() and not tab.unmount_button.isEnabled()     # T02 沒有卡可以卸
    tab.select_tool("T01")
    assert tab.unmount_button.isEnabled()

    def fill(dialog):
        assert isinstance(dialog, UnmountDialog)
        dialog.when.set_value(T3)
        dialog.note.setText("送修")

    auto_dialog.append(fill)
    tab.unmount_button.click()
    assert where(Session)["T01"] == "" and idle(Session) == ["PC-01", "PC-02", "PC-10"]
    assert table(tab.log_table)[0] == ["2026-12-12 09:00", "PC-01", "卸下", "T01", "", "送修"]


def test_double_click_and_right_click_on_a_tool(tab, Session, cards, monkeypatch):
    mount(Session, "T01", cards["PC-01"])
    tab.refresh()
    tab.select_tool("T01")
    opened = []
    monkeypatch.setattr(tab, "mount_card", lambda: opened.append(1))
    tab.tool_table.doubleClicked.emit(tab.tool_table.model().index(0, 1))     # 探針卡那一欄：直接打字，不開對話框
    assert opened == []
    tab.tool_table.doubleClicked.emit(tab.tool_table.model().index(0, 0))
    assert opened == [1]
    assert [label for label, _action in tab.tool_actions()] == ["裝上／更換探針卡…", "卸下探針卡", "編輯這張探針卡"]
    tab.select_tool("T02")
    assert [label for label, _action in tab.tool_actions()] == ["裝上／更換探針卡…"]


# ---------------------------------------------------------------- 探針卡清單

def test_card_views_and_search(tab, Session, cards):
    mount(Session, "T01", cards["PC-01"])
    with session_scope(Session) as s:
        service.update_card(s, cards["PC-10"], card_no="PC-10", is_active=False)
    tab.refresh()
    assert [r[:2] for r in table(tab.card_table)] == [["PC-02", "閒置"]]
    qh.select_combo(tab.view_combo, service.VIEW_MOUNTED)
    assert [r[:2] for r in table(tab.card_table)] == [["PC-01", "T01"]]
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    assert [r[:2] for r in table(tab.card_table)] == [["PC-01", "T01"], ["PC-02", "閒置"]]
    qh.select_combo(tab.view_combo, service.VIEW_INACTIVE)
    assert [r[:2] for r in table(tab.card_table)] == [["PC-10", "已停用"]]
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    tab.keyword.setText("v93k")                               # 搜尋自訂欄位
    assert [r[0] for r in table(tab.card_table)] == ["PC-02"]
    assert tab.idle_label.text() == "閒置探針卡 1 張：PC-02"   # 上方的閒置清單不受篩選影響


def test_new_card_with_custom_fields(tab, Session, cards, auto_dialog):
    def fill(dialog):
        assert isinstance(dialog, CardDialog) and dialog.is_new and list(dialog.custom) == [cards["model"]]
        dialog.card_no.setText("PC-20")
        dialog.custom[cards["model"]].setText("UF3000")
        dialog.note.setPlainText("新買的")

    auto_dialog.append(fill)
    tab.new_card_button.click()
    assert tab.idle_label.text() == "閒置探針卡 4 張：PC-01、PC-02、PC-10、PC-20"
    assert table(tab.card_table)[3][:3] == ["PC-20", "閒置", "UF3000"] and table(tab.card_table)[3][4] == "新買的"
    assert tab.current_card_id() is not None and tab.log_box.title() == "PC-20 的換卡紀錄（0 筆）"


def test_edit_rename_and_retire_a_card(tab, Session, cards, auto_dialog, dialogs):
    tab.select_card(cards["PC-02"])

    def fill(dialog):
        assert not dialog.is_new and dialog.card_no.text() == "PC-02"
        assert dialog.custom[cards["model"]].text() == "V93K" and dialog.active.isChecked()
        dialog.card_no.setText("PC-002")
        dialog.custom[cards["model"]].setText("V93K-B")
        dialog.active.setChecked(False)

    auto_dialog.append(fill)
    tab.card_table.doubleClicked.emit(tab.card_table.model().index(1, 0))     # 雙擊就是編輯
    assert idle(Session) == ["PC-01", "PC-10"]                # 停用後不算閒置
    qh.select_combo(tab.view_combo, service.VIEW_INACTIVE)
    assert table(tab.card_table)[0][:3] == ["PC-002", "已停用", "V93K-B"]

    qh.select_combo(tab.view_combo, service.VIEW_IDLE)
    tab.select_card(cards["PC-01"])
    auto_dialog.append(lambda d: d.card_no.setText("pc-10"))  # 改成已經有的卡號：擋下
    tab.edit_card()
    assert "探針卡號 PC-10 已經存在" in dialogs["warn"][-1]


def test_mounted_card_can_be_edited_from_the_tool_row_but_not_retired(tab, Session, cards, cfg, dialogs):
    mount(Session, "T01", cards["PC-02"])
    tab.refresh()
    card = tab._tool("T01")["card"]
    dialog = CardDialog(tab.fields, card, tab)
    dialog.on_submit = lambda values: tab._update_card(card["id"], values)
    dialog.active.setChecked(False)
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert "探針卡 PC-02 還裝在 T01 上，請先卸下再停用" in dialogs["warn"][-1]


def test_delete_an_unused_card(tab, Session, cards, monkeypatch, dialogs):
    tab.delete_card()
    assert "請先選一張探針卡" in dialogs["info"][-1]
    tab.select_card(cards["PC-10"])
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or False)
    tab.delete_card_button.click()
    assert "PC-10" in asked[0] and "換卡紀錄" not in asked[0]            # 沒有紀錄的卡，不用多提醒
    assert idle(Session) == ["PC-01", "PC-02", "PC-10"]               # 按「否」：沒刪
    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    tab.delete_card_button.click()
    assert idle(Session) == ["PC-01", "PC-02"]


# ---------------------------------------------------------------- 換卡紀錄

@pytest.fixture
def moved(tab, Session, cards):
    """PC-01：T01 → T02；PC-02 被擠下來。"""
    mount(Session, "T01", cards["PC-01"], T1)
    mount(Session, "T02", cards["PC-02"], T1)
    mount(Session, "T02", cards["PC-01"], T2)
    tab.refresh()
    return cards


def test_history_follows_the_selection(tab, moved):
    assert tab.log_box.title() == "全部換卡紀錄（4 筆）" and not tab.all_logs_button.isEnabled()
    tab.select_tool("T01")
    assert tab.log_box.title() == "T01 的換卡紀錄（2 筆）"
    assert [row[1:5] for row in table(tab.log_table)] == [["PC-01", "換機台", "T01", "T02"],
                                                          ["PC-01", "裝上", "", "T01"]]
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    tab.select_card(moved["PC-02"])
    assert tab.log_box.title() == "PC-02 的換卡紀錄（2 筆）"
    assert [row[2] for row in table(tab.log_table)] == ["卸下", "裝上"]
    assert table(tab.log_table)[0][5] == "換上 PC-01"         # 被換下來的那張，說明自動寫是誰換上去
    tab.all_logs_button.click()
    assert tab.log_box.title() == "全部換卡紀錄（4 筆）"


def test_edit_a_change_record(tab, moved, Session, auto_dialog, dialogs):
    tab.edit_log()
    assert "請先選一筆換卡紀錄" in dialogs["info"][-1]
    tab.select_tool("T01")
    tab.log_table.selectRow(1)                                # PC-01 裝上 T01

    def fill(dialog):
        assert isinstance(dialog, LogDialog) and dialog.note.text() == ""
        dialog.when.set_value("2026-12-10T05:00:00Z")
        dialog.note.setText("補記")

    auto_dialog.append(fill)
    tab.edit_log_button.click()
    assert table(tab.log_table)[1] == ["2026-12-10 13:00", "PC-01", "裝上", "", "T01", "補記"]

    tab.log_table.selectRow(1)
    auto_dialog.append(lambda d: d.when.set_value(T3))        # 晚於下一筆：擋下
    tab.edit_log()
    assert "時間不可晚於這張卡的後一筆紀錄" in dialogs["warn"][-1]


def test_delete_any_change_record(tab, moved, Session, monkeypatch, dialogs):
    tab.delete_log()
    assert "請先選一筆換卡紀錄" in dialogs["info"][-1]
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or True)

    tab.select_tool("T01")
    tab.log_table.selectRow(1)                                # PC-01 的第一筆（裝上 T01），不是最新的
    assert tab.delete_log_button.isEnabled()                  # 任何一筆都可以刪
    tab.delete_log_button.click()
    assert "PC-01" in asked[0] and "其餘的紀錄會自動接起來，它現在的位置不變" in asked[0]
    assert where(Session) == {"T01": "", "T02": "PC-01"}      # 位置沒變
    with session_scope(Session) as s:
        left = service.history(s, card_id=moved["PC-01"])
    assert [(r["from_tool_id"], r["to_tool_id"]) for r in left] == [("", "T02")]     # 剩下那筆改成從閒置裝上

    tab.select_tool("T02")
    tab.log_table.selectRow(0)                                # PC-01 最新的一筆
    tab.delete_log_button.click()
    assert "這是 PC-01 最新的一筆紀錄，刪除後它會回到「閒置」" in asked[1]
    assert where(Session) == {"T01": "", "T02": ""} and "PC-01" in tab.idle_label.text()


def test_delete_record_can_be_declined_or_refused(tab, moved, Session, monkeypatch, dialogs):
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    tab.select_card(moved["PC-02"])                           # PC-02 原本在 T02，現在 T02 裝著 PC-01
    tab.log_table.selectRow(0)
    monkeypatch.setattr(qh, "confirm", lambda parent, text: False)
    tab.delete_log()
    assert tab.log_box.title() == "PC-02 的換卡紀錄（2 筆）"   # 按「否」：沒刪
    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    tab.delete_log()
    assert "刪除後 PC-02 應該回到 T02，但 T02 現在裝著 PC-01，請先卸下它" in dialogs["warn"][-1]
    assert where(Session)["T02"] == "PC-01" and tab.log_box.title() == "PC-02 的換卡紀錄（2 筆）"


def test_delete_a_card_with_history_or_still_mounted(tab, moved, Session, monkeypatch):
    asked = []
    monkeypatch.setattr(qh, "confirm", lambda parent, text: asked.append(text) or True)
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    tab.select_card(moved["PC-02"])                           # 閒置、有 2 筆紀錄
    tab.delete_card_button.click()
    assert "PC-02" in asked[0] and "2 筆換卡紀錄會一起刪除" in asked[0] and "停用" in asked[0]
    assert "PC-02" not in idle(Session)

    tab.select_card(moved["PC-01"])                           # 還裝在 T02 上
    tab.delete_card()
    assert "這張卡現在裝在 T02 上，刪除後 T02 就沒有卡" in asked[1]
    assert where(Session) == {"T01": "", "T02": ""} and tab.log_box.title() == "全部換卡紀錄（0 筆）"
    assert [row[0] for row in table(tab.card_table)] == ["PC-10"]


# ---------------------------------------------------------------- 自訂欄位、排序、匯出

def test_custom_fields_become_columns_in_both_tables(tab, Session, cards):
    type_card(tab, "T01", "PC-02")
    first_table = tab.tool_table
    with session_scope(Session) as s:
        pins = service.save_field(s, None, "針數", 5).id
        service.update_card(s, cards["PC-02"], card_no="PC-02", values={pins: "512"})
    tab.refresh()
    assert headers(tab.tool_table) == ["機台", "探針卡", "針數", "型號", "裝上時間", "備註"]
    assert headers(tab.card_table) == ["探針卡", "位置", "針數", "型號", "自何時起", "備註"]
    assert table(tab.tool_table)[0][:4] == ["T01", "PC-02", "512", "V93K"] and tab.tool_table is not first_table
    type_card(tab, "T02", "PC-10")                            # 換過表格之後，直接打字一樣有作用
    assert where(Session)["T02"] == "PC-10"

    with session_scope(Session) as s:                         # 停用後這一欄消失，內容還在
        service.save_field(s, cards["model"], "型號", 10, is_active=False)
    tab.refresh()
    assert headers(tab.tool_table) == ["機台", "探針卡", "針數", "裝上時間", "備註"]
    with session_scope(Session) as s:
        assert service.card_rows(s, service.VIEW_MOUNTED)[0]["values"][cards["model"]] == "V93K"


def test_headers_sort_with_tool_order_as_the_default(tab, Session, cards, cfg):
    with session_scope(Session) as s:
        core.add_tool(s, "Tool10")
        core.add_tool(s, "Tool2")
    mount(Session, "T02", cards["PC-10"])
    mount(Session, "Tool10", cards["PC-01"])
    tab.refresh()
    tools = lambda: [row[0] for row in table(tab.tool_table)]             # noqa: E731
    assert tools() == ["T01", "T02", "Tool2", "Tool10"]       # 預設依機台編號，Tool2 在 Tool10 前面
    header = tab.tool_table.horizontalHeader()
    header.sectionClicked.emit(1)                             # 探針卡 升序：沒裝卡的排最後，維持機台順序
    assert tools() == ["Tool10", "T02", "T01", "Tool2"] and tab.tool_sort_label.text() == "排序：探針卡 升序"
    assert cfg.sort_orders == {"probecards.tools": ["card_no", "asc"]}
    header.sectionClicked.emit(1)
    assert tools() == ["T02", "Tool10", "T01", "Tool2"]
    header.sectionClicked.emit(1)
    assert tools() == ["T01", "T02", "Tool2", "Tool10"] and tab.tool_sort_label.text() == "排序：機台編號"
    type_card(tab, "Tool2", "PC-02")                          # 排序後打字仍然對到正確的機台
    assert where(Session)["Tool2"] == "PC-02"

    cards_header = tab.card_table.horizontalHeader()
    qh.select_combo(tab.view_combo, service.VIEW_ALL)
    cards_header.sectionClicked.emit(1)                       # 位置
    assert tab.card_sort_label.text() == "排序：位置 升序"
    assert [row[1] for row in table(tab.card_table)] == ["T02", "Tool2", "Tool10"]


def test_export_both_tables(tab, Session, cards, tmp_path, monkeypatch):
    mount(Session, "T01", cards["PC-02"])
    tab.refresh()
    names, target = [], tmp_path / "out.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: names.append(name) or str(target))
    tab.export_button.click()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "機台,探針卡,型號,裝上時間,備註" and lines[1] == "T01,PC-02,V93K,2026-12-11 09:00,"
    assert lines[2] == "T02,,,,"
    tab.export_cards_button.click()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "探針卡,位置,型號,自何時起,備註" and [l.split(",")[0] for l in lines[1:]] == ["PC-01", "PC-10"]
    assert names[0].startswith("probe_cards_by_tool_") and names[1].startswith("probe_cards_")


def test_no_idle_cards_and_new_tools_show_up(tab, Session, cards):
    for tool, card in (("T01", "PC-01"), ("T02", "PC-02")):
        mount(Session, tool, cards[card])
    with session_scope(Session) as s:
        service.update_card(s, cards["PC-10"], card_no="PC-10", is_active=False)
        core.add_tool(s, "T03")
    tab.refresh()
    assert tab.idle_label.text() == "閒置探針卡 0 張"
    assert [row[:2] for row in table(tab.tool_table)] == [["T01", "PC-01"], ["T02", "PC-02"], ["T03", ""]]


def test_english_labels(qtbot, cfg, Session, cards, dialogs):
    set_language("en")
    widget = ProbeCardTab(cfg, Session)
    qtbot.addWidget(widget)
    assert headers(widget.tool_table) == ["Tool", "Probe card", "型號", "Mounted at", "Note"]
    assert headers(widget.card_table) == ["Probe card", "Location", "型號", "Since", "Note"]
    assert widget.idle_label.text() == "Idle probe cards (3): PC-01, PC-02, PC-10"
    assert widget.tool_sort_label.text() == "Order: Tool ID" and widget.card_sort_label.text() == "Order: Probe card ID"
    assert widget.log_box.title() == "All card change records (0)"
    assert [b.text() for b in (widget.mount_button, widget.unmount_button, widget.new_card_button)] == [
        "Mount / change probe card…", "Remove probe card", "New probe card…"]


def test_real_typing_in_the_cell(tab, Session, qtbot):
    """不是直接改格子內容，而是真的打開編輯框、敲鍵盤、按 Enter，確認整個流程不會出錯。"""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit

    def type_into(row, text, expected):
        tool_id = tab.tools[row]["tool_id"]
        tab.tool_table.setCurrentCell(row, 1)
        tab.tool_table.editItem(tab.tool_table.item(row, 1))
        # 上一次的編輯框關閉後要等事件迴圈才真的刪除，所以只挑看得見的那一個
        editors = [e for e in tab.tool_table.viewport().findChildren(QLineEdit) if e.isVisible()]
        assert len(editors) == 1
        editor = editors[0]
        editor.selectAll()
        if text:
            QTest.keyClicks(editor, text)
        else:
            QTest.keyClick(editor, Qt.Key.Key_Delete)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        # 按下 Enter 之後，編輯框收尾與後續處理都排在事件佇列裡，逐輪處理到做完為止。
        # 用 processEvents 而不是 qtbot.wait：前面的測試關過主視窗後，巢狀的事件迴圈會立刻返回。
        for _round in range(20):
            QApplication.processEvents()
            if where(Session)[tool_id] == expected:
                break
        assert where(Session)[tool_id] == expected
        assert tab.tool_table.item(row, 1).text() == expected

    type_into(0, "pc-02", "PC-02")
    assert table(tab.tool_table)[0][1] == "PC-02" and tab.current_tool_id() == "T01"
    type_into(1, "PC-10", "PC-10")
    assert where(Session) == {"T01": "PC-02", "T02": "PC-10"}
    type_into(0, "", "")                                      # 清空再按 Enter：卸下
    assert tab.idle_label.text() == "閒置探針卡 2 張：PC-01、PC-02"
    with session_scope(Session) as s:
        assert len(service.history(s)) == 3

    tab.tool_table.setCurrentCell(0, 0)                       # 其他欄不能編輯
    tab.tool_table.editItem(tab.tool_table.item(0, 0))
    assert [e for e in tab.tool_table.viewport().findChildren(QLineEdit) if e.isVisible()] == []
