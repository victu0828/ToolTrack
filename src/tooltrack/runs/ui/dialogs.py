"""Run 貨的對話框：跑貨紀錄、重測紀錄。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QSpinBox, QWidget

from ...core import qt_helpers as qh
from ...core import services as core
from ...core import timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr


class RunDialog(qh.FormDialog):
    """run 為 None 代表新增。issue_api 由主視窗提供，用來列出可連結的 issue。"""

    def __init__(self, cfg: AppConfig, Session, issue_api=None, run: Optional[dict] = None,  # noqa: ANN001
                 preset_tool: Optional[str] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯跑貨紀錄") if run else tr("新增跑貨紀錄"), parent)
        self.cfg = cfg
        self.wafer = QLineEdit()
        self.tool = QComboBox()
        self.start = qh.DateTimeField(cfg.timezone)
        self.end = qh.DateTimeField(cfg.timezone, nullable=True)
        self.date = qh.DateField(optional=True)
        self.fail_die = QSpinBox()
        self.fail_die.setRange(0, 99_999_999)
        self.issue = QComboBox()
        self.note = QLineEdit()

        with session_scope(Session) as s:
            tools = [(t.tool_id, t.tool_id) for t in core.list_tools(s)]
        qh.fill_combo(self.tool, tools, run["tool_id"] if run else preset_tool)
        choices = issue_api.issue_choices() if issue_api is not None else []
        qh.fill_combo(self.issue, [(None, tr("（無）"))] + choices, run["issue_id"] if run else None)

        if run:
            self.wafer.setText(run["wafer_id"])
            self.start.set_value(run["start_time"])
            self.end.set_value(run["end_time"])
            if run["run_date"] != timeutil.local_date_of(run["start_time"], cfg.timezone):
                self.date.set_value(run["run_date"])   # 曾經手動改過日期
            self.fail_die.setValue(run["fail_die"])
            self.note.setText(run["note"])

        self.form.addRow("Wafer ID", self.wafer)
        self.form.addRow(tr("機台"), self.tool)
        self.form.addRow(tr("開始時間"), self.start)
        self.form.addRow(tr("結束時間"), self.end)
        self.form.addRow(tr("日期"), self.date)
        self.form.addRow("", QLabel(tr("日期不勾選時，依開始時間自動帶入。結束時間勾選後才會記錄。")))
        self.form.addRow("Fail die", self.fail_die)
        self.form.addRow("Issue", self.issue)
        self.form.addRow(tr("備註"), self.note)
        self.resize(600, 400)

    def values(self) -> dict:
        return {
            "wafer_id": self.wafer.text(), "tool_id": self.tool.currentData() or "",
            "start_time": self.start.value(), "end_time": self.end.value(),
            "run_date": self.date.value(), "fail_die": self.fail_die.value(),
            "issue_id": self.issue.currentData(), "note": self.note.text(), "tz": self.cfg.timezone,
        }


class RetestDialog(qh.FormDialog):
    def __init__(self, cfg: AppConfig, retest: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(tr("編輯重測紀錄") if retest else tr("新增重測紀錄"), parent)
        self.start = qh.DateTimeField(cfg.timezone)
        self.end = qh.DateTimeField(cfg.timezone, nullable=True)
        self.note = QLineEdit()
        if retest:
            self.start.set_value(retest["retest_start"])
            self.end.set_value(retest["retest_end"])
            self.note.setText(retest["note"])
        self.form.addRow(tr("重測開始"), self.start)
        self.form.addRow(tr("重測結束"), self.end)
        self.form.addRow(tr("備註"), self.note)
        self.resize(520, 220)

    def values(self) -> dict:
        return {"retest_start": self.start.value(), "retest_end": self.end.value(), "note": self.note.text()}
