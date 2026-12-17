"""各模組畫面共用的小元件與工具。

版面一律用 layout 與 splitter，不寫死尺寸：視窗和對話框都可以自由縮放。
表格欄寬預設跟著視窗寬度伸縮；使用者手動拖過欄寬後改為固定（見 ColumnScaler）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable, Iterable, Optional, Sequence

from PySide6.QtCore import QDate, QDateTime, QEvent, QObject, Qt, QTime
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QMenu, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..version import APP_NAME
from . import timeutil
from .errors import ValidationError
from .export import stamped_name, write_table
from . import sorting
from .i18n import tr
from .services import match_tool

ID_ROLE = Qt.ItemDataRole.UserRole


# ---------------------------------------------------------------- 訊息視窗

def _box(parent, icon, text: str) -> None:  # noqa: ANN001
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(APP_NAME)
    box.setText(text)
    box.addButton(tr("確定"), QMessageBox.ButtonRole.AcceptRole)
    box.exec()


def info(parent, text: str) -> None:  # noqa: ANN001
    _box(parent, QMessageBox.Icon.Information, text)


def warn(parent, text: str) -> None:  # noqa: ANN001
    _box(parent, QMessageBox.Icon.Warning, text)


def error(parent, text: str) -> None:  # noqa: ANN001
    _box(parent, QMessageBox.Icon.Critical, text)


def confirm(parent, text: str) -> bool:  # noqa: ANN001
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(APP_NAME)
    box.setText(text)
    yes = box.addButton(tr("是"), QMessageBox.ButtonRole.YesRole)
    no = box.addButton(tr("否"), QMessageBox.ButtonRole.NoRole)
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes


def ask_text(parent, title: str, label: str, text: str = "") -> Optional[str]:  # noqa: ANN001
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    dialog.setTextValue(text)
    dialog.setOkButtonText(tr("確定"))
    dialog.setCancelButtonText(tr("取消"))
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.textValue().strip()
    return None


def ask_save_path(parent, default_name: str) -> str:  # noqa: ANN001
    path, chosen = QFileDialog.getSaveFileName(parent, tr("匯出"), default_name,
                                               "Excel (*.xlsx);;CSV (*.csv)")
    if path and not path.lower().endswith((".xlsx", ".csv")):
        path += ".csv" if "csv" in chosen.lower() else ".xlsx"
    return path


def ask_save_file(parent, title: str, default_name: str, file_filter: str) -> str:  # noqa: ANN001
    """問要存成哪個檔案（單一格式）。沒打副檔名會自動補上。取消回傳空字串。"""
    path, _chosen = QFileDialog.getSaveFileName(parent, title, default_name, file_filter)
    suffix = file_filter[file_filter.index("*") + 1:file_filter.index(")")]
    if path and not path.lower().endswith(suffix):
        path += suffix
    return path


def ask_open_file(parent, title: str, file_filter: str) -> str:  # noqa: ANN001
    path, _chosen = QFileDialog.getOpenFileName(parent, title, "", file_filter)
    return path


def ask_folder(parent, title: str, start: str = "") -> str:  # noqa: ANN001
    return QFileDialog.getExistingDirectory(parent, title, start)


def guarded(parent, action: Callable, *args, **kwargs):  # noqa: ANN001
    """執行動作；輸入不合規則時跳出提示。回傳 (是否成功, 結果)。"""
    try:
        return True, action(*args, **kwargs)
    except ValidationError as exc:
        warn(parent, str(exc))
        return False, None


def run_dialog(dialog: QDialog) -> bool:
    """開啟對話框並等使用者按下確定或取消。"""
    return dialog.exec() == QDialog.DialogCode.Accepted


# ---------------------------------------------------------------- 表格

MIN_COLUMN_WIDTH = 44


class ColumnScaler(QObject):
    """欄寬管理，有兩種模式。

    自動（預設）：欄寬照比例跟著視窗縮放，剛好填滿表格。

    手動：使用者用滑鼠拖過任何一欄的邊線後進入，行為和 Excel 一樣。
    只有被拖的那一欄改變，其他欄寬完全不動；總寬度超出就出現水平捲軸，
    縮放視窗也不會再自動調整。調整後的欄寬記在設定檔，下次開啟還原。
    在標題列按右鍵選「恢復自動欄寬」可以回到自動模式。

    store / key：欄寬要記在哪個字典、用哪個名稱。不給就只在這次執行期間有效。
    """

    def __init__(self, view, header: QHeaderView, weights: Optional[Sequence[float]] = None,  # noqa: ANN001
                 store: Optional[dict] = None, key: str = ""):
        super().__init__(view)
        self._view, self._header = view, header
        self._weights = [float(w) for w in (weights or [])]
        self._store = store if key else None
        self._key = key
        self._busy = False
        self.manual = False
        header.setStretchLastSection(False)
        header.setCascadingSectionResizes(False)
        header.setMinimumSectionSize(MIN_COLUMN_WIDTH // 2)
        for index in range(header.count()):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive)
        view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header.sectionResized.connect(self._user_resized)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._menu)
        view.viewport().installEventFilter(self)

        saved = self._saved_widths()
        if saved:
            self.manual = True
            self._set_widths(saved)
        else:
            self.apply()

    def eventFilter(self, _watched, event) -> bool:  # noqa: ANN001, N802
        if event.type() == QEvent.Type.Resize and not self.manual:
            self.apply()
        return False

    def widths(self) -> list[int]:
        return [self._header.sectionSize(i) for i in range(self._header.count())]

    def _set_widths(self, widths: Sequence[int]) -> None:
        self._busy = True
        for index, width in enumerate(widths):
            self._header.resizeSection(index, int(width))
        self._busy = False

    def _saved_widths(self) -> Optional[list[int]]:
        saved = self._store.get(self._key) if self._store is not None else None
        if (isinstance(saved, list) and len(saved) == self._header.count()
                and all(isinstance(w, int) and w > 0 for w in saved)):
            return saved
        return None

    def apply(self) -> None:
        """自動模式：照比例把欄寬排滿目前的寬度。"""
        count = self._header.count()
        if count == 0:
            return
        weights = (self._weights + [1.0] * count)[:count]
        total = sum(weights) or 1.0
        width = max(self._view.viewport().width(), MIN_COLUMN_WIDTH * count)
        sizes, used = [], 0
        for index, weight in enumerate(weights):
            size = width - used if index == count - 1 else int(width * weight / total)
            size = max(MIN_COLUMN_WIDTH // 2, size)
            sizes.append(size)
            used += size
        self._set_widths(sizes)

    def _user_resized(self, _index: int, _old: int, _new: int) -> None:
        """使用者拖了某一欄：從此固定所有欄寬，並記下來。"""
        if self._busy:
            return
        self.manual = True
        if self._store is not None:
            self._store[self._key] = self.widths()

    def reset(self) -> None:
        """回到自動模式，並忘掉記住的欄寬。"""
        self.manual = False
        if self._store is not None:
            self._store.pop(self._key, None)
        self.apply()

    def _menu(self, position) -> None:  # noqa: ANN001
        menu = QMenu(self._header)
        action = menu.addAction(tr("恢復自動欄寬"))
        action.setEnabled(self.manual)
        action.triggered.connect(self.reset)
        menu.exec(self._header.mapToGlobal(position))


def setup_table(table: QTableWidget, headers: Sequence[str], weights: Optional[Sequence[float]] = None,
                editable: bool = False, store: Optional[dict] = None, key: str = "") -> None:
    """weights：自動模式下各欄寬度的比例（不給就平均分配）。store / key 見 ColumnScaler。"""
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    if not editable:
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.column_scaler = ColumnScaler(table, table.horizontalHeader(), weights, store, key)


SORT_MARKS = {sorting.ASC: " ▲", sorting.DESC: " ▼"}


def plain_header(text: object) -> str:
    """欄位標題去掉排序箭頭，匯出或比對欄位名稱時用。"""
    text = "" if text is None else str(text)
    for mark in SORT_MARKS.values():
        if text.endswith(mark):
            return text[:-len(mark)]
    return text


class HeaderSort:
    """讓清單可以點欄位的標題來排序，三種排法輪流切換：

    最後更動時間（預設，最近改過的在最前面）→ 升序 → 降序 → 回到最後更動時間。

    columns：[(欄位在畫面上的位置, 名稱, 取值函式)]，只有這些欄的標題可以點。
    取值函式回傳用來比大小的值，見 core/sorting.py 的 by / text / ranked。
    updated：取「最後更動時間」的函式。on_change：排法改變後要做的事（重新整理清單）。
    store / key：把排法記在設定檔的 sort_orders[key]，下次開啟沿用。
    資料的順序由 apply() 決定，表格本身不排序，所以列與資料的對應不會亂掉。
    排序中的欄位，標題後面加上 ▲（升序）或 ▼（降序）。用文字而不用 Qt 內建的箭頭，
    是因為內建箭頭朝上還是朝下，每個作業系統的外觀不一樣。
    """

    def __init__(self, header: QHeaderView, columns: Sequence[tuple],
                 updated: Optional[Callable[[dict], object]], on_change: Callable[[], None],
                 store: Optional[dict] = None, key: str = "", base_label: Optional[str] = None):
        """updated 給 None、並給 base_label（例如「機台編號」）：預設順序就是資料原本的先後。"""
        self.header, self.updated, self.on_change = header, updated, on_change
        self.store, self.key, self.base_label = store, key, base_label
        self.index_of = {name: index for index, name, _get in columns}
        self.name_at = {index: name for index, name, _get in columns}
        self.getters = {name: get for _index, name, get in columns}
        self.column, self.mode = sorting.clean_state((store or {}).get(key), list(self.getters))
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self.clicked)
        hint = (tr("點一下切換排序：最後更動時間 → 升序 → 降序") if base_label is None
                else tr("點一下切換排序：{base} → 升序 → 降序").format(base=base_label))
        model = header.model()
        self.titles = {index: plain_header(model.headerData(index, Qt.Orientation.Horizontal))
                       for index in self.name_at}
        for index in self.name_at:
            model.setHeaderData(index, Qt.Orientation.Horizontal, hint, Qt.ItemDataRole.ToolTipRole)
        self._show()

    def clicked(self, index: int) -> None:
        if index not in self.name_at:
            return                                # 點到不能排序的欄：沒有反應
        self.column, self.mode = sorting.next_state(self.column, self.mode, self.name_at[index])
        if self.store is not None and self.key:
            if self.mode == sorting.UPDATED:
                self.store.pop(self.key, None)
            else:
                self.store[self.key] = [self.column, self.mode]
        self._show()
        self.on_change()

    def _show(self) -> None:
        model = self.header.model()
        for index, title in self.titles.items():
            if self.mode != sorting.UPDATED and self.name_at[index] == self.column:
                title += SORT_MARKS[self.mode]
            model.setHeaderData(index, Qt.Orientation.Horizontal, title)

    def apply(self, rows: Sequence[dict]) -> list[dict]:
        return sorting.sort_rows(rows, self.mode, self.getters.get(self.column), self.updated)

    def describe(self) -> str:
        """目前的排法，顯示在清單上方。"""
        if self.mode == sorting.UPDATED:
            return (tr("排序：最後更動時間") if self.base_label is None
                    else tr("排序：{base}").format(base=self.base_label))
        title = self.titles[self.index_of[self.column]]
        text = tr("排序：{column} 升序") if self.mode == sorting.ASC else tr("排序：{column} 降序")
        return text.format(column=title)


def scale_tree_columns(tree, weights: Optional[Sequence[float]] = None,  # noqa: ANN001
                       store: Optional[dict] = None, key: str = "") -> None:
    tree.column_scaler = ColumnScaler(tree, tree.header(), weights, store, key)


def add_context_menu(view, actions: Callable[[], list]) -> None:  # noqa: ANN001
    """替清單加上右鍵選單。

    actions()：回傳目前可以做的事 [(文字, 動作)]，文字給 None 代表分隔線。
    在某一列上按右鍵會先選取那一列。
    """
    def show(position) -> None:  # noqa: ANN001
        index = view.indexAt(position)
        if index.isValid():
            view.setCurrentIndex(index)
        entries = actions()
        if not entries:
            return
        menu = QMenu(view)
        for label, action in entries:
            if label is None:
                menu.addSeparator()
            else:
                menu.addAction(label, action)
        menu.exec(view.viewport().mapToGlobal(position))

    view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    view.customContextMenuRequested.connect(show)
    view.context_actions = actions


def fill_table(table: QTableWidget, rows: Sequence[Sequence], ids: Optional[Sequence] = None) -> None:
    keep = selected_id(table)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem("" if value is None else str(value))
            item.setToolTip(item.text())     # 欄位太窄被截斷時，滑鼠停上去可看到完整內容
            if c == 0 and ids is not None:
                item.setData(ID_ROLE, ids[r])
            table.setItem(r, c, item)
    if keep is not None and ids is not None and keep in list(ids):
        table.selectRow(list(ids).index(keep))


def selected_id(table: QTableWidget):  # noqa: ANN201
    row = table.currentRow()
    if row < 0 or table.item(row, 0) is None:
        return None
    return table.item(row, 0).data(ID_ROLE)


def table_content(table: QTableWidget) -> tuple[list[str], list[list[str]]]:
    headers = [plain_header(table.horizontalHeaderItem(c).text()) for c in range(table.columnCount())]
    rows = [[table.item(r, c).text() if table.item(r, c) else "" for c in range(table.columnCount())]
            for r in range(table.rowCount())]
    return headers, rows


def export_rows(parent, default_name: str, headers: Sequence[str], rows: Sequence[Sequence]) -> Optional[str]:  # noqa: ANN001
    """問存檔位置並匯出。預設檔名會加上 ISO 週數與日期。回傳路徑；取消回傳 None。"""
    path = ask_save_path(parent, stamped_name(default_name))
    if not path:
        return None
    try:
        write_table(path, headers, rows)
    except ValidationError as exc:
        warn(parent, str(exc))
        return None
    except OSError as exc:
        error(parent, tr("無法寫入檔案：{detail}").format(detail=exc))
        return None
    info(parent, tr("已匯出：{path}").format(path=path))
    return path


# ---------------------------------------------------------------- 下拉選單

def fill_combo(combo: QComboBox, choices: Sequence[tuple], current=None) -> None:  # noqa: ANN001
    """choices：[(值, 顯示文字)]。"""
    blocked = combo.blockSignals(True)
    combo.clear()
    for value, label in choices:
        combo.addItem(label, value)
    select_combo(combo, current)
    combo.blockSignals(blocked)


def select_combo(combo: QComboBox, value) -> bool:  # noqa: ANN001
    for index in range(combo.count()):
        if combo.itemData(index) == value:
            combo.setCurrentIndex(index)
            return True
    return False


class ToolPicker(QComboBox):
    """機台欄位：可以從清單挑，也可以直接打字，只打號碼就會帶出機台（打 3 → PRB-03）。

    留白代表不指定機台。value() 在找不到或同時符合好幾台時拋出 ValidationError。
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._tools: list[str] = []
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.lineEdit().setPlaceholderText(tr("打號碼就好，例如 3"))
        self.lineEdit().setClearButtonEnabled(True)
        self.setToolTip(tr("可以只打機台的號碼（例如 3），或從清單選。不指定機台就留白。"))
        self.lineEdit().editingFinished.connect(self.tidy)

    def set_tools(self, tool_ids: Sequence[str], current: Optional[str] = None) -> None:
        typed = self.currentText()
        blocked = self.blockSignals(True)
        self._tools = list(tool_ids)
        self.clear()
        for tool_id in self._tools:
            self.addItem(tool_id, tool_id)
        self.blockSignals(blocked)
        self.set_value(current if current is not None else typed)

    def set_value(self, tool_id: Optional[str]) -> None:
        index = self.findData(tool_id) if tool_id else -1
        self.setCurrentIndex(index)
        if index < 0:
            self.setEditText(tool_id or "")

    def value(self) -> Optional[str]:
        return match_tool(self._tools, self.currentText())

    def tidy(self) -> None:
        """離開欄位時，把打的號碼換成完整的機台編號；對不上的先留著，送出時再提示。"""
        try:
            tool_id = self.value()
        except ValidationError:
            return
        if tool_id:
            self.setCurrentIndex(self.findData(tool_id))


