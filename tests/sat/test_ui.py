"""SAT 分頁的畫面測試。對話框不真的跳出來，改由測試直接填欄位再按確定。"""

import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core import timeutil
from tooltrack.core.db import session_scope
from tooltrack.sat import service
from tooltrack.sat.ui.dialogs import BatchDialog, TestDialog, TestStatusDialog
from tooltrack.sat.ui.tab import SatTab

from ..conftest import R_FAB

SAT, QUAL, VERIF, CASE = 1, 2, 3, 4


def ago(hours):
    return timeutil.add_seconds(timeutil.now_iso(), -int(hours * 3600))


class FakeIssueApi:
    """代替 Issue 模組：SAT 模組只認得這個方法。"""

    def __init__(self):
        self.created = []

    def create_issue(self, tool_id, description):
        self.created.append((tool_id, description))
        return None


@pytest.fixture
def templates(Session, seeded):
    with session_scope(Session) as s:
        leak = service.save_template(s, None, QUAL, "Leak rate", "抽到底壓後關閥，量 10 分鐘壓升", 10).id
        repeat = service.save_template(s, None, QUAL, "Stage repeatability", "同一點來回 30 次", 20).id
        alarm = service.save_template(s, None, VERIF, "Alarm 清單核對", "", 10).id
    return {"leak": leak, "repeat": repeat, "alarm": alarm}


@pytest.fixture
def api():
    return FakeIssueApi()


@pytest.fixture
def tab(qtbot, cfg, Session, templates, dialogs, api):
    widget = SatTab(cfg, Session, issue_api=api)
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


# ---------------------------------------------------------------- 新增測試

def test_picking_a_template_fills_name_and_description(cfg, Session, templates, qtbot):
    dialog = TestDialog(cfg, Session)
    qtbot.addWidget(dialog)
    assert _items(dialog.category) == ["SAT", "Qualification", "Verification", "Test case"]

    qh.select_combo(dialog.category, QUAL)
    assert _items(dialog.template) == ["（自訂，自己寫）", "Leak rate", "Stage repeatability"]
    qh.select_combo(dialog.template, templates["leak"])
    assert dialog.title_edit.text() == "Leak rate"
    assert dialog.description.toPlainText() == "抽到底壓後關閥，量 10 分鐘壓升"

    # 還沒自己改過：換範本會跟著換
    qh.select_combo(dialog.template, templates["repeat"])
    assert dialog.title_edit.text() == "Stage repeatability"

    # 自己改過描述之後，換範本不會蓋掉自己寫的
    dialog.description.setPlainText("改成來回 50 次，加熱後再做一輪")
    qh.select_combo(dialog.template, templates["leak"])
    assert dialog.title_edit.text() == "Leak rate"
    assert dialog.description.toPlainText() == "改成來回 50 次，加熱後再做一輪"

    # 換大分類：範本清單跟著換
    qh.select_combo(dialog.category, CASE)
    assert _items(dialog.template) == ["（自訂，自己寫）"]


def test_new_custom_test_through_the_dialog(tab, Session, auto_dialog):
    def fill(dialog):
        assert isinstance(dialog, TestDialog)
        qh.select_combo(dialog.tool, "T02")
        qh.select_combo(dialog.category, CASE)
        dialog.title_edit.setText("48 小時 soak test")
        dialog.description.setPlainText("客戶臨時要求，每 4 小時記錄一次")

    auto_dialog.append(fill)
    test_id = tab.tracking.new_item()

    assert tab.tracking.current_item_id() == test_id
    row = tab.tracking.rows[0]
    assert (row["tool_id"], row["category"], row["title"], row["status"], row["template_id"]) == (
        "T02", "Test case", "48 小時 soak test", "Open", None)
    detail = tab.tracking.detail
    assert "48 小時 soak test" in detail.title.text()
    assert "客戶臨時要求，每 4 小時記錄一次" in detail.meta.text() and "大分類：Test case" in detail.meta.text()


def test_missing_name_keeps_the_dialog_open(tab, cfg, Session, dialogs):
    dialog = TestDialog(cfg, Session)
    qh.select_combo(dialog.category, CASE)
    dialog.on_submit = tab.tracking._create
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialogs["warn"] == ["請填寫測試名稱"]


