"""日報與週報。

報告橫跨五個模組，所以放在外殼這一層。分成兩步：
  build_report()  從資料庫算出報告內容（純資料，不碰 Excel，可以單獨測試）
  write_report()  把內容寫成排好版的 Excel

設計重點是一眼看出「當日／本週／累計」的差異：
  日報的每個指標並排三欄：當日、本週（週一到報告日）、累計。
  週報並排：週一到週日每一天、本週合計、累計。
  另一張表列出未關閉數量在各時間點的變化（週初 → … → 期末）與增減。
各模組的明細頁裡，當日有異動的列標黃底，本週有異動的列標藍底。

所有數字都由紀錄即時計算，和畫面上的時間統計是同一份資料來源。
週次採 ISO 8601：一週從週一開始，日期以設定的時區為準。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..actions.models import Action, ActionCategory, ActionField
from ..core import services as core
from ..core import timeutil
from ..core.export import format_table
from ..core.i18n import tr
from ..core.models import Party, PendingReason
from ..core.statuses import CANCELLED, CLOSED, IN_PROGRESS, MONITORING, OPEN, PENDING, TERMINAL
from ..events.models import Event, EventLog, EventStage, EventType
from ..issues.models import Issue, IssueLog
from ..runs.models import Run
from ..sat.models import SatCategory, SatTest, SatTestLog
from ..version import APP_NAME

DAILY, WEEKLY = "daily", "weekly"
MODULES = ["issues", "runs", "sat", "events", "actions"]
ACTIVE_STATUSES = [OPEN, IN_PROGRESS, PENDING, MONITORING]
DAY_FILL, WEEK_FILL, TOTAL_FILL = "FFF2CC", "DDEBF7", "EDEDED"


@dataclass
class ReportOptions:
    kind: str = DAILY            # daily / weekly
    date: str = ""               # 當地日期 YYYY-MM-DD；週報給那一週裡的任何一天
    issues: bool = True
    runs: bool = True
    sat: bool = True
    events: bool = True
    actions: bool = True
    log: bool = True             # 附「異動紀錄」頁
    idle: bool = True            # 明細頁也列出本週沒有異動的未關閉項目

    def to_dict(self) -> dict:
        return {name: getattr(self, name) for name in [*MODULES, "log", "idle"]}

    @classmethod
    def from_saved(cls, kind: str, date: str, saved: Optional[dict]) -> "ReportOptions":
        options = cls(kind=kind, date=date)
        for name, value in (saved or {}).items():
            if name in options.to_dict() and isinstance(value, bool):
                setattr(options, name, value)
        return options


@dataclass
class Sheet:
    name: str
    headers: list
    rows: list
    marks: list                  # 每一列的標記："day" 當日有異動 / "week" 本週有異動 / ""
    title: str = ""


@dataclass
class ReportData:
    kind: str
    title: str
    week_label: str
    date: str
    lines: list                  # 總覽頁上方的說明文字
    activity_columns: list
    activity_rows: list          # [(模組, 指標, [各欄的值])]
    snapshot_columns: list
    snapshot_rows: list          # [(模組, 狀態, [各時間點的值], 增減)]
    sheets: list = field(default_factory=list)
    filename: str = ""


# ---------------------------------------------------------------- 讀資料

@dataclass
class _Tracked:
    """一個可追蹤的模組（Issue、測試、事件）在報告裡需要的東西。"""
    key: str
    label: str
    items: list
    logs: dict                               # 項目 id → 依時間排序的紀錄
    headers: list
    cells: Callable                          # (項目, 期末那筆紀錄) → 明細頁的識別欄位
    title: Callable                          # 項目 → 異動紀錄頁上的名稱


def _load_logs(session: Session, log_model, fk: str) -> dict:  # noqa: ANN001
    grouped: dict = {}
    for log in session.scalars(select(log_model).order_by(log_model.changed_at, log_model.id)):
        grouped.setdefault(getattr(log, fk), []).append(log)
    return grouped


def _flat(text: Optional[str]) -> str:
    return " ".join((text or "").split())


def _tracked_modules(session: Session, options: ReportOptions) -> list[_Tracked]:
    parties = {p.id: p.name for p in session.scalars(select(Party))}
    result = []
    if options.issues:
        paths = core.category_paths(session)
        result.append(_Tracked(
            "issues", "Issues", list(session.scalars(select(Issue).order_by(Issue.id))),
            _load_logs(session, IssueLog, "issue_id"),
            [tr("編號"), tr("機台"), tr("子模組"), tr("分類"), tr("問題描述"), tr("下一步")],
            lambda i, _log: [f"#{i.id}", i.tool_id, i.submodule or "", paths.get(i.category_id, ""),
                             i.description, i.next_action or ""],
            lambda i: f"[{i.tool_id}] {_flat(i.description)}"))
    if options.sat:
        categories = {c.id: c.name for c in session.scalars(select(SatCategory))}
        result.append(_Tracked(
            "sat", "SAT", list(session.scalars(select(SatTest).order_by(SatTest.id))),
            _load_logs(session, SatTestLog, "test_id"),
            [tr("編號"), tr("機台"), tr("大分類"), tr("測試名稱"), tr("結果"), tr("要做什麼"), tr("下一步")],
            lambda t, _log: [f"#{t.id}", t.tool_id, categories.get(t.category_id, ""), t.title,
                             (t.result or "") + (f" ({t.result_note})" if t.result_note else ""),
                             t.description or "", t.next_action or ""],
            lambda t: f"[{t.tool_id}] {t.title}"))
    if options.events:
        types = {t.id: t.name for t in session.scalars(select(EventType))}
        stages = {s.id: s.name for s in session.scalars(select(EventStage))}
        result.append(_Tracked(
            "events", "Events", list(session.scalars(select(Event).order_by(Event.id))),
            _load_logs(session, EventLog, "event_id"),
            [tr("編號"), tr("類型"), tr("標題"), tr("階段"), tr("預定日期"), tr("相關對象"), tr("機台"),
             tr("描述"), tr("下一步")],
            lambda e, log: [f"#{e.id}", types.get(e.type_id, ""), e.title, stages.get(log.stage_id, ""),
                            e.target_date or "", parties.get(e.related_party_id, ""), e.tool_id or "",
                            e.description or "", e.next_action or ""],
            lambda e: f"[{types.get(e.type_id, '')}] {e.title}"))
    return result


# ---------------------------------------------------------------- 計算

def _in(moment: str, start: Optional[str], end: str) -> bool:
    return (start is None or moment >= start) and moment < end


def _state_at(logs: list, moment: str):  # noqa: ANN202
    """某個時間點（不含）之前的最後一筆紀錄；那時還沒開立就回傳 None。"""
    state = None
    for log in logs:
        if log.changed_at >= moment:
            break
        state = log
    return state


def _activity(module: _Tracked, start: Optional[str], end: str) -> dict:
    counts = {"new": 0, "closed": 0, "cancelled": 0, "reopened": 0, "updates": 0, "stage": 0,
              "Pass": 0, "Fail": 0, "NA": 0}
    for item in module.items:
        logs = module.logs.get(item.id, [])
        previous_stage = None
        for log in logs:
            stage = getattr(log, "stage_id", None)
            if _in(log.changed_at, start, end):
                if log.old_status is None:
                    counts["new"] += 1
                else:
                    counts["updates"] += 1
                    if stage != previous_stage:
                        counts["stage"] += 1
                    if log.new_status == CLOSED and log.old_status != CLOSED:
                        counts["closed"] += 1
                        result = getattr(item, "result", None)
                        if result in ("Pass", "Fail", "NA"):
                            counts[result] += 1
                    if log.new_status == CANCELLED and log.old_status != CANCELLED:
                        counts["cancelled"] += 1
                    if log.old_status in TERMINAL and log.new_status not in TERMINAL:
                        counts["reopened"] += 1
            previous_stage = stage
    return counts


def _snapshot(module: _Tracked, moment: str, stale_days: int, tz: str) -> dict:
    """某個時間點的未關閉數量。久未更新與已過預定日期也以那個時間點為準。"""
    counts = {status: 0 for status in ACTIVE_STATUSES}
    counts.update(stale=0, overdue=0)
    reference_day = timeutil.local_date_of(timeutil.add_seconds(moment, -1), tz)
    for item in module.items:
        state = _state_at(module.logs.get(item.id, []), moment)
        if state is None or state.new_status in TERMINAL:
            continue
        counts[state.new_status] += 1
        if timeutil.seconds_between(state.changed_at, moment) > stale_days * 86400:
            counts["stale"] += 1
        target = getattr(item, "target_date", None)
        if target and target < reference_day:
            counts["overdue"] += 1
    return counts


def _chain(logs: list, start: str, end: str, reasons: dict) -> str:
    """一段期間內的狀態變化，例如「Open → In Progress → Pending（等料）」。沒有異動回傳空字串。"""
    inside = [log for log in logs if _in(log.changed_at, start, end)]
    if not inside:
        return ""

    def name(log) -> str:  # noqa: ANN001
        if log.new_status == PENDING and log.pending_reason_id in reasons:
            return PENDING + tr("（") + reasons[log.pending_reason_id] + tr("）")
        return log.new_status

    before = _state_at(logs, start)
    steps = [tr("新開立")] if before is None else [name(before)]
    notes = 0
    for log in inside:
        label = name(log)
        if label != steps[-1]:
            steps.append(label)
        elif log.old_status is not None:
            notes += 1
    text = " → ".join(steps)
    if notes:
        text += tr("（") + tr("進度更新 {n} 筆").format(n=notes) + tr("）")
    return text


def _hours(seconds: Optional[float]):  # noqa: ANN202
    return "" if seconds is None else round(seconds / 3600, 2)


# ---------------------------------------------------------------- 組報告

def default_filename(options: ReportOptions) -> str:
    """檔名帶 ISO 週數與日期，例如 ToolTrack_Daily_2026-W50_2026-12-11.xlsx。"""
    week = timeutil.iso_week_label(options.date)
    if options.kind == WEEKLY:
        monday = timeutil.week_start(options.date)
        return f"{APP_NAME}_Weekly_{week}_{monday}_{timeutil.add_days(monday, 6)}.xlsx"
    return f"{APP_NAME}_Daily_{week}_{options.date}.xlsx"


def build_report(session: Session, options: ReportOptions, tz: str, stale_days: int = 7,
                 now: Optional[str] = None) -> ReportData:
    now = now or timeutil.now_iso()
    date = options.date or timeutil.today_local(tz, now)
    options.date = date
    daily = options.kind != WEEKLY
    monday = timeutil.week_start(date)
    sunday = timeutil.add_days(monday, 6)
    week = timeutil.iso_week_label(date)

    def at(day: str, add: int = 0) -> str:
        return timeutil.local_date_start_iso(day, tz, add_days=add)

    def day_label(day: str) -> str:
        return f"{timeutil.weekday_name(day)} {day[5:]}"

    week_begin = at(monday)
    if daily:
        day_begin, end = at(date), at(date, 1)
        windows = [(tr("當日") + f" {date[5:]}", day_begin, end), (tr("本週") + f" {week[5:]}", week_begin, end)]
        points = [(tr("週初"), week_begin, week_begin), (tr("前一日"), day_begin, week_begin),
                  (tr("當日") + f" {date[5:]}", end, day_begin)]
    else:
        day_begin, end = None, at(monday, 7)
        days = [timeutil.add_days(monday, offset) for offset in range(7)]
        windows = [(day_label(day), at(day), at(day, 1)) for day in days]
        windows.append((tr("本週") + f" {week[5:]}", week_begin, end))
        points = [(tr("週初"), week_begin, week_begin)] + [(day_label(day), at(day, 1), at(day)) for day in days]
    windows.append((tr("累計"), None, end))

    reasons = {r.id: r.name for r in session.scalars(select(PendingReason))}
    parties = {p.id: p.name for p in session.scalars(select(Party))}
    tracked = _tracked_modules(session, options)
    runs = list(session.scalars(select(Run).order_by(Run.start_time, Run.id))) if options.runs else []

    # ---- 期間活動：還沒到的日子留白
    def per_window(compute: Callable) -> list:
        return ["" if start is not None and start > now else compute(start, stop) for _label, start, stop in windows]

    activity_rows: list = []
    for module in tracked:
        counts = [None if start is not None and start > now else _activity(module, start, stop)
                  for _label, start, stop in windows]

        def row(metric: str, key: str, module=module, counts=counts) -> None:  # noqa: ANN001
            activity_rows.append((module.label, metric, ["" if c is None else c[key] for c in counts]))

        if module.key == "issues":
            row(tr("新開立"), "new"), row(tr("關閉"), "closed"), row(tr("取消"), "cancelled")
            row(tr("重開"), "reopened"), row(tr("紀錄更新"), "updates")
        elif module.key == "sat":
            row(tr("新增測試"), "new"), row(tr("完成"), "closed")
            row("Pass", "Pass"), row("Fail", "Fail"), row("NA", "NA"), row(tr("紀錄更新"), "updates")
        else:
            row(tr("新增事件"), "new"), row(tr("關閉"), "closed"), row(tr("取消"), "cancelled")
            row(tr("階段變更"), "stage"), row(tr("紀錄更新"), "updates")
    if options.runs:
        def started(start, stop) -> list:  # noqa: ANN001
            return [r for r in runs if _in(r.start_time, start, stop)]

        activity_rows += [
            ("Runs", tr("跑貨片數"), per_window(lambda a, b: len(started(a, b)))),
            ("Runs", tr("完成片數"), per_window(lambda a, b: sum(1 for r in started(a, b) if r.end_time))),
            ("Runs", tr("Fail die 合計"), per_window(lambda a, b: sum(r.fail_die for r in started(a, b)))),
            ("Runs", tr("重測次數"), per_window(
                lambda a, b: sum(1 for r in runs for x in r.retests if _in(x.retest_start, a, b)))),
            ("Runs", tr("跑貨時間（小時）"), per_window(lambda a, b: _hours(sum(
                timeutil.seconds_between(r.start_time, r.end_time) for r in started(a, b) if r.end_time)))),
        ]

    todo = list(session.scalars(select(Action).order_by(Action.id))) if options.actions else []

    def finished(action, moment: str) -> bool:  # noqa: ANN001
        return bool(action.done_at) and action.done_at < moment

    if options.actions:
        activity_rows += [
            ("Actions", tr("新增"), per_window(lambda a, b: sum(1 for x in todo if _in(x.created_at, a, b)))),
            ("Actions", tr("完成"), per_window(
                lambda a, b: sum(1 for x in todo if x.done_at and _in(x.done_at, a, b)))),
        ]

    # ---- 未關閉數量在各時間點的變化
    snapshot_rows: list = []
    for module in tracked:
        shots = [None if begins > now else _snapshot(module, min(moment, now), stale_days, tz)
                 for _label, moment, begins in points]

        def srow(label: str, pick: Callable, module=module, shots=shots) -> None:  # noqa: ANN001
            values = ["" if shot is None else pick(shot) for shot in shots]
            filled = [value for value in values if value != ""]
            snapshot_rows.append((module.label, label, values, filled[-1] - filled[0] if filled else ""))

        for status in ACTIVE_STATUSES:
            srow(status, lambda shot, status=status: shot[status])
        srow(tr("未關閉合計"), lambda shot: sum(shot[status] for status in ACTIVE_STATUSES))
        srow(tr("久未更新（超過 {n} 天）").format(n=stale_days), lambda shot: shot["stale"])
        if module.key == "events":
            srow(tr("已過預定日期"), lambda shot: shot["overdue"])

    if options.actions:
        def waiting(moment: str) -> dict:
            day = timeutil.local_date_of(timeutil.add_seconds(moment, -1), tz)
            pending = [x for x in todo if x.created_at < moment and not finished(x, moment)]
            return {"open": len(pending), "overdue": sum(1 for x in pending if x.due_date and x.due_date < day)}

        shots = [None if begins > now else waiting(min(moment, now)) for _label, moment, begins in points]
        for label, key in ((tr("未完成"), "open"), (tr("已過期限"), "overdue")):
            values = ["" if shot is None else shot[key] for shot in shots]
            filled = [value for value in values if value != ""]
            snapshot_rows.append(("Actions", label, values, filled[-1] - filled[0] if filled else ""))

    # ---- 各模組的明細頁
    sheets: list[Sheet] = []
    period = f"{week}　{date}" if daily else f"{week}　{monday} ～ {sunday}"
    limit = min(end, now)
    for module in tracked:
        rows = []
        for item in module.items:
            logs = module.logs.get(item.id, [])
            state = _state_at(logs, end)
            if state is None:
                continue
            week_chain = _chain(logs, week_begin, end, reasons)
            day_chain = _chain(logs, day_begin, end, reasons) if daily else ""
            if not week_chain and (state.new_status in TERMINAL or not options.idle):
                continue
            mark = "day" if day_chain else ("week" if week_chain else "")
            notes = [log.note for log in logs if _in(log.changed_at, week_begin, end) and log.note]
            idle_days = max(0, timeutil.seconds_between(state.changed_at, limit)) // 86400
            cells = [*module.cells(item, state), state.new_status, reasons.get(state.pending_reason_id, ""),
                     parties.get(state.party_id, "")]
            if daily:
                cells.append(day_chain)
            cells += [week_chain, _flat(notes[-1]) if notes else "",
                      timeutil.format_local(logs[0].changed_at, tz), timeutil.format_local(state.changed_at, tz),
                      idle_days if state.new_status not in TERMINAL else ""]
            rows.append((({"day": 0, "week": 1}.get(mark, 2)), item.id, cells, mark))
        rows.sort(key=lambda entry: entry[:2])
        headers = [*module.headers, tr("期末狀態"), tr("Pending 原因"), tr("等待對象")]
        if daily:
            headers.append(tr("當日異動"))
        headers += [tr("本週異動"), tr("本週最新說明"), tr("開立時間"), tr("最後紀錄"), tr("未更新天數")]
        sheets.append(Sheet(module.label, headers, [entry[2] for entry in rows], [entry[3] for entry in rows],
                            f"{module.label}　{period}"))

    if options.runs:
        rows, marks = [], []
        for run in runs:
            if not _in(run.start_time, week_begin, end):
                continue
            day = timeutil.local_date_of(run.start_time, tz)
            total = sum(timeutil.seconds_between(x.retest_start, x.retest_end) for x in run.retests if x.retest_end)
            rows.append([timeutil.iso_week_label(day), day, timeutil.weekday_name(day), run.wafer_id,
                         run.tool_id or "", timeutil.format_local(run.start_time, tz),
                         timeutil.format_local(run.end_time, tz),
                         _hours(timeutil.seconds_between(run.start_time, run.end_time) if run.end_time else None),
                         run.fail_die, len(run.retests), _hours(total) if run.retests else "",
                         f"#{run.issue_id}" if run.issue_id else "", run.note or ""])
            marks.append("day" if daily and _in(run.start_time, day_begin, end) else "week")
        sheets.insert(1 if options.issues else 0, Sheet(
            "Runs", [tr("週次"), tr("日期"), tr("星期"), "Wafer ID", tr("機台"), tr("開始"), tr("結束"),
                     tr("跑貨時間（小時）"), "Fail die", tr("重測次數"), tr("重測時間（小時）"), "Issue", tr("備註")],
            rows, marks, f"Runs　{period}"))

    if options.actions:
        categories = {c.id: c.name for c in session.scalars(select(ActionCategory))}
        custom = list(session.scalars(select(ActionField).where(ActionField.is_active == 1)
                                      .order_by(ActionField.sort_order, ActionField.id)))
        last_day = timeutil.local_date_of(timeutil.add_seconds(limit, -1), tz)

        def changes(action, start: str) -> str:  # noqa: ANN001
            steps = [tr("新增")] if _in(action.created_at, start, end) else []
            if action.done_at and _in(action.done_at, start, end):
                steps.append(tr("完成"))
            return " → ".join(steps)

        rows = []
        for action in todo:
            if action.created_at >= end:
                continue
            done = finished(action, end)
            week_change = changes(action, week_begin)
            day_change = changes(action, day_begin) if daily else ""
            if not week_change and (done or not options.idle):
                continue
            mark = "day" if day_change else ("week" if week_change else "")
            late = bool(action.due_date) and not done and action.due_date < last_day
            filled = {value.field_id: value.value for value in action.values}
            cells = [f"#{action.id}", action.tool_id or "", categories.get(action.category_id, ""),
                     _flat(action.content), action.owner or "", action.due_date or "",
                     *[filled.get(field.id, "") for field in custom],
                     tr("已完成") if done else (tr("已過期限") if late else tr("未完成"))]
            if daily:
                cells.append(day_change)
            cells += [week_change, timeutil.format_local(action.created_at, tz),
                      timeutil.format_local(action.done_at, tz) if done else ""]
            rows.append(({"day": 0, "week": 1}.get(mark, 2), action.id, cells, mark))
        rows.sort(key=lambda entry: entry[:2])
        headers = [tr("編號"), tr("機台"), tr("分類"), tr("內容"), tr("負責人"), tr("期限"),
                   *[field.name for field in custom], tr("期末狀態")]
        if daily:
            headers.append(tr("當日異動"))
        headers += [tr("本週異動"), tr("建立時間"), tr("完成時間")]
        sheets.append(Sheet("Actions", headers, [entry[2] for entry in rows], [entry[3] for entry in rows],
                            f"Actions　{period}"))

    if options.log and tracked:
        stage_names = {s.id: s.name for s in session.scalars(select(EventStage))}
        entries = []
        for module in tracked:
            for item in module.items:
                for log in module.logs.get(item.id, []):
                    if not _in(log.changed_at, week_begin, end):
                        continue
                    day = timeutil.local_date_of(log.changed_at, tz)
                    entries.append((log.changed_at, [
                        timeutil.iso_week_label(day), day, timeutil.weekday_name(day),
                        timeutil.format_local(log.changed_at, tz)[11:], module.label, f"#{item.id}",
                        module.title(item), log.old_status or tr("（開立）"), log.new_status,
                        reasons.get(log.pending_reason_id, ""), parties.get(log.party_id, ""),
                        stage_names.get(getattr(log, "stage_id", None), ""), _flat(log.note),
                    ], "day" if daily and _in(log.changed_at, day_begin, end) else "week"))
        entries.sort(key=lambda entry: entry[0])
        sheets.append(Sheet(
            tr("異動紀錄"), [tr("週次"), tr("日期"), tr("星期"), tr("時間"), tr("模組"), tr("編號"), tr("項目"),
                         tr("原狀態"), tr("新狀態"), tr("Pending 原因"), tr("等待對象"), tr("階段"), tr("說明")],
            [entry[1] for entry in entries], [entry[2] for entry in entries], tr("異動紀錄") + f"　{period}"))

    if daily:
        lines = [tr("報告日期：{week}　{date}（{weekday}）").format(week=week, date=date,
                                                              weekday=timeutil.weekday_name(date)),
                 tr("本週：{start} ～ {end}（週一至週日）。本週的數字統計到報告日期當天為止。").format(
                     start=monday, end=sunday)]
    else:
        lines = [tr("報告週次：{week}　{start} ～ {end}（週一至週日）").format(week=week, start=monday, end=sunday)]
    lines += [tr("累計：從最早的資料到報告期間結束為止。"),
              tr("產生時間：{time}（{tz}）").format(time=timeutil.format_local(now, tz), tz=tz)]

    return ReportData(
        kind=options.kind, title=tr("ToolTrack 日報") if daily else tr("ToolTrack 週報"), week_label=week,
        date=date, lines=lines, activity_columns=[label for label, _start, _stop in windows],
        activity_rows=activity_rows, snapshot_columns=[label for label, _moment, _begins in points],
        snapshot_rows=snapshot_rows, sheets=sheets, filename=default_filename(options))


# ---------------------------------------------------------------- 寫成 Excel

def write_report(path: str | Path, data: ReportData) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    def fill(color: str) -> PatternFill:
        return PatternFill("solid", start_color=color, end_color=color)

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    # ---- 總覽
    sheet = book.active
    sheet.title = tr("總覽")
    sheet["A1"] = data.title
    sheet["A1"].font = Font(bold=True, size=16)
    for offset, line in enumerate(data.lines):
        sheet.cell(row=2 + offset, column=1, value=line)
    row = 3 + len(data.lines)

    def section(title: str, headers: list, body: list, top: int) -> int:
        """寫一張小表：模組名稱只在每個模組的第一列出現。回傳下一個可以用的列號。"""
        sheet.cell(row=top, column=1, value=title).font = Font(bold=True, size=12)
        for column, header in enumerate(headers, start=1):
            sheet.cell(row=top + 1, column=column, value=header)
        previous = None
        for offset, cells in enumerate(body):
            for column, value in enumerate(cells, start=1):
                sheet.cell(row=top + 2 + offset, column=column, value=value)
            module = sheet.cell(row=top + 2 + offset, column=1)
            if module.value == previous:
                module.value = None
            else:
                previous = module.value
        format_table(sheet, top=top + 1, columns=len(headers), rows=len(body), autofilter=False, freeze=False)
        for offset in range(len(body)):
            sheet.cell(row=top + 2 + offset, column=1).font = Font(bold=True)
        return top + len(body) + 3

    activity_top = row
    headers = [tr("模組"), tr("指標"), *data.activity_columns]
    row = section(tr("期間活動"), headers, [[module, metric, *values] for module, metric, values
                                           in data.activity_rows], row)
    # 用底色分出三組：當日（或每一天）、本週、累計
    total_column, week_column = len(headers), len(headers) - 1
    for offset in range(len(data.activity_rows)):
        line = activity_top + 2 + offset
        sheet.cell(row=line, column=total_column).fill = fill(TOTAL_FILL)
        sheet.cell(row=line, column=week_column).fill = fill(WEEK_FILL)
        if data.kind == DAILY:
            sheet.cell(row=line, column=3).fill = fill(DAY_FILL)

    snapshot_top = row
    headers = [tr("模組"), tr("狀態"), *data.snapshot_columns, tr("增減")]
    section(tr("未關閉數量（各時間點）"), headers,
            [[module, label, *values, delta] for module, label, values, delta in data.snapshot_rows], row)
    delta_column = len(headers)
    for offset, (_module, label, _values, delta) in enumerate(data.snapshot_rows):
        line = snapshot_top + 2 + offset
        cell = sheet.cell(row=line, column=delta_column)
        cell.number_format = "+0;-0;0"
        if isinstance(delta, int) and delta:
            cell.font = Font(bold=True, color="C00000" if delta > 0 else "00803C")   # 增加紅、減少綠
        if label in (tr("未關閉合計"), tr("未完成")):
            for column in range(2, delta_column + 1):
                bold = sheet.cell(row=line, column=column)
                bold.font = Font(bold=True, color=bold.font.color)
    sheet.column_dimensions["A"].width = max(sheet.column_dimensions["A"].width or 0, 12)

    # ---- 各明細頁
    if data.kind == DAILY:
        legend = tr("黃底：當日有異動　　藍底：本週有異動　　無底色：本週沒有異動、但還沒關閉")
    else:
        legend = tr("藍底：本週有異動　　無底色：本週沒有異動、但還沒關閉")
    for detail in data.sheets:
        page = book.create_sheet(detail.name[:31])
        page["A1"] = detail.title or detail.name
        page["A1"].font = Font(bold=True, size=14)
        if tr("期末狀態") in detail.headers:
            page["A2"] = legend
        elif data.kind == DAILY:                       # 跑貨與異動紀錄只列本週的資料，沒有「沒異動」這一種
            page["A2"] = tr("黃底：當日　　藍底：本週其他日子")
        page["A2"].font = Font(color="7F7F7F")
        top = 4
        for column, header in enumerate(detail.headers, start=1):
            page.cell(row=top, column=column, value=header)
        for offset, cells in enumerate(detail.rows):
            for column, value in enumerate(cells, start=1):
                page.cell(row=top + 1 + offset, column=column, value=value)
        format_table(page, top=top, columns=len(detail.headers), rows=len(detail.rows))
        for offset, mark in enumerate(detail.marks):
            color = {"day": DAY_FILL, "week": WEEK_FILL}.get(mark)
            if color:
                for column in range(1, len(detail.headers) + 1):
                    page.cell(row=top + 1 + offset, column=column).fill = fill(color)
        if not detail.rows:
            page.cell(row=top + 1, column=1, value=tr("（這段期間沒有資料）")).font = Font(color="7F7F7F")

    # 列印或轉 PDF 時：橫向，整張表縮成一頁寬
    from openpyxl.worksheet.properties import PageSetupProperties

    for page in book.worksheets:
        page.page_setup.orientation = "landscape"
        page.page_setup.fitToWidth = 1
        page.page_setup.fitToHeight = 0
        page.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    book.save(path)
    return path
