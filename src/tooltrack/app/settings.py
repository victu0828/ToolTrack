"""設定頁：一般設定，以及機台、分類樹、往來對象類型、往來對象、Pending 原因的維護。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ..actions import service as actions
from ..core import qt_helpers as qh
from ..probecards import service as probecards
from ..core import services as core
from ..core import timeutil
from ..core.backup import copy_database
from ..core.config import AppConfig, save_config
from ..core.db import session_scope
from ..core.errors import ValidationError
from ..core.i18n import LANGUAGES, tr
from ..events import service as events
from ..sat import service as sat


# ---------------------------------------------------------------- 通用的清單維護頁

@dataclass
class Field:
    key: str
    label: str
    kind: str = "text"                       # text / multiline / int / bool / choice
    choices: Optional[Callable[[], list]] = None
    fixed_on_edit: bool = False              # 建立後不能改（例如機台編號）


class RecordDialog(qh.FormDialog):
    def __init__(self, title: str, fields: list[Field], record: Optional[dict] = None,
                 parent: Optional[QWidget] = None, defaults: Optional[dict] = None):
        super().__init__(title, parent)
        self.fields = fields
        self.widgets: dict[str, QWidget] = {}
        for field in fields:
            value = record.get(field.key) if record else (defaults or {}).get(field.key)
            if field.kind == "int":
                widget = QSpinBox()
                widget.setRange(0, 9999)
                widget.setValue(int(value or 0))
            elif field.kind == "bool":
                widget = QCheckBox()
                widget.setChecked(bool(value) if record else field.key == "is_active")
            elif field.kind == "choice":
                widget = QComboBox()
                qh.fill_combo(widget, field.choices(), value)
            elif field.kind == "multiline":
                widget = QPlainTextEdit("" if value is None else str(value))
            else:
                widget = QLineEdit("" if value is None else str(value))
                if record and field.fixed_on_edit:
                    widget.setReadOnly(True)
            self.widgets[field.key] = widget
            self.form.addRow(field.label, widget)
        tall = sum(1 for field in fields if field.kind == "multiline")
        self.resize(480 + 80 * tall, 120 + 34 * len(fields) + 140 * tall)

    def values(self) -> dict:
        result = {}
        for field in self.fields:
            widget = self.widgets[field.key]
            if field.kind == "int":
                result[field.key] = widget.value()
            elif field.kind == "bool":
                result[field.key] = widget.isChecked()
            elif field.kind == "choice":
                result[field.key] = widget.currentData()
            elif field.kind == "multiline":
                result[field.key] = widget.toPlainText()
            else:
                result[field.key] = widget.text()
        return result


class ListPage(QWidget):
    """一張表加上新增、編輯（與刪除）按鈕。子類別只需要說明欄位與存取方式。"""

    title = ""
    hint = ""
    can_delete = False

    def __init__(self, Session, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.Session = Session
        self.records: list[dict] = []
        self.table = QTableWidget()
        qh.setup_table(self.table, self.headers(), [2] + [1] * (len(self.headers()) - 1))
        self.add_button = QPushButton(tr("新增"))
        self.edit_button = QPushButton(tr("編輯"))
        self.delete_button = QPushButton(tr("刪除"))
        self.delete_button.setVisible(self.can_delete)
        layout = QVBoxLayout(self)
        if self.hint:
            label = QLabel(self.hint)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addLayout(qh.button_row(self.add_button, self.edit_button, self.delete_button))
        layout.addWidget(self.table, 1)
        self.add_button.clicked.connect(self.add)
        self.edit_button.clicked.connect(self.edit)
        self.delete_button.clicked.connect(self.delete)
        self.table.doubleClicked.connect(self.edit)
        self.reload()

    # 子類別實作
    def headers(self) -> list[str]: raise NotImplementedError
    def fields(self) -> list[Field]: raise NotImplementedError
    def load(self, s) -> list[dict]: raise NotImplementedError          # noqa: ANN001
    def texts(self, record: dict) -> list: raise NotImplementedError
    def save(self, s, record_id, values: dict) -> None: raise NotImplementedError   # noqa: ANN001
    def remove(self, s, record_id) -> None: raise NotImplementedError   # noqa: ANN001

    def reload(self) -> None:
        with session_scope(self.Session) as s:
            self.records = self.load(s)
        qh.fill_table(self.table, [self.texts(r) for r in self.records], ids=[r["id"] for r in self.records])

    def _selected(self) -> Optional[dict]:
        record_id = qh.selected_id(self.table)
        record = next((r for r in self.records if r["id"] == record_id), None)
        if record is None:
            qh.info(self, tr("請先選一筆資料"))
        return record

    def _store(self, record_id, values: dict) -> None:  # noqa: ANN001
        with session_scope(self.Session) as s:
            self.save(s, record_id, values)

    def add(self) -> None:
        # 新資料的排序預設排在最後面
        last = max((r.get("sort_order", 0) for r in self.records), default=0)
        dialog = RecordDialog(tr("新增") + " " + self.title, self.fields(), parent=self,
                              defaults={"sort_order": last + 10})
        dialog.on_submit = lambda values: self._store(None, values)
        if qh.run_dialog(dialog):
            self.reload()

    def edit(self) -> None:
        record = self._selected()
        if record is None:
            return
        dialog = RecordDialog(tr("編輯") + " " + self.title, self.fields(), record, parent=self)
        dialog.on_submit = lambda values: self._store(record["id"], values)
        if qh.run_dialog(dialog):
            self.reload()

    def delete(self) -> None:
        record = self._selected()
        if record is None or not qh.confirm(self, tr("確定刪除這筆資料？")):
            return

        def run() -> None:
            with session_scope(self.Session) as s:
                self.remove(s, record["id"])

        qh.guarded(self, run)
        self.reload()


def _check(value) -> str:  # noqa: ANN001
    return "✓" if value else ""


def _type_choices(Session, optional: bool) -> list:  # noqa: ANN001
    with session_scope(Session) as s:
        choices = [(t.id, t.name) for t in core.list_party_types(s)]
    return ([(None, tr("（無）"))] if optional else []) + choices


class ToolsPage(ListPage):
    can_delete = True

    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("機台")
        self.hint = tr("預設對象：這台機台 Pending 時自動帶入的往來對象，可以不填。機台編號建立後不能修改。")
        super().__init__(Session, parent)

    def headers(self): return [tr("機台編號"), tr("備註"), tr("預設對象")]

    def _party_choices(self) -> list:
        with session_scope(self.Session) as s:
            types = {t.id: t.name for t in core.list_party_types(s)}
            parties = [(p.id, p.name + tr("（") + types.get(p.type_id, "") + tr("）")) for p in core.list_parties(s)]
        return [(None, tr("（無）"))] + parties

    def fields(self):
        return [Field("id", tr("機台編號"), fixed_on_edit=True), Field("note", tr("備註")),
                Field("customer_id", tr("預設對象"), "choice", self._party_choices)]

    def load(self, s):
        names = {p.id: p.name for p in core.list_parties(s)}
        return [{"id": t.tool_id, "note": t.note or "", "customer_id": t.customer_id,
                 "customer": names.get(t.customer_id, "")} for t in core.list_tools(s)]

    def texts(self, r): return [r["id"], r["note"], r["customer"]]

    def save(self, s, record_id, v):
        if record_id is None:
            core.add_tool(s, v["id"], v["note"], v["customer_id"])
        else:
            core.update_tool(s, record_id, v["note"], v["customer_id"])

    def remove(self, s, record_id): core.delete_tool(s, record_id)


class PartyTypesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("對象類型")
        self.hint = tr("往來對象的類型。停用後舊資料保留，新資料不能選。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        return [{"id": t.id, "name": t.name, "sort_order": t.sort_order, "is_active": t.is_active}
                for t in core.list_party_types(s)]

    def texts(self, r): return [r["name"], r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        core.save_party_type(s, record_id, v["name"], v["sort_order"], v["is_active"])


class PartiesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("往來對象")
        self.hint = tr("客戶、ATE 廠商、原廠等。Pending 時「等誰」的選單會依類型列出這裡的對象。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("類型"), tr("地區"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")),
                Field("type_id", tr("類型"), "choice", lambda: _type_choices(self.Session, False)),
                Field("region", tr("地區")), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        types = {t.id: t.name for t in core.list_party_types(s)}
        return [{"id": p.id, "name": p.name, "type_id": p.type_id, "type": types.get(p.type_id, ""),
                 "region": p.region or "", "sort_order": p.sort_order, "is_active": p.is_active}
                for p in core.list_parties(s)]

    def texts(self, r): return [r["name"], r["type"], r["region"], r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        core.save_party(s, record_id, v["name"], v["type_id"], v["region"], v["sort_order"], v["is_active"])


class ReasonsPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("Pending 原因")
        self.hint = tr("連結類型：選這個原因時，要再選一個該類型的對象。備註必填：選這個原因時一定要寫說明。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("連結類型"), tr("備註必填"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")),
                Field("party_type_id", tr("連結類型"), "choice", lambda: _type_choices(self.Session, True)),
                Field("requires_note", tr("備註必填"), "bool"), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        types = {t.id: t.name for t in core.list_party_types(s)}
        return [{"id": r.id, "name": r.name, "party_type_id": r.party_type_id,
                 "type": types.get(r.party_type_id, ""), "requires_note": r.requires_note,
                 "sort_order": r.sort_order, "is_active": r.is_active} for r in core.list_pending_reasons(s)]

    def texts(self, r):
        return [r["name"], r["type"], _check(r["requires_note"]), r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        core.save_pending_reason(s, record_id, v["name"], v["party_type_id"], v["requires_note"],
                                 v["sort_order"], v["is_active"])


class SatCategoriesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("測試大分類")
        self.hint = tr("SAT 分頁的大分類，例如 SAT、Qualification、Verification、Test case，可以自己新增。"
                       "停用後舊資料保留，新資料不能選。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        return [{"id": c.id, "name": c.name, "sort_order": c.sort_order, "is_active": c.is_active}
                for c in sat.list_categories(s)]

    def texts(self, r): return [r["name"], r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        sat.save_category(s, record_id, v["name"], v["sort_order"], v["is_active"])


class SatTemplatesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("測試範本")
        self.hint = tr("預先定義好的標準測試。新增測試時選範本，會自動帶入名稱與描述；"
                       "也可以用「從範本批次新增」一次開出整個大分類的測試。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("大分類"), tr("預設描述"), tr("排序"), tr("使用中")]

    def _category_choices(self) -> list:
        with session_scope(self.Session) as s:
            return [(c.id, c.name) for c in sat.list_categories(s)]

    def fields(self):
        return [Field("category_id", tr("大分類"), "choice", self._category_choices),
                Field("name", tr("名稱")), Field("description", tr("預設描述"), "multiline"),
                Field("sort_order", tr("排序"), "int"), Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        names = {c.id: c.name for c in sat.list_categories(s)}
        return [{"id": t.id, "name": t.name, "category_id": t.category_id,
                 "category": names.get(t.category_id, ""), "description": t.description or "",
                 "sort_order": t.sort_order, "is_active": t.is_active} for t in sat.list_templates(s)]

    def texts(self, r):
        return [r["name"], r["category"], " ".join(r["description"].split()), r["sort_order"],
                _check(r["is_active"])]

    def save(self, s, record_id, v):
        sat.save_template(s, record_id, v["category_id"], v["name"], v["description"], v["sort_order"],
                          v["is_active"])


class EventTypesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("事件類型")
        self.hint = tr("Events 分頁的事件類型，例如量產準備、Move-in、pre-SAT、SAT，可以自己新增。"
                       "停用後舊資料保留，新資料不能選。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        return [{"id": t.id, "name": t.name, "sort_order": t.sort_order, "is_active": t.is_active}
                for t in events.list_types(s)]

    def texts(self, r): return [r["name"], r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        events.save_type(s, record_id, v["name"], v["sort_order"], v["is_active"])


class EventStagesPage(ListPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("事件階段")
        self.hint = tr("每種事件類型自己的階段清單，照「排序」由小到大排列，例如 Move-in 的"
                       "規劃、到廠、安裝。沒有階段的類型就不用設定。")
        super().__init__(Session, parent)

    def headers(self): return [tr("名稱"), tr("事件類型"), tr("排序"), tr("使用中")]

    def _type_choices(self) -> list:
        with session_scope(self.Session) as s:
            return [(t.id, t.name) for t in events.list_types(s)]

    def fields(self):
        return [Field("type_id", tr("事件類型"), "choice", self._type_choices), Field("name", tr("名稱")),
                Field("sort_order", tr("排序"), "int"), Field("is_active", tr("使用中"), "bool")]

    def load(self, s):
        names = {t.id: t.name for t in events.list_types(s)}
        return [{"id": st.id, "name": st.name, "type_id": st.type_id, "type": names.get(st.type_id, ""),
                 "sort_order": st.sort_order, "is_active": st.is_active} for st in events.list_stages(s)]

    def texts(self, r): return [r["name"], r["type"], r["sort_order"], _check(r["is_active"])]

    def save(self, s, record_id, v):
        events.save_stage(s, record_id, v["type_id"], v["name"], v["sort_order"], v["is_active"])


# ---------------------------------------------------------------- 分類樹

class _NamedPage(ListPage):
    """只有名稱、排序、使用中三欄的清單。"""

    def headers(self): return [tr("名稱"), tr("排序"), tr("使用中")]

    def fields(self):
        return [Field("name", tr("名稱")), Field("sort_order", tr("排序"), "int"),
                Field("is_active", tr("使用中"), "bool")]

    def texts(self, r): return [r["name"], r["sort_order"], _check(r["is_active"])]

    @staticmethod
    def _records(items) -> list[dict]:  # noqa: ANN001
        return [{"id": i.id, "name": i.name, "sort_order": i.sort_order, "is_active": i.is_active} for i in items]


class ActionCategoriesPage(_NamedPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("Action 分類")
        self.hint = tr("Actions 分頁的分類，名稱自己取，可以新增、改名。停用後舊資料保留，新資料不能選。")
        super().__init__(Session, parent)

    def load(self, s): return self._records(actions.list_categories(s))

    def save(self, s, record_id, v):
        actions.save_category(s, record_id, v["name"], v["sort_order"], v["is_active"])


class ActionFieldsPage(_NamedPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("Action 自訂欄位")
        self.hint = tr("替 Actions 分頁加上自己的欄位，例如 Lot、優先度、會議。每個欄位在清單上多一欄，"
                       "內容是自由填寫的文字，順序依「排序」。停用後清單不再顯示這一欄，已經填的內容仍然保留。")
        super().__init__(Session, parent)

    def load(self, s): return self._records(actions.list_fields(s))

    def save(self, s, record_id, v):
        actions.save_field(s, record_id, v["name"], v["sort_order"], v["is_active"])


class ProbeCardFieldsPage(_NamedPage):
    def __init__(self, Session, parent=None):  # noqa: ANN001
        self.title = tr("探針卡自訂欄位")
        self.hint = tr("替探針卡加上自己的欄位，例如型號、針數、廠商。資料記在探針卡上，卡換到別台機台時跟著卡走。"
                       "每個欄位在 Probe Card 分頁的表格多一欄，內容是自由填寫的文字，順序依「排序」。"
                       "停用後表格不再顯示這一欄，已經填的內容仍然保留。")
        super().__init__(Session, parent)

    def load(self, s): return self._records(probecards.list_fields(s))

    def save(self, s, record_id, v):
        probecards.save_field(s, record_id, v["name"], v["sort_order"], v["is_active"])


class CategoryPage(QWidget):
    def __init__(self, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.Session = Session
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.add_top_button = QPushButton(tr("新增最上層分類"))
        self.add_child_button = QPushButton(tr("新增子分類"))
        self.rename_button = QPushButton(tr("改名"))
        self.delete_button = QPushButton(tr("刪除"))
        hint = QLabel(tr("分類可以一直往下分，不限層數。也可以在分類上按右鍵操作。"))
        hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(qh.button_row(self.add_top_button, self.add_child_button, self.rename_button,
                                       self.delete_button))
        layout.addWidget(self.tree, 1)
        self.add_top_button.clicked.connect(lambda: self.add(top=True))
        self.add_child_button.clicked.connect(lambda: self.add(top=False))
        self.rename_button.clicked.connect(self.rename)
        self.delete_button.clicked.connect(self.delete)
        self.tree.itemDoubleClicked.connect(lambda *_: self.rename())
        self.reload()

    def reload(self, select: Optional[int] = None) -> None:
        with session_scope(self.Session) as s:
            categories = [(c.id, c.name, c.parent_id) for c in core.list_categories(s)]
        self.tree.clear()
        items: dict[int, QTreeWidgetItem] = {}
        for cid, name, _parent in categories:
            item = QTreeWidgetItem([name])
            item.setData(0, qh.ID_ROLE, cid)
            items[cid] = item
        for cid, _name, parent in categories:
            if parent in items:
                items[parent].addChild(items[cid])
            else:
                self.tree.addTopLevelItem(items[cid])
        self.tree.expandAll()
        if select in items:
            self.tree.setCurrentItem(items[select])

    def current_id(self) -> Optional[int]:
        item = self.tree.currentItem()
        return item.data(0, qh.ID_ROLE) if item else None

    def _menu(self, position) -> None:  # noqa: ANN001
        menu = QMenu(self)
        menu.addAction(tr("新增子分類"), lambda: self.add(top=False))
        menu.addAction(tr("改名"), self.rename)
        menu.addAction(tr("刪除"), self.delete)
        menu.addSeparator()
        menu.addAction(tr("新增最上層分類"), lambda: self.add(top=True))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def _do(self, action: Callable) -> tuple[bool, object]:
        def run():  # noqa: ANN202
            with session_scope(self.Session) as s:
                return action(s)
        return qh.guarded(self, run)

    def add(self, top: bool) -> None:
        parent_id = None if top else self.current_id()
        if not top and parent_id is None:
            qh.info(self, tr("請先選一個分類"))
            return
        name = qh.ask_text(self, tr("新增分類"), tr("分類名稱"))
        if name is None:
            return
        ok, new_id = self._do(lambda s: core.add_category(s, name, parent_id).id)
        if ok:
            self.reload(select=new_id)

    def rename(self) -> None:
        category_id = self.current_id()
        if category_id is None:
            qh.info(self, tr("請先選一個分類"))
            return
        name = qh.ask_text(self, tr("改名"), tr("分類名稱"), self.tree.currentItem().text(0))
        if name is None:
            return
        ok, _ = self._do(lambda s: core.rename_category(s, category_id, name))
        if ok:
            self.reload(select=category_id)

    def delete(self) -> None:
        category_id = self.current_id()
        if category_id is None:
            qh.info(self, tr("請先選一個分類"))
            return
        if qh.confirm(self, tr("確定刪除這個分類？")):
            self._do(lambda s: core.delete_category(s, category_id))
            self.reload()


# ---------------------------------------------------------------- 一般設定

class GeneralPage(QWidget):
    def __init__(self, cfg: AppConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.cfg = cfg
        self.restart_needed = False

        self.language = QComboBox()
        qh.fill_combo(self.language, list(LANGUAGES.items()), cfg.language)
        self.timezone = QComboBox()
        self.timezone.setEditable(True)
        self.timezone.addItems(timeutil.COMMON_ZONES)
        self.timezone.setCurrentText(cfg.timezone)
        self.stale_days = QSpinBox()
        self.stale_days.setRange(1, 365)
        self.stale_days.setValue(cfg.stale_days)
        self.backup_on_start = QCheckBox(tr("每天啟動時自動備份"))
        self.backup_on_start.setChecked(cfg.backup_on_start)
        self.backup_keep = QSpinBox()
        self.backup_keep.setRange(1, 365)
        self.backup_keep.setValue(cfg.backup_keep)
        self.backup_dir = QLineEdit(cfg.backup_dir)
        self.backup_dir.setPlaceholderText(str(cfg.resolved_backup_dir()))
        self.db_path = QLineEdit(cfg.db_path)
        self.db_path.setPlaceholderText(str(cfg.resolved_db_path()))
        backup_browse = QPushButton(tr("瀏覽"))
        db_browse = QPushButton(tr("瀏覽"))
        self.save_button = QPushButton(tr("儲存設定"))

        def with_button(edit: QLineEdit, button: QPushButton) -> QWidget:
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(edit, 1)
            row.addWidget(button)
            return box

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(tr("語言"), self.language)
        form.addRow(tr("時區"), self.timezone)
        form.addRow(tr("久未更新門檻（天）"), self.stale_days)
        form.addRow(tr("自動備份"), self.backup_on_start)
        form.addRow(tr("自動備份保留份數"), self.backup_keep)
        form.addRow(tr("備份資料夾"), with_button(self.backup_dir, backup_browse))
        form.addRow(tr("資料庫檔案"), with_button(self.db_path, db_browse))
        note = QLabel(tr("備份資料夾與資料庫檔案留空代表使用預設位置（灰色字）。"
                         "建議把備份資料夾設到網路磁碟或有同步的資料夾。"
                         "語言與資料庫檔案的變更在重新啟動後生效。"))
        note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addLayout(qh.button_row(self.save_button))
        layout.addStretch(1)

        backup_browse.clicked.connect(self._pick_backup_dir)
        db_browse.clicked.connect(self._pick_db)
        self.save_button.clicked.connect(self.save)

    def _pick_backup_dir(self) -> None:
        folder = qh.ask_folder(self, tr("備份資料夾"), str(self.cfg.resolved_backup_dir()))
        if folder:
            self.backup_dir.setText(folder)

    def _pick_db(self) -> None:
        folder = qh.ask_folder(self, tr("資料庫要放在哪個資料夾"), str(self.cfg.resolved_db_path().parent))
        if folder:
            self.db_path.setText(str(Path(folder) / self.cfg.resolved_db_path().name))

    def save(self) -> bool:
        cfg = self.cfg
        zone = self.timezone.currentText().strip()
        try:
            timeutil.get_zone(zone)
        except ValidationError as exc:
            qh.warn(self, str(exc))
            return False

        old_db = cfg.resolved_db_path()
        new_text = self.db_path.text().strip()
        new_db = Path(new_text) if new_text else AppConfig(home=cfg.home).resolved_db_path()
        db_changed = new_db != old_db
        if db_changed and not new_db.exists():
            if qh.confirm(self, tr("新位置還沒有資料庫。要把目前的資料複製過去嗎？\n"
                                   "選「否」的話，下次啟動會在新位置建立空的資料庫。")):
                try:
                    copy_database(old_db, new_db)
                except Exception as exc:  # noqa: BLE001
                    qh.error(self, tr("複製失敗：{detail}").format(detail=exc))
                    return False

        language_changed = self.language.currentData() != cfg.language
        cfg.language = self.language.currentData()
        cfg.timezone = zone
        cfg.stale_days = self.stale_days.value()
        cfg.backup_on_start = self.backup_on_start.isChecked()
        cfg.backup_keep = self.backup_keep.value()
        cfg.backup_dir = self.backup_dir.text().strip()
        cfg.db_path = new_text
        save_config(cfg)
        self.restart_needed = self.restart_needed or db_changed or language_changed
        if db_changed or language_changed:
            qh.info(self, tr("設定已儲存。語言與資料庫檔案的變更，請關閉程式後重新開啟才會生效。"))
        else:
            qh.info(self, tr("設定已儲存。"))
        return True


# ---------------------------------------------------------------- 設定視窗

class SettingsDialog(QDialog):
    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle(tr("設定"))
        self.setSizeGripEnabled(True)
        self.general = GeneralPage(cfg)
        self.tools = ToolsPage(Session)
        self.categories = CategoryPage(Session)
        self.party_types = PartyTypesPage(Session)
        self.parties = PartiesPage(Session)
        self.reasons = ReasonsPage(Session)
        self.sat_categories = SatCategoriesPage(Session)
        self.sat_templates = SatTemplatesPage(Session)
        self.event_types = EventTypesPage(Session)
        self.event_stages = EventStagesPage(Session)
        self.action_categories = ActionCategoriesPage(Session)
        self.action_fields = ActionFieldsPage(Session)
        self.probe_card_fields = ProbeCardFieldsPage(Session)
        self.pages = QTabWidget()
        self.pages.addTab(self.general, tr("一般"))
        self.pages.addTab(self.tools, tr("機台"))
        self.pages.addTab(self.categories, tr("分類樹"))
        self.pages.addTab(self.party_types, tr("對象類型"))
        self.pages.addTab(self.parties, tr("往來對象"))
        self.pages.addTab(self.reasons, tr("Pending 原因"))
        self.pages.addTab(self.sat_categories, tr("測試大分類"))
        self.pages.addTab(self.sat_templates, tr("測試範本"))
        self.pages.addTab(self.event_types, tr("事件類型"))
        self.pages.addTab(self.event_stages, tr("事件階段"))
        self.pages.addTab(self.action_categories, tr("Action 分類"))
        self.pages.addTab(self.action_fields, tr("Action 自訂欄位"))
        self.pages.addTab(self.probe_card_fields, tr("探針卡自訂欄位"))
        self.pages.currentChanged.connect(self._page_changed)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("關閉"))
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.pages, 1)
        layout.addWidget(buttons)
        self.resize(1080, 600)

    def _page_changed(self, _index: int) -> None:
        page = self.pages.currentWidget()
        if hasattr(page, "reload"):
            page.reload()
