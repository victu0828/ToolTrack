"""事件模組的規則與查詢。不碰畫面，可單獨測試。

一筆事件 = 一件不分機台的事（等前段 wafer、新機台 move-in…）。
狀態、Pending 原因、紀錄與時間統計的規則和 issue 相同，都在共用核心（core/workflow.py）；
這裡處理事件自己的欄位：類型、階段、預定日期、相關對象、相關機台。

階段是每個類型自己定義的清單。改階段和改狀態一樣會寫一筆紀錄，
紀錄上的 stage_id 是「這筆紀錄之後所在的階段」，各階段停留多久就由它計算。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import timeutil
from ..core import workflow as wf
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Party, Tool
from ..core.statuses import CANCELLED, OPEN, TERMINAL
from ..core.workflow_stats import METRICS, terminal_index
from .models import Event, EventLog, EventStage, EventType

KEEP = object()          # change_status 的 stage_id 預設值：階段不動
OVERDUE = "overdue"      # 多出來的檢視：已過預定日期
flow = wf.Workflow(Event, EventLog, "event_id", lambda: tr("找不到這筆事件"))


def _name(value: Optional[str]) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(tr("名稱不可空白"))
    return text


def _date(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(tr("日期格式錯誤")) from exc


def _days_between(start: str, end: str) -> int:
    return (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days


# ---------------------------------------------------------------- 類型與階段

def list_types(session: Session, active_only: bool = False) -> list[EventType]:
    stmt = select(EventType).order_by(EventType.sort_order, EventType.id)
    if active_only:
        stmt = stmt.where(EventType.is_active == 1)
    return list(session.scalars(stmt))


def save_type(session: Session, type_id: Optional[int], name: str, sort_order: int = 0,
              is_active: bool = True) -> EventType:
    obj = session.get(EventType, type_id) if type_id else EventType()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    obj.name = _name(name)
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


def list_stages(session: Session, type_id: Optional[int] = None, active_only: bool = False) -> list[EventStage]:
    stmt = select(EventStage).order_by(EventStage.type_id, EventStage.sort_order, EventStage.id)
    if type_id is not None:
        stmt = stmt.where(EventStage.type_id == type_id)
    if active_only:
        stmt = stmt.where(EventStage.is_active == 1)
    return list(session.scalars(stmt))


def save_stage(session: Session, stage_id: Optional[int], type_id: Optional[int], name: str,
               sort_order: int = 0, is_active: bool = True) -> EventStage:
    obj = session.get(EventStage, stage_id) if stage_id else EventStage()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    if not type_id or session.get(EventType, type_id) is None:
        raise ValidationError(tr("請選擇事件類型"))
    if obj.id is not None and obj.type_id != type_id:
        in_use = session.scalar(select(Event.id).where(Event.stage_id == obj.id).limit(1))
        if in_use is not None:
            raise ValidationError(tr("這個階段已有事件使用，不能搬到別的類型"))
    obj.type_id = type_id
    obj.name = _name(name)
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


def _check_stage(session: Session, type_id: int, stage_id: Optional[int],
                 current: Optional[int] = None) -> Optional[int]:
    """階段必須屬於這個類型；停用的階段只有原本就在那個階段時才能保留。"""
    if not stage_id:
        return None
    stage = session.get(EventStage, stage_id)
    if stage is None or stage.type_id != type_id:
        raise ValidationError(tr("這個階段不屬於所選的事件類型"))
    if not stage.is_active and stage.id != current:
        raise ValidationError(tr("這個階段已停用，請選擇其他階段"))
    return stage.id


def _stage_name(session: Session, stage_id: Optional[int]) -> str:
    stage = session.get(EventStage, stage_id) if stage_id else None
    return stage.name if stage else "-"


# ---------------------------------------------------------------- 新增與修改

def _check_fields(session: Session, type_id: Optional[int], title: str, related_party_id: Optional[int],
                  tool_id: Optional[str], target_date: Optional[str]) -> dict:
    kind = session.get(EventType, type_id) if type_id else None
    if kind is None:
        raise ValidationError(tr("請選擇事件類型"))
    title = (title or "").strip()
    if not title:
        raise ValidationError(tr("請填寫標題"))
    if related_party_id and session.get(Party, related_party_id) is None:
        raise ValidationError(tr("找不到這個對象"))
    tool_id = (tool_id or "").strip() or None
    if tool_id and session.get(Tool, tool_id) is None:
        raise ValidationError(tr("找不到這台機台"))
    return {"type_id": kind.id, "title": title, "related_party_id": related_party_id or None,
            "tool_id": tool_id, "target_date": _date(target_date)}


def create_event(session: Session, *, type_id: int, title: str, description: str = "",
                 stage_id: Optional[int] = None, related_party_id: Optional[int] = None,
                 tool_id: Optional[str] = None, target_date: Optional[str] = None, next_action: str = "",
                 opened_at: Optional[str] = None, now: Optional[str] = None) -> Event:
    """開立事件，並自動寫入第一筆紀錄（NULL → Open）。機台、對象、預定日期、階段都可以不填。"""
    now = now or timeutil.now_iso()
    fields = _check_fields(session, type_id, title, related_party_id, tool_id, target_date)
    stage_id = _check_stage(session, fields["type_id"], stage_id)
    opened_at = wf.resolve_time(opened_at, now)
    event = Event(**fields, description=(description or "").strip(), status=OPEN, stage_id=stage_id,
                  next_action=(next_action or "").strip(), created_at=opened_at, updated_at=now)
    session.add(event)
    session.flush()
    flow.start(session, event, opened_at, now).stage_id = stage_id
    session.flush()
    return event


def update_event(session: Session, event_id: int, *, type_id: int, title: str, description: str = "",
                 related_party_id: Optional[int] = None, tool_id: Optional[str] = None,
                 target_date: Optional[str] = None, next_action: str = "",
                 opened_at: Optional[str] = None, now: Optional[str] = None) -> Event:
    """修改基本資料。狀態與階段要用 change_status 改，才會留下紀錄。opened_at 有給就一併更正開立時間。

    換了類型時，原本的階段不屬於新類型，會自動清空並寫一筆紀錄。
    """
    now = now or timeutil.now_iso()
    event = flow.get(session, event_id)
    fields = _check_fields(session, type_id, title, related_party_id, tool_id, target_date)
    if fields["type_id"] != event.type_id and event.stage_id is not None:
        old_type, new_type = session.get(EventType, event.type_id), session.get(EventType, fields["type_id"])
        tag = f"Type: {old_type.name} → {new_type.name}. Stage: {_stage_name(session, event.stage_id)} → -"
        changed_at = max(now, flow.logs(session, event_id)[-1].changed_at)
        log = flow.change_status(session, event_id, event.status, pending_reason_id=event.pending_reason_id,
                                 party_id=event.party_id, note=tag, changed_at=changed_at,
                                 now=max(now, changed_at))
        event.stage_id = log.stage_id = None
    for name, value in fields.items():
        setattr(event, name, value)
    event.description = (description or "").strip()
    event.next_action = (next_action or "").strip()
    event.updated_at = now
    session.flush()
    flow.set_opened_at(session, event_id, opened_at, now)
    return event


def change_status(session: Session, event_id: int, new_status: str, *, stage_id=KEEP,  # noqa: ANN001
                  pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
                  note: str = "", changed_at: Optional[str] = None, now: Optional[str] = None) -> EventLog:
    """改狀態、改階段或補充進度，每次都寫一筆紀錄。

    stage_id 不給代表階段不動，給 None 代表清空。
    階段有變動時，紀錄的說明會自動帶上「Stage: 舊 → 新」，所以只改階段時不用另外寫說明。
    """
    event = flow.get(session, event_id)
    old_stage = event.stage_id
    new_stage = old_stage if stage_id is KEEP else _check_stage(session, event.type_id, stage_id, old_stage)
    tag = ""
    if new_stage != old_stage:
        tag = f"Stage: {_stage_name(session, old_stage)} → {_stage_name(session, new_stage)}"
    log_note = wf.tagged_note(session, tag, note, new_status, pending_reason_id)
    log = flow.change_status(session, event_id, new_status, pending_reason_id=pending_reason_id,
                             party_id=party_id, note=log_note, changed_at=changed_at, now=now)
    event.stage_id = log.stage_id = new_stage
    session.flush()
    return log


def add_note(session: Session, event_id: int, note: str, *, changed_at: Optional[str] = None,
             now: Optional[str] = None) -> EventLog:
    """只補充進度，不改狀態也不改階段。"""
    event = flow.get(session, event_id)
    return change_status(session, event_id, event.status, pending_reason_id=event.pending_reason_id,
                         party_id=event.party_id, note=note, changed_at=changed_at, now=now)


def _sync_stage(session: Session, event_id: int) -> None:
    """事件目前的階段 = 最後一筆紀錄的階段。

    中途換過類型的話，舊紀錄的階段可能不屬於現在的類型，這時就清空。
    """
    event = flow.get(session, event_id)
    last = flow.logs(session, event_id)[-1]
    stage = session.get(EventStage, last.stage_id) if last.stage_id else None
    event.stage_id = stage.id if stage is not None and stage.type_id == event.type_id else None
    session.flush()


def edit_log(session: Session, log_id: int, *, changed_at: Optional[str] = None,
             note: Optional[str] = None, new_status: Optional[str] = None,
             pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
             stage_id=KEEP, now: Optional[str] = None) -> EventLog:  # noqa: ANN001
    """事後更正某筆紀錄：時間、說明、狀態、Pending 原因與對象、階段。

    stage_id 不給代表階段不動。紀錄上的階段是「這筆紀錄之後所在的階段」，
    改了之後各階段停留時間會跟著重算；改的是最後一筆時，事件目前的階段也跟著變。
    """
    log = flow.edit_log(session, log_id, changed_at=changed_at, note=note, new_status=new_status,
                        pending_reason_id=pending_reason_id, party_id=party_id, now=now)
    if stage_id is not KEEP and (stage_id or None) != log.stage_id:
        event = flow.get(session, log.event_id)
        log.stage_id = _check_stage(session, event.type_id, stage_id)
        session.flush()
    _sync_stage(session, log.event_id)
    return log


def delete_usage(session: Session, event_id: int) -> dict:
    return flow.usage(session, event_id)


def delete_event(session: Session, event_id: int) -> dict:
    """刪除整筆事件與它的全部狀態紀錄。"""
    return flow.delete(session, event_id)


def delete_log(session: Session, log_id: int, now: Optional[str] = None) -> EventLog:
    """刪除一筆紀錄（開立紀錄除外），狀態與階段依剩下的紀錄重新整理。"""
    last = flow.delete_log(session, log_id, now)
    _sync_stage(session, last.event_id)
    return last


def undo_last_log(session: Session, event_id: int, now: Optional[str] = None) -> EventLog:
    """刪除最後一筆紀錄，狀態與階段都退回上一筆。用來更正填錯的變更。"""
    previous = flow.undo_last(session, event_id, now)
    _sync_stage(session, event_id)
    return previous


def get_logs(session: Session, event_id: int) -> list[EventLog]:
    return flow.logs(session, event_id)


# ---------------------------------------------------------------- 階段時間

def stage_durations(logs: list, now: str) -> list[tuple[int, int]]:
    """每個階段累計停留的秒數：[(stage_id, 秒)]，依第一次進入的順序。

    和狀態時間一樣由相鄰兩筆紀錄的 changed_at 相減；事件結束後就不再累計。
    """
    ended = terminal_index(logs)
    if ended is not None:
        logs = logs[: ended + 1]
    totals: dict[int, int] = {}
    for index, log in enumerate(logs):
        last = index == len(logs) - 1
        if last and ended is not None:
            break
        end = now if last else logs[index + 1].changed_at
        if log.stage_id is not None:
            seconds = max(0, timeutil.seconds_between(log.changed_at, end))
            totals[log.stage_id] = totals.get(log.stage_id, 0) + seconds
    return list(totals.items())


# ---------------------------------------------------------------- 查詢

def _lookups(session: Session) -> dict:
    types = {t.id: t for t in session.scalars(select(EventType))}
    stages = {s.id: s for s in session.scalars(select(EventStage))}
    reasons, parties, _types = wf.names(session)
    return {"types": types, "stages": stages, "reasons": reasons, "parties": parties}


def _row(event: Event, look: dict, today: str) -> dict:
    kind, stage = look["types"].get(event.type_id), look["stages"].get(event.stage_id)
    party, related = look["parties"].get(event.party_id), look["parties"].get(event.related_party_id)
    overdue = bool(event.target_date) and event.status not in TERMINAL and event.target_date < today
    return {
        "id": event.id, "status": event.status,
        "type_id": event.type_id, "type": kind.name if kind else "",
        "title": event.title, "description": event.description or "",
        "stage_id": event.stage_id, "stage": stage.name if stage else "",
        # 分組時的排列順序：先照類型，再照階段在設定頁的排序
        "stage_rank": ((kind.sort_order, kind.id) if kind else (0, 0)) + ((stage.sort_order, stage.id) if stage else (0, 0)),
        "pending_reason_id": event.pending_reason_id,
        "pending_reason": look["reasons"].get(event.pending_reason_id, ""),
        "party_id": event.party_id, "party": party.name if party else "",
        "related_party_id": event.related_party_id, "related_party": related.name if related else "",
        "tool_id": event.tool_id, "tool": event.tool_id or "",
        "target_date": event.target_date or "", "overdue": overdue,
        "days_overdue": _days_between(event.target_date, today) if overdue else 0,
        "next_action": event.next_action or "",
        "created_at": event.created_at, "closed_at": event.closed_at, "updated_at": event.updated_at,
    }


def list_events(session: Session, *, view: str = "open", status: Optional[str] = None,
                tool_id: Optional[str] = None, type_id: Optional[int] = None, keyword: str = "",
                stale_days: int = 7, today: Optional[str] = None, now: Optional[str] = None) -> list[dict]:
    """追蹤清單。view：open 未關閉 / pending / stale 久未更新 / overdue 已過預定日期 / all 全部。

    today 是當地日期（YYYY-MM-DD），用來判斷預定日期過了沒；不給就用 now 的 UTC 日期。
    """
    now = now or timeutil.now_iso()
    today = today or now[:10]
    stmt = select(Event).order_by(Event.id)
    if tool_id:
        stmt = stmt.where(Event.tool_id == tool_id)
    if status:
        stmt = stmt.where(Event.status == status)
    if type_id:
        stmt = stmt.where(Event.type_id == type_id)
    events = list(session.scalars(stmt))
    last_changed = flow.last_changed(session)
    look = _lookups(session)
    keyword = (keyword or "").strip().lower()

    rows = []
    for event in events:
        last_at = last_changed.get(event.id, event.created_at)
        stale, idle = wf.staleness(event.status, last_at, now, stale_days)
        row = _row(event, look, today)
        if view == OVERDUE:
            if not row["overdue"]:
                continue
        elif not wf.in_view(view, event.status, stale):
            continue
        row.update(last_changed_at=last_at, idle_seconds=idle, stale=stale)
        if keyword:
            haystack = " ".join(str(row[k]) for k in
                                ("id", "type", "title", "description", "stage", "tool", "related_party",
                                 "next_action", "pending_reason", "party", "target_date")).lower()
            if keyword not in haystack:
                continue
        rows.append(row)
    return rows


def get_detail(session: Session, event_id: int, today: Optional[str] = None,
               now: Optional[str] = None) -> dict:
    """單一事件的資料、紀錄、時間軸區段、狀態統計，以及各階段停留時間。"""
    now = now or timeutil.now_iso()
    event = flow.get(session, event_id)
    look = _lookups(session)
    stage_times = [(look["stages"][stage_id].name if stage_id in look["stages"] else "?", seconds)
                   for stage_id, seconds in stage_durations(flow.logs(session, event_id), now)]
    detail = flow.detail(session, event_id, now)
    stage_of = {log.id: log.stage_id for log in flow.logs(session, event_id)}
    for entry in detail["logs"]:          # 紀錄表格與編輯紀錄的視窗需要每一筆的階段
        entry["stage_id"] = stage_of.get(entry["id"])
        stage = look["stages"].get(entry["stage_id"])
        entry["stage"] = stage.name if stage else ""
    return {"item": _row(event, look, today or now[:10]), "stage_times": stage_times, **detail}


# ---------------------------------------------------------------- 彙總統計

def aggregate_stats(session: Session, *, tool_id: Optional[str] = None, type_id: Optional[int] = None,
                    date_from: Optional[str] = None, date_to: Optional[str] = None,
                    today: Optional[str] = None, now: Optional[str] = None) -> dict:
    """依條件彙總。Cancelled 的事件不列入。另外統計已過預定日期的筆數。"""
    now = now or timeutil.now_iso()
    today = today or now[:10]
    stmt = select(Event).where(Event.status != CANCELLED).order_by(Event.id)
    if tool_id:
        stmt = stmt.where(Event.tool_id == tool_id)
    if type_id:
        stmt = stmt.where(Event.type_id == type_id)
    if date_from:
        stmt = stmt.where(Event.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Event.created_at < date_to)
    events = list(session.scalars(stmt))

    all_stats, summary = flow.summarize(session, events, now)
    look = _lookups(session)
    rows = [_row(event, look, today) for event in events]
    summary["overdue"] = sum(1 for row in rows if row["overdue"])
    summary["per_event"] = [{
        "id": row["id"], "type": row["type"], "title": row["title"], "status": row["status"],
        "stage": row["stage"], "target_date": row["target_date"], "tool": row["tool"],
        "related_party": row["related_party"], "created_at": row["created_at"],
        "reopen_count": stats.reopen_count, **{name: getattr(stats, name) for name in METRICS},
    } for row, stats in zip(rows, all_stats)]
    return summary
