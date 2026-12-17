"""Events 分頁：事件的追蹤清單與時間統計，操作方式與 Issues 分頁相同。

清單、分組、詳細頁、統計表格等共用的部分在 core/workflow_views.py，
這裡只有事件自己的欄位（類型、階段、預定日期、相關對象、相關機台）。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QTabWidget, QVBoxLayout, QWidget

from ...core import qt_helpers as qh
from ...core import sorting, timeutil
from ...core.config import AppConfig
from ...core.db import session_scope
from ...core.i18n import tr
from ...core.statuses import STATUSES
from ...core.workflow_views import StatsViewBase, TrackingViewBase
from ...core.workflow_widgets import DetailPanel
from .. import service
from .dialogs import EventDialog, EventLogEditDialog, EventStatusDialog


def _today(cfg: AppConfig) -> str:
    """設定時區的今天，用來判斷預定日期過了沒。"""
    return timeutil.local_date_of(timeutil.now_iso(), cfg.timezone)


def _type_choices(s) -> list[tuple]:  # noqa: ANN001
    return [(None, tr("全部類型"))] + [(t.id, t.name) for t in service.list_types(s)]


def _overdue_text(row: dict) -> str:
    return tr("已過預定日期 {n} 天").format(n=row["days_overdue"])


class EventDetail(DetailPanel):
    key = "events"

    def load(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.get_detail(s, item_id, today=_today(self.cfg))

    def placeholder(self) -> str:
        return tr("請從左邊選一筆事件")

    def headline(self, item: dict) -> str:
        return f"#{item['id']}  [{item['type']}] {item['title']}"

    def meta_lines(self, item: dict) -> list[str]:
        lines = []
        if item["stage"]:
            lines.append(tr("階段：") + item["stage"])
        if item["target_date"]:
            text = tr("預定日期：") + item["target_date"]
            if item["overdue"]:
                text += tr("（") + _overdue_text(item) + tr("）")
            lines.append(text)
        if item["related_party"]:
            lines.append(tr("相關對象：") + item["related_party"])
        if item["tool"]:
            lines.append(tr("相關機台：") + item["tool"])
        if item["description"]:
            lines.append(item["description"])
        if item["next_action"]:
            lines.append(tr("下一步：") + item["next_action"])
        return lines

    def extra_stat_lines(self, detail: dict) -> list[tuple[str, str]]:
        return [(tr("階段：") + name, timeutil.format_duration(seconds))
                for name, seconds in detail["stage_times"]]

    def save_log(self, s, log_id: int, values: dict) -> None:  # noqa: ANN001
        service.edit_log(s, log_id, **values)

    def remove_log(self, s, log_id: int) -> None:  # noqa: ANN001
        service.delete_log(s, log_id)

    def extra_log_columns(self) -> list[tuple[str, str]]:
        return [(tr("階段"), "stage")]

    def log_dialog(self, log: dict) -> EventLogEditDialog:
        return EventLogEditDialog(self.cfg, self.Session, self._item, log, self)


class EventTracking(TrackingViewBase):
    key = "events"
    weights = [1.8, 1.7, 3.2, 1.6, 1.5, 2.1, 1.6, 1.3, 1.5, 1.2, 1.9, 1.6, 1.6]
    export_name = "events.xlsx"
    default_group = {"open": "type", "pending": "pending_reason", "stale": "", service.OVERDUE: "", "all": ""}

    # ------------------------------------------------------------ 畫面組成

    def column_headers(self) -> list[str]:
        return [tr("編號"), tr("類型"), tr("標題"), tr("狀態"), tr("階段"), tr("預定日期"), tr("Pending 原因"),
                tr("等待對象"), tr("相關對象"), tr("機台"), tr("下一步"), tr("開立時間"), tr("最後紀錄")]

    def sort_getters(self) -> list:
        by, text = sorting.by, sorting.text
        # 階段照設定頁排的順序（先類型、再階段），不是照名稱
        stage = sorting.named("stage", lambda row: row["stage_rank"] if row["stage"] else None)
        return [by("id"), text("type"), text("title"), sorting.ranked("status", STATUSES), stage,
                by("target_date"), text("pending_reason"), text("party"), text("related_party"), text("tool"),
                text("next_action"), by("created_at"), by("last_changed_at")]

    def group_choices(self) -> list[tuple]:
        return [("type", tr("依類型")), ("status", tr("依狀態")), ("stage", tr("依階段")),
                ("related_party", tr("依相關對象")), ("tool", tr("依機台")),
                ("pending_reason", tr("依 Pending 原因"))]

    def extra_views(self) -> list[tuple]:
        return [(service.OVERDUE, tr("已過預定日期"))]

    def extra_filters(self) -> list[tuple]:
        self.type_combo = QComboBox()
        return [(tr("類型"), self.type_combo)]

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        qh.fill_combo(self.type_combo, _type_choices(s), self.type_combo.currentData())

    def new_label(self) -> str:
        return tr("新增事件")

    def status_label(self) -> str:
        return tr("更新狀態／階段")

    def select_hint(self) -> str:
        return tr("請先選一筆事件")

    def delete_label(self) -> str:
        return tr("刪除事件")

    def item_title(self, row: dict) -> str:
        return f"[{row['type']}] {row['title']}"

    def delete_usage(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_usage(s, item_id)

    def delete_item(self, s, item_id: int) -> dict:  # noqa: ANN001
        return service.delete_event(s, item_id)

    def make_detail(self) -> EventDetail:
        return EventDetail(self.cfg, self.Session)

    def status_dialog(self, row: dict) -> EventStatusDialog:
        return EventStatusDialog(self.cfg, self.Session, row, row["last_changed_at"], self)

    # ------------------------------------------------------------ 清單

    def query(self, s) -> list[dict]:  # noqa: ANN001
        return service.list_events(
            s, view=self.view_combo.currentData(), status=self.status_combo.currentData(),
            tool_id=self.tool_combo.currentData(), type_id=self.type_combo.currentData(),
            keyword=self.keyword.text(), stale_days=self.cfg.stale_days, today=_today(self.cfg))

    def row_texts(self, row: dict, short: bool = True) -> list[str]:
        tz, when = self.cfg.timezone, self.when(short)
        return [f"#{row['id']}", row["type"], row["title"], row["status"], row["stage"], row["target_date"],
                row["pending_reason"], row["party"], row["related_party"], row["tool"], row["next_action"],
                when(row["created_at"], tz), when(row["last_changed_at"], tz)]

    def row_alerts(self, row: dict) -> list[str]:
        """久未更新或已過預定日期，整列都會標紅。"""
        return super().row_alerts(row) + ([_overdue_text(row)] if row["overdue"] else [])

    def refresh(self) -> None:
        super().refresh()
        overdue = sum(1 for row in self.rows if row["overdue"])
        if overdue:
            self.count_label.setText(self.count_label.text() + tr("，")
                                     + tr("{n} 筆已過預定日期").format(n=overdue))

    def sort_groups(self, group_key: str, names: list[str]) -> list[str]:
        """類型照設定頁的排序；階段照所屬類型與階段的排序；其餘同共用的規則。"""
        if group_key == "type":
            order = [self.type_combo.itemText(i) for i in range(self.type_combo.count())]
            rank = {name: (index,) for index, name in enumerate(order)}
        elif group_key == "stage":
            rank = {row["stage"]: row["stage_rank"] for row in self.rows if row["stage"]}
        else:
            return super().sort_groups(group_key, names)
        none = tr("（無）")
        known = sorted((n for n in names if n in rank), key=lambda name: rank[name])
        return known + sorted(n for n in names if n not in rank and n != none) + ([none] if none in names else [])

    def apply_status(self, s, item_id: int, values: dict) -> None:  # noqa: ANN001
        service.change_status(s, item_id, values.pop("new_status"), **values)

    # ------------------------------------------------------------ 動作

    def new_item(self) -> Optional[int]:
        preset = {"type_id": self.type_combo.currentData(), "tool_id": self.tool_combo.currentData()}
        dialog = EventDialog(self.cfg, self.Session, preset=preset, parent=self)
        dialog.on_submit = self._create
        if not qh.run_dialog(dialog):
            return None
        self.show_created(dialog.result_value)
        return dialog.result_value

    def _create(self, values: dict) -> int:
        with session_scope(self.Session) as s:
            return service.create_event(s, **values).id

    def edit_item(self) -> None:
        row = self.current_row()
        if row is None:
            return
        dialog = EventDialog(self.cfg, self.Session, event=row, parent=self)
        dialog.on_submit = lambda values: self._update(row["id"], values)
        if qh.run_dialog(dialog):
            self.refresh()
            self.changed.emit()

    def _update(self, event_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            service.update_event(s, event_id, **values)


class EventStats(StatsViewBase):
    key = "events"
    export_name = "event_stats.xlsx"

    def extra_filters(self) -> list[tuple]:
        self.type_combo = QComboBox()
        return [(tr("類型"), self.type_combo)]

    def refresh_filters(self, s) -> None:  # noqa: ANN001
        qh.fill_combo(self.type_combo, _type_choices(s), self.type_combo.currentData())

    def count_header(self) -> str:
        return tr("事件數")

    def aggregate(self, s, tool_id, date_from, date_to) -> dict:  # noqa: ANN001
        return service.aggregate_stats(s, tool_id=tool_id, type_id=self.type_combo.currentData(),
                                       date_from=date_from, date_to=date_to, today=_today(self.cfg))

    def summary_text(self, result: dict) -> str:
        return tr("共 {n} 筆事件（不含 Cancelled），其中 {o} 筆已過預定日期。重開次數合計 {r}。"
                  "尚未結束的事件以現在時間計算。").format(
                      n=result["count"], o=result["overdue"], r=result["reopen_total"])

    def detail_items(self, result: dict) -> list[dict]:
        return result["per_event"]

    def detail_headers(self) -> list[str]:
        return [tr("編號"), tr("類型"), tr("標題"), tr("狀態"), tr("階段"), tr("預定日期"), tr("相關對象"),
                tr("機台"), tr("開立時間")]

    def detail_cells(self, item: dict) -> list:
        return [item["id"], item["type"], item["title"], item["status"], item["stage"], item["target_date"],
                item["related_party"], item["tool"], timeutil.format_local(item["created_at"], self.cfg.timezone)]


class EventsTab(QWidget):
    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.tracking = EventTracking(cfg, Session)
        self.stats = EventStats(cfg, Session)
        self.pages = QTabWidget()
        self.pages.addTab(self.tracking, tr("追蹤"))
        self.pages.addTab(self.stats, tr("時間統計"))
        self.pages.currentChanged.connect(lambda _index: self.refresh())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)

    def refresh(self) -> None:
        self.pages.currentWidget().refresh()
