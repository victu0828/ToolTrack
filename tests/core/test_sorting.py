"""清單排序：三種排法（最後更動時間、升序、降序），以及各種欄位怎麼比大小。"""

import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core import sorting
from tooltrack.core.config import AppConfig, load_config, save_config
from tooltrack.core.i18n import set_language
from tooltrack.core.sorting import ASC, DESC, UPDATED

ROWS = [
    {"id": 1, "created": "2026-12-10T01:00:00Z", "done": None, "updated": "2026-12-11T05:00:00Z"},
    {"id": 2, "created": "2026-12-08T01:00:00Z", "done": "2026-12-09T01:00:00Z", "updated": "2026-12-09T01:00:00Z"},
    {"id": 3, "created": "2026-12-12T01:00:00Z", "done": "", "updated": "2026-12-12T01:00:00Z"},
    {"id": 4, "created": "2026-12-09T01:00:00Z", "done": "2026-12-14T01:00:00Z", "updated": "2026-12-14T01:00:00Z"},
]


def ids(rows):
    return [row["id"] for row in rows]


def order(mode, key=None):
    get = (lambda row: row[key]) if key else None
    return ids(sorting.sort_rows(ROWS, mode, get, lambda row: row["updated"]))


# ---------------------------------------------------------------- 排法的切換

def test_clicking_a_column_cycles_through_three_modes():
    state = (None, UPDATED)                                   # 一開始：最後更動時間
    state = sorting.next_state(*state, "created")
    assert state == ("created", ASC)                          # 點第一下：升序
    state = sorting.next_state(*state, "created")
    assert state == ("created", DESC)                         # 第二下：降序
    state = sorting.next_state(*state, "created")
    assert state == (None, UPDATED)                           # 第三下：回到最後更動時間
    assert sorting.next_state(*state, "created") == ("created", ASC)


def test_clicking_another_column_starts_with_ascending():
    assert sorting.next_state("created", ASC, "done") == ("done", ASC)
    assert sorting.next_state("created", DESC, "done") == ("done", ASC)


# ---------------------------------------------------------------- 排出來的順序

def test_last_changed_puts_the_most_recent_first():
    assert order(UPDATED) == [4, 3, 1, 2]
    assert order(UPDATED, "created") == [4, 3, 1, 2]          # 這個排法不看點的是哪一欄


def test_ascending_and_descending():
    assert order(ASC, "created") == [2, 4, 1, 3]
    assert order(DESC, "created") == [3, 1, 4, 2]


def test_rows_without_a_value_always_go_last():
    assert order(ASC, "done") == [2, 4, 3, 1]                 # 沒有完成時間的排最後，彼此依最後更動時間
    assert order(DESC, "done") == [4, 2, 3, 1]


def test_equal_values_are_ordered_by_last_change():
    rows = [{"id": 5, "owner": "Amy", "updated": "2026-12-01"}, {"id": 3, "owner": "Bob", "updated": "2026-12-05"},
            {"id": 9, "owner": "Amy", "updated": "2026-12-09"}, {"id": 7, "owner": "Bob", "updated": "2026-12-02"},
            {"id": 1, "owner": "", "updated": "2026-12-03"}, {"id": 2, "owner": "", "updated": "2026-12-08"}]
    get, updated = sorting.text("owner"), sorting.by("updated")
    # 同一個負責人裡面，最近改過的在前；升序降序都一樣。沒有負責人的排最後
    assert ids(sorting.sort_rows(rows, ASC, get, updated)) == [9, 5, 3, 7, 2, 1]
    assert ids(sorting.sort_rows(rows, DESC, get, updated)) == [3, 7, 9, 5, 2, 1]
    assert ids(sorting.sort_rows(rows, UPDATED, get, updated)) == [9, 2, 3, 1, 7, 5]


def test_rows_with_no_change_time_and_identical_rows_stay_put():
    rows = [{"id": n, "day": "2026-12-11", "updated": None} for n in (5, 3, 9)]
    for mode in (ASC, DESC, UPDATED):
        assert ids(sorting.sort_rows(rows, mode, sorting.by("day"), sorting.by("updated"))) == [5, 3, 9]