def test_batch_add_from_templates(tab, auto_dialog, dialogs, templates):
    def fill(dialog):
        assert isinstance(dialog, BatchDialog)
        qh.select_combo(dialog.tool, "T01")
        qh.select_combo(dialog.category, QUAL)
        names = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        assert names == ["Leak rate", "Stage repeatability"]
        assert all(dialog.list.item(i).checkState() == qh.Qt.CheckState.Checked for i in range(2))

    auto_dialog.append(fill)
    created = tab.tracking.new_batch()

    assert len(created) == 2 and dialogs["info"] == ["已新增 2 筆測試。"]
    assert [(r["tool_id"], r["title"], r["category"]) for r in tab.tracking.rows] == [
        ("T01", "Leak rate", "Qualification"), ("T01", "Stage repeatability", "Qualification")]


def test_batch_dialog_respects_unticked_and_empty_categories(cfg, Session, templates, qtbot):
    dialog = BatchDialog(cfg, Session)
    qtbot.addWidget(dialog)
    qh.select_combo(dialog.category, QUAL)
    dialog.list.item(0).setCheckState(qh.Qt.CheckState.Unchecked)
    assert dialog.values()["template_ids"] == [templates["repeat"]]
    qh.select_combo(dialog.category, CASE)                 # 這個大分類沒有範本
    assert dialog.list.count() == 0 and dialog.values()["template_ids"] == []
    assert not dialog.empty_hint.isHidden()


# ---------------------------------------------------------------- 狀態與結果

def _make(Session, **kwargs):
    with session_scope(Session) as s:
        return service.create_test(s, **kwargs).id


def test_status_dialog_has_result_fields_and_same_pending_logic(cfg, Session, templates, seeded, qtbot):
    _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate")
    with session_scope(Session) as s:
        row = service.list_tests(s)[0]
    dialog = TestStatusDialog(cfg, Session, row, row["last_changed_at"])
    qtbot.addWidget(dialog)

    assert _items(dialog.result_combo) == ["（未填）", "Pass", "Fail", "NA"]
    assert not dialog.form.isRowVisible(dialog.reason)
    qh.select_combo(dialog.status, "Pending")
    qh.select_combo(dialog.reason, R_FAB)
    assert dialog.form.isRowVisible(dialog.party)
    assert dialog.values()["party_id"] == seeded["fab_a"]     # 機台預設對象照樣自動帶入

    qh.select_combo(dialog.status, "Closed")
    assert "關閉測試前請先填寫結果。" in dialog.hint.text()
    qh.select_combo(dialog.result_combo, "Pass")
    assert "關閉測試前請先填寫結果。" not in dialog.hint.text()
    dialog.result_note_edit.setText("1.2e-6 Torr")
    values = dialog.values()
    assert (values["new_status"], values["result"], values["result_note"]) == ("Closed", "Pass", "1.2e-6 Torr")


def test_closing_without_result_is_refused(tab, Session, auto_dialog, dialogs):
    test_id = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate")
    tab.refresh()
    tab.tracking.select_item(test_id)
    auto_dialog.append(lambda dialog: qh.select_combo(dialog.status, "Closed"))
    tab.tracking.change_status()
    assert dialogs["warn"] == ["關閉測試前請先填寫結果"]
    assert tab.tracking.rows[0]["status"] == "Open"


def test_entering_result_updates_list_detail_and_timeline(tab, Session, auto_dialog):
    test_id = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate", opened_at=ago(30))
    with session_scope(Session) as s:
        service.change_status(s, test_id, "In Progress", changed_at=ago(20))
    tab.refresh()
    tab.tracking.select_item(test_id)

    def fill(dialog):
        assert isinstance(dialog, TestStatusDialog)
        qh.select_combo(dialog.status, "Closed")
        qh.select_combo(dialog.result_combo, "Fail")
        dialog.result_note_edit.setText("壓升超標")
        dialog.time.set_value(ago(10))

    auto_dialog.append(fill)
    tab.tracking.change_status()

    qh.select_combo(tab.tracking.view_combo, "all")
    tab.tracking.select_item(test_id)
    row = tab.tracking.rows[0]
    assert (row["status"], row["result"], row["result_note"]) == ("Closed", "Fail", "壓升超標")
    texts = tab.tracking.row_texts(row)
    assert texts[3:6] == ["Leak rate", "Closed", "Fail"]
    detail = tab.tracking.detail
    assert "結果：Fail（壓升超標）" in detail.meta.text()
    assert detail.log_table.rowCount() == 3
    assert detail.log_table.item(2, 5).text() == "Result: Fail (壓升超標)"
    values = [detail.stats_table.item(r, 1).text() for r in range(detail.stats_table.rowCount())]
    assert values[0] == "10 小時 0 分" and values[1] == "10 小時 0 分"      # 等待處理、處理時間
    rects = detail.timeline.segment_rects()
    assert len(rects) == 2 and abs(rects[0].width() - rects[1].width()) <= 2


