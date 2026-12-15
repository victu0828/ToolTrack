"""Actions 分頁：待辦事項清單。

最上面一列是快速新增：機台只要打號碼（3 → PRB-03），打完內容按 Enter 就是一筆。
清單的欄位除了固定的幾欄，還有使用者在設定頁自己定義的欄位。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QVBoxLayout, QWidget,
)

from ...core import qt_helpers as qh
from ...core import services as core
from ...core import sorting, timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from .. import service
from .dialogs import ActionDialog, BatchDialog

DONE_MARK, OPEN_MARK = "☑", "☐"
OVERDUE_COLOR, DONE_COLOR = "#C00000", "#808080"


class ActionsTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.rows: list[dict] = []
        self.fields: list[tuple[int, str]] = []          # 目前顯示的自訂欄位 [(id, 名稱)]
        self._columns: Optional[tuple] = None

        # ---- 快速新增
        self.quick_tool = qh.ToolPicker()
        self.quick_category = QComboBox()
        self.quick_content = QLineEdit()
        self.quick_content.setPlaceholderText(tr("要做什麼？打完按 Enter 就新增一筆"))
        self.quick_add = QPushButton(tr("新增"))
        quick = QGroupBox(tr("快速新增"))
        quick_layout = QHBoxLayout(quick)
        for label, widget, stretch in ((tr("機台"), self.quick_tool, 2), (tr("分類"), self.quick_category, 2),
                                       (tr("內容"), self.quick_content, 9)):
            quick_layout.addWidget(QLabel(label))
            quick_layout.addWidget(widget, stretch)
        quick_layout.addWidget(self.quick_add)

        # ---- 篩選
        self.view_combo = QComboBox()
        qh.fill_combo(self.view_combo, [(service.VIEW_OPEN, tr("未完成")), (service.VIEW_DONE, tr("已完成")),
                                        (service.VIEW_ALL, tr("全部"))], service.VIEW_OPEN)
        self.tool_combo = QComboBox()
        self.category_combo = QComboBox()
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(tr("搜尋內容、負責人或自訂欄位"))
        self.keyword.setClearButtonEnabled(True)
        self.count_label = QLabel()
        filters = QHBoxLayout()
        for label, widget in ((tr("顯示"), self.view_combo), (tr("機台"), self.tool_combo),
                              (tr("分類"), self.category_combo)):
            filters.addWidget(QLabel(label))
            filters.addWidget(widget)
        filters.addWidget(self.keyword, 1)
        filters.addWidget(self.count_label)
        self.sort_label = QLabel()
        filters.addWidget(self.sort_label)

        self.new_button = QPushButton(tr("新增 Action…"))
        self.batch_button = QPushButton(tr("貼上多行新增…"))
        self.edit_button = QPushButton(tr("編輯 Action"))
        self.done_button = QPushButton(tr("標記完成"))
        self.delete_button = QPushButton(tr("刪除 Action"))
        self.export_button = QPushButton(tr("匯出"))

        self.table: Optional[QTableWidget] = None        # 在 _build_table 建立，欄位跟著自訂欄位變
        self._table_layout = QVBoxLayout()
        self._table_layout.setContentsMargins(0, 0, 0, 0)

        layout = QVBoxLayout(self)
        layout.addWidget(quick)
        layout.addLayout(filters)
        layout.addLayout(qh.button_row(self.new_button, self.batch_button, self.edit_button, self.done_button,
                                       self.delete_button, self.export_button))
        layout.addLayout(self._table_layout, 1)

        self.quick_tool.lineEdit().returnPressed.connect(self.quick_content.setFocus)
        self.quick_content.returnPressed.connect(self.add_quick)
        self.quick_add.clicked.connect(self.add_quick)
        for combo in (self.view_combo, self.tool_combo, self.category_combo):
            combo.currentIndexChanged.connect(self.refresh)
        self.keyword.textChanged.connect(self.refresh)
        self.new_button.clicked.connect(self.new_action)
        self.batch_button.clicked.connect(self.new_batch)
        self.edit_button.clicked.connect(self.edit_action)
        self.done_button.clicked.connect(self.toggle_done)
        self.delete_button.clicked.connect(self.delete_action)
        self.export_button.clicked.connect(self.export)
        self.refresh()

    # ------------------------------------------------------------ 清單

    def _headers(self) -> list[str]:
        return [tr("完成"), tr("編號"), tr("機台"), tr("分類"), tr("內容"), tr("負責人"), tr("期限"),
                *[name for _id, name in self.fields], tr("建立時間"), tr("完成時間")]

    def _build_table(self) -> None:
        """自訂欄位有增減或改名時，換一張欄位對得上的表格。欄寬依欄位組合各自記住。"""
        columns = tuple(self.fields)
        if columns == self._columns:
            return
        self._columns = columns
        old = self.table
        self.table = QTableWidget()
        key = "actions.list" + "".join(f".{field_id}" for field_id, _name in self.fields)
        qh.setup_table(self.table, self._headers(), [0.6, 0.7, 1.3, 1.3, 5, 1.2, 1.3,
                                                     *[1.3] * len(self.fields), 1.7, 1.7],
                       store=self.cfg.column_widths, key=key)
        self.table.horizontalHeaderItem(0).setToolTip(tr("點這一欄的方格就可以標記完成或取消完成"))
        # 點任何一欄的標題切換排序：最後更動時間 → 升序 → 降序。自訂欄位增減時排法照舊
        by, text = sorting.by, sorting.text
        custom = [sorting.named(f"field:{field_id}",
                                lambda row, field_id=field_id: sorting.natural(row["values"].get(field_id)))
                  for field_id, _name in self.fields]
        self.sorter = qh.HeaderSort(
            self.table.horizontalHeader(),
            sorting.columns([sorting.named("done", lambda row: int(row["done"])),      # 升序：未完成的在前
                             by("id"), text("tool_id"), text("category"), text("content"), text("owner"),
                             by("due_date"), *custom, by("created_at"), by("done_at")]),
            by("updated_at"), self.refresh, self.cfg.sort_orders, "actions.list")
        if old is None:
            self._table_layout.addWidget(self.table)
        else:
            self._table_layout.replaceWidget(old, self.table)
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(self._double_clicked)
        self.table.cellClicked.connect(self._cell_clicked)
        qh.add_context_menu(self.table, self.row_actions)

    def _texts(self, row: dict) -> list:
        tz = self.cfg.timezone
        return [DONE_MARK if row["done"] else OPEN_MARK, f"#{row['id']}", row["tool_id"], row["category"],
                " ".join(row["content"].split()), row["owner"], row["due_date"],
                *[row["values"].get(field_id, "") for field_id, _name in self.fields],
                timeutil.format_local(row["created_at"], tz), timeutil.format_local(row["done_at"], tz)]

    def refresh(self) -> None:
        with session_scope(self.Session) as s:
            tools = [t.tool_id for t in core.list_tools(s)]
            categories = service.list_categories(s)
            self.fields = [(f.id, f.name) for f in service.list_fields(s, active_only=True)]
            qh.fill_combo(self.tool_combo, [(None, tr("全部機台"))] + [(t, t) for t in tools],
                          self.tool_combo.currentData())
            qh.fill_combo(self.category_combo, [(None, tr("全部分類"))] + [(c.id, c.name) for c in categories],
                          self.category_combo.currentData())
            qh.fill_combo(self.quick_category, [(None, tr("（未分類）"))] +
                          [(c.id, c.name) for c in categories if c.is_active], self.quick_category.currentData())
            self.quick_tool.set_tools(tools)
            self.rows = service.action_rows(s, view=self.view_combo.currentData(),
                                            tool_id=self.tool_combo.currentData(),
                                            category_id=self.category_combo.currentData(),
                                            keyword=self.keyword.text(), tz=self.cfg.timezone)
            totals = service.counts(s, tz=self.cfg.timezone)
        self._build_table()
        self.rows = self.sorter.apply(self.rows)
        blocked = self.table.blockSignals(True)
        qh.fill_table(self.table, [self._texts(row) for row in self.rows], ids=[row["id"] for row in self.rows])
        due_column = 6
        for index, row in enumerate(self.rows):
            self.table.item(index, 0).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.item(index, 4).setToolTip(row["content"])           # 多行內容在提示裡完整顯示
            if row["done"]:
                for column in range(self.table.columnCount()):
                    self.table.item(index, column).setForeground(QBrush(QColor(DONE_COLOR)))
            elif row["overdue"]:
                item = self.table.item(index, due_column)
                item.setForeground(QBrush(QColor(OVERDUE_COLOR)))
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setToolTip(tr("已過期限"))
        self.table.blockSignals(blocked)
        self.count_label.setText(tr("顯示 {n} 筆　未完成 {open}　已過期限 {overdue}").format(
            n=len(self.rows), open=totals["open"], overdue=totals["overdue"]))
        self.sort_label.setText(self.sorter.describe())
        self._update_buttons()

    def _row(self, action_id) -> Optional[dict]:  # noqa: ANN001
        return next((row for row in self.rows if row["id"] == action_id), None)

    def current_id(self) -> Optional[int]:
        return qh.selected_id(self.table)

    def _selected(self) -> Optional[dict]:
        row = self._row(self.current_id())
        if row is None:
            qh.info(self, tr("請先選一筆 Action"))
        return row

    def select_action(self, action_id: int) -> None:
        for index, row in enumerate(self.rows):
            if row["id"] == action_id:
                self.table.selectRow(index)

    def _update_buttons(self) -> None:
        row = self._row(self.current_id())
        self.done_button.setText(tr("取消完成") if row and row["done"] else tr("標記完成"))
        for button in (self.edit_button, self.done_button, self.delete_button):
            button.setEnabled(row is not None)

    def row_actions(self) -> list[tuple]:
        new = [(self.new_button.text(), self.new_action), (self.batch_button.text(), self.new_batch)]
        if self._row(self.current_id()) is None:
            return new
        return [(self.done_button.text(), self.toggle_done), (self.edit_button.text(), self.edit_action),
                (self.delete_button.text(), self.delete_action), (None, None), *new]

    def _double_clicked(self, index) -> None:  # noqa: ANN001
        if index.column() != 0:                      # 第一欄留給「點一下就完成」
            self.edit_action()

    def _cell_clicked(self, row: int, column: int) -> None:
        if column == 0 and 0 <= row < len(self.rows):
            self._set_done(self.rows[row]["id"], not self.rows[row]["done"])

    # ------------------------------------------------------------ 新增

    def _preset(self) -> dict:
        """新增時預先帶入快速新增列或篩選條件上選的機台與分類。"""
        try:
            tool_id = self.quick_tool.value()
        except Exception:  # noqa: BLE001  打到一半對不上就不帶
            tool_id = None
        return {"tool_id": tool_id or self.tool_combo.currentData(),
                "category_id": self.quick_category.currentData() or self.category_combo.currentData()}

    def add_quick(self) -> Optional[int]:
        """快速新增列：機台（可只打號碼）、分類、內容。新增後留著機台與分類，方便連續輸入。"""
        def run() -> int:
            tool_id = self.quick_tool.value()
            with session_scope(self.Session) as s:
                return service.create_action(s, content=self.quick_content.text(), tool_id=tool_id,
                                             category_id=self.quick_category.currentData()).id

        ok, action_id = qh.guarded(self, run)
        if not ok:
            return None
        self.quick_tool.tidy()
        self.quick_content.clear()
        self._show(action_id)
        self.quick_content.setFocus()
        return action_id

    def _show(self, action_id: int) -> None:
        """重新整理並選到剛新增的那一筆；被篩選條件擋住時，改回看得到它的條件。"""
        self.refresh()
        if self._row(action_id) is None:
            for combo, value in ((self.view_combo, service.VIEW_OPEN), (self.tool_combo, None),
                                 (self.category_combo, None)):
                blocked = combo.blockSignals(True)
                qh.select_combo(combo, value)
                combo.blockSignals(blocked)
            blocked = self.keyword.blockSignals(True)
            self.keyword.clear()
            self.keyword.blockSignals(blocked)
            self.refresh()
        self.select_action(action_id)

    def new_action(self) -> None:
        dialog = ActionDialog(self.cfg, self.Session, preset=self._preset(), parent=self)
        dialog.on_submit = self._create
        if qh.run_dialog(dialog):
            self._show(dialog.result_value)

    def _create(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_action(s, **values).id

    def new_batch(self) -> None:
        dialog = BatchDialog(self.cfg, self.Session, preset=self._preset(), parent=self)
        dialog.on_submit = self._create_many
        if qh.run_dialog(dialog):
            ids = dialog.result_value
            self._show(ids[0])
            qh.info(self, tr("已新增 {n} 筆 Action").format(n=len(ids)))

    def _create_many(self, values: dict) -> list[int]:
        with session_scope(self.Session) as s:
            return [action.id for action in service.create_many(s, **values)]

    # ------------------------------------------------------------ 編輯、完成、刪除

    def edit_action(self) -> None:
        row = self._selected()
        if row is None:
            return
        dialog = ActionDialog(self.cfg, self.Session, action=row, parent=self)
        dialog.on_submit = lambda values: self._update(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _update(self, action_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_action(s, action_id, **values)

    def _set_done(self, action_id: int, done: bool) -> None:
        def run() -> None:
            with session_scope(self.Session) as s:
                service.set_done(s, action_id, done)

        qh.guarded(self, run)
        self.refresh()

    def toggle_done(self) -> None:
        row = self._selected()
        if row is not None:
            self._set_done(row["id"], not row["done"])

    def delete_action(self) -> None:
        row = self._selected()
        if row is None:
            return
        text = " ".join(row["content"].split())
        if qh.confirm(self, tr("確定刪除這筆 Action？刪除後無法復原。\n\n{text}").format(text=text[:80])):
            with session_scope(self.Session) as s:
                service.delete_action(s, row["id"])
            self.refresh()

    def export(self) -> None:
        headers, rows = qh.table_content(self.table)
        qh.export_rows(self, "actions.xlsx", headers, rows)