# ---------------------------------------------------------------- 各種欄位怎麼比大小

def _sorted(values, mode=ASC, get=None):
    rows = [{"v": value, "updated": "same"} for value in values]
    return [row["v"] for row in sorting.sort_rows(rows, mode, get or sorting.text("v"), sorting.by("updated"))]


def test_text_ignores_case_and_reads_numbers_as_numbers():
    assert _sorted(["Tool10", "tool2", "Tool1", "TOOL3"]) == ["Tool1", "tool2", "TOOL3", "Tool10"]
    assert _sorted(["PRB-12", "PRB-03", "CP-1", "prb-2"]) == ["CP-1", "prb-2", "PRB-03", "PRB-12"]
    assert _sorted(["bob", "Amy", "carol", "amy"]) == ["Amy", "amy", "bob", "carol"]
    assert _sorted(["LOT9", "LOT10", "LOT1"], DESC) == ["LOT10", "LOT9", "LOT1"]
    assert _sorted(["W-2", "10", "9", "W-10"]) == ["9", "10", "W-2", "W-10"]          # 純數字在文字前面


def test_text_treats_blank_and_spacing_sensibly():
    assert _sorted(["b", "", "a", None, "  "]) == ["a", "b", "", None, "  "]          # 空白的都排最後
    assert sorting.natural("  多行\n內容  ") == sorting.natural("多行 內容")           # 換行與多餘空白不影響
    assert sorting.natural("PRB-03") == sorting.natural("prb-3")
    assert sorting.natural("") is None and sorting.natural(None) is None and sorting.natural(0) is not None


def test_chinese_text_groups_identical_values_together():
    values = ["會議追蹤", "日常", "客戶要求", "日常", "會議追蹤"]
    result = _sorted(values)
    assert result == sorted(values)                            # 依字元內碼
    assert result == ["客戶要求", "日常", "日常", "會議追蹤", "會議追蹤"]         # 相同的排在一起


def test_numbers_and_ids_compare_as_numbers():
    assert _sorted([10, 2, 33, 1], get=sorting.by("v")) == [1, 2, 10, 33]             # 編號 #2 在 #10 前面
    assert _sorted([10, None, 0, 2], DESC, sorting.by("v")) == [10, 2, 0, None]       # 0 是有值的


def test_ranked_follows_the_given_order_not_the_alphabet():
    statuses = ["Open", "In Progress", "Pending", "Monitoring", "Closed", "Cancelled"]
    get = sorting.ranked("v", statuses)
    mixed = ["Closed", "Open", "Cancelled", "Pending", "In Progress", "Monitoring"]
    assert _sorted(mixed, get=get) == statuses                 # 照流程，不是照字母
    assert _sorted(mixed, DESC, get) == statuses[::-1]
    results = sorting.ranked("v", ["Pass", "Fail", "NA"])
    assert _sorted(["NA", "", "Fail", "Pass", None], get=results) == ["Pass", "Fail", "NA", "", None]
    assert _sorted(["Zeta", "Closed", "Alpha", "Open"], get=get) == ["Open", "Closed", "Alpha", "Zeta"]   # 不認得的排在後面


def test_getters_carry_their_names():
    getters = [sorting.by("id"), sorting.text("tool_id"), sorting.ranked("status", ["Open"]),
               sorting.named("field:7", lambda row: row["x"])]
    assert sorting.columns(getters) == [(0, "id", getters[0]), (1, "tool_id", getters[1]),
                                        (2, "status", getters[2]), (3, "field:7", getters[3])]


