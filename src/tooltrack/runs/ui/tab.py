"""Runs 分頁：上半是跑貨清單，下半是選取那一片的重測紀錄。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter, QTableWidget,
    QVBoxLayout, QWidget,
)

from ...core import qt_helpers as qh
from ...core import services as core
from ...core import sorting, timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from .. import service
from .dialogs import RetestDialog, RunDialog


class RunsTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, issue_api=None, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session, self.issue_api = cfg, Session, issue_api
        self.rows: list[dict] = []
        self.retests: list[dict] = []

        self.tool_combo = QComboBox()
        self.date_from = qh.DateField(optional=True)
        self.date_to = qh.DateField(optional=True)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(tr("Wafer ID 或備註"))
        self.keyword.setClearButtonEnabled(True)
        self.count_label = QLabel()
        filters = QHBoxLayout()
        for label, widget in ((tr("機台"), self.tool_combo), (tr("日期 從"), self.date_from), (tr("到"), self.date_to)):
            filters.addWidget(QLabel(label))
            filters.addWidget(widget)
        filters.addWidget(self.keyword, 1)
        filters.addWidget(self.count_label)
        self.sort_label = QLabel()
        filters.addWidget(self.sort_label)

        self.new_button = QPushButton(tr("新增跑貨"))
        self.edit_button = QPushButton(tr("編輯跑貨"))
        self.delete_button = QPushButton(tr("刪除跑貨"))
        self.issue_button = QPushButton(tr("由這片開 Issue"))
        self.export_button = QPushButton(tr("匯出"))

        self.table = QTableWidget()
        qh.setup_table(self.table, [tr("編號"), "Wafer ID", tr("機台"), tr("日期"), tr("開始"), tr("結束"),
                                    tr("跑貨時間"), "Fail die", tr("重測次數"), tr("重測時間合計"), "Issue",
                                    tr("備註")],
                       [0.7, 2, 1.3, 1.4, 1.8, 1.8, 1.5, 1, 1, 1.5, 0.8, 2.5],
                       store=cfg.column_widths, key="runs.list")
        # 點任何一欄的標題切換排序：最後更動時間 → 升序 → 降序
        by, text = sorting.by, sorting.text
        self.sorter = qh.HeaderSort(
            self.table.horizontalHeader(),
            sorting.columns([by("id"), text("wafer_id"), text("tool_id"), by("run_date"), by("start_time"),
                             by("end_time"), by("run_seconds"), by("fail_die"), by("retest_count"),
                             by("retest_total_seconds"), by("issue_id"), text("note")]),
            by("updated_at"), self.refresh, cfg.sort_orders, "runs.list")

        self.retest_new = QPushButton(tr("新增重測"))
        self.retest_edit = QPushButton(tr("編輯重測"))
        self.retest_delete = QPushButton(tr("刪除重測"))
        self.retest_table = QTableWidget()
        qh.setup_table(self.retest_table, [tr("次"), tr("重測開始"), tr("重測結束"), tr("等待時間"),
                                           tr("重測時間"), tr("備註")], [0.6, 2, 2, 1.5, 1.5, 3],
                       store=cfg.column_widths, key="runs.retests")
        self.retest_box = QGroupBox(tr("重測紀錄"))
        retest_layout = QVBoxLayout(self.retest_box)
        retest_layout.addLayout(qh.button_row(self.retest_new, self.retest_edit, self.retest_delete))
        retest_layout.addWidget(self.retest_table, 1)

        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addLayout(qh.button_row(self.new_button, self.edit_button, self.delete_button,
                                           self.issue_button, self.export_button))
        top_layout.addWidget(self.table, 1)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self.retest_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        layout.addWidget(splitter, 1)

        self.tool_combo.currentIndexChanged.connect(self.refresh)
        self.keyword.textChanged.connect(self.refresh)
        for field in (self.date_from, self.date_to):
            field.edit.dateChanged.connect(self.refresh)
            field.check.toggled.connect(self.refresh)
        self.table.itemSelectionChanged.connect(self.refresh_retests)
        self.table.doubleClicked.connect(self.edit_run)
        self.retest_table.doubleClicked.connect(self.edit_retest)
        qh.add_context_menu(self.table, self.run_actions)
        qh.add_context_menu(self.retest_table, self.retest_actions)
        self.new_button.clicked.connect(self.new_run)
        self.edit_button.clicked.connect(self.edit_run)
        self.delete_button.clicked.connect(self.delete_run)
        self.issue_button.clicked.connect(self.open_issue)
        self.export_button.clicked.connect(self.export)
        self.retest_new.clicked.connect(self.new_retest)
        self.retest_edit.clicked.connect(self.edit_retest)
        self.retest_delete.clicked.connect(self.delete_retest)
        self.refresh()

    # ------------------------------------------------------------ 清單

    def _run_texts(self, row: dict) -> list:
        tz, fmt = self.cfg.timezone, timeutil.format_duration
        return [row["id"], row["wafer_id"], row["tool_id"], row["run_date"],
                timeutil.format_local(row["start_time"], tz), timeutil.format_local(row["end_time"], tz),
                fmt(row["run_seconds"]), row["fail_die"], row["retest_count"],
                fmt(row["retest_total_seconds"]), f"#{row['issue_id']}" if row["issue_id"] else "", row["note"]]

    def refresh(self) -> None:
        with session_scope(self.Session) as s:
            tools = [(None, tr("全部機台"))] + [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
            qh.fill_combo(self.tool_combo, tools, self.tool_combo.currentData())
            self.rows = self.sorter.apply(service.run_rows(
                s, tool_id=self.tool_combo.currentData(), date_from=self.date_from.value(),
                date_to=self.date_to.value(), keyword=self.keyword.text()))
        blocked = self.table.blockSignals(True)
        qh.fill_table(self.table, [self._run_texts(row) for row in self.rows], ids=[r["id"] for r in self.rows])
        self.table.blockSignals(blocked)
        self.count_label.setText(tr("共 {n} 筆").format(n=len(self.rows)))
        self.sort_label.setText(self.sorter.describe())
        self.refresh_retests()

    def refresh_retests(self) -> None:
        run_id = qh.selected_id(self.table)
        tz, fmt = self.cfg.timezone, timeutil.format_duration
        self.retests = []
        if run_id is not None:
            with session_scope(self.Session) as s:
                self.retests = service.retest_rows(s, run_id)
        row = self._row(run_id)
        self.retest_box.setTitle(tr("重測紀錄") + (tr("：") + row["wafer_id"] if row else ""))
        for button in (self.retest_new, self.retest_edit, self.retest_delete):
            button.setEnabled(run_id is not None)
        qh.fill_table(self.retest_table, [[
            item["index"], timeutil.format_local(item["retest_start"], tz),
            timeutil.format_local(item["retest_end"], tz), fmt(item["wait_seconds"]),
            fmt(item["retest_seconds"]), item["note"],
        ] for item in self.retests], ids=[item["id"] for item in self.retests])

    def _row(self, run_id) -> Optional[dict]:  # noqa: ANN001
        return next((row for row in self.rows if row["id"] == run_id), None)

    def _selected_run(self) -> Optional[dict]:
        row = self._row(qh.selected_id(self.table))
        if row is None:
            qh.info(self, tr("請先選一筆跑貨紀錄"))
        return row

    def _selected_retest(self) -> Optional[dict]:
        retest_id = qh.selected_id(self.retest_table)
        item = next((r for r in self.retests if r["id"] == retest_id), None)
        if item is None:
            qh.info(self, tr("請先選一筆重測紀錄"))
        return item

    def select_run(self, run_id: int) -> None:
        for index, row in enumerate(self.rows):
            if row["id"] == run_id:
                self.table.selectRow(index)

    # ------------------------------------------------------------ 右鍵選單

    def run_actions(self) -> list[tuple]:
        new = (self.new_button.text(), self.new_run)
        if qh.selected_id(self.table) is None:
            return [new]
        return [(self.edit_button.text(), self.edit_run), (self.retest_new.text(), self.new_retest),
                (self.issue_button.text(), self.open_issue), (self.delete_button.text(), self.delete_run),
                (None, None), new]

    def retest_actions(self) -> list[tuple]:
        if qh.selected_id(self.table) is None:
            return []
        new = (self.retest_new.text(), self.new_retest)
        if qh.selected_id(self.retest_table) is None:
            return [new]
        return [(self.retest_edit.text(), self.edit_retest), (self.retest_delete.text(), self.delete_retest),
                (None, None), new]

    # ------------------------------------------------------------ 跑貨

    def new_run(self) -> None:
        dialog = RunDialog(self.cfg, self.Session, self.issue_api,
                           preset_tool=self.tool_combo.currentData(), parent=self)
        dialog.on_submit = self._create_run
        if qh.run_dialog(dialog):
            self.refresh()
            self.select_run(dialog.result_value)

    def _create_run(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_run(s, **values).id

    def edit_run(self) -> None:
        row = self._selected_run()
        if row is None:
            return
        dialog = RunDialog(self.cfg, self.Session, self.issue_api, run=row, parent=self)
        dialog.on_submit = lambda values: self._update_run(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _update_run(self, run_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_run(s, run_id, **values)

    def delete_run(self) -> None:
        row = self._selected_run()
        if row is None:
            return
        if qh.confirm(self, tr("確定刪除 {wafer} 的跑貨紀錄？重測紀錄會一併刪除，無法復原。").format(wafer=row["wafer_id"])):
            with session_scope(self.Session) as s:
                service.delete_run(s, row["id"])
            self.refresh()

    def open_issue(self) -> None:
        """由這片 wafer 開一筆 issue 並連結。實際的開立動作交給 Issue 模組。"""
        row = self._selected_run()
        if row is None or self.issue_api is None:
            return
        if row["issue_id"]:
            qh.info(self, tr("這片已經連結 Issue #{n}").format(n=row["issue_id"]))
            return
        text = tr("Wafer {wafer} 跑貨異常，Fail die {n}").format(wafer=row["wafer_id"], n=row["fail_die"])
        issue_id = self.issue_api.create_issue(row["tool_id"], text)
        if issue_id:
            with session_scope(self.Session) as s:
                service.link_issue(s, row["id"], issue_id)
            self.refresh()

    def export(self) -> None:
        headers, rows = qh.table_content(self.table)
        qh.export_rows(self, "runs.xlsx", headers, rows)

    # ------------------------------------------------------------ 重測

    def new_retest(self) -> None:
        row = self._selected_run()
        if row is None:
            return
        dialog = RetestDialog(self.cfg, parent=self)
        dialog.on_submit = lambda values: self._add_retest(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _add_retest(self, run_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.add_retest(s, run_id, **values)

    def edit_retest(self) -> None:
        item = self._selected_retest()
        if item is None:
            return
        dialog = RetestDialog(self.cfg, retest=item, parent=self)
        dialog.on_submit = lambda values: self._update_retest(item["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _update_retest(self, retest_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_retest(s, retest_id, **values)

    def delete_retest(self) -> None:
        item = self._selected_retest()
        if item is None:
            return
        if qh.confirm(self, tr("確定刪除第 {n} 次重測紀錄？").format(n=item["index"])):
            with session_scope(self.Session) as s:
                service.delete_retest(s, item["id"])
            self.refresh()
