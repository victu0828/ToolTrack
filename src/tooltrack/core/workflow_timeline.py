"""時間軸：把各段狀態依持續時間的比例畫成一條橫條。"""

from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .statuses import CANCELLED, CLOSED, IN_PROGRESS, MONITORING, OPEN, PENDING, STATUSES
from .workflow_stats import Segment

STATUS_COLORS = {
    OPEN: "#8d99ae",
    IN_PROGRESS: "#2a7de1",
    PENDING: "#f2a900",
    MONITORING: "#2e9e5b",
    CLOSED: "#4a4e57",
    CANCELLED: "#c2c5cc",
}

MARGIN = 6
BAR_HEIGHT = 26


class TimelineBar(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._segments: Sequence[Segment] = []
        self._tips: Sequence[str] = []
        self._rects: list[QRect] = []
        self.setMinimumHeight(BAR_HEIGHT + 34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_segments(self, segments: Sequence[Segment], tips: Sequence[str] = ()) -> None:
        self._segments = list(segments)
        self._tips = list(tips)
        self.update()

    def segment_rects(self) -> list[QRect]:
        """每一段在畫面上的位置，寬度與持續時間成比例，加總剛好填滿可用寬度。"""
        width = max(1, self.width() - 2 * MARGIN)
        weights = [max(0, seg.seconds) for seg in self._segments]
        if sum(weights) == 0:
            weights = [1] * len(weights)
        total = sum(weights) or 1
        rects, done = [], 0
        for weight in weights:
            left = MARGIN + round(width * done / total)
            done += weight
            right = MARGIN + round(width * done / total)
            rects.append(QRect(left, MARGIN, max(2, right - left), BAR_HEIGHT))
        return rects

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self._rects = self.segment_rects()
        for seg, rect in zip(self._segments, self._rects):
            color = QColor(STATUS_COLORS.get(seg.status, "#999999"))
            painter.fillRect(rect, color)
            if seg.ongoing:   # 還在進行中的那一段加上斜線
                painter.fillRect(rect, QBrush(QColor(255, 255, 255, 110), Qt.BrushStyle.BDiagPattern))
            painter.setPen(QPen(self.palette().window().color(), 1))
            painter.drawRect(rect)

        # 圖例：只列出有出現的狀態
        used = [name for name in STATUSES if any(seg.status == name for seg in self._segments)]
        x, y = MARGIN, MARGIN + BAR_HEIGHT + 8
        metrics = painter.fontMetrics()
        for name in used:
            painter.fillRect(QRect(x, y, 12, 12), QColor(STATUS_COLORS[name]))
            painter.setPen(self.palette().windowText().color())
            painter.drawText(x + 16, y + 11, name)
            x += 16 + metrics.horizontalAdvance(name) + 14
        painter.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001, N802
        position = event.position().toPoint()
        for index, rect in enumerate(self._rects):
            if rect.contains(position) and index < len(self._tips):
                QToolTip.showText(event.globalPosition().toPoint(), self._tips[index], self)
                return
        QToolTip.hideText()
