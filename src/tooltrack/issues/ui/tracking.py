"""Issue 的追蹤清單。清單、分組、詳細頁等共用的部分在 core/workflow_views.py。"""

from __future__ import annotations

from typing import Optional

from ...core import qt_helpers as qh
from ...core import sorting
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.statuses import STATUSES
from ...core.workflow_views import TrackingViewBase
from .. import service
from .detail import IssueDetail
from .dialogs import IssueDialog


class TrackingView(TrackingViewBase):
    key = "issues"
    weights = [1.5, 1.5, 1.7, 2.2, 1.3, 1.2, 2, 3.4, 1.9, 1.9, 1.9]
    export_name = "issues.xlsx"

    def column_headers(self) -> list[str]:
        return [tr("編號"), tr("機台"), tr("狀態"), tr("Pending 原因"), tr("對象"), tr("子模組"),
                tr("分類"), tr("問題描述"), tr("下一步"), tr("開立時間"), tr("最後紀錄")]

    def sort_getters(self) -> list:
        by, text = sorting.by, sorting.text
        return [by("id"), text("tool_id"), sorting.ranked("status", STATUSES), text("pending_reason"),
                text("party"), text("submodule"), text("category"), text("description"), text("next_action"),
                by("created_at"), by("last_changed_at")]

    def group_choices(self) -> list[tuple]:
        return [("tool_id", tr("依機台")), ("status", tr("依狀態")), ("pending_reason", tr("依 Pending 原因"))]

    def new_label(self) -> str:
        return tr("新增 Issue")

    def select_hint(self) -> str:
        return tr("請先選一筆 issue")

    def delete_label(self) -> str:
        return tr("刪除 Issue")

    def item_title(self, row: dict) -> str:
        return f"{row['tool_id']}　{row['description']}"

    def delete_usage(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_usage(s, item_id)

    def delete_item(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_issue(s, item_id)

    def make_detail(self) -> IssueDetail:
        return IssueDetail(self.cfg, self.Session)

    def query(self, s) -> list[dict]:  # noqa: ANN001
        return service.issue_rows(
            s, view=self.view_combo.currentData(), status=self.status_combo.currentData(),
            tool_id=self.tool_combo.currentData(), keyword=self.keyword.text(),
            stale_days=self.cfg.stale_days)

    def row_texts(self, row: dict, short: bool = True) -> list[str]:
        tz, when = self.cfg.timezone, self.when(short)
        return [f"#{row['id']}", row["tool_id"], row["status"], row["pending_reason"], row["party"],
                row["submodule"], row["category"], " ".join(row["description"].split()), row["next_action"],
                when(row["created_at"], tz), when(row["last_changed_at"], tz)]

    def apply_status(self, s, item_id: int, values: dict) -> None:  # noqa: ANN001
        service.change_status(s, item_id, values.pop("new_status"), **values)

    # ------------------------------------------------------------ 新增與編輯

    def new_issue(self, tool_id: Optional[str] = None, description: str = "") -> Optional[int]:
        """開新 issue。其他模組（Run 貨、SAT）也經由這裡開。回傳新 issue 的編號。"""
        preset = {"tool_id": tool_id or self.tool_combo.currentData(), "description": description}
        dialog = IssueDialog(self.cfg, self.Session, preset=preset, parent=self)
        dialog.on_submit = self._create
        if not qh.run_dialog(dialog):
            return None
        self.show_created(dialog.result_value)
        return dialog.result_value

    def _create(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_issue(s, **values).id

    def edit_issue(self) -> None:
        row = self.current_row()
        if row is None:
            return
        dialog = IssueDialog(self.cfg, self.Session, issue=row, parent=self)
        dialog.on_submit = lambda values: self._update(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.changed.emit()

    def _update(self, issue_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_issue(s, issue_id, **values)

    # 共用的畫面用 item 這個說法，這裡保留 issue 的名稱
    new_item = new_issue
    edit_item = edit_issue
    select_issue = TrackingViewBase.select_item
    current_issue_id = TrackingViewBase.current_item_id
