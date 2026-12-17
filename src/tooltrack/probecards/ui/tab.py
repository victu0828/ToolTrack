"""Probe Card 分頁：以機台為主。

上面是機台對照表：每台機台一列，「探針卡」那一格可以直接打卡號（清空就是卸下）。
左下是探針卡清單，預設只看閒置的；右下是選到的機台或探針卡的換卡紀錄。
探針卡的額外欄位由使用者在設定頁自己定義，兩張表都會多出那些欄。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter,
    QTableWidget, QVBoxLayout, QWidget,
)

from ...core import qt_helpers as qh
from ...core import sorting, timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.errors import ValidationError
from ...core.i18n import tr
from .. import service
from .dialogs import CardDialog, LogDialog, MountDialog, UnmountDialog

CARD_COLUMN = 1                 # 機台對照表裡可以直接打字的那一欄


class ProbeCardTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.tools: list[dict] = []
        self.cards: list[dict] = []
        self.logs: list[dict] = []
        self.fields: list[tuple[int, str]] = []          # 目前顯示的自訂欄位 [(id, 名稱)]
        self._columns: Optional[tuple] = None
        self._focus: tuple = ("all", None)               # 換卡紀錄看的是誰：("tool", 機台) / ("card", id)
        self._filling = False

        self.idle_label = QLabel()
        self.idle_label.setWordWrap(True)
        self.idle_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = self.idle_label.font()
        font.setBold(True)
        self.idle_label.setFont(font)

        # ---- 機台對照
        self.mount_button = QPushButton(tr("裝上／更換探針卡…"))
        self.unmount_button = QPushButton(tr("卸下探針卡"))
        self.export_button = QPushButton(tr("匯出"))
        self.tool_sort_label = QLabel()
        self.tool_table: Optional[QTableWidget] = None
        self._tool_layout = QVBoxLayout()
        tool_buttons = qh.button_row(self.mount_button, self.unmount_button, self.export_button)
        tool_buttons.addWidget(self.tool_sort_label)
        tool_box = QGroupBox(tr("機台對照：在「探針卡」那一格直接打卡號，清空就是卸下"))
        tool_layout = QVBoxLayout(tool_box)
        tool_layout.addLayout(tool_buttons)
        tool_layout.addLayout(self._tool_layout, 1)

        # ---- 探針卡清單
        self.view_combo = QComboBox()
        qh.fill_combo(self.view_combo, [(service.VIEW_IDLE, tr("閒置")), (service.VIEW_MOUNTED, tr("裝機中")),
                                        (service.VIEW_ALL, tr("全部")), (service.VIEW_INACTIVE, tr("已停用"))],
                      service.VIEW_IDLE)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(tr("搜尋卡號、備註或自訂欄位"))
        self.keyword.setClearButtonEnabled(True)
        self.card_sort_label = QLabel()
        self.new_card_button = QPushButton(tr("新增探針卡…"))
        self.edit_card_button = QPushButton(tr("編輯探針卡"))
        self.delete_card_button = QPushButton(tr("刪除探針卡"))
        self.export_cards_button = QPushButton(tr("匯出"))
        self.card_table: Optional[QTableWidget] = None
        self._card_layout = QVBoxLayout()
        filters = QHBoxLayout()
        filters.addWidget(QLabel(tr("顯示")))
        filters.addWidget(self.view_combo)
        filters.addWidget(self.keyword, 1)
        filters.addWidget(self.card_sort_label)
        self.card_box = QGroupBox(tr("探針卡"))
        card_layout = QVBoxLayout(self.card_box)
        card_layout.addLayout(filters)
        card_layout.addLayout(qh.button_row(self.new_card_button, self.edit_card_button, self.delete_card_button,
                                            self.export_cards_button))
        card_layout.addLayout(self._card_layout, 1)

        # ---- 換卡紀錄
        self.edit_log_button = QPushButton(tr("編輯這筆紀錄"))
        self.delete_log_button = QPushButton(tr("刪除這筆紀錄"))
        self.all_logs_button = QPushButton(tr("看全部紀錄"))
        self.log_table = QTableWidget()
        qh.setup_table(self.log_table, [tr("時間"), tr("探針卡"), tr("動作"), tr("從"), tr("到"), tr("說明")],
                       [1.8, 1.3, 1, 1.1, 1.1, 2.6], store=cfg.column_widths, key="probecards.log")
        self.log_box = QGroupBox(tr("換卡紀錄"))
        log_layout = QVBoxLayout(self.log_box)
        log_layout.addLayout(qh.button_row(self.edit_log_button, self.delete_log_button, self.all_logs_button))
        log_layout.addWidget(self.log_table, 1)

        lower = QSplitter(Qt.Orientation.Horizontal)
        lower.addWidget(self.card_box)
        lower.addWidget(self.log_box)
        lower.setStretchFactor(0, 1)
        lower.setStretchFactor(1, 1)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(tool_box)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.addWidget(self.idle_label)
        layout.addWidget(splitter, 1)

        self.mount_button.clicked.connect(self.mount_card)
        self.unmount_button.clicked.connect(self.unmount_card)
        self.export_button.clicked.connect(lambda: self._export(self.tool_table, "probe_cards_by_tool.xlsx"))
        self.export_cards_button.clicked.connect(lambda: self._export(self.card_table, "probe_cards.xlsx"))
        self.view_combo.currentIndexChanged.connect(self.refresh)
        self.keyword.textChanged.connect(self.refresh)
        self.new_card_button.clicked.connect(self.new_card)
        self.edit_card_button.clicked.connect(self.edit_card)
        self.delete_card_button.clicked.connect(self.delete_card)
        self.edit_log_button.clicked.connect(self.edit_log)
        self.delete_log_button.clicked.connect(self.delete_log)
        self.all_logs_button.clicked.connect(lambda: self._show_history(("all", None)))
        self.log_table.itemSelectionChanged.connect(self._update_buttons)
        self.log_table.doubleClicked.connect(lambda _index: self.edit_log())
        self.refresh()

    # ------------------------------------------------------------ 表格

    def _tool_headers(self) -> list[str]:
        return [tr("機台"), tr("探針卡"), *[name for _id, name in self.fields], tr("裝上時間"), tr("備註")]

    def _card_headers(self) -> list[str]:
        return [tr("探針卡"), tr("位置"), *[name for _id, name in self.fields], tr("自何時起"), tr("備註")]

    def _swap(self, old: Optional[QTableWidget], layout: QVBoxLayout) -> QTableWidget:
        table = QTableWidget()
        if old is None:
            layout.addWidget(table)
        else:
            layout.replaceWidget(old, table)
            old.hide()
            old.setParent(None)
            old.deleteLater()
        return table

    def _build_tables(self) -> None:
        """自訂欄位有增減或改名時，換成欄位對得上的表格。欄寬與排序依欄位組合各自記住。"""
        columns = tuple(self.fields)
        if columns == self._columns:
            return
        self._columns = columns
        suffix = "".join(f".{field_id}" for field_id, _name in self.fields)
        extra = [1.3] * len(self.fields)
        text, by = sorting.text, sorting.by
        custom = [sorting.named(f"field:{field_id}",
                                lambda row, field_id=field_id: sorting.natural(row["values"].get(field_id)))
                  for field_id, _name in self.fields]

        self.tool_table = self._swap(self.tool_table, self._tool_layout)
        qh.setup_table(self.tool_table, self._tool_headers(), [1.4, 1.6, *extra, 1.7, 3], editable=True,
                       store=self.cfg.column_widths, key="probecards.tools" + suffix)
        self.tool_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                        | QAbstractItemView.EditTrigger.EditKeyPressed
                                        | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.tool_table.horizontalHeaderItem(CARD_COLUMN).setToolTip(
            tr("雙擊這一欄的格子，或選到格子直接打字，就可以填卡號；清空就是卸下"))
        self.tool_sorter = qh.HeaderSort(
            self.tool_table.horizontalHeader(),
            sorting.columns([text("tool_id"), text("card_no"), *custom, by("since"), text("note")]),
            None, self.refresh, self.cfg.sort_orders, "probecards.tools", base_label=tr("機台編號"))
        self.tool_table.itemSelectionChanged.connect(self._tool_selected)
        self.tool_table.itemChanged.connect(self._cell_edited)
        self.tool_table.doubleClicked.connect(self._tool_double_clicked)
        qh.add_context_menu(self.tool_table, self.tool_actions)

        self.card_table = self._swap(self.card_table, self._card_layout)
        qh.setup_table(self.card_table, self._card_headers(), [1.5, 1.3, *extra, 1.7, 2.6],
                       store=self.cfg.column_widths, key="probecards.cards" + suffix)
        self.card_sorter = qh.HeaderSort(
            self.card_table.horizontalHeader(),
            sorting.columns([text("card_no"), text("tool_id"), *custom, by("since"), text("note")]),
            None, self.refresh, self.cfg.sort_orders, "probecards.cards", base_label=tr("探針卡號"))
        self.card_table.itemSelectionChanged.connect(self._card_selected)
        self.card_table.doubleClicked.connect(lambda _index: self.edit_card())
        qh.add_context_menu(self.card_table, self.card_actions)

    def refresh(self) -> None:
        tz = self.cfg.timezone
        tool_id, card_id = self.current_tool_id(), self.current_card_id()
        with session_scope(self.Session) as s:
            self.fields = [(f.id, f.name) for f in service.list_fields(s, active_only=True)]
            tools = service.tool_rows(s)
            cards = service.card_rows(s, self.view_combo.currentData(), self.keyword.text())
            idle = service.idle_card_numbers(s)
        self._build_tables()
        self.tools, self.cards = self.tool_sorter.apply(tools), self.card_sorter.apply(cards)

        self._filling = True
        qh.fill_table(self.tool_table, [
            [row["tool_id"], row["card_no"], *[row["values"].get(field_id, "") for field_id, _n in self.fields],
             timeutil.format_local(row["since"], tz), " ".join(row["note"].split())] for row in self.tools],
            ids=[row["tool_id"] for row in self.tools])
        for index in range(self.tool_table.rowCount()):          # 只有「探針卡」那一格可以打字
            for column in range(self.tool_table.columnCount()):
                item = self.tool_table.item(index, column)
                if column == CARD_COLUMN:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self._filling = False
        self._select(self.tool_table, [row["tool_id"] for row in self.tools], tool_id)

        qh.fill_table(self.card_table, [
            [row["card_no"], self._place(row), *[row["values"].get(field_id, "") for field_id, _n in self.fields],
             timeutil.format_local(row["since"], tz), " ".join(row["note"].split())] for row in self.cards],
            ids=[row["id"] for row in self.cards])
        self._select(self.card_table, [row["id"] for row in self.cards], card_id)

        if idle:
            self.idle_label.setText(tr("閒置探針卡 {n} 張：{cards}").format(n=len(idle), cards=tr("、").join(idle)))
        else:
            self.idle_label.setText(tr("閒置探針卡 0 張"))
        self.tool_sort_label.setText(self.tool_sorter.describe())
        self.card_sort_label.setText(self.card_sorter.describe())
        self._show_history(self._focus)

    @staticmethod
    def _select(table: QTableWidget, ids: list, wanted) -> None:  # noqa: ANN001
        if wanted in ids:
            blocked = table.blockSignals(True)
            table.selectRow(ids.index(wanted))
            table.blockSignals(blocked)

    @staticmethod
    def _place(row: dict) -> str:
        if not row["is_active"]:
            return tr("已停用")
        return row["tool_id"] or tr("閒置")

    def current_tool_id(self) -> Optional[str]:
        return qh.selected_id(self.tool_table) if self.tool_table is not None else None

    def current_card_id(self) -> Optional[int]:
        return qh.selected_id(self.card_table) if self.card_table is not None else None

    def _tool(self, tool_id: Optional[str] = None) -> Optional[dict]:
        tool_id = tool_id or self.current_tool_id()
        return next((row for row in self.tools if row["tool_id"] == tool_id), None)

    def _card(self) -> Optional[dict]:
        card_id = self.current_card_id()
        return next((row for row in self.cards if row["id"] == card_id), None)

    def select_tool(self, tool_id: str) -> None:
        ids = [row["tool_id"] for row in self.tools]
        if tool_id in ids:
            self.tool_table.selectRow(ids.index(tool_id))

    def select_card(self, card_id: int) -> None:
        ids = [row["id"] for row in self.cards]
        if card_id in ids:
            self.card_table.selectRow(ids.index(card_id))

    # ------------------------------------------------------------ 換卡紀錄

    def _tool_selected(self) -> None:
        tool_id = self.current_tool_id()
        if tool_id:
            self._show_history(("tool", tool_id))

    def _card_selected(self) -> None:
        card_id = self.current_card_id()
        if card_id:
            self._show_history(("card", card_id))

    def _show_history(self, focus: tuple) -> None:
        kind, key = focus
        tz = self.cfg.timezone
        with session_scope(self.Session) as s:
            if kind == "card" and s.get(service.ProbeCard, key) is None:
                kind, key = "all", None                           # 那張卡已經被刪掉
            self.logs = service.history(s, tool_id=key if kind == "tool" else None,
                                        card_id=key if kind == "card" else None)
            name = s.get(service.ProbeCard, key).card_no if kind == "card" else key
        self._focus = (kind, key)
        selected = qh.selected_id(self.log_table)
        qh.fill_table(self.log_table, [
            [timeutil.format_local(row["changed_at"], tz), row["card_no"], self._action(row),
             row["from_tool_id"], row["to_tool_id"], row["note"]] for row in self.logs],
            ids=[row["id"] for row in self.logs])
        self._select(self.log_table, [row["id"] for row in self.logs], selected)
        title = tr("全部換卡紀錄") if kind == "all" else tr("{name} 的換卡紀錄").format(name=name)
        self.log_box.setTitle(tr("{title}（{n} 筆）").format(title=title, n=len(self.logs)))
        self._update_buttons()

    @staticmethod
    def _action(row: dict) -> str:
        if row["from_tool_id"] and row["to_tool_id"]:
            return tr("換機台")
        return tr("裝上") if row["to_tool_id"] else tr("卸下")

    def _log(self) -> Optional[dict]:
        log_id = qh.selected_id(self.log_table)
        return next((row for row in self.logs if row["id"] == log_id), None)

    def _update_buttons(self) -> None:
        tool, card, log = self._tool(), self._card(), self._log()
        self.mount_button.setEnabled(tool is not None)
        self.unmount_button.setEnabled(bool(tool and tool["card"]))
        self.edit_card_button.setEnabled(card is not None)
        self.delete_card_button.setEnabled(card is not None)
        self.edit_log_button.setEnabled(log is not None)
        self.delete_log_button.setEnabled(log is not None)
        self.all_logs_button.setEnabled(self._focus[0] != "all")

    def tool_actions(self) -> list[tuple]:
        tool = self._tool()
        if tool is None:
            return []
        actions = [(self.mount_button.text(), self.mount_card)]
        if tool["card"]:
            actions.append((self.unmount_button.text(), self.unmount_card))
            actions.append((tr("編輯這張探針卡"), lambda: self._edit_card(tool["card"])))
        return actions

    def card_actions(self) -> list[tuple]:
        new = [(self.new_card_button.text(), self.new_card)]
        if self._card() is None:
            return new
        return [(self.edit_card_button.text(), self.edit_card), (self.delete_card_button.text(), self.delete_card),
                (None, None), *new]

    # ------------------------------------------------------------ 裝上、卸下

    def _set_card(self, tool_id: str, card_no: str, **move) -> bool:
        """把卡號填到機台上。卡號還沒建立時先問要不要新增。回傳有沒有成功。"""
        def run(create: bool) -> None:
            with session_scope(self.Session) as s:
                service.set_tool_card(s, tool_id, card_no, create=create, **move)

        try:
            run(False)
        except service.CardNotFound as missing:
            if not qh.confirm(self, tr("還沒有探針卡 {card} 的資料。\n要新增這張卡，並裝到 {tool} 上嗎？").format(
                    card=missing.card_no, tool=tool_id)):
                return False
            ok, _result = qh.guarded(self, run, True)
            return ok
        except ValidationError as exc:
            qh.warn(self, str(exc))
            return False
        return True

    def _cell_edited(self, item) -> None:  # noqa: ANN001
        """在「探針卡」那一格直接打字：填卡號就是裝上或換卡，清空就是卸下。"""
        if self._filling or item.column() != CARD_COLUMN or not 0 <= item.row() < len(self.tools):
            return
        tool, typed = self.tools[item.row()], item.text()
        # 等這一格的編輯結束之後再處理：處理時會重新整理整張表，不能在編輯還沒收尾時做
        QTimer.singleShot(0, lambda: self._apply_cell(tool, typed))

    def _apply_cell(self, tool: dict, typed: str) -> None:
        if " ".join(typed.split()).casefold() != tool["card_no"].casefold():
            self._set_card(tool["tool_id"], typed)
        self.refresh()                                            # 不管成不成功，畫面都回到資料庫的實際內容
        self.select_tool(tool["tool_id"])

    def _tool_double_clicked(self, index) -> None:  # noqa: ANN001
        if index.column() != CARD_COLUMN:                         # 「探針卡」那一欄雙擊是直接打字
            self.mount_card()

    def _selected_tool(self) -> Optional[dict]:
        tool = self._tool()
        if tool is None:
            qh.info(self, tr("請先選一台機台"))
        return tool

    def mount_card(self) -> None:
        tool = self._selected_tool()
        if tool is None:
            return
        with session_scope(self.Session) as s:
            cards = service.card_rows(s, service.VIEW_IDLE) + service.card_rows(s, service.VIEW_MOUNTED)
        dialog = MountDialog(self.cfg, tool["tool_id"], tool["card_no"], cards, self)
        dialog.on_submit = lambda values: self._mount(tool, values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.select_tool(tool["tool_id"])

    def _mount(self, tool: dict, values: dict) -> None:
        card_no = " ".join((values["card_no"] or "").split())
        if not card_no:
            raise ValidationError(tr("請選一張探針卡，或打卡號"))
        if card_no.casefold() == tool["card_no"].casefold():
            raise ValidationError(tr("探針卡 {card} 已經裝在 {tool} 上").format(card=tool["card_no"],
                                                                         tool=tool["tool_id"]))
        if not self._set_card(tool["tool_id"], card_no, changed_at=values["changed_at"], note=values["note"]):
            raise ValidationError(tr("沒有變更"))

    def unmount_card(self) -> None:
        tool = self._selected_tool()
        if tool is None:
            return
        if not tool["card"]:
            qh.info(self, tr("{tool} 上沒有探針卡").format(tool=tool["tool_id"]))
            return
        dialog = UnmountDialog(self.cfg, tool["tool_id"], tool["card_no"], self)
        dialog.on_submit = lambda values: self._unmount(tool["card"]["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.select_tool(tool["tool_id"])

    def _unmount(self, card_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.unmount(s, card_id, **values)

    # ------------------------------------------------------------ 探針卡

    def new_card(self) -> None:
        dialog = CardDialog(self.fields, parent=self)
        dialog.on_submit = self._create_card
        if qh.run_dialog(dialog):
            self.refresh()
            self.select_card(dialog.result_value)

    def _create_card(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_card(s, **values).id

    def edit_card(self) -> None:
        card = self._card()
        if card is None:
            qh.info(self, tr("請先選一張探針卡"))
            return
        self._edit_card(card)

    def _edit_card(self, card: dict) -> None:
        # 停用的欄位只在這張卡已經有填內容時才出現
        with session_scope(self.Session) as s:
            fields = [(f.id, f.name) for f in service.list_fields(s) if f.is_active or card["values"].get(f.id)]
        dialog = CardDialog(fields, card, self)
        dialog.on_submit = lambda values: self._update_card(card["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _update_card(self, card_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_card(s, card_id, **values)

    def delete_card(self) -> None:
        card = self._card()
        if card is None:
            qh.info(self, tr("請先選一張探針卡"))
            return
        text = tr("確定刪除探針卡 {card}？刪除後無法復原。").format(card=card["card_no"])
        if card["moves"]:
            text += "\n" + tr("它的 {n} 筆換卡紀錄會一起刪除。只是不再使用的話，建議改用「編輯探針卡」停用，紀錄才會留著。").format(
                n=card["moves"])
        if card["tool_id"]:
            text += "\n" + tr("這張卡現在裝在 {tool} 上，刪除後 {tool} 就沒有卡。").format(tool=card["tool_id"])
        if not qh.confirm(self, text):
            return

        def run() -> None:
            with session_scope(self.Session) as s:
                service.delete_card(s, card["id"])

        qh.guarded(self, run)
        self.refresh()

    # ------------------------------------------------------------ 紀錄的修改與復原

    def edit_log(self) -> None:
        log = self._log()
        if log is None:
            qh.info(self, tr("請先選一筆換卡紀錄"))
            return
        summary = f"{log['card_no']}　{self._action(log)}　{log['from_tool_id'] or '－'} → {log['to_tool_id'] or '－'}"
        dialog = LogDialog(self.cfg, log, summary, self)
        dialog.on_submit = lambda values: self._edit_log(log["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()

    def _edit_log(self, log_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.edit_log(s, log_id, **values)

    def delete_log(self) -> None:
        """刪除選到的換卡紀錄。最新的一筆刪掉後卡會回到之前的地方，先在確認訊息裡講清楚。"""
        log = self._log()
        if log is None:
            qh.info(self, tr("請先選一筆換卡紀錄"))
            return
        text = tr("確定刪除這筆換卡紀錄？刪除後無法復原。\n\n{summary}").format(
            summary=f"{log['card_no']}　{self._action(log)}　{log['from_tool_id'] or '－'} → {log['to_tool_id'] or '－'}")
        if log["is_last"]:
            text += "\n\n" + tr("這是 {card} 最新的一筆紀錄，刪除後它會回到「{place}」。").format(
                card=log["card_no"], place=log["from_tool_id"] or tr("閒置"))
        else:
            text += "\n\n" + tr("{card} 其餘的紀錄會自動接起來，它現在的位置不變。").format(card=log["card_no"])
        if not qh.confirm(self, text):
            return

        def run() -> None:
            with session_scope(self.Session) as s:
                service.delete_log(s, log["id"])

        qh.guarded(self, run)
        self.refresh()

    def _export(self, table: QTableWidget, name: str) -> None:
        headers, rows = qh.table_content(table)
        qh.export_rows(self, name, headers, rows)
