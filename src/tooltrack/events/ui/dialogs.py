"""事件的對話框：新增／編輯、更新狀態（含階段）。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QPlainTextEdit, QWidget

from ...core import qt_helpers as qh
from ...core import services as core
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.workflow_widgets import LogEditDialog, StatusDialog
from .. import service


def _stage_choices(stages: list, type_id: Optional[int], keep: Optional[int] = None) -> list[tuple]:
    """某個類型可以選的階段。stages：[(id, 名稱, 類型 id, 使用中)]。停用的只保留目前所在的那個。"""
    return [(None, tr("（未設定）"))] + [(sid, name) for sid, name, tid, active in stages
                                       if tid == type_id and (active or sid == keep)]


def _load_stages(s) -> list:  # noqa: ANN001
    return [(st.id, st.name, st.type_id, bool(st.is_active)) for st in service.list_stages(s)]


class EventDialog(qh.FormDialog):
    """新增或編輯一筆事件。event 為 None 代表新增。機台、對象、預定日期都可以不填。"""

    def __init__(self, cfg: AppConfig, Session, event: Optional[dict] = None,  # noqa: ANN001
                 preset: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯事件") if event else tr("新增事件"), parent)
        self.is_new = event is None
        data = event or preset or {}

        with session_scope(Session) as s:
            types = [(t.id, t.name) for t in service.list_types(s) if t.is_active or t.id == data.get("type_id")]
            self._stages = _load_stages(s)
            type_names = {t.id: t.name for t in core.list_party_types(s)}
            parties = [(p.id, p.name + tr("（") + type_names.get(p.type_id, "") + tr("）"))
                       for p in core.list_parties(s) if p.is_active or p.id == data.get("related_party_id")]
            tools = [(t.tool_id, t.tool_id) for t in core.list_tools(s)]

        self.type = QComboBox()
        self.stage = QComboBox()
        self.title_edit = QLineEdit(data.get("title", ""))
        self.description = QPlainTextEdit(data.get("description", ""))
        self.description.setPlaceholderText(tr("這件事的背景、要等什麼、完成的條件"))
        self.related_party = QComboBox()
        self.tool = QComboBox()
        self.target = qh.DateField(optional=True)
        self.next_action = QLineEdit(data.get("next_action", ""))
        self.opened = qh.DateTimeField(cfg.timezone)

        qh.fill_combo(self.type, types, data.get("type_id"))
        qh.fill_combo(self.related_party, [(None, tr("（無）"))] + parties, data.get("related_party_id"))
        qh.fill_combo(self.tool, [(None, tr("（無）"))] + tools, data.get("tool_id"))
        self.target.set_value(data.get("target_date") or None)
        self._fill_stages()

        self.form.addRow(tr("類型"), self.type)
        if self.is_new:
            self.form.addRow(tr("階段"), self.stage)
        self.form.addRow(tr("標題"), self.title_edit)
        self.form.addRow(tr("描述"), self.description)
        self.form.addRow(tr("相關對象"), self.related_party)
        self.form.addRow(tr("相關機台"), self.tool)
        self.form.addRow(tr("預定日期"), self.target)
        self.form.addRow(tr("下一步"), self.next_action)
        self.form.addRow(tr("開立時間"), self.opened)
        if not self.is_new:
            self.opened.set_value(data.get("created_at"))
        hints = [tr("相關對象、相關機台、預定日期都可以不填；預定日期要勾選才會記錄。")]
        if not self.is_new:
            hints.append(tr("狀態與階段請用「更新狀態／階段」修改，才會留下紀錄。換類型時原本的階段會清空。"))
        if not types:
            hints.append(tr("還沒有事件類型，請先到「設定」的事件類型新增。"))
        hint = QLabel("\n".join(hints))
        hint.setWordWrap(True)
        self.form.addRow("", hint)

        self.type.currentIndexChanged.connect(lambda _index: self._fill_stages())
        self.resize(640, 520)

    def _fill_stages(self) -> None:
        choices = _stage_choices(self._stages, self.type.currentData())
        qh.fill_combo(self.stage, choices, None)
        self.stage.setEnabled(len(choices) > 1)

    def values(self) -> dict:
        data = {
            "type_id": self.type.currentData(),
            "title": self.title_edit.text(),
            "description": self.description.toPlainText(),
            "related_party_id": self.related_party.currentData(),
            "tool_id": self.tool.currentData(),
            "target_date": self.target.value(),
            "next_action": self.next_action.text(),
        }
        data["opened_at"] = self.opened.value()
        if self.is_new:
            data["stage_id"] = self.stage.currentData()
        return data


class EventStatusDialog(StatusDialog):
    """更新狀態、改階段、補充進度。比 issue 的多了「階段」。"""

    def __init__(self, cfg: AppConfig, Session, item: dict, last_changed_at: str = "",  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        with session_scope(Session) as s:
            self._stages = _load_stages(s)
        super().__init__(cfg, Session, item, last_changed_at, parent)

    def title_text(self) -> str:
        return tr("更新狀態／階段")

    def add_extra_rows(self) -> None:
        # Pending 要選對象時，優先帶入這件事的相關對象
        self._default_party = self.item.get("related_party_id") or self._default_party
        choices = _stage_choices(self._stages, self.item.get("type_id"), self.item.get("stage_id"))
        self.stage_combo = QComboBox()
        qh.fill_combo(self.stage_combo, choices, self.item.get("stage_id"))
        self.form.addRow(tr("階段"), self.stage_combo)
        self.form.setRowVisible(self.stage_combo, len(choices) > 1)

    def values(self) -> dict:
        data = super().values()
        data["stage_id"] = self.stage_combo.currentData()
        return data


class EventLogEditDialog(LogEditDialog):
    """事後更正事件的一筆紀錄。比共用的多了「階段」：這筆紀錄之後所在的階段。"""

    def __init__(self, cfg: AppConfig, Session, item: dict, log: dict,  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        with session_scope(Session) as s:
            self._stages = _load_stages(s)
        super().__init__(cfg, Session, item, log, parent)

    def add_extra_rows(self) -> None:
        current = self.log.get("stage_id")
        choices = _stage_choices(self._stages, self.item.get("type_id"), current)
        if current is not None and current not in [value for value, _name in choices]:
            # 中途換過類型：這筆紀錄的階段屬於舊類型，仍然列出來讓它可以保留
            choices.append((current, self.log.get("stage", "")))
        self.stage_combo = QComboBox()
        qh.fill_combo(self.stage_combo, choices, current)
        self.form.addRow(tr("階段"), self.stage_combo)
        self.form.setRowVisible(self.stage_combo, len(choices) > 1)

    def values(self) -> dict:
        data = super().values()
        data["stage_id"] = self.stage_combo.currentData()
        return data
