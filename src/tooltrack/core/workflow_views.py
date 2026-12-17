"""可追蹤項目共用的兩個畫面：追蹤清單、時間統計。

Issue 與測試（SAT 分頁）各自繼承，補上自己的欄位、篩選條件與對話框。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter, QTableWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import qt_helpers as qh
from . import services as core
from . import sorting, timeutil
from .config import AppConfig
from .db import session_scope
from .i18n import tr
from .statuses import STATUSES
from .workflow_widgets import DetailPanel, StatusDialog, metric_labels

STALE_COLOR = "#c62828"


class TrackingViewBase(QWidget):
    """追蹤清單：未關閉、Pending、久未更新、全部，都在同一張清單上切換。

    左邊是清單（可分組），右邊是選取那一筆的詳細頁。
    """

    changed = Signal()
    key = ""                       # 欄寬記憶用的名稱
    weights: list = []             # 自動模式下各欄寬度的比例
    export_name = "export.xlsx"
    default_group = {"open": "tool_id", "pending": "pending_reason", "stale": "", "all": ""}

    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.rows: list[dict] = []

        self.view_combo = QComboBox()
        qh.fill_combo(self.view_combo, [("open", tr("未關閉")), ("pending", tr("Pending 清單")),
                                        ("stale", tr("久未更新")), *self.extra_views(),
                                        ("all", tr("全部"))], "open")
        self.status_combo = QComboBox()
        qh.fill_combo(self.status_combo, [(None, tr("全部狀態"))] + [(name, name) for name in STATUSES])
        self.tool_combo = QComboBox()
        self.group_combo = QComboBox()
        qh.fill_combo(self.group_combo, [("", tr("不分組"))] + self.group_choices(),
                      self.default_group.get("open", ""))
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(tr("關鍵字"))
        self.keyword.setClearButtonEnabled(True)
        self.count_label = QLabel()
        self.sort_label = QLabel()

        self._extra_filters = self.extra_filters()
        filters = QHBoxLayout()
        for label, widget in [(tr("檢視"), self.view_combo), (tr("狀態"), self.status_combo),
                              (tr("機台"), self.tool_combo), *self._extra_filters,
                              (tr("分組"), self.group_combo)]:
            filters.addWidget(QLabel(label))
            filters.addWidget(widget)
        filters.addWidget(self.keyword, 1)
        filters.addWidget(self.count_label)
        filters.addWidget(self.sort_label)

        self.new_button = QPushButton(self.new_label())
        self.edit_button = QPushButton(tr("編輯內容"))
        self.status_button = QPushButton(self.status_label())
        self.delete_button = QPushButton(self.delete_label())
        self.export_button = QPushButton(tr("匯出"))
        self.refresh_button = QPushButton(tr("重新整理"))

        self.headers = self.column_headers()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(self.headers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(14)
        qh.scale_tree_columns(self.tree, self.weights, cfg.column_widths, f"{self.key}.list")
        # 點任何一欄的標題切換排序：最後更動時間 → 升序 → 降序
        self.sorter = qh.HeaderSort(self.tree.header(), sorting.columns(self.sort_getters()),
                                    sorting.by("updated_at"), self.refresh, cfg.sort_orders, f"{self.key}.list")

        self.detail = self.make_detail()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.tree)
        splitter.addWidget(self.detail)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 4)
        splitter.setSizes([560, 440])
        splitter.setChildrenCollapsible(False)
        self.splitter = splitter

        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        self._extra_buttons = self.extra_buttons()
        layout.addLayout(qh.button_row(self.new_button, *self.buttons_after_new(), self.edit_button,
                                       self.status_button, *self._extra_buttons, self.delete_button,
                                       self.export_button, self.refresh_button))
        layout.addWidget(splitter, 1)

        self.view_combo.currentIndexChanged.connect(self._view_changed)
        for combo in [self.status_combo, self.tool_combo, self.group_combo,
                      *[w for _label, w in self._extra_filters if isinstance(w, QComboBox)]]:
            combo.currentIndexChanged.connect(self.refresh)
        self.keyword.textChanged.connect(self.refresh)
        self.tree.currentItemChanged.connect(lambda *_: self.detail.show_item(self.current_item_id()))
        # 雙擊項目開啟編輯視窗；雙擊分組標題只是展開或收合。右鍵選單列出所有可做的事
        self.tree.itemDoubleClicked.connect(
            lambda item, _column: self.edit_item() if item.data(0, qh.ID_ROLE) is not None else None)
        qh.add_context_menu(self.tree, self.context_actions)
        self.new_button.clicked.connect(lambda: self.new_item())
        self.edit_button.clicked.connect(self.edit_item)
        self.status_button.clicked.connect(self.change_status)
        self.delete_button.clicked.connect(self.delete_current)
        self.export_button.clicked.connect(self.export)
        self.refresh_button.clicked.connect(self.refresh)
        self.detail.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------ 繼承時要提供

    def column_headers(self) -> list[str]: raise NotImplementedError
    def sort_getters(self) -> list: raise NotImplementedError              # 每一欄怎麼排，順序同 column_headers
    def group_choices(self) -> list[tuple]: raise NotImplementedError       # [(列資料的鍵, 顯示文字)]
    def new_label(self) -> str: raise NotImplementedError
    def select_hint(self) -> str: raise NotImplementedError                 # 沒選項目時的提示
    def make_detail(self) -> DetailPanel: raise NotImplementedError
    def query(self, s) -> list[dict]: raise NotImplementedError             # noqa: ANN001
    def row_texts(self, row: dict, short: bool = True) -> list[str]: raise NotImplementedError
    def new_item(self): raise NotImplementedError                           # noqa: ANN201
    def edit_item(self) -> None: raise NotImplementedError
    def apply_status(self, s, item_id: int, values: dict) -> None: raise NotImplementedError   # noqa: ANN001
    def delete_label(self) -> str: raise NotImplementedError                # 「刪除 Issue」
    def item_title(self, row: dict) -> str: raise NotImplementedError       # 刪除前給使用者確認的那一行文字
    def delete_usage(self, s, item_id: int) -> dict: raise NotImplementedError   # noqa: ANN001
    def delete_item(self, s, item_id: int) -> dict: raise NotImplementedError    # noqa: ANN001

    def status_label(self) -> str:
        return tr("更新狀態／進度")

    def extra_filters(self) -> list[tuple]:
        """多出來的篩選條件：[(標籤, 元件)]，排在「機台」後面。"""
        return []

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        """重新載入多出來的篩選選單內容。"""

    def extra_views(self) -> list[tuple]:
        """多出來的檢視：[(代號, 顯示文字)]，排在「全部」前面。"""
        return []

    def row_alerts(self, row: dict) -> list[str]:
        """這一列需要提醒的事。只要有任何一項，整列標成紅色，文字顯示在提示裡。"""
        if row["stale"]:
            return [tr("已 {n} 天沒有新紀錄").format(n=row["idle_seconds"] // 86400)]
        return []

    def buttons_after_new(self) -> list[QPushButton]:
        return []

    def extra_buttons(self) -> list[QPushButton]:
        return []

    def status_dialog(self, row: dict) -> StatusDialog:
        return StatusDialog(self.cfg, self.Session, row, row["last_changed_at"], self)

    # ------------------------------------------------------------ 清單

    def when(self, short: bool):  # noqa: ANN201
        """short=True 用在畫面清單（只顯示月日時分），匯出時用完整時間。"""
        return timeutil.format_short if short else timeutil.format_local

    def _view_changed(self) -> None:
        qh.select_combo(self.group_combo, self.default_group.get(self.view_combo.currentData(), ""))
        self.refresh()

    def refresh(self) -> None:
        keep = self.current_item_id()
        with session_scope(self.Session) as s:
            tools = [(None, tr("全部機台"))] + [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
            qh.fill_combo(self.tool_combo, tools, self.tool_combo.currentData())
            self.refresh_filters(s)
            self.rows = self.sorter.apply(self.query(s))

        blocked = self.tree.blockSignals(True)
        self.tree.clear()
        group_key = self.group_combo.currentData()
        grouped: dict[str, list[QTreeWidgetItem]] = {}
        stale_brush = QBrush(QColor(STALE_COLOR))
        selected = None
        for row in self.rows:
            texts = self.row_texts(row)
            item = QTreeWidgetItem(texts)
            item.setData(0, qh.ID_ROLE, row["id"])
            alerts = "\n".join(self.row_alerts(row))
            for column, text in enumerate(texts):
                item.setToolTip(column, f"{text}\n{alerts}".strip())
                if alerts:
                    item.setForeground(column, stale_brush)
            if group_key:
                grouped.setdefault(row[group_key] or tr("（無）"), []).append(item)
            else:
                self.tree.addTopLevelItem(item)
            if row["id"] == keep:
                selected = item
        for name in self.sort_groups(group_key, list(grouped)):
            group = QTreeWidgetItem(self.tree, [name])
            group.addChildren(grouped[name])
            group.setText(0, name + tr("（") + str(group.childCount()) + tr("）"))
            group.setFirstColumnSpanned(True)
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            group.setExpanded(True)
        self.tree.blockSignals(blocked)

        stale_count = sum(1 for row in self.rows if row["stale"])
        text = tr("共 {n} 筆").format(n=len(self.rows))
        if stale_count:
            text += tr("，") + tr("{n} 筆超過 {d} 天未更新").format(n=stale_count, d=self.cfg.stale_days)
        self.count_label.setText(text)
        self.sort_label.setText(self.sorter.describe())
        if selected is not None:
            self.tree.setCurrentItem(selected)
        self.detail.show_item(self.current_item_id())

    def sort_groups(self, group_key: str, names: list[str]) -> list[str]:
        """分組標題的順序：狀態照流程順序，其他照名稱，「（無）」排最後。"""
        none = tr("（無）")
        if group_key == "status":
            order = {name: index for index, name in enumerate(STATUSES)}
            return sorted(names, key=lambda name: order.get(name, len(order)))
        return sorted((n for n in names if n != none), key=str.lower) + ([none] if none in names else [])

    def current_item_id(self) -> Optional[int]:
        item = self.tree.currentItem()
        return item.data(0, qh.ID_ROLE) if item is not None else None

    def select_item(self, item_id: int) -> bool:
        for index in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(index)
            for item in [top] + [top.child(i) for i in range(top.childCount())]:
                if item.data(0, qh.ID_ROLE) == item_id:
                    self.tree.setCurrentItem(item)
                    return True
        return False

    def current_row(self) -> Optional[dict]:
        item_id = self.current_item_id()
        row = next((r for r in self.rows if r["id"] == item_id), None)
        if row is None:
            qh.info(self, self.select_hint())
        return row

    def show_created(self, item_id: int) -> None:
        """新增之後：重新整理並選到新的那一筆（目前的篩選看不到就切到「全部」）。"""
        self.refresh()
        if not self.select_item(item_id):
            qh.select_combo(self.view_combo, "all")
            self.select_item(item_id)
        self.changed.emit()

    # ------------------------------------------------------------ 動作

    def context_actions(self) -> list[tuple]:
        """右鍵選單的內容：選到某一筆時列出能對它做的事，否則只有新增。"""
        new = (self.new_label(), lambda: self.new_item())
        if self.current_item_id() is None:
            return [new]
        return [(tr("編輯內容"), self.edit_item), (self.status_label(), self.change_status),
                *[(button.text(), button.click) for button in self._extra_buttons],
                (self.delete_label(), self.delete_current), (None, None), new]

    def delete_current(self) -> None:
        """刪除選到的那一筆，連同它的狀態紀錄。先說清楚會刪掉什麼，確認後才做。"""
        row = self.current_row()
        if row is None:
            return
        with session_scope(self.Session) as s:
            usage = self.delete_usage(s, row["id"])
        text = tr("確定要{action}？\n\n#{id}　{title}\n\n它的 {n} 筆狀態紀錄會一起刪除，刪除後無法復原。").format(
            action=self.delete_label(), id=row["id"], title=" ".join(self.item_title(row).split())[:80],
            n=usage["logs"])
        if usage["links"]:
            text += "\n" + tr("另外有 {n} 筆其他資料連結到它，那些資料不會被刪除，只會解除連結。").format(n=usage["links"])
        if not qh.confirm(self, text):
            return

        def run() -> None:
            with session_scope(self.Session) as s:
                self.delete_item(s, row["id"])

        ok, _result = qh.guarded(self, run)
        self.refresh()
        if ok:
            self.changed.emit()

    def change_status(self) -> None:
        row = self.current_row()
        if row is None:
            return
        dialog = self.status_dialog(row)
        dialog.on_submit = lambda values: self._change(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.changed.emit()

    def _change(self, item_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            self.apply_status(s, item_id, dict(values))

    def export(self) -> None:
        qh.export_rows(self, self.export_name, self.headers,
                       [self.row_texts(row, short=False) for row in self.rows])


# ---------------------------------------------------------------- 時間統計

def _boxed(title: str, table: QTableWidget) -> QGroupBox:
    box = QGroupBox(title)
    layout = QVBoxLayout(box)
    layout.addWidget(table)
    return box


class StatsViewBase(QWidget):
    """彙總統計：各指標的平均與中位數、Pending 依原因與對象的總時數排行。"""

    key = ""
    export_name = "stats.xlsx"

    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.result: Optional[dict] = None

        self.tool_combo = QComboBox()
        self.date_from = qh.DateField(optional=True)
        self.date_to = qh.DateField(optional=True)
        self.run_button = QPushButton(tr("計算"))
        self.export_button = QPushButton(tr("匯出"))
        self.summary = QLabel()
        self.summary.setWordWrap(True)

        filters = QHBoxLayout()
        for label, widget in [(tr("機台"), self.tool_combo), *self.extra_filters(),
                              (tr("開立日期 從"), self.date_from), (tr("到"), self.date_to)]:
            filters.addWidget(QLabel(label))
            filters.addWidget(widget, 1)
        filters.addWidget(self.run_button)
        filters.addWidget(self.export_button)

        count = self.count_header()
        self.metric_table = QTableWidget()
        qh.setup_table(self.metric_table, [tr("指標"), tr("平均"), tr("中位數")], [3, 2, 2],
                       store=cfg.column_widths, key=f"{self.key}.stats_metrics")
        self.reason_table = QTableWidget()
        qh.setup_table(self.reason_table, [tr("Pending 原因"), tr("總時間"), tr("總時數"), count],
                       [3, 2, 1.5, 1], store=cfg.column_widths, key=f"{self.key}.stats_reasons")
        self.party_table = QTableWidget()
        qh.setup_table(self.party_table, [tr("對象"), tr("類型"), tr("總時間"), tr("總時數"), count],
                       [2.5, 1.5, 2, 1.5, 1], store=cfg.column_widths, key=f"{self.key}.stats_parties")

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(_boxed(tr("各狀態持續時間"), self.metric_table))
        top.addWidget(_boxed(tr("Pending 原因排行"), self.reason_table))
        outer = QSplitter(Qt.Orientation.Vertical)
        outer.addWidget(top)
        outer.addWidget(_boxed(tr("各對象卡住時間"), self.party_table))
        outer.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        layout.addWidget(self.summary)
        layout.addWidget(outer, 1)

        self.run_button.clicked.connect(self.calculate)
        self.export_button.clicked.connect(self.export)
        self.refresh()

    # ------------------------------------------------------------ 繼承時要提供

    def count_header(self) -> str: raise NotImplementedError                # 「Issue 數」「測試數」
    def aggregate(self, s, tool_id, date_from, date_to) -> dict: raise NotImplementedError   # noqa: ANN001
    def summary_text(self, result: dict) -> str: raise NotImplementedError
    def detail_headers(self) -> list[str]: raise NotImplementedError        # 匯出明細中，指標欄位前面的欄
    def detail_cells(self, item: dict) -> list: raise NotImplementedError
    def detail_items(self, result: dict) -> list[dict]: raise NotImplementedError

    def extra_filters(self) -> list[tuple]:
        return []

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        pass

    # ------------------------------------------------------------

    def refresh(self) -> None:
        with session_scope(self.Session) as s:
            tools = [(None, tr("全部機台"))] + [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
            qh.fill_combo(self.tool_combo, tools, self.tool_combo.currentData())
            self.refresh_filters(s)
        self.calculate()

    def calculate(self) -> None:
        tz = self.cfg.timezone
        start, end = self.date_from.value(), self.date_to.value()
        with session_scope(self.Session) as s:
            self.result = self.aggregate(
                s, self.tool_combo.currentData(),
                timeutil.local_date_start_iso(start, tz) if start else None,
                timeutil.local_date_start_iso(end, tz, add_days=1) if end else None)
        result, fmt, labels = self.result, timeutil.format_duration, metric_labels()
        self.summary.setText(self.summary_text(result))
        qh.fill_table(self.metric_table, [[labels[name], fmt(mean), fmt(median)]
                                          for name, mean, median in result["metrics"]])
        qh.fill_table(self.reason_table, [[name, fmt(seconds), timeutil.hours(seconds), count]
                                          for name, seconds, count in result["pending_by_reason"]])
        qh.fill_table(self.party_table, [[name, kind, fmt(seconds), timeutil.hours(seconds), count]
                                         for name, kind, seconds, count in result["pending_by_party"]])

    def export_content(self) -> tuple[list[str], list[list]]:
        """匯出內容：彙總在上，各筆明細在下（時間單位為小時，方便在 Excel 再分析）。"""
        result, labels, hours, count = self.result, metric_labels(), timeutil.hours, self.count_header()
        headers = [tr("指標"), tr("平均（小時）"), tr("中位數（小時）"), count]
        rows: list[list] = [[labels[name], hours(mean), hours(median), result["count"]]
                            for name, mean, median in result["metrics"]]
        rows += [[], [tr("Pending 原因"), tr("總時數"), "", count]]
        rows += [[name, hours(seconds), "", number] for name, seconds, number in result["pending_by_reason"]]
        rows += [[], [tr("對象"), tr("總時數"), tr("類型"), count]]
        rows += [[name, hours(seconds), kind, number] for name, kind, seconds, number in result["pending_by_party"]]
        rows += [[], [*self.detail_headers(), *[labels[name] + tr("（小時）") for name in labels], tr("重開次數")]]
        for item in self.detail_items(result):
            rows.append([*self.detail_cells(item), *[hours(item[name]) for name in labels], item["reopen_count"]])
        return headers, rows

    def export(self) -> None:
        if self.result is None:
            self.calculate()
        headers, rows = self.export_content()
        qh.export_rows(self, self.export_name, headers, rows)
