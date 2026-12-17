"""Issue 模組的規則與查詢。不碰畫面，可單獨測試。

狀態、Pending 原因、紀錄與時間統計的規則在共用核心（core/workflow.py），
這裡只處理 issue 自己的欄位。所有時間參數都是 ISO 8601 UTC 字串，now 只在測試時傳入。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import services as core
from ..core import timeutil
from ..core import workflow as wf
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Category, Tool
from ..core.workflow_stats import METRICS
from .models import CANCELLED, OPEN, Issue, IssueLog

VIEWS = wf.VIEWS
flow = wf.Workflow(Issue, IssueLog, "issue_id", lambda: tr("找不到這筆 issue"))


def _check_fields(session: Session, tool_id: str, description: str,
                  category_id: Optional[int]) -> tuple[str, str]:
    tool_id = (tool_id or "").strip()
    if not tool_id or session.get(Tool, tool_id) is None:
        raise ValidationError(tr("請選擇機台"))
    description = (description or "").strip()
    if not description:
        raise ValidationError(tr("請填寫問題描述"))
    if category_id is not None and session.get(Category, category_id) is None:
        raise ValidationError(tr("找不到這個分類"))
    return tool_id, description


# ---------------------------------------------------------------- 新增與修改

def create_issue(session: Session, *, tool_id: str, description: str, submodule: str = "",
                 category_id: Optional[int] = None, next_action: str = "",
                 opened_at: Optional[str] = None, now: Optional[str] = None) -> Issue:
    """開立 issue，並自動寫入第一筆紀錄（NULL → Open）。"""
    now = now or timeutil.now_iso()
    tool_id, description = _check_fields(session, tool_id, description, category_id)
    opened_at = wf.resolve_time(opened_at, now)
    issue = Issue(tool_id=tool_id, submodule=(submodule or "").strip(), category_id=category_id,
                  description=description, status=OPEN, next_action=(next_action or "").strip(),
                  created_at=opened_at, updated_at=now)
    session.add(issue)
    session.flush()
    flow.start(session, issue, opened_at, now)
    return issue


def update_issue(session: Session, issue_id: int, *, tool_id: str, description: str,
                 submodule: str = "", category_id: Optional[int] = None, next_action: str = "",
                 opened_at: Optional[str] = None, now: Optional[str] = None) -> Issue:
    """修改基本資料。狀態要用 change_status 改，才會留下紀錄。opened_at 有給就一併更正開立時間。"""
    issue = flow.get(session, issue_id)
    tool_id, description = _check_fields(session, tool_id, description, category_id)
    issue.tool_id = tool_id
    issue.description = description
    issue.submodule = (submodule or "").strip()
    issue.category_id = category_id
    issue.next_action = (next_action or "").strip()
    issue.updated_at = now or timeutil.now_iso()
    session.flush()
    flow.set_opened_at(session, issue_id, opened_at, now)
    return issue


def change_status(session: Session, issue_id: int, new_status: str, *,
                  pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
                  note: str = "", changed_at: Optional[str] = None,
                  now: Optional[str] = None) -> IssueLog:
    """改狀態或補充進度，每次都寫一筆 issue_log。"""
    return flow.change_status(session, issue_id, new_status, pending_reason_id=pending_reason_id,
                              party_id=party_id, note=note, changed_at=changed_at, now=now)


def add_note(session: Session, issue_id: int, note: str, *, changed_at: Optional[str] = None,
             now: Optional[str] = None) -> IssueLog:
    """只補充進度，不改狀態。"""
    return flow.add_note(session, issue_id, note, changed_at=changed_at, now=now)


def edit_log(session: Session, log_id: int, *, changed_at: Optional[str] = None,
             note: Optional[str] = None, new_status: Optional[str] = None,
             pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
             now: Optional[str] = None) -> IssueLog:
    """事後更正某筆紀錄：時間、說明、狀態、Pending 原因與對象。時間必須維持在前後兩筆之間。"""
    return flow.edit_log(session, log_id, changed_at=changed_at, note=note, new_status=new_status,
                         pending_reason_id=pending_reason_id, party_id=party_id, now=now)


def delete_usage(session: Session, issue_id: int) -> dict:
    """刪除前的提醒用：這筆 issue 有幾筆狀態紀錄、有幾筆跑貨或 SAT 連結到它。"""
    return flow.usage(session, issue_id)


def delete_issue(session: Session, issue_id: int) -> dict:
    """刪除整筆 issue 與它的全部狀態紀錄。連結到它的跑貨與 SAT 不會刪，只解除連結。"""
    return flow.delete(session, issue_id)


def delete_log(session: Session, log_id: int, now: Optional[str] = None) -> IssueLog:
    """刪除一筆紀錄（開立紀錄除外），狀態依剩下的紀錄重新整理。"""
    return flow.delete_log(session, log_id, now)


def undo_last_log(session: Session, issue_id: int, now: Optional[str] = None) -> IssueLog:
    """刪除最後一筆紀錄，狀態退回上一筆。用來更正填錯的狀態變更。"""
    return flow.undo_last(session, issue_id, now)


def get_logs(session: Session, issue_id: int) -> list[IssueLog]:
    return flow.logs(session, issue_id)


# ---------------------------------------------------------------- 查詢

def _row(issue: Issue, reasons: dict, parties: dict, paths: dict) -> dict:
    party = parties.get(issue.party_id)
    return {
        "id": issue.id, "tool_id": issue.tool_id, "status": issue.status,
        "pending_reason_id": issue.pending_reason_id,
        "pending_reason": reasons.get(issue.pending_reason_id, ""),
        "party_id": issue.party_id, "party": party.name if party else "",
        "submodule": issue.submodule or "", "category_id": issue.category_id,
        "category": paths.get(issue.category_id, ""),
        "description": issue.description, "next_action": issue.next_action or "",
        "created_at": issue.created_at, "closed_at": issue.closed_at, "updated_at": issue.updated_at,
    }


def issue_rows(session: Session, *, view: str = "open", status: Optional[str] = None,
               tool_id: Optional[str] = None, keyword: str = "", stale_days: int = 7,
               now: Optional[str] = None) -> list[dict]:
    """追蹤清單。view：open 未關閉 / pending / stale 久未更新 / all 全部。"""
    now = now or timeutil.now_iso()
    stmt = select(Issue).order_by(Issue.tool_id, Issue.id)
    if tool_id:
        stmt = stmt.where(Issue.tool_id == tool_id)
    if status:
        stmt = stmt.where(Issue.status == status)
    issues = list(session.scalars(stmt))
    last_changed = flow.last_changed(session)
    reasons, parties, _types = wf.names(session)
    paths = core.category_paths(session)
    keyword = (keyword or "").strip().lower()

    rows = []
    for issue in issues:
        last_at = last_changed.get(issue.id, issue.created_at)
        stale, idle = wf.staleness(issue.status, last_at, now, stale_days)
        if not wf.in_view(view, issue.status, stale):
            continue
        row = _row(issue, reasons, parties, paths)
        row.update(last_changed_at=last_at, idle_seconds=idle, stale=stale)
        if keyword:
            haystack = " ".join(str(row[k]) for k in
                                ("id", "tool_id", "submodule", "category", "description", "next_action",
                                 "pending_reason", "party")).lower()
            if keyword not in haystack:
                continue
        rows.append(row)
    return rows


def issue_detail(session: Session, issue_id: int, now: Optional[str] = None) -> dict:
    """單一 issue 的資料、紀錄、時間軸區段與統計。"""
    issue = flow.get(session, issue_id)
    reasons, parties, _types = wf.names(session)
    item = _row(issue, reasons, parties, core.category_paths(session))
    return {"item": item, "issue": item, **flow.detail(session, issue_id, now)}


def list_submodules(session: Session) -> list[str]:
    values = session.scalars(select(Issue.submodule).distinct().order_by(Issue.submodule))
    return [v for v in values if v]


def issue_choices(session: Session, tool_id: Optional[str] = None, limit: int = 500) -> list[tuple[int, str]]:
    """給其他模組連結 issue 用的下拉選項，新的在前。"""
    stmt = select(Issue).order_by(Issue.id.desc()).limit(limit)
    if tool_id:
        stmt = stmt.where(Issue.tool_id == tool_id)
    result = []
    for issue in session.scalars(stmt):
        text = " ".join(issue.description.split())
        result.append((issue.id, f"#{issue.id} [{issue.tool_id}] {text[:50]}"))
    return result


# ---------------------------------------------------------------- 彙總統計

def aggregate_stats(session: Session, *, tool_id: Optional[str] = None,
                    category_id: Optional[int] = None, submodule: Optional[str] = None,
                    date_from: Optional[str] = None, date_to: Optional[str] = None,
                    now: Optional[str] = None) -> dict:
    """依條件彙總。Cancelled 的 issue 不列入。

    date_from / date_to 是 issue 開立時間的範圍（UTC，含起不含迄）。
    category_id 會包含底下所有子分類。
    """
    stmt = select(Issue).where(Issue.status != CANCELLED).order_by(Issue.id)
    if tool_id:
        stmt = stmt.where(Issue.tool_id == tool_id)
    if category_id is not None:
        stmt = stmt.where(Issue.category_id.in_(core.descendant_ids(session, category_id)))
    if submodule:
        stmt = stmt.where(Issue.submodule == submodule)
    if date_from:
        stmt = stmt.where(Issue.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Issue.created_at < date_to)
    issues = list(session.scalars(stmt))

    all_stats, summary = flow.summarize(session, issues, now)
    paths = core.category_paths(session)
    summary["per_issue"] = [{
        "id": issue.id, "tool_id": issue.tool_id, "category": paths.get(issue.category_id, ""),
        "submodule": issue.submodule or "", "status": issue.status, "created_at": issue.created_at,
        "reopen_count": stats.reopen_count, **{name: getattr(stats, name) for name in METRICS},
    } for issue, stats in zip(issues, all_stats)]
    return summary
