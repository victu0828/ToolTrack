"""Issue 的時間統計。表格與匯出等共用的部分在 core/workflow_views.py。"""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox

from ...core import qt_helpers as qh
from ...core import services as core
from ...core import timeutil
from ...core.i18n import tr
from ...core.workflow_views import StatsViewBase
from ...core.workflow_widgets import metric_labels  # noqa: F401
from .. import service


class StatsView(StatsViewBase):
    key = "issues"
    export_name = "issue_stats.xlsx"

    def extra_filters(self) -> list[tuple]:
        self.category_combo = QComboBox()
        self.submodule_combo = QComboBox()
        return [(tr("分類"), self.category_combo), (tr("子模組"), self.submodule_combo)]

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        categories = sorted(core.category_paths(s).items(), key=lambda pair: pair[1])
        submodules = [(name, name) for name in service.list_submodules(s)]
        qh.fill_combo(self.category_combo, [(None, tr("全部分類"))] + categories, self.category_combo.currentData())
        qh.fill_combo(self.submodule_combo, [(None, tr("全部子模組"))] + submodules,
                      self.submodule_combo.currentData())

    def count_header(self) -> str:
        return tr("Issue 數")

    def aggregate(self, s, tool_id, date_from, date_to) -> dict:  # noqa: ANN001
        return service.aggregate_stats(
            s, tool_id=tool_id, category_id=self.category_combo.currentData(),
            submodule=self.submodule_combo.currentData(), date_from=date_from, date_to=date_to)

    def summary_text(self, result: dict) -> str:
        return tr("共 {n} 筆 issue（不含 Cancelled），重開次數合計 {r}。"
                  "尚未結束的 issue 以現在時間計算。").format(n=result["count"], r=result["reopen_total"])

    def detail_items(self, result: dict) -> list[dict]:
        return result["per_issue"]

    def detail_headers(self) -> list[str]:
        return [tr("編號"), tr("機台"), tr("分類"), tr("子模組"), tr("狀態"), tr("開立時間")]

    def detail_cells(self, item: dict) -> list:
        return [item["id"], item["tool_id"], item["category"], item["submodule"], item["status"],
                timeutil.format_local(item["created_at"], self.cfg.timezone)]
