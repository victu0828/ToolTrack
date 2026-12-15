"""Events 分頁的畫面測試。對話框不真的跳出來，改由測試直接填欄位再按確定。"""

import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core import timeutil
from tooltrack.core.db import session_scope
from tooltrack.events import service
from tooltrack.events.ui.dialogs import EventDialog, EventStatusDialog
from tooltrack.events.ui.tab import EventsTab

from ..conftest import R_FAB

READY, MOVE_IN, PRE_SAT, SAT, OTHER = 1, 2, 3, 4, 5


def ago(hours):
    return timeutil.add_seconds(timeutil.now_iso(), -int(hours * 3600))


def day(offset, cfg):
    """設定時區的今天加減幾天。"""
    today = timeutil.local_date_of(timeutil.now_iso(), cfg.timezone)
    return timeutil.local_date_of(timeutil.add_seconds(timeutil.local_date_start_iso(today, cfg.timezone),
                                                       offset * 86400 + 3600), cfg.timezone)


@pytest.fixture
def stages(Session, seeded):
    with session_scope(Session) as s:
        return {x.name: x.id for x in service.list_stages(s, MOVE_IN)}


@pytest.fixture
def tab(qtbot, cfg, Session, stages, dialogs):
    widget = EventsTab(cfg, Session)
    qtbot.addWidget(widget)
    widget.resize(1400, 800)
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


def _items(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def _make(Session, **kwargs):
    with session_scope(Session) as s:
        return service.create_event(s, **kwargs).id


def _tops(tracking):
    return [tracking.tree.topLevelItem(i).text(0) for i in range(tracking.tree.topLevelItemCount())]


# ---------------------------------------------------------------- 新增與編輯

def test_new_event_dialog_choices(cfg, Session, stages, qtbot):
    dialog = EventDialog(cfg, Session)
    qtbot.addWidget(dialog)
    assert _items(dialog.type) == ["量產準備", "Move-in", "pre-SAT", "SAT", "其他"]
    assert _items(dialog.tool) == ["（無）", "T01", "T02"]
    assert _items(dialog.related_party) == ["（無）", "ATE Vendor A（ATE）", "Fab A（Fab）", "Fabless A（Fabless）"]

    assert _items(dialog.stage) == ["（未設定）"] and not dialog.stage.isEnabled()     # 量產準備沒有階段
    qh.select_combo(dialog.type, MOVE_IN)
    assert _items(dialog.stage) == ["（未設定）", "規劃", "到廠", "安裝", "pre-SAT", "SAT", "交機"]
    assert dialog.stage.isEnabled()

    # 什麼都不選：機台、對象、預定日期、階段都是空的
    values = dialog.values()
    assert (values["tool_id"], values["related_party_id"], values["target_date"], values["stage_id"]) == (
        None, None, None, None)


def test_new_overall_event_without_a_tool(tab, Session, seeded, auto_dialog):
    def fill(dialog):
        assert isinstance(dialog, EventDialog)
        qh.select_combo(dialog.type, READY)
        dialog.title_edit.setText("等 Fab 前段 wafer 準備量產")
        dialog.description.setPlainText("前段預計 12 月中出貨")
        qh.select_combo(dialog.related_party, seeded["fab_a"])
        dialog.target.set_value("2026-12-20")

    auto_dialog.append(fill)
    event_id = tab.tracking.new_item()

    assert tab.tracking.current_item_id() == event_id
    row = tab.tracking.rows[0]
    assert (row["type"], row["title"], row["tool"], row["related_party"], row["target_date"], row["status"]) == (
        "量產準備", "等 Fab 前段 wafer 準備量產", "", "Fab A", "2026-12-20", "Open")
    detail = tab.tracking.detail
    assert "[量產準備] 等 Fab 前段 wafer 準備量產" in detail.title.text()
    assert "預定日期：2026-12-20" in detail.meta.text() and "相關對象：Fab A" in detail.meta.text()
    assert "相關機台" not in detail.meta.text()


def test_missing_title_keeps_the_dialog_open(tab, cfg, Session, dialogs):
    dialog = EventDialog(cfg, Session)
    dialog.on_submit = tab.tracking._create
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialogs["warn"] == ["請填寫標題"]
    assert tab.tracking.rows == []


def test_edit_keeps_values_and_does_not_offer_the_stage(tab, cfg, Session, seeded, stages, auto_dialog):
    event_id = _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["到廠"], tool_id="T01",
                     related_party_id=seeded["fab_a"], target_date="2026-12-20")
    tab.refresh()
    tab.tracking.select_item(event_id)
    dialog = EventDialog(cfg, Session, event=tab.tracking.rows[0])
    values = dialog.values()
    assert (values["type_id"], values["title"], values["tool_id"], values["related_party_id"],
            values["target_date"]) == (MOVE_IN, "PRB-03 move-in", "T01", seeded["fab_a"], "2026-12-20")
    assert "stage_id" not in values                      # 階段只能在「更新狀態／階段」改，才會留紀錄
    assert values["opened_at"] == tab.tracking.rows[0]["created_at"]     # 開立時間可以在這裡更正

    auto_dialog.append(lambda d: d.target.set_value("2027-01-05"))
    tab.tracking.edit_item()
    row = tab.tracking.rows[0]
    assert (row["target_date"], row["stage"]) == ("2027-01-05", "到廠")


