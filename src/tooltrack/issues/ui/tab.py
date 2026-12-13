"""Issues 分頁：追蹤清單與統計兩個子頁。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from .. import service
from .stats_view import StatsView
from .tracking import TrackingView


class IssuesTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.tracking = TrackingView(cfg, Session)
        self.stats = StatsView(cfg, Session)
        self.pages = QTabWidget()
        self.pages.addTab(self.tracking, tr("追蹤"))
        self.pages.addTab(self.stats, tr("時間統計"))
        self.pages.currentChanged.connect(lambda _index: self.refresh())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)

    def refresh(self) -> None:
        self.pages.currentWidget().refresh()

    # ---- 提供給其他模組的介面（由主視窗轉交，模組之間不直接互相呼叫） ----

    def create_issue(self, tool_id: Optional[str], description: str) -> Optional[int]:
        """開啟「新增 Issue」對話框並預先填好內容，回傳新 issue 的編號。"""
        return self.tracking.new_issue(tool_id, description)

    def issue_choices(self, tool_id: Optional[str] = None) -> list[tuple[int, str]]:
        with session_scope(self.Session) as s:
            return service.issue_choices(s, tool_id)
