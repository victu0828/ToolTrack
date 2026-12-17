"""探針卡的對話框：裝上／更換、卸下、新增與編輯探針卡、修改換卡紀錄。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QWidget

from ...core import qt_helpers as qh
from ...core.config import AppConfig
from ...core.i18n import tr


class _MoveForm(qh.FormDialog):
    """有「時間」與「說明」的對話框。時間預設是現在，可以往回補記。"""

    def __init__(self, title: str, cfg: AppConfig, parent: Optional[QWidget] = None):
        super().__init__(title, parent)
        self.when = qh.DateTimeField(cfg.timezone)
        self.when.set_now()
        self.note = QLineEdit()

    def add_move_rows(self) -> None:
        self.form.addRow(tr("時間"), self.when)
        self.form.addRow(tr("說明"), self.note)

    def move_values(self) -> dict:
        return {"changed_at": self.when.value(), "note": self.note.text()}


class MountDialog(_MoveForm):
    """替一台機台裝上或更換探針卡。可以從清單挑，也可以直接打卡號（沒建過的卡會先問要不要新增）。"""

    def __init__(self, cfg: AppConfig, tool_id: str, current: str, cards: list[dict],
                 parent: Optional[QWidget] = None):
        super().__init__(tr("{tool}：裝上／更換探針卡").format(tool=tool_id), cfg, parent)
        self.card = QComboBox()
        self.card.setEditable(True)
        self.card.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for row in cards:                              # 閒置的排前面，裝在別台的標出位置
            if row["card_no"] == current:
                continue
            label = row["card_no"] if not row["tool_id"] else tr("{card}（目前在 {tool}）").format(
                card=row["card_no"], tool=row["tool_id"])
            self.card.addItem(label, row["card_no"])
        self.card.setCurrentIndex(-1)
        self.card.setEditText("")
        self.card.lineEdit().setPlaceholderText(tr("選一張卡，或直接打卡號"))
        self.form.addRow(tr("機台"), QLabel(tool_id))
        self.form.addRow(tr("目前的探針卡"), QLabel(current or tr("（沒有）")))
        self.form.addRow(tr("要裝上的探針卡"), self.card)
        self.add_move_rows()
        if current:
            hint = QLabel(tr("裝上新卡後，{card} 會自動卸下變成閒置。").format(card=current))
            hint.setWordWrap(True)
            self.form.addRow("", hint)
        self.resize(560, 300)
        self.card.setFocus()

    def card_no(self) -> str:
        index = self.card.findText(self.card.currentText())
        return self.card.itemData(index) if index >= 0 else self.card.currentText()

    def values(self) -> dict:
        return {"card_no": self.card_no(), **self.move_values()}


class UnmountDialog(_MoveForm):
    def __init__(self, cfg: AppConfig, tool_id: str, card_no: str, parent: Optional[QWidget] = None):
        super().__init__(tr("{tool}：卸下探針卡").format(tool=tool_id), cfg, parent)
        self.form.addRow(tr("機台"), QLabel(tool_id))
        self.form.addRow(tr("要卸下的探針卡"), QLabel(card_no))
        self.add_move_rows()
        self.resize(520, 240)

    def values(self) -> dict:
        return self.move_values()


class CardDialog(qh.FormDialog):
    """新增或編輯一張探針卡：卡號、自訂欄位、備註；編輯時可以停用。"""

    def __init__(self, fields: list[tuple[int, str]], card: Optional[dict] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(tr("編輯探針卡") if card else tr("新增探針卡"), parent)
        self.is_new = card is None
        data = card or {}
        values = data.get("values") or {}
        self.card_no = QLineEdit(data.get("card_no", ""))
        self.custom: dict[int, QLineEdit] = {field_id: QLineEdit(values.get(field_id, ""))
                                             for field_id, _name in fields}
        self.note = QPlainTextEdit(data.get("note", ""))
        self.note.setTabChangesFocus(True)
        self.active = QCheckBox(tr("使用中（取消勾選 = 停用，不再出現在閒置清單）"))
        self.active.setChecked(bool(data.get("is_active", True)))
        self.form.addRow(tr("探針卡號"), self.card_no)
        for field_id, name in fields:
            self.form.addRow(name, self.custom[field_id])
        self.form.addRow(tr("備註"), self.note)
        if not self.is_new:
            self.form.addRow("", self.active)
        self.resize(560, 300 + 34 * len(fields))
        self.card_no.setFocus()

    def values(self) -> dict:
        result = {"card_no": self.card_no.text(), "note": self.note.toPlainText(),
                  "values": {field_id: edit.text() for field_id, edit in self.custom.items()}}
        if not self.is_new:
            result["is_active"] = self.active.isChecked()
        return result


class LogDialog(_MoveForm):
    """修改一筆換卡紀錄的時間與說明。"""

    def __init__(self, cfg: AppConfig, log: dict, summary: str, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯換卡紀錄"), cfg, parent)
        self.when.set_value(log["changed_at"])
        self.note.setText(log["note"])
        self.form.addRow(tr("紀錄"), QLabel(summary))
        self.add_move_rows()
        self.resize(520, 220)

    def values(self) -> dict:
        return self.move_values()
