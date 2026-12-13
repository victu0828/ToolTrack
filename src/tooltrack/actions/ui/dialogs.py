"""Actions 的對話框：新增／編輯一筆、一次貼多行。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QCheckBox, QComboBox, QCompleter, QLabel, QLineEdit, QPlainTextEdit, QWidget

from ...core import qt_helpers as qh
from ...core import services as core
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from .. import service


class _ActionForm(qh.FormDialog):
    """兩個對話框共用的欄位：機台、分類、負責人、期限、自訂欄位。"""

    def __init__(self, title: str, cfg: AppConfig, Session, data: dict, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(title, parent)
        self.cfg = cfg
        values = data.get("values") or {}
        with session_scope(Session) as s:
            tools = [t.tool_id for t in core.list_tools(s)]
            categories = [(c.id, c.name) for c in service.list_categories(s)
                          if c.is_active or c.id == data.get("category_id")]
            # 停用的欄位只在這筆已經有填內容時才出現，不然就看不到也改不了
            self._fields = [(f.id, f.name) for f in service.list_fields(s) if f.is_active or values.get(f.id)]
            owners = service.list_owners(s)

        self.tool = qh.ToolPicker()
        self.tool.set_tools(tools, data.get("tool_id") or None)
        self.category = QComboBox()
        qh.fill_combo(self.category, [(None, tr("（未分類）"))] + categories, data.get("category_id"))
        self.owner = QLineEdit(data.get("owner", ""))
        self.owner.setCompleter(QCompleter(owners, self.owner))
        self.due = qh.DateField(optional=True)
        self.due.set_value(data.get("due_date") or None)
        self.custom: dict[int, QLineEdit] = {field_id: QLineEdit(values.get(field_id, ""))
                                             for field_id, _name in self._fields}

    def add_common_rows(self) -> None:
        self.form.addRow(tr("負責人"), self.owner)
        self.form.addRow(tr("期限"), self.due)
        for field_id, name in self._fields:
            self.form.addRow(name, self.custom[field_id])

    def common_values(self) -> dict:
        return {"tool_id": self.tool.value(), "category_id": self.category.currentData(),
                "owner": self.owner.text(), "due_date": self.due.value(),
                "values": {field_id: edit.text() for field_id, edit in self.custom.items()}}


class ActionDialog(_ActionForm):
    """新增或編輯一筆 action。action 為 None 代表新增；編輯時每個欄位都可以改，包含是否完成與時間。"""

    def __init__(self, cfg: AppConfig, Session, action: Optional[dict] = None,  # noqa: ANN001
                 preset: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯 Action") if action else tr("新增 Action"), cfg, Session,
                         action or preset or {}, parent)
        self.is_new = action is None
        data = action or preset or {}
        self.content = QPlainTextEdit(data.get("content", ""))
        self.content.setPlaceholderText(tr("要做什麼，自己寫"))
        self.content.setTabChangesFocus(True)
        self.done_check = QCheckBox(tr("已完成"))
        self.done_at = qh.DateTimeField(cfg.timezone)
        self.created = qh.DateTimeField(cfg.timezone)

        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("分類"), self.category)
        self.form.addRow(tr("內容"), self.content)
        self.add_common_rows()
        if not self.is_new:
            self.done_check.setChecked(bool(action["done"]))
            if action["done_at"]:
                self.done_at.set_value(action["done_at"])
            self.created.set_value(action["created_at"])
            self.done_at.setEnabled(self.done_check.isChecked())
            self.done_check.toggled.connect(self.done_at.setEnabled)
            self.form.addRow(tr("完成"), self.done_check)
            self.form.addRow(tr("完成時間"), self.done_at)
            self.form.addRow(tr("建立時間"), self.created)
        self.resize(620, 460 + 34 * len(self._fields))
        self.content.setFocus()

    def values(self) -> dict:
        result = {"content": self.content.toPlainText(), **self.common_values()}
        if not self.is_new:
            result.update(done=self.done_check.isChecked(), created_at=self.created.value(),
                          done_at=self.done_at.value() if self.done_check.isChecked() else None)
        return result


class BatchDialog(_ActionForm):
    """一次貼多行：每一行變成一筆 action，機台、分類、負責人、期限都相同。"""

    def __init__(self, cfg: AppConfig, Session, preset: Optional[dict] = None,  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        super().__init__(tr("貼上多行，一次新增多筆 Action"), cfg, Session, preset or {}, parent)
        self.text = QPlainTextEdit((preset or {}).get("text", ""))
        self.text.setPlaceholderText(tr("一行一筆，直接從 Excel、郵件或筆記貼上"))
        self.count = QLabel()
        hint = QLabel(tr("空行會略過；行首的「-」「•」「1.」這類符號會自動拿掉。"))
        hint.setWordWrap(True)
        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("分類"), self.category)
        self.form.addRow(tr("內容"), self.text)
        self.form.addRow("", self.count)
        self.form.addRow("", hint)
        self.add_common_rows()
        self.text.textChanged.connect(self._show_count)
        self._show_count()
        self.resize(660, 520 + 34 * len(self._fields))
        self.text.setFocus()

    def lines(self) -> list[str]:
        return service.split_lines(self.text.toPlainText())

    def _show_count(self) -> None:
        self.count.setText(tr("會新增 {n} 筆").format(n=len(self.lines())))

    def values(self) -> dict:
        return {"text": self.text.toPlainText(), **self.common_values()}
