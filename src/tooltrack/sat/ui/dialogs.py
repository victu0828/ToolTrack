"""測試的對話框：新增／編輯、從範本批次新增、更新狀態（含結果）。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QWidget,
)

from ...core import qt_helpers as qh
from ...core import services as core
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.statuses import CLOSED
from ...core.workflow_widgets import StatusDialog
from .. import service
from ..models import RESULTS


def _load_choices(Session, keep_category: Optional[int] = None) -> tuple[list, list, dict]:  # noqa: ANN001
    """(機台選項, 大分類選項, {大分類 id: [(範本 id, 名稱, 描述)]})。停用的大分類與範本不列出。"""
    with session_scope(Session) as s:
        tools = [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
        categories = [(c.id, c.name) for c in service.list_categories(s)
                      if c.is_active or c.id == keep_category]
        templates: dict[int, list] = {}
        for template in service.list_templates(s, active_only=True):
            templates.setdefault(template.category_id, []).append(
                (template.id, template.name, template.description or ""))
    return tools, categories, templates


class TestDialog(qh.FormDialog):
    """新增或編輯一筆測試。test 為 None 代表新增。

    選了範本會自動帶入測試名稱與描述，之後仍可自己改；選「自訂」就完全自己寫。
    """

    __test__ = False     # 類別名稱以 Test 開頭，告訴 pytest 這不是測試

    def __init__(self, cfg: AppConfig, Session, test: Optional[dict] = None,  # noqa: ANN001
                 preset: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯測試") if test else tr("新增測試"), parent)
        self.is_new = test is None
        data = test or preset or {}
        tools, categories, self._templates = _load_choices(Session, data.get("category_id"))
        self._filled = ("", "")      # 上一次由範本帶入的（名稱, 描述），用來判斷使用者有沒有自己改過

        self.tool = QComboBox()
        self.category = QComboBox()
        self.template = QComboBox()
        self.title_edit = QLineEdit()
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(tr("這個測試要做什麼、條件、判定標準"))
        self.next_action = QLineEdit()
        self.opened = qh.DateTimeField(cfg.timezone)

        qh.fill_combo(self.tool, tools, data.get("tool_id"))
        qh.fill_combo(self.category, categories, data.get("category_id"))
        self.title_edit.setText(data.get("title", ""))
        self.description.setPlainText(data.get("description", ""))
        self.next_action.setText(data.get("next_action", ""))
        self._load_templates(data.get("template_id"))

        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("大分類"), self.category)
        self.form.addRow(tr("範本"), self.template)
        self.form.addRow(tr("測試名稱"), self.title_edit)
        self.form.addRow(tr("要做什麼"), self.description)
        self.form.addRow(tr("下一步"), self.next_action)
        self.form.addRow(tr("開立時間"), self.opened)
        hints = []
        if not self.is_new:
            self.opened.set_value(data.get("created_at"))
            hints.append(tr("狀態與結果請用「更新狀態／結果」修改，才會留下紀錄。"))
        if not tools:
            hints.append(tr("還沒有機台，請先到「設定」新增機台。"))
        if not categories:
            hints.append(tr("還沒有大分類，請先到「設定」的測試大分類新增。"))
        if hints:
            self.form.addRow("", QLabel("\n".join(hints)))

        self.category.currentIndexChanged.connect(lambda _index: self._load_templates(None))
        self.template.currentIndexChanged.connect(self._apply_template)
        self.resize(640, 480)

    def _load_templates(self, current: Optional[int]) -> None:
        options = self._templates.get(self.category.currentData(), [])
        qh.fill_combo(self.template, [(None, tr("（自訂，自己寫）"))] + [(tid, name) for tid, name, _d in options],
                      current)

    def _apply_template(self) -> None:
        """選了範本：名稱與描述還是空的，或仍是上一個範本帶入的內容時，才會覆寫。"""
        options = {tid: (name, text) for tid, name, text in self._templates.get(self.category.currentData(), [])}
        chosen = options.get(self.template.currentData())
        if chosen is None:
            return
        if self.title_edit.text().strip() in ("", self._filled[0]):
            self.title_edit.setText(chosen[0])
        if self.description.toPlainText().strip() in ("", self._filled[1]):
            self.description.setPlainText(chosen[1])
        self._filled = chosen

    def values(self) -> dict:
        data = {
            "tool_id": self.tool.currentData() or "",
            "category_id": self.category.currentData(),
            "template_id": self.template.currentData(),
            "title": self.title_edit.text(),
            "description": self.description.toPlainText(),
            "next_action": self.next_action.text(),
        }
        data["opened_at"] = self.opened.value()
        return data


class BatchDialog(qh.FormDialog):
    """從範本批次新增：選機台與大分類，勾選的每個範本各開成一筆測試。"""

    def __init__(self, cfg: AppConfig, Session, preset: Optional[dict] = None,  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        super().__init__(tr("從範本批次新增"), parent)
        data = preset or {}
        tools, categories, self._templates = _load_choices(Session)

        self.tool = QComboBox()
        self.category = QComboBox()
        self.list = QListWidget()
        self.opened = qh.DateTimeField(cfg.timezone)
        self.empty_hint = QLabel(tr("這個大分類還沒有範本，請先到「設定」的測試範本新增。"))
        self.empty_hint.setWordWrap(True)
        qh.fill_combo(self.tool, tools, data.get("tool_id"))
        qh.fill_combo(self.category, categories, data.get("category_id"))

        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("大分類"), self.category)
        self.form.addRow(tr("範本"), self.list)
        self.form.addRow("", self.empty_hint)
        self.form.addRow(tr("開立時間"), self.opened)
        self.category.currentIndexChanged.connect(self._load_templates)
        self._load_templates()
        self.resize(560, 480)

    def _load_templates(self) -> None:
        options = self._templates.get(self.category.currentData(), [])
        self.list.clear()
        for template_id, name, text in options:
            entry = QListWidgetItem(name)
            entry.setData(qh.ID_ROLE, template_id)
            entry.setToolTip(text)
            entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            entry.setCheckState(Qt.CheckState.Checked)      # 預設全選，不要的自己取消
            self.list.addItem(entry)
        self.empty_hint.setVisible(not options)

    def values(self) -> dict:
        checked = [self.list.item(i).data(qh.ID_ROLE) for i in range(self.list.count())
                   if self.list.item(i).checkState() == Qt.CheckState.Checked]
        return {"tool_id": self.tool.currentData() or "", "category_id": self.category.currentData(),
                "template_ids": checked, "opened_at": self.opened.value()}


class TestStatusDialog(StatusDialog):
    """更新狀態、補充進度、填結果。比 issue 的多了「結果」與「結果說明」。"""

    __test__ = False

    def title_text(self) -> str:
        return tr("更新狀態／結果")

    def add_extra_rows(self) -> None:
        self.result_combo = QComboBox()   # 不能叫 result：會蓋掉對話框自己的 result()
        qh.fill_combo(self.result_combo, [("", tr("（未填）"))] + [(name, name) for name in RESULTS],
                      self.item.get("result", ""))
        self.result_note_edit = QLineEdit(self.item.get("result_note", ""))
        self.result_note_edit.setPlaceholderText(tr("量測值或結論，可不填"))
        self.form.addRow(tr("結果"), self.result_combo)
        self.form.addRow(tr("結果說明"), self.result_note_edit)
        self.result_combo.currentIndexChanged.connect(lambda _index: self._sync())

    def extra_hints(self) -> list[str]:
        if self.status.currentData() == CLOSED and not self.result_combo.currentData():
            return [tr("關閉測試前請先填寫結果。")]
        return []

    def values(self) -> dict:
        data = super().values()
        data["result"] = self.result_combo.currentData()
        data["result_note"] = self.result_note_edit.text()
        return data