# ---------------------------------------------------------------- 清單

def test_filters_and_grouping(tab, Session):
    a = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate")
    b = _make(Session, tool_id="T02", category_id=VERIF, title="Alarm 核對")
    c = _make(Session, tool_id="T02", category_id=QUAL, title="Stage repeatability")
    with session_scope(Session) as s:
        service.change_status(s, c, "In Progress", result="Fail")
    tracking = tab.tracking
    tracking.refresh()

    # 預設依大分類分組
    tops = [tracking.tree.topLevelItem(i).text(0) for i in range(tracking.tree.topLevelItemCount())]
    assert tops == ["Qualification（2）", "Verification（1）"]

    qh.select_combo(tracking.category_combo, VERIF)
    assert [r["id"] for r in tracking.rows] == [b]
    qh.select_combo(tracking.category_combo, None)
    qh.select_combo(tracking.result_combo, "Fail")
    assert [r["id"] for r in tracking.rows] == [c]
    qh.select_combo(tracking.result_combo, service.NO_RESULT)
    assert [r["id"] for r in tracking.rows] == [a, b]
    qh.select_combo(tracking.result_combo, None)

    qh.select_combo(tracking.group_combo, "result")
    tops = [tracking.tree.topLevelItem(i).text(0) for i in range(tracking.tree.topLevelItemCount())]
    assert tops == ["Fail（1）", "（無）（2）"]
    tracking.keyword.setText("alarm")
    assert [r["id"] for r in tracking.rows] == [b]


def test_open_issue_goes_through_the_issue_module(tab, Session, api):
    test_id = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate")
    with session_scope(Session) as s:
        service.change_status(s, test_id, "In Progress", result="Fail", result_note="壓升超標")
    tab.refresh()
    tab.tracking.select_item(test_id)
    tab.tracking.open_issue()
    assert api.created == [("T01", "[Qualification] Leak rate\n結果：Fail 壓升超標")]


def test_export_list_has_full_times_and_result_note(tab, Session, tmp_path, monkeypatch):
    test_id = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate",
                    opened_at="2026-12-01T01:00:00Z")
    with session_scope(Session) as s:
        service.change_status(s, test_id, "In Progress", result="Pass", result_note="1.2e-6",
                              changed_at="2026-12-01T03:00:00Z")
    tab.refresh()
    target = tmp_path / "tests.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    tab.tracking.export()
    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("編號,機台,大分類,測試名稱,狀態,結果")
    assert lines[1].startswith("#1,T01,Qualification,Leak rate,In Progress,Pass（1.2e-6）")
    assert "2026-12-01 09:00,2026-12-01 11:00" in lines[1]


# ---------------------------------------------------------------- 時間統計

def test_stats_page(tab, Session, seeded, tmp_path, monkeypatch):
    a = _make(Session, tool_id="T01", category_id=QUAL, title="Leak rate", opened_at=ago(12))
    _make(Session, tool_id="T02", category_id=VERIF, title="Alarm 核對", opened_at=ago(5))
    with session_scope(Session) as s:
        service.change_status(s, a, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"], changed_at=ago(10))
        service.change_status(s, a, "Closed", result="Pass", changed_at=ago(4))
    tab.pages.setCurrentIndex(1)
    stats = tab.stats
    assert "共 2 筆測試" in stats.summary.text() and "Pass 1、Fail 0、NA 0、未填 1" in stats.summary.text()
    assert stats.reason_table.horizontalHeaderItem(3).text() == "測試數"
    assert stats.reason_table.item(0, 0).text() == "等客戶（Fab）"

    qh.select_combo(stats.category_combo, QUAL)
    stats.calculate()
    assert "共 1 筆測試" in stats.summary.text()
    assert stats.metric_table.item(2, 1).text() == "6 小時 0 分"          # 卡住時間

    target = tmp_path / "stats.csv"
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: str(target))
    stats.export()
    text = target.read_text(encoding="utf-8-sig")
    assert "編號,機台,大分類,測試名稱,狀態,結果,開立時間" in text
    assert "T01,Qualification,Leak rate,Closed,Pass" in text


