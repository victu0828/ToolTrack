"""匯出日報／週報前的選項：哪一天（或哪一週）、要包含哪些內容。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QVBoxLayout, QWidget

from ..core import qt_helpers as qh
from ..core import timeutil
from ..core.config import AppConfig
from ..core.i18n import tr
from .report import DAILY, MODULES, WEEKLY, ReportOptions, default_filename


class ReportDialog(qh.FormDialog):
    """日報與週報各自記住上一次勾選的內容，切換報告類型時會換成那一種的勾選。"""

    def __init__(self, cfg: AppConfig, kind: str = DAILY, parent: Optional[QWidget] = None):
        super().__init__(tr("匯出報告"), parent)
        self.cfg = cfg
        self._kind = kind

        self.kind = QComboBox()
        qh.fill_combo(self.kind, [(DAILY, tr("日報（Daily）")), (WEEKLY, tr("週報（Weekly）"))], kind)
        self.date = qh.DateField()
        self.date.set_value(timeutil.today_local(cfg.timezone))
        self.period = QLabel()
        self.period.setWordWrap(True)

        self.checks = {
            "issues": QCheckBox(tr("Issues 問題紀錄")),
            "runs": QCheckBox(tr("Runs 量產追蹤")),
            "sat": QCheckBox(tr("SAT 測試")),
            "events": QCheckBox(tr("Events 事件")),
            "actions": QCheckBox(tr("Actions 待辦")),
            "log": QCheckBox(tr("附上異動紀錄（本週每一筆狀態變更）")),
            "idle": QCheckBox(tr("明細也列出本週沒有異動、但還沒關閉的項目")),
        }
        modules, extras = QWidget(), QWidget()
        for box, names in ((modules, MODULES), (extras, ["log", "idle"])):
            layout = QVBoxLayout(box)
            layout.setContentsMargins(0, 0, 0, 0)
            for name in names:
                layout.addWidget(self.checks[name])

        self.form.addRow(tr("報告類型"), self.kind)
        self.form.addRow(tr("日期"), self.date)
        self.form.addRow(tr("期間"), self.period)
        self.form.addRow(tr("包含模組"), modules)
        self.form.addRow(tr("其他內容"), extras)
        hint = QLabel(tr("總覽頁一定會有：日報並排「當日／本週／累計」，週報並排「每一天／本週／累計」。"
                         "日報與週報的勾選會各自記住。"))
        hint.setWordWrap(True)
        self.form.addRow("", hint)

        self._load(kind)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.date.edit.dateChanged.connect(lambda _date: self._show_period())
        self._show_period()
        self.resize(560, 450)

    def _load(self, kind: str) -> None:
        saved = ReportOptions.from_saved(kind, "", self.cfg.report_options.get(kind)).to_dict()
        for name, box in self.checks.items():
            box.setChecked(saved[name])

    def _kind_changed(self) -> None:
        """換報告類型：先記下剛才那一種的勾選，再換成另一種上次的勾選。"""
        self.cfg.report_options[self._kind] = self._checked()
        self._kind = self.kind.currentData()
        self._load(self._kind)
        self._show_period()

    def _checked(self) -> dict:
        return {name: box.isChecked() for name, box in self.checks.items()}

    def _show_period(self) -> None:
        date = self.date.value()
        week, monday = timeutil.iso_week_label(date), timeutil.week_start(date)
        if self.kind.currentData() == WEEKLY:
            text = tr("{week}　{start} ～ {end}（週一至週日）").format(
                week=week, start=monday, end=timeutil.add_days(monday, 6))
        else:
            text = tr("{week}　{date}（{weekday}）").format(week=week, date=date,
                                                        weekday=timeutil.weekday_name(date))
        self.period.setText(text + "\n" + tr("檔名：{name}").format(name=default_filename(self.options())))

    def options(self) -> ReportOptions:
        return ReportOptions(kind=self.kind.currentData(), date=self.date.value(), **self._checked())

    def values(self) -> dict:
        return {"options": self.options()}