# ---------------------------------------------------------------- 狀態與階段

def test_status_dialog_has_stage_and_prefers_the_related_party(cfg, Session, seeded, stages, qtbot):
    _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["規劃"],
          related_party_id=seeded["fab_a"])
    with session_scope(Session) as s:
        row = service.list_events(s)[0]
    dialog = EventStatusDialog(cfg, Session, row, row["last_changed_at"])
    qtbot.addWidget(dialog)

    assert dialog.form.isRowVisible(dialog.stage_combo)
    assert _items(dialog.stage_combo) == ["（未設定）", "規劃", "到廠", "安裝", "pre-SAT", "SAT", "交機"]
    assert dialog.stage_combo.currentText() == "規劃"
    qh.select_combo(dialog.status, "Pending")
    qh.select_combo(dialog.reason, R_FAB)
    assert dialog.values()["party_id"] == seeded["fab_a"]       # 沒有機台，改用事件的相關對象帶入
    qh.select_combo(dialog.stage_combo, stages["到廠"])
    assert dialog.values()["stage_id"] == stages["到廠"]


def test_status_dialog_hides_stage_for_types_without_stages(cfg, Session, seeded, qtbot):
    _make(Session, type_id=READY, title="等 wafer")
    with session_scope(Session) as s:
        row = service.list_events(s)[0]
    dialog = EventStatusDialog(cfg, Session, row)
    qtbot.addWidget(dialog)
    assert not dialog.form.isRowVisible(dialog.stage_combo)
    assert dialog.values()["stage_id"] is None


def test_changing_stage_updates_list_detail_and_stage_times(tab, Session, stages, auto_dialog):
    event_id = _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["規劃"], opened_at=ago(30))
    tab.refresh()
    tab.tracking.select_item(event_id)

    def fill(dialog):
        assert isinstance(dialog, EventStatusDialog)
        qh.select_combo(dialog.status, "In Progress")
        qh.select_combo(dialog.stage_combo, stages["到廠"])
        dialog.time.set_value(ago(10))

    auto_dialog.append(fill)
    tab.tracking.change_status()

    row = tab.tracking.rows[0]
    assert (row["status"], row["stage"]) == ("In Progress", "到廠")
    detail = tab.tracking.detail
    assert "階段：到廠" in detail.meta.text()
    headers = [detail.log_table.horizontalHeaderItem(c).text() for c in range(detail.log_table.columnCount())]
    assert headers == ["時間", "原狀態", "新狀態", "原因", "對象", "階段", "說明", "輸入時間"]
    assert [detail.log_table.item(r, 5).text() for r in range(2)] == ["規劃", "到廠"]      # 每筆紀錄之後的階段
    assert detail.log_table.item(1, 6).text() == "Stage: 規劃 → 到廠"
    lines = {detail.stats_table.item(r, 0).text(): detail.stats_table.item(r, 1).text()
             for r in range(detail.stats_table.rowCount())}
    assert lines["等待處理"] == "20 小時 0 分" and lines["處理時間"] == "10 小時 0 分"
    assert lines["階段：規劃"] == "20 小時 0 分" and lines["階段：到廠"] == "10 小時 0 分"
    assert len(detail.timeline.segment_rects()) == 2