def test_groups_follow_a_sensible_order(tab, Session):
    """分組標題：大分類照設定頁的排序，狀態照流程順序，不是照資料碰巧出現的順序。"""
    _make(Session, tool_id="T01", category_id=CASE, title="c")
    _make(Session, tool_id="T01", category_id=VERIF, title="v")
    late = _make(Session, tool_id="T02", category_id=SAT, title="s")
    with session_scope(Session) as s:
        service.change_status(s, late, "Monitoring", note="觀察")
    tracking = tab.tracking
    tracking.refresh()

    def tops():
        return [tracking.tree.topLevelItem(i).text(0) for i in range(tracking.tree.topLevelItemCount())]

    assert tops() == ["SAT（1）", "Verification（1）", "Test case（1）"]
    qh.select_combo(tracking.group_combo, "status")
    assert tops() == ["Open（2）", "Monitoring（1）"]


# ---------------------------------------------------------------- 點欄位的標題排序

def _names(tracking):
    tree = tracking.tree
    return [tree.topLevelItem(i).text(3) for i in range(tree.topLevelItemCount())]


def test_sat_columns_sort_by_what_they_mean(tab, Session):
    with session_scope(Session) as s:
        made = {}
        for title, tool, now in (("Case 10", "T02", "2026-12-01T01:00:00Z"), ("case 2", "T01", "2026-12-02T01:00:00Z"),
                                 ("Case 1", "T01", "2026-12-03T01:00:00Z"), ("Case 3", "T02", "2026-12-04T01:00:00Z")):
            made[title] = service.create_test(s, tool_id=tool, category_id=QUAL, title=title,
                                              opened_at="2026-11-30T00:00:00Z", now=now).id
        for title, result, now in (("Case 10", "NA", "2026-12-05T00:00:00Z"), ("case 2", "Fail", "2026-12-06T00:00:00Z"),
                                   ("Case 1", "Pass", "2026-12-07T00:00:00Z")):
            service.change_status(s, made[title], "Closed", result=result, changed_at=now, now=now)
    tracking, header = tab.tracking, tab.tracking.tree.header()
    qh.select_combo(tracking.view_combo, "all")
    qh.select_combo(tracking.group_combo, "")
    assert _names(tracking) == ["Case 1", "case 2", "Case 10", "Case 3"]          # 預設：最近改過的在前
    assert sorted(tracking.sorter.name_at) == list(range(len(tracking.headers)))

    header.sectionClicked.emit(5)                             # 結果：Pass → Fail → NA，還沒有結果的排最後
    assert _names(tracking) == ["Case 1", "case 2", "Case 10", "Case 3"]
    assert tracking.sort_label.text() == "排序：結果 升序"
    header.sectionClicked.emit(5)
    assert _names(tracking) == ["Case 10", "case 2", "Case 1", "Case 3"]
    header.sectionClicked.emit(3)                             # 測試名稱：不分大小寫，2 在 10 前面
    assert _names(tracking) == ["Case 1", "case 2", "Case 3", "Case 10"]
    header.sectionClicked.emit(4)                             # 狀態：Open 在 Closed 前面
    assert _names(tracking) == ["Case 3", "Case 1", "case 2", "Case 10"]
    header.sectionClicked.emit(1)                             # 機台：同一台裡面最近改過的在前
    assert _names(tracking) == ["Case 1", "case 2", "Case 10", "Case 3"]
    header.sectionClicked.emit(11)                            # Issue：都沒有連結
    assert _names(tracking) == ["Case 1", "case 2", "Case 10", "Case 3"]