def test_numbers_sort_as_numbers_and_input_is_not_changed():
    rows = [{"id": 1, "seconds": 36000, "updated": "a"}, {"id": 2, "seconds": 7200, "updated": "b"},
            {"id": 3, "seconds": None, "updated": "c"}, {"id": 4, "seconds": 0, "updated": "d"}]
    get = lambda row: row["seconds"]                          # noqa: E731
    assert ids(sorting.sort_rows(rows, ASC, get, lambda row: row["updated"])) == [4, 2, 1, 3]    # 0 是有值的
    assert ids(sorting.sort_rows(rows, DESC, get, lambda row: row["updated"])) == [1, 2, 4, 3]
    assert ids(rows) == [1, 2, 3, 4]
    assert sorting.sort_rows([], ASC, get, get) == []


# ---------------------------------------------------------------- 記住排法

@pytest.mark.parametrize("saved, expected", [
    (["created", "asc"], ("created", ASC)),
    (["done", "desc"], ("done", DESC)),
    (None, (None, UPDATED)),
    (["created", "updated"], (None, UPDATED)),
    (["gone", "asc"], (None, UPDATED)),                       # 欄位已經不存在
    (["created"], (None, UPDATED)),
    ("created asc", (None, UPDATED)),
    ([["created"], "asc"], (None, UPDATED)),
])
def test_saved_state_is_checked(saved, expected):
    assert sorting.clean_state(saved, ["created", "done"]) == expected


def test_sort_orders_are_saved_in_the_config_file(tmp_path):
    cfg = AppConfig(home=tmp_path)
    assert cfg.sort_orders == {}
    cfg.sort_orders["runs.list"] = ["start_time", "desc"]
    save_config(cfg)
    assert load_config(tmp_path).sort_orders == {"runs.list": ["start_time", "desc"]}


# ---------------------------------------------------------------- 表格標題

@pytest.fixture
def table(qtbot):
    from PySide6.QtWidgets import QTableWidget
    widget = QTableWidget()
    qtbot.addWidget(widget)
    qh.setup_table(widget, ["編號", "建立時間", "完成時間"])
    return widget


def titles(table):
    return [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]


def make(table, store=None, calls=None):
    return qh.HeaderSort(table.horizontalHeader(),
                       [(1, "created", lambda row: row["created"]), (2, "done", lambda row: row["done"])],
                       lambda row: row["updated"], lambda: calls.append(1) if calls is not None else None,
                       store, "demo.list")


def test_header_clicks_cycle_and_refresh(table):
    calls, store = [], {}
    sorter = make(table, store, calls)
    header = table.horizontalHeader()
    assert sorter.describe() == "排序：最後更動時間" and ids(sorter.apply(ROWS)) == [4, 3, 1, 2]
    assert titles(table) == ["編號", "建立時間", "完成時間"] and store == {}

    header.sectionClicked.emit(1)
    assert sorter.describe() == "排序：建立時間 升序" and ids(sorter.apply(ROWS)) == [2, 4, 1, 3]
    assert titles(table) == ["編號", "建立時間 ▲", "完成時間"]                    # 升序的箭頭朝上
    assert store == {"demo.list": ["created", "asc"]} and calls == [1]

    header.sectionClicked.emit(1)
    assert sorter.describe() == "排序：建立時間 降序" and ids(sorter.apply(ROWS)) == [3, 1, 4, 2]
    assert titles(table) == ["編號", "建立時間 ▼", "完成時間"]
    assert store == {"demo.list": ["created", "desc"]}

    header.sectionClicked.emit(1)
    assert sorter.describe() == "排序：最後更動時間" and titles(table) == ["編號", "建立時間", "完成時間"]
    assert store == {} and calls == [1, 1, 1]                 # 回到預設就不用記
    assert not header.isSortIndicatorShown()                  # 不用 Qt 內建的箭頭：方向每個系統不一樣


def test_other_columns_are_not_sortable(table):
    calls = []
    sorter = make(table, {}, calls)
    header = table.horizontalHeader()
    header.sectionClicked.emit(2)
    header.sectionClicked.emit(0)                             # 「編號」不是時間欄位：沒有反應
    assert sorter.describe() == "排序：完成時間 升序" and calls == [1]
    assert titles(table) == ["編號", "建立時間", "完成時間 ▲"]                    # 箭頭留在原本那一欄
    header.sectionClicked.emit(1)                             # 換一欄：從升序開始，箭頭跟著換
    assert sorter.describe() == "排序：建立時間 升序" and titles(table) == ["編號", "建立時間 ▲", "完成時間"]