# ---------------------------------------------------------------- 清單

def test_overdue_rows_are_red_and_have_their_own_view(tab, cfg, Session):
    late = _make(Session, type_id=READY, title="過期了", target_date=day(-3, cfg))
    _make(Session, type_id=READY, title="今天到期", target_date=day(0, cfg))
    _make(Session, type_id=READY, title="還沒到", target_date=day(5, cfg))
    done = _make(Session, type_id=READY, title="過期但已結束", target_date=day(-9, cfg))
    with session_scope(Session) as s:
        service.change_status(s, done, "Closed")
    tracking = tab.tracking
    qh.select_combo(tracking.group_combo, "")
    tracking.refresh()

    assert "共 3 筆" in tracking.count_label.text() and "1 筆已過預定日期" in tracking.count_label.text()
    colors = {tracking.tree.topLevelItem(i).text(2): tracking.tree.topLevelItem(i).foreground(0).color().name()
              for i in range(tracking.tree.topLevelItemCount())}
    assert colors["過期了"] == "#c62828"
    assert colors["今天到期"] != "#c62828" and colors["還沒到"] != "#c62828"
    assert "已過預定日期 3 天" in tracking.tree.topLevelItem(0).toolTip(0)

    assert "已過預定日期" in _items(tracking.view_combo)
    qh.select_combo(tracking.view_combo, service.OVERDUE)
    assert [r["id"] for r in tracking.rows] == [late]
    assert "過期了" in tracking.detail.title.text() or tracking.select_item(late)


def test_filters_and_grouping(tab, Session, seeded, stages):
    a = _make(Session, type_id=OTHER, title="其他事項")
    b = _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["交機"], tool_id="T01")
    c = _make(Session, type_id=MOVE_IN, title="PRB-04 move-in", stage_id=stages["到廠"],
              related_party_id=seeded["fab_a"])
    d = _make(Session, type_id=READY, title="等 wafer", related_party_id=seeded["fab_a"])
    tracking = tab.tracking
    tracking.refresh()

    # 預設依類型分組，順序照設定頁的排序
    assert _tops(tracking) == ["量產準備（1）", "Move-in（2）", "其他（1）"]
    qh.select_combo(tracking.group_combo, "stage")
    assert _tops(tracking) == ["到廠（1）", "交機（1）", "（無）（2）"]       # 照階段排序，不是照筆畫
    qh.select_combo(tracking.group_combo, "related_party")
    assert _tops(tracking) == ["Fab A（2）", "（無）（2）"]
    qh.select_combo(tracking.group_combo, "tool")
    assert _tops(tracking) == ["T01（1）", "（無）（3）"]

    qh.select_combo(tracking.type_combo, MOVE_IN)
    assert [r["id"] for r in tracking.rows] == [b, c]
    qh.select_combo(tracking.type_combo, None)
    qh.select_combo(tracking.tool_combo, "T01")
    assert [r["id"] for r in tracking.rows] == [b]
    qh.select_combo(tracking.tool_combo, None)
    tracking.keyword.setText("wafer")
    assert [r["id"] for r in tracking.rows] == [d]
    assert a