# ---------------------------------------------------------------- 時間與日期欄位

class DateTimeField(QWidget):
    """時間輸入欄，附「現在」按鈕。

    畫面上顯示的是設定時區的當地時間；value() 回傳 UTC 的 ISO 8601 字串。
    nullable=True 時多一個勾選框，不勾代表還沒有這個時間。
    """

    def __init__(self, tz_name: str, nullable: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._tz = tz_name
        self.edit = QDateTimeEdit()
        self.edit.setCalendarPopup(True)
        self.edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.now_button = QPushButton(tr("現在"))
        self.now_button.clicked.connect(self.set_now)
        self.check: Optional[QCheckBox] = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if nullable:
            self.check = QCheckBox()
            self.check.setToolTip(tr("勾選後才會記錄這個時間"))
            self.check.toggled.connect(self.edit.setEnabled)
            layout.addWidget(self.check)
            self.edit.setEnabled(False)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.now_button)
        self._show(timeutil.now_iso())

    def _show(self, iso: str) -> None:
        local = timeutil.iso_to_local_naive(iso, self._tz)
        self.edit.setDateTime(QDateTime(QDate(local.year, local.month, local.day),
                                        QTime(local.hour, local.minute, local.second)))

    def set_now(self) -> None:
        self.set_value(timeutil.now_iso())

    def set_value(self, iso: Optional[str]) -> None:
        if iso:
            self._show(iso)
        if self.check is not None:
            self.check.setChecked(bool(iso))

    def value(self) -> Optional[str]:
        if self.check is not None and not self.check.isChecked():
            return None
        moment = self.edit.dateTime()
        date, time = moment.date(), moment.time()
        naive = datetime(date.year(), date.month(), date.day(), time.hour(), time.minute(), time.second())
        return timeutil.local_naive_to_iso(naive, self._tz)


