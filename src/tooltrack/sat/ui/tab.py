"""SAT 分頁：測試的追蹤清單與時間統計，操作方式與 Issues 分頁相同。

清單、分組、詳細頁、統計表格等共用的部分在 core/workflow_views.py，
這裡只有測試自己的欄位、篩選條件與對話框。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ...core import qt_helpers as qh
from ...core import sorting, timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.statuses import STATUSES
from ...core.workflow_views import StatsViewBase, TrackingViewBase
from ...core.workflow_widgets import DetailPanel
from .. import service
from ..models import RESULTS
from .dialogs import BatchDialog, TestDialog, TestStatusDialog


def _category_choices(s) -> list[tuple]:  # noqa: ANN001
    return [(None, tr("全部大分類"))] + [(c.id, c.name) for c in service.list_categories(s)]


class TestDetail(DetailPanel):
    __test__ = False
    key = "sat"

    def load(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.get_detail(s, item_id)

    def placeholder(self) -> str:
        return tr("請從左邊選一筆測試")

    def headline(self, item: dict) -> str:
        return f"#{item['id']}  {item['tool_id']}  {item['title']}"

    def meta_lines(self, item: dict) -> list[str]:
        lines = [tr("大分類：") + item["category"]]
        result = item["result"] or tr("（未填）")
        if item["result_note"]:
            result += tr("（") + item["result_note"] + tr("）")
        lines.append(tr("結果：") + result)
        if item["description"]:
            lines.append(item["description"])
        if item["next_action"]:
            lines.append(tr("下一步：") + item["next_action"])
        if item["issue_id"]:
            lines.append(tr("已連結 Issue #{n}").format(n=item["issue_id"]))
        return lines

    def save_log(self, s, log_id: int, values: dict) -> None:  # noqa: ANN001
        service.edit_log(s, log_id, **values)

    def remove_log(self, s, log_id: int) -> None:  # noqa: ANN001
        service.delete_log(s, log_id)

    def delete_hint(self) -> str:
        return tr("測試的結果不會跟著改變，需要的話請再用「更新狀態／結果」修改。")


class TestTracking(TrackingViewBase):
    __test__ = False
    key = "sat"
    weights = [1.4, 1.4, 1.7, 2.6, 1.6, 1.1, 1.9, 1.3, 3, 1.7, 1.7, 1]
    export_name = "tests.xlsx"
    default_group = {"open": "category", "pending": "pending_reason", "stale": "", "all": ""}

    def __init__(self, cfg: AppConfig, Session, issue_api=None, parent: Optional[QWidget] = None):  # noqa: ANN001
        self.issue_api = issue_api
        super().__init__(cfg, Session, parent)

    # ------------------------------------------------------------ 畫面組成

    def column_headers(self) -> list[str]:
        return [tr("編號"), tr("機台"), tr("大分類"), tr("測試名稱"), tr("狀態"), tr("結果"),
                tr("Pending 原因"), tr("對象"), tr("要做什麼"), tr("開立時間"), tr("最後紀錄"), "Issue"]

    def sort_getters(self) -> list:
        by, text = sorting.by, sorting.text
        return [by("id"), text("tool_id"), text("category"), text("title"), sorting.ranked("status", STATUSES),
                sorting.ranked("result", RESULTS), text("pending_reason"), text("party"), text("description"),
                by("created_at"), by("last_changed_at"), by("issue_id")]

    def group_choices(self) -> list[tuple]:
        return [("category", tr("依大分類")), ("tool_id", tr("依機台")), ("status", tr("依狀態")),
                ("result", tr("依結果")), ("pending_reason", tr("依 Pending 原因"))]

    def extra_filters(self) -> list[tuple]:
        self.category_combo = QComboBox()
        self.result_combo = QComboBox()
        qh.fill_combo(self.result_combo, [(None, tr("全部結果"))] + [(name, name) for name in RESULTS]
                      + [(service.NO_RESULT, tr("（未填）"))])
        return [(tr("大分類"), self.category_combo), (tr("結果"), self.result_combo)]

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        qh.fill_combo(self.category_combo, _category_choices(s), self.category_combo.currentData())

    def buttons_after_new(self) -> list[QPushButton]:
        self.batch_button = QPushButton(tr("從範本批次新增"))
        self.batch_button.clicked.connect(self.new_batch)
        return [self.batch_button]

    def extra_buttons(self) -> list[QPushButton]:
        self.issue_button = QPushButton(tr("為這筆測試開 Issue"))
        self.issue_button.clicked.connect(self.open_issue)
        return [self.issue_button]

    def new_label(self) -> str:
        return tr("新增測試")

    def status_label(self) -> str:
        return tr("更新狀態／結果")

    def select_hint(self) -> str:
        return tr("請先選一筆測試")

    def delete_label(self) -> str:
        return tr("刪除測試")

    def item_title(self, row: dict) -> str:
        return f"{row['tool_id']}　{row['title']}"

    def delete_usage(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_usage(s, item_id)

    def delete_item(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_test(s, item_id)

    def make_detail(self) -> TestDetail:
        return TestDetail(self.cfg, self.Session)

    def status_dialog(self, row: dict) -> TestStatusDialog:
        return TestStatusDialog(self.cfg, self.Session, row, row["last_changed_at"], self)

    # ------------------------------------------------------------ 清單

    def sort_groups(self, group_key: str, names: list[str]) -> list[str]:
        """大分類照設定頁的排序，結果照 Pass / Fail / NA，其餘同共用的規則。"""
        if group_key == "category":
            order = [self.category_combo.itemText(i) for i in range(self.category_combo.count())]
        elif group_key == "result":
            order = list(RESULTS)
        else:
            return super().sort_groups(group_key, names)
        rank = {name: index for index, name in enumerate(order)}
        return sorted(names, key=lambda name: rank.get(name, len(rank)))

    def query(self, s) -> list[dict]:  # noqa: ANN001
        return service.list_tests(
            s, view=self.view_combo.currentData(), status=self.status_combo.currentData(),
            tool_id=self.tool_combo.currentData(), category_id=self.category_combo.currentData(),
            result=self.result_combo.currentData(), keyword=self.keyword.text(),
            stale_days=self.cfg.stale_days)

    def row_texts(self, row: dict, short: bool = True) -> list[str]:
        tz, when = self.cfg.timezone, self.when(short)
        result = row["result"]
        if not short and row["result_note"]:
            result += tr("（") + row["result_note"] + tr("）")
        return [f"#{row['id']}", row["tool_id"], row["category"], row["title"], row["status"], result,
                row["pending_reason"], row["party"], " ".join(row["description"].split()),
                when(row["created_at"], tz), when(row["last_changed_at"], tz),
                f"#{row['issue_id']}" if row["issue_id"] else ""]

    def apply_status(self, s, item_id: int, values: dict) -> None:  # noqa: ANN001
        service.change_status(s, item_id, values.pop("new_status"), **values)

    # ------------------------------------------------------------ 動作

    def _preset(self) -> dict:
        return {"tool_id": self.tool_combo.currentData(), "category_id": self.category_combo.currentData()}

    def new_item(self) -> Optional[int]:
        dialog = TestDialog(self.cfg, self.Session, preset=self._preset(), parent=self)
        dialog.on_submit = self._create
        if not qh.run_dialog(dialog):
            return None
        self.show_created(dialog.result_value)
        return dialog.result_value

    def _create(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_test(s, **values).id

    def new_batch(self) -> list[int]:
        dialog = BatchDialog(self.cfg, self.Session, preset=self._preset(), parent=self)
        dialog.on_submit = self._create_batch
        if not qh.run_dialog(dialog):
            return []
        created = dialog.result_value
        self.show_created(created[0])
        qh.info(self, tr("已新增 {n} 筆測試。").format(n=len(created)))
        return created

    def _create_batch(self, values: dict) -> list[int]:
        with session_scope(self.Session) as s:
            return [test.id for test in service.create_from_templates(s, **values)]

    def edit_item(self) -> None:
        row = self.current_row()
        if row is None:
            return
        dialog = TestDialog(self.cfg, self.Session, test=row, parent=self)
        dialog.on_submit = lambda values: self._update(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.changed.emit()

    def _update(self, test_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_test(s, test_id, **values)

    def open_issue(self) -> None:
        """為選取的測試開一筆 issue 並連結。實際的開立動作交給 Issue 模組。"""
        row = self.current_row()
        if row is None or self.issue_api is None:
            return
        if row["issue_id"]:
            qh.info(self, tr("這筆測試已經連結 Issue #{n}").format(n=row["issue_id"]))
            return
        parts = [f"[{row['category']}] {row['title']}"]
        if row["result"]:
            parts.append(tr("結果：") + row["result"] + (f" {row['result_note']}" if row["result_note"] else ""))
        issue_id = self.issue_api.create_issue(row["tool_id"], "\n".join(parts))
        if issue_id:
            with session_scope(self.Session) as s:
                service.link_issue(s, row["id"], issue_id)
            self.refresh()


class TestStats(StatsViewBase):
    __test__ = False
    key = "sat"
    export_name = "test_stats.xlsx"

    def extra_filters(self) -> list[tuple]:
        self.category_combo = QComboBox()
        return [(tr("大分類"), self.category_combo)]

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        qh.fill_combo(self.category_combo, _category_choices(s), self.category_combo.currentData())

    def count_header(self) -> str:
        return tr("測試數")

    def aggregate(self, s, tool_id, date_from, date_to) -> dict:  # noqa: ANN001
        return service.aggregate_stats(s, tool_id=tool_id, category_id=self.category_combo.currentData(),
                                       date_from=date_from, date_to=date_to)

    def summary_text(self, result: dict) -> str:
        counts = result["results"]
        return tr("共 {n} 筆測試（不含 Cancelled）：Pass {p}、Fail {f}、NA {na}、未填 {none}。"
                  "重開次數合計 {r}。尚未結束的測試以現在時間計算。").format(
                      n=result["count"], p=counts["Pass"], f=counts["Fail"], na=counts["NA"],
                      none=counts[""], r=result["reopen_total"])

    def detail_items(self, result: dict) -> list[dict]:
        return result["per_test"]

    def detail_headers(self) -> list[str]:
        return [tr("編號"), tr("機台"), tr("大分類"), tr("測試名稱"), tr("狀態"), tr("結果"), tr("開立時間")]

    def detail_cells(self, item: dict) -> list:
        return [item["id"], item["tool_id"], item["category"], item["title"], item["status"], item["result"],
                timeutil.format_local(item["created_at"], self.cfg.timezone)]


class SatTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, issue_api=None, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.tracking = TestTracking(cfg, Session, issue_api)
        self.stats = TestStats(cfg, Session)
        self.pages = QTabWidget()
        self.pages.addTab(self.tracking, tr("追蹤"))
        self.pages.addTab(self.stats, tr("時間統計"))
        self.pages.currentChanged.connect(lambda _index: self.refresh())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)

    def refresh(self) -> None:
        self.pages.currentWidget().refresh()