def test_saved_order_is_restored_and_headers_explain_themselves(table):
    from PySide6.QtCore import Qt
    sorter = make(table, {"demo.list": ["done", "desc"]})
    assert sorter.describe() == "排序：完成時間 降序" and ids(sorter.apply(ROWS)) == [4, 2, 3, 1]
    assert titles(table) == ["編號", "建立時間", "完成時間 ▼"]
    model = table.horizontalHeader().model()
    tip = model.headerData(1, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    assert tip == "點一下切換排序：最後更動時間 → 升序 → 降序"
    assert not model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    assert not table.isSortingEnabled()                       # 表格自己不排序，列與資料的對應才不會亂


def test_exported_headers_have_no_arrow(table):
    sorter = make(table)
    sorter.clicked(1)
    assert titles(table)[1] == "建立時間 ▲"
    assert qh.table_content(table)[0] == ["編號", "建立時間", "完成時間"]
    assert qh.plain_header("完成時間 ▼") == "完成時間" and qh.plain_header("完成時間") == "完成時間"
    assert qh.plain_header(None) == ""


def test_tree_headers_get_the_arrow_too(qtbot):
    from PySide6.QtWidgets import QTreeWidget
    tree = QTreeWidget()
    qtbot.addWidget(tree)
    tree.setHeaderLabels(["編號", "開立時間"])
    sorter = qh.HeaderSort(tree.header(), [(1, "created", lambda row: row["created"])],
                         lambda row: row["updated"], lambda: None)
    tree.header().sectionClicked.emit(1)
    tree.header().sectionClicked.emit(1)
    assert tree.headerItem().text(1) == "開立時間 ▼" and sorter.describe() == "排序：開立時間 降序"
    tree.header().sectionClicked.emit(1)
    assert tree.headerItem().text(1) == "開立時間"


def test_english_description(table):
    set_language("en")
    table.setHorizontalHeaderLabels(["ID", "Created", "Done at"])
    sorter = make(table)
    assert sorter.describe() == "Order: last changed"
    sorter.clicked(2)
    assert sorter.describe() == "Order: Done at, ascending"
    sorter.clicked(2)
    assert sorter.describe() == "Order: Done at, descending"


# ---------------------------------------------------------------- 預設順序不是最後更動時間的清單

def test_base_order_can_be_the_order_given(table):
    """像機台對照表：預設依機台編號，點標題才換排法；值相同的維持原本的先後。"""
    rows = [{"id": 1, "created": "b", "done": "x"}, {"id": 2, "created": "a", "done": "x"},
            {"id": 3, "created": "", "done": "y"}]
    sorter = qh.HeaderSort(table.horizontalHeader(),
                           [(1, "created", sorting.by("created")), (2, "done", sorting.by("done"))],
                           None, lambda: None, {}, "demo.base", base_label="機台編號")
    assert sorter.describe() == "排序：機台編號" and ids(sorter.apply(rows)) == [1, 2, 3]
    sorter.clicked(1)
    assert sorter.describe() == "排序：建立時間 升序" and ids(sorter.apply(rows)) == [2, 1, 3]
    sorter.clicked(2)
    assert ids(sorter.apply(rows)) == [1, 2, 3]               # done 相同的維持原本先後
    sorter.clicked(2)
    assert ids(sorter.apply(rows)) == [3, 1, 2]
    sorter.clicked(2)
    assert sorter.describe() == "排序：機台編號" and ids(sorter.apply(rows)) == [1, 2, 3]
    from PySide6.QtCore import Qt
    tip = table.horizontalHeader().model().headerData(1, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    assert tip == "點一下切換排序：機台編號 → 升序 → 降序"
