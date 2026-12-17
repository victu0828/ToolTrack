"""可追蹤項目共用的畫面元件：更新狀態對話框、編輯紀錄對話框、詳細頁。

Issue 與測試（SAT 分頁）共用，各自繼承後補上自己的欄位。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QLabel, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QVBoxLayout, QWidget,
)

from . import qt_helpers as qh
from . import services as core
from . import timeutil
from .config import AppConfig
from .db import session_scope
from .i18n import tr
from .statuses import PENDING, STATUSES
from .workflow_stats import IssueStats
from .workflow_timeline import TimelineBar


def pending_label(reason: str, party: str = "") -> str:
    """例如「（等客戶（Fab）：Fab A）」。"""
    return tr("（") + reason + (tr("：") + party if party else "") + tr("）")


def metric_labels() -> dict[str, str]:
    return {
        "open_seconds": tr("等待處理"),
        "in_progress_seconds": tr("處理時間"),
        "pending_seconds": tr("卡住時間（合計）"),
        "monitoring_seconds": tr("監控時間"),
        "total_seconds": tr("總時程"),
    }


def stats_lines(stats: IssueStats, reason_names: dict, party_names: dict) -> list[tuple[str, str]]:
    """詳細頁上顯示的指標，一列一項。"""
    fmt = timeutil.format_duration
    lines = [
        (tr("等待處理"), fmt(stats.open_seconds)),
        (tr("處理時間"), fmt(stats.in_progress_seconds)),
        (tr("卡住時間（合計）"), fmt(stats.pending_seconds)),
    ]
    for reason_id, seconds in sorted(stats.pending_by_reason.items(), key=lambda pair: -pair[1]):
        lines.append(("    " + tr("原因：") + reason_names.get(reason_id, "?"), fmt(seconds)))
    for party_id, seconds in sorted(stats.pending_by_party.items(), key=lambda pair: -pair[1]):
        lines.append(("    " + tr("對象：") + party_names.get(party_id, "?"), fmt(seconds)))
    total_label = tr("總時程") if stats.finished else tr("總時程（到目前為止）")
    lines += [
        (tr("監控時間"), fmt(stats.monitoring_seconds)),
        (total_label, fmt(stats.total_seconds)),
        (tr("重開次數"), str(stats.reopen_count)),
    ]
    return lines


# ---------------------------------------------------------------- 對話框

class StatusDialog(qh.FormDialog):
    """改狀態或補充進度。

    狀態選 Pending 時出現原因選單；原因有連結類型時，再出現該類型的對象選單。
    item 需要的內容：id, status, tool_id, pending_reason_id, party_id。
    """

    def __init__(self, cfg: AppConfig, Session, item: dict, last_changed_at: str = "",  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        super().__init__(self.title_text() + f"  #{item['id']}", parent)
        self.item = self.issue = item

        with session_scope(Session) as s:
            current_reason, current_party = item.get("pending_reason_id"), item.get("party_id")
            self._reasons = {r.id: (r.name, r.party_type_id, bool(r.requires_note))
                             for r in core.list_pending_reasons(s)
                             if r.is_active or r.id == current_reason}
            self._parties = [(p.id, p.name, p.type_id) for p in core.list_parties(s)
                             if p.is_active or p.id == current_party]
            tool = next((t for t in core.list_tools(s) if t.tool_id == item["tool_id"]), None)
            self._default_party = tool.customer_id if tool else None

        self.status = QComboBox()
        qh.fill_combo(self.status, [(name, name) for name in STATUSES], item["status"])
        self.reason = QComboBox()
        qh.fill_combo(self.reason, [(rid, name) for rid, (name, _t, _n) in self._reasons.items()],
                      item.get("pending_reason_id"))
        self.party = QComboBox()
        self.time = qh.DateTimeField(cfg.timezone)
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText(self.note_placeholder())
        self.hint = QLabel()
        self.hint.setWordWrap(True)

        self.form.addRow(*[QLabel(text) for text in self.current_row()])
        self.form.addRow(self.status_row_label(), self.status)
        self.form.addRow(tr("Pending 原因"), self.reason)
        self.form.addRow(tr("等待對象"), self.party)
        self.add_extra_rows()
        self.form.addRow(tr("時間"), self.time)
        self.form.addRow(tr("說明"), self.note)
        self.form.addRow("", self.hint)
        if last_changed_at:
            self._last_text = tr("上一筆紀錄的時間：{t}（新時間不可比它早）").format(
                t=timeutil.format_local(last_changed_at, cfg.timezone, seconds=True))
        else:
            self._last_text = ""

        self.status.currentIndexChanged.connect(self._sync)
        self.reason.currentIndexChanged.connect(self._sync)
        self._sync()
        self.resize(600, 460)

    # ---- 繼承時可以改的地方

    def title_text(self) -> str:
        return tr("更新狀態／進度")

    def current_row(self) -> tuple[str, str]:
        """最上面那一列唯讀的資訊：(標籤, 內容)。"""
        return tr("目前狀態"), self.item["status"]

    def status_row_label(self) -> str:
        return tr("新狀態")

    def note_placeholder(self) -> str:
        return tr("進度說明（狀態沒改變時必填）")

    def add_extra_rows(self) -> None:
        """在「時間」上方加自己的欄位（例如測試的結果）。"""

    def extra_hints(self) -> list[str]:
        return []

    # ----

    def linked_type(self) -> Optional[int]:
        """目前選的原因連結到哪個對象類型；不需要選對象時回傳 None。"""
        if self.status.currentData() != PENDING:
            return None
        reason = self._reasons.get(self.reason.currentData())
        return reason[1] if reason else None

    def _sync(self) -> None:
        pending = self.status.currentData() == PENDING
        type_id = self.linked_type()
        self.form.setRowVisible(self.reason, pending)
        self.form.setRowVisible(self.party, bool(type_id))

        hints = []
        if type_id:
            choices = [(pid, name) for pid, name, tid in self._parties if tid == type_id]
            wanted = self.party.currentData()
            valid = {pid for pid, _ in choices}
            if wanted not in valid:
                wanted = next((pid for pid in (self.item.get("party_id"), self._default_party)
                               if pid in valid), None)
            if not choices:
                choices = [(None, tr("（沒有可選的對象）"))]
                hints.append(tr("這個類型還沒有對象，請先到「設定」的往來對象新增。"))
            qh.fill_combo(self.party, choices, wanted)
        reason = self._reasons.get(self.reason.currentData())
        if pending and reason and reason[2]:
            hints.append(tr("選這個原因時，說明必填。"))
        hints += self.extra_hints()
        if self._last_text:
            hints.append(self._last_text)
        self.hint.setText("\n".join(hints))

    def values(self) -> dict:
        pending = self.status.currentData() == PENDING
        return {
            "new_status": self.status.currentData(),
            "pending_reason_id": self.reason.currentData() if pending else None,
            "party_id": self.party.currentData() if self.linked_type() else None,
            "changed_at": self.time.value(),
            "note": self.note.toPlainText(),
        }


class LogEditDialog(StatusDialog):
    """事後更正一筆紀錄：狀態、Pending 原因與對象、時間、說明都可以改。

    畫面和「更新狀態」相同，差別是它改的是既有的那一筆，不會新增紀錄。
    item：這筆紀錄所屬的項目（需要 id 與 tool_id）；log：要改的紀錄。
    """

    def __init__(self, cfg: AppConfig, Session, item: dict, log: dict,  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        self.log = log
        entry = {**item, "status": log["new_status"], "pending_reason_id": log.get("pending_reason_id"),
                 "party_id": log.get("party_id")}
        super().__init__(cfg, Session, entry, "", parent)
        self.time.set_value(log["changed_at"])
        self.note.setPlainText(log.get("note", ""))

    def title_text(self) -> str:
        return tr("編輯紀錄")

    def current_row(self) -> tuple[str, str]:
        return tr("原狀態"), self.log.get("old_status") or tr("（開立）")

    def status_row_label(self) -> str:
        return tr("狀態")

    def note_placeholder(self) -> str:
        return ""

    def extra_hints(self) -> list[str]:
        return [tr("時間必須在前後兩筆紀錄之間。存檔後，下一筆紀錄的「原狀態」與目前的狀態會跟著更新，"
                   "時間統計也會重算。")]


# ---------------------------------------------------------------- 詳細頁

class DetailPanel(QWidget):
    """單一項目的詳細頁：標題、說明、時間軸、各狀態持續時間、完整紀錄。

    繼承時要提供：key（欄寬記憶用的名稱）、load、headline、meta_lines、save_log、placeholder。
    """

    changed = Signal()
    key = ""

    def __init__(self, cfg: AppConfig, Session, parent: Optional[QWidget] = None):  # noqa: ANN001
        super().__init__(parent)
        self.cfg, self.Session = cfg, Session
        self.item_id: Optional[int] = None
        self._item: dict = {}
        self._logs: list[dict] = []
        self._log_columns = self.extra_log_columns()

        self.title = QLabel()
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        self.title.setFont(font)
        self.title.setWordWrap(True)
        self.meta = QLabel()
        self.meta.setWordWrap(True)
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.timeline = TimelineBar()

        self.stats_table = QTableWidget()
        qh.setup_table(self.stats_table, [tr("指標"), tr("時間")], [3, 2],
                       store=cfg.column_widths, key=f"{self.key}.detail_stats")
        self.log_table = QTableWidget()
        qh.setup_table(self.log_table,
                       [tr("時間"), tr("原狀態"), tr("新狀態"), tr("原因"), tr("對象"),
                        *[header for header, _key in self._log_columns], tr("說明"), tr("輸入時間")],
                       [3, 1.5, 1.5, 1.6, 1.2, *[1.3] * len(self._log_columns), 3, 1.8],
                       store=cfg.column_widths, key=f"{self.key}.detail_logs")
        self.edit_log_button = QPushButton(tr("編輯這筆紀錄"))
        self.edit_log_button.setToolTip(tr("狀態、Pending 原因、對象、時間、說明都可以改"))
        self.edit_log_button.clicked.connect(self.edit_log)
        self.delete_log_button = QPushButton(tr("刪除這筆紀錄"))
        self.delete_log_button.setToolTip(tr("刪掉選取的紀錄，狀態依剩下的紀錄重新整理。開立紀錄不能刪"))
        self.delete_log_button.clicked.connect(self.delete_log)
        self.log_table.doubleClicked.connect(self.edit_log)
        qh.add_context_menu(self.log_table, self.log_actions)

        log_box = QWidget()
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.addWidget(self.log_table, 1)
        log_layout.addLayout(qh.button_row(self.edit_log_button, self.delete_log_button))

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.stats_table)
        splitter.addWidget(log_box)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 0, 0)
        layout.addWidget(self.title)
        layout.addWidget(self.meta)
        layout.addWidget(self.timeline)
        layout.addWidget(splitter, 1)
        self.show_item(None)

    # ---- 繼承時要提供

    def load(self, s, item_id: int) -> dict:  # noqa: ANN001
        """回傳 {"item", "logs", "segments", "stats", "reason_names", "party_names"}。"""
        raise NotImplementedError

    def headline(self, item: dict) -> str:
        return f"#{item['id']}  {item['tool_id']}"

    def meta_lines(self, item: dict) -> list[str]:
        return []

    def save_log(self, s, log_id: int, values: dict) -> None:  # noqa: ANN001
        raise NotImplementedError

    def placeholder(self) -> str:
        return ""

    def extra_stat_lines(self, detail: dict) -> list[tuple[str, str]]:
        """接在指標表格後面的列（例如事件的各階段停留時間）。"""
        return []

    def remove_log(self, s, log_id: int) -> None:  # noqa: ANN001
        """刪除一筆紀錄，其餘紀錄與狀態重新整理。"""
        raise NotImplementedError

    def delete_hint(self) -> str:
        """刪除紀錄前，要多提醒使用者的事。"""
        return ""

    def extra_log_columns(self) -> list[tuple[str, str]]:
        """紀錄表格多出來的欄：[(標題, 紀錄資料的鍵)]，排在「對象」後面。"""
        return []

    def log_dialog(self, log: dict) -> LogEditDialog:
        """編輯紀錄用的對話框。"""
        return LogEditDialog(self.cfg, self.Session, self._item, log, self)

    # ----

    def show_item(self, item_id: Optional[int]) -> None:
        self.item_id = item_id
        if item_id is None:
            self.title.setText(self.placeholder())
            self.meta.setText("")
            self.timeline.set_segments([])
            self.stats_table.setRowCount(0)
            self.log_table.setRowCount(0)
            self._item, self._logs = {}, []
            self.edit_log_button.setEnabled(False)
            self.delete_log_button.setEnabled(False)
            return
        with session_scope(self.Session) as s:
            detail = self.load(s, item_id)
        item, tz = detail["item"], self.cfg.timezone
        self._item, self._logs = item, detail["logs"]
        self.edit_log_button.setEnabled(True)
        self.delete_log_button.setEnabled(len(self._logs) > 1)      # 開立紀錄不能刪

        status = item["status"]
        if item["pending_reason"]:
            status += pending_label(item["pending_reason"], item["party"])
        self.title.setText(f"{self.headline(item)}  {status}")
        self.meta.setText("\n".join(self.meta_lines(item)))

        reason_names, party_names = detail["reason_names"], detail["party_names"]
        tips = []
        for seg in detail["segments"]:
            label = seg.status
            if seg.pending_reason_id:
                label += pending_label(reason_names.get(seg.pending_reason_id, "?"),
                                       party_names.get(seg.party_id, "?") if seg.party_id else "")
            end = tr("現在") if seg.ongoing else timeutil.format_local(seg.end, tz)
            tips.append(f"{label}\n{timeutil.format_local(seg.start, tz)} → {end}\n"
                        f"{timeutil.format_duration(seg.seconds)}")
        self.timeline.set_segments(detail["segments"], tips)

        qh.fill_table(self.stats_table, [*stats_lines(detail["stats"], reason_names, party_names),
                                         *self.extra_stat_lines(detail)])
        qh.fill_table(self.log_table, [[
            timeutil.format_local(log["changed_at"], tz), log["old_status"], log["new_status"],
            log["pending_reason"], log["party"], *[log.get(key, "") for _header, key in self._log_columns],
            " ".join(log["note"].split()), timeutil.format_short(log["created_at"], tz),
        ] for log in self._logs], ids=[log["id"] for log in self._logs])

    def edit_log(self) -> None:
        log_id = qh.selected_id(self.log_table)
        if log_id is None:
            qh.info(self, tr("請先選一筆紀錄"))
            return
        log = next(entry for entry in self._logs if entry["id"] == log_id)
        dialog = self.log_dialog(log)
        dialog.on_submit = lambda values: self._save_log(log_id, values)
        if qh.run_dialog(dialog):
            self.show_item(self.item_id)
            self.changed.emit()

    def log_actions(self) -> list[tuple]:
        """紀錄表格的右鍵選單。"""
        log_id = qh.selected_id(self.log_table)
        if self.item_id is None or log_id is None:
            return []
        actions = [(tr("編輯這筆紀錄"), self.edit_log)]
        if self._logs and log_id != self._logs[0]["id"]:       # 開立紀錄不能刪
            actions.append((tr("刪除這筆紀錄"), self.delete_log))
        return actions

    def delete_log(self) -> None:
        """刪掉選取的紀錄（開立紀錄除外），其餘紀錄與狀態重新整理。"""
        log_id = qh.selected_id(self.log_table)
        if self.item_id is None or log_id is None:
            qh.info(self, tr("請先選一筆紀錄"))
            return
        log = next(entry for entry in self._logs if entry["id"] == log_id)
        if log_id == self._logs[0]["id"]:
            qh.info(self, tr("開立紀錄不能單獨刪除。要把整筆刪掉，請用清單上方的刪除按鈕。"))
            return
        text = tr("確定刪除這筆紀錄？\n\n{when}　{old} → {new}\n\n"
                  "狀態會依剩下的紀錄重新整理，時間統計也會重算。刪除後無法復原。").format(
                      when=timeutil.format_local(log["changed_at"], self.cfg.timezone),
                      old=log["old_status"], new=log["new_status"])
        if self.delete_hint():
            text += "\n" + self.delete_hint()
        if not qh.confirm(self, text):
            return
        ok, _ = qh.guarded(self, self._remove_log, log_id)
        if ok:
            self.show_item(self.item_id)
            self.changed.emit()

    def _remove_log(self, log_id: int) -> None:
        with session_scope(self.Session) as s:
            self.remove_log(s, log_id)

    def _save_log(self, log_id: int, values: dict) -> None:
        with session_scope(self.Session) as s:
            self.save_log(s, log_id, values)
