"""單一 issue 的詳細頁：時間軸、各狀態持續時間、完整紀錄。"""

from __future__ import annotations

from ...core.i18n import tr
from ...core.workflow_widgets import DetailPanel, pending_label, stats_lines  # noqa: F401
from .. import service


class IssueDetail(DetailPanel):
    key = "issues"

    def load(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.issue_detail(s, item_id)

    def placeholder(self) -> str:
        return tr("請從左邊選一筆 issue")

    def meta_lines(self, item: dict) -> list[str]:
        lines = [item["description"]]
        where = " / ".join(x for x in (item["submodule"], item["category"]) if x)
        if where:
            lines.append(tr("位置：") + where)
        if item["next_action"]:
            lines.append(tr("下一步：") + item["next_action"])
        return lines

    def save_log(self, s, log_id: int, values: dict) -> None:  # noqa: ANN001
        service.edit_log(s, log_id, **values)

    def remove_log(self, s, log_id: int) -> None:  # noqa: ANN001
        service.delete_log(s, log_id)

    show_issue = DetailPanel.show_item