def test_export_list(tab, Session, seeded, stages, tmp_path, monkeypatch):
    _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["到廠"], tool_id="T01",
          related_party_id=seeded["fab_a"], target_date="2026-12-20", opened_at="2026-12-01T01:00:00Z")
    tab.refresh()
    target = tmp_path / "events.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    tab.tracking.export()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "編號,類型,標題,狀態,階段,預定日期,Pending 原因,等待對象,相關對象,機台,下一步,開立時間,最後紀錄"
    assert lines[1] == "#1,Move-in,PRB-03 move-in,Open,到廠,2026-12-20,,,Fab A,T01,,2026-12-01 09:00,2026-12-01 09:00"


# ---------------------------------------------------------------- 時間統計

def test_stats_page(tab, cfg, Session, seeded, tmp_path, monkeypatch):
    a = _make(Session, type_id=READY, title="等 wafer", related_party_id=seeded["fab_a"],
              target_date=day(-2, cfg), opened_at=ago(12))
    _make(Session, type_id=MOVE_IN, title="PRB-03 move-in", opened_at=ago(5))
    with session_scope(Session) as s:
        service.change_status(s, a, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"], changed_at=ago(10))
    tab.pages.setCurrentIndex(1)
    stats = tab.stats
    assert "共 2 筆事件" in stats.summary.text() and "其中 1 筆已過預定日期" in stats.summary.text()
    assert stats.reason_table.horizontalHeaderItem(3).text() == "事件數"
    assert stats.reason_table.item(0, 0).text() == "等客戶（Fab）"
    assert stats.party_table.item(0, 0).text() == "Fab A"

    qh.select_combo(stats.type_combo, MOVE_IN)
    stats.calculate()
    assert "共 1 筆事件" in stats.summary.text() and stats.reason_table.rowCount() == 0

    qh.select_combo(stats.type_combo, None)
    stats.calculate()                                  # 匯出的是畫面上目前算出來的結果
    target = tmp_path / "stats.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    stats.export()
    text = target.read_text(encoding="utf-8-sig")
    assert "編號,類型,標題,狀態,階段,預定日期,相關對象,機台,開立時間" in text
    assert "1,量產準備,等 wafer,Pending,," in text


# ---------------------------------------------------------------- 點欄位的標題排序

def _titles(tracking):
    tree = tracking.tree
    return [tree.topLevelItem(i).text(2) for i in range(tree.topLevelItemCount())]


def test_event_columns_sort_by_what_they_mean(tab, Session, stages):
    order = list(stages.values())                             # Move-in 的階段，照設定頁的順序
    with session_scope(Session) as s:
        for title, stage, target, now in (("late stage", order[2], "2026-12-20", "2026-12-01T00:00:00Z"),
                                          ("early stage", order[0], None, "2026-12-02T00:00:00Z"),
                                          ("no stage", None, "2026-12-10", "2026-12-03T00:00:00Z")):
            service.create_event(s, type_id=MOVE_IN, title=title, stage_id=stage, target_date=target,
                                 opened_at="2026-11-30T00:00:00Z", now=now)
    tracking, header = tab.tracking, tab.tracking.tree.header()
    qh.select_combo(tracking.group_combo, "")
    assert _titles(tracking) == ["no stage", "early stage", "late stage"]         # 預設：最近改過的在前
    assert sorted(tracking.sorter.name_at) == list(range(len(tracking.headers)))

    header.sectionClicked.emit(4)                             # 階段：照設定頁的順序，不是照名稱；沒有階段的排最後
    assert _titles(tracking) == ["early stage", "late stage", "no stage"]
    assert tracking.sort_label.text() == "排序：階段 升序"
    header.sectionClicked.emit(4)
    assert _titles(tracking) == ["late stage", "early stage", "no stage"]
    header.sectionClicked.emit(2)                             # 標題
    assert _titles(tracking) == ["early stage", "late stage", "no stage"]
    header.sectionClicked.emit(5)                             # 預定日期：沒有日期的排最後
    assert _titles(tracking) == ["no stage", "late stage", "early stage"]
    header.sectionClicked.emit(1)                             # 類型都一樣：依最後更動時間
    assert _titles(tracking) == ["no stage", "early stage", "late stage"]
