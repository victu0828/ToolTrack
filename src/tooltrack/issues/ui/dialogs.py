"""Issue 的對話框。

新增／編輯是 issue 自己的；改狀態與修改紀錄用共用核心的（與測試相同）。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QPlainTextEdit, QWidget

from ...core import qt_helpers as qh
from ...core import services as core
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.workflow_widgets import LogEditDialog, StatusDialog  # noqa: F401
from .. import service


class IssueDialog(qh.FormDialog):
    """新增或編輯 issue 的基本資料。issue 為 None 代表新增。"""

    def __init__(self, cfg: AppConfig, Session, issue: Optional[dict] = None,  # noqa: ANN001
                 preset: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯 Issue") if issue else tr("新增 Issue"), parent)
        self.is_new = issue is None
        data = issue or preset or {}

        self.tool = QComboBox()
        self.submodule = QComboBox()
        self.submodule.setEditable(True)
        self.category = QComboBox()
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(tr("發生了什麼事、錯誤訊息、發生條件"))
        self.next_action = QLineEdit()
        self.opened = qh.DateTimeField(cfg.timezone)

        with session_scope(Session) as s:
            tools = [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
            categories = sorted(core.category_paths(s).items(), key=lambda pair: pair[1])
            submodules = service.list_submodules(s)
        qh.fill_combo(self.tool, tools, data.get("tool_id"))
        qh.fill_combo(self.category, [(None, tr("（未分類）"))] + categories, data.get("category_id"))
        self.submodule.addItems([""] + submodules)
        self.submodule.setCurrentText(data.get("submodule", ""))
        self.description.setPlainText(data.get("description", ""))
        self.next_action.setText(data.get("next_action", ""))

        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("子模組"), self.submodule)
        self.form.addRow(tr("分類"), self.category)
        self.form.addRow(tr("問題描述"), self.description)
        self.form.addRow(tr("下一步"), self.next_action)
        self.form.addRow(tr("開立時間"), self.opened)
        if not self.is_new:
            self.opened.set_value(data.get("created_at"))
            hint = QLabel(tr("狀態與 Pending 原因請用「更新狀態／進度」修改，才會留下紀錄。"))
            hint.setWordWrap(True)
            self.form.addRow("", hint)
        if not tools:
            self.form.addRow("", QLabel(tr("還沒有機台，請先到「設定」新增機台。")))
        self.resize(620, 420)

    def values(self) -> dict:
        return {
            "tool_id": self.tool.currentData() or "",
            "submodule": self.submodule.currentText(),
            "category_id": self.category.currentData(),
            "description": self.description.toPlainText(),
            "next_action": self.next_action.text(),
            "opened_at": self.opened.value(),
        }