class DateField(QWidget):
    """日期輸入欄（YYYY-MM-DD）。optional=True 時不勾代表不限制。"""

    def __init__(self, optional: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.edit = QDateEdit(QDate.currentDate())
        self.edit.setCalendarPopup(True)
        self.edit.setDisplayFormat("yyyy-MM-dd")
        self.check: Optional[QCheckBox] = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if optional:
            self.check = QCheckBox()
            self.check.toggled.connect(self.edit.setEnabled)
            layout.addWidget(self.check)
            self.edit.setEnabled(False)
        layout.addWidget(self.edit, 1)

    def set_value(self, text: Optional[str]) -> None:
        if text:
            self.edit.setDate(QDate.fromString(text, "yyyy-MM-dd"))
        if self.check is not None:
            self.check.setChecked(bool(text))

    def value(self) -> Optional[str]:
        if self.check is not None and not self.check.isChecked():
            return None
        return self.edit.date().toString("yyyy-MM-dd")


# ---------------------------------------------------------------- 表單對話框

class FormDialog(QDialog):
    """標籤加欄位的對話框，可縮放。

    按「確定」時呼叫 on_submit(values)；規則不符就顯示訊息並停在對話框。
    """

    def __init__(self, title: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setSizeGripEnabled(True)
        self.on_submit: Optional[Callable[[dict], object]] = None
        self.result_value = None
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("確定"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        outer.addLayout(self.form, 1)
        outer.addWidget(self.buttons)
        self.resize(560, 320)

    def values(self) -> dict:
        raise NotImplementedError

    def accept(self) -> None:
        if self.on_submit is not None:
            # 讀欄位時也可能不合規則（例如機台欄打了對不上的號碼），一樣提示後停在對話框
            ok, result = guarded(self, lambda: self.on_submit(self.values()))
            if not ok:
                return
            self.result_value = result
        super().accept()


def button_row(*buttons: QPushButton) -> QHBoxLayout:
    layout = QHBoxLayout()
    for button in buttons:
        layout.addWidget(button)
    layout.addStretch(1)
    return layout
