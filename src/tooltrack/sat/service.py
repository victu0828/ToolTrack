"""SAT 分頁（測試）的規則與查詢。不碰畫面，可單獨測試。

一筆測試 = 一個測試項目、一個結果。狀態、Pending 原因、紀錄與時間統計的規則
和 issue 相同，都在共用核心（core/workflow.py）；這裡處理測試自己的欄位：
大分類、範本、測試名稱、描述、結果。
"""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import timeutil
from ..core import workflow as wf
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Tool
from ..core.statuses import CANCELLED, CLOSED, OPEN
from ..core.workflow_stats import METRICS
from .models import RESULTS, SatCategory, SatTemplate, SatTest, SatTestLog

NO_RESULT = "none"      # 篩選用：還沒填結果
flow = wf.Workflow(SatTest, SatTestLog, "test_id", lambda: tr("找不到這筆測試"))

_RESULT_ALIASES = {
    "pass": "Pass", "p": "Pass", "ok": "Pass", "o": "Pass",
    "fail": "Fail", "f": "Fail", "ng": "Fail", "x": "Fail",
    "na": "NA", "n/a": "NA", "-": "NA",
}


def normalize_result(text: Optional[str]) -> str:
    """把輸入整理成 Pass / Fail / NA；空白維持空白。"""
    value = (text or "").strip()
    if not value:
        return ""
    result = _RESULT_ALIASES.get(value.lower())
    if result is None:
        raise ValidationError(tr("結果只能是 Pass / Fail / NA：{value}").format(value=value))
    return result


def _name(value: Optional[str]) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(tr("名稱不可空白"))
    return text


# ---------------------------------------------------------------- 大分類

def list_categories(session: Session, active_only: bool = False) -> list[SatCategory]:
    stmt = select(SatCategory).order_by(SatCategory.sort_order, SatCategory.id)
    if active_only:
        stmt = stmt.where(SatCategory.is_active == 1)
    return list(session.scalars(stmt))


def save_category(session: Session, category_id: Optional[int], name: str, sort_order: int = 0,
                  is_active: bool = True) -> SatCategory:
    obj = session.get(SatCategory, category_id) if category_id else SatCategory()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    obj.name = _name(name)
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


# ---------------------------------------------------------------- 範本

def list_templates(session: Session, category_id: Optional[int] = None,
                   active_only: bool = False) -> list[SatTemplate]:
    stmt = select(SatTemplate).order_by(SatTemplate.category_id, SatTemplate.sort_order, SatTemplate.id)
    if category_id is not None:
        stmt = stmt.where(SatTemplate.category_id == category_id)
    if active_only:
        stmt = stmt.where(SatTemplate.is_active == 1)
    return list(session.scalars(stmt))


def save_template(session: Session, template_id: Optional[int], category_id: Optional[int], name: str,
                  description: str = "", sort_order: int = 0, is_active: bool = True) -> SatTemplate:
    obj = session.get(SatTemplate, template_id) if template_id else SatTemplate()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    if not category_id or session.get(SatCategory, category_id) is None:
        raise ValidationError(tr("請選擇大分類"))
    obj.category_id = category_id
    obj.name = _name(name)
    obj.description = (description or "").strip()
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


# ---------------------------------------------------------------- 新增與修改

def _check_fields(session: Session, tool_id: str, category_id: Optional[int], template_id: Optional[int],
                  title: str, description: str) -> dict:
    """檢查並整理欄位。選了範本而名稱或描述留空時，用範本的內容補上。"""
    tool_id = (tool_id or "").strip()
    if not tool_id or session.get(Tool, tool_id) is None:
        raise ValidationError(tr("請選擇機台"))
    category = session.get(SatCategory, category_id) if category_id else None
    if category is None:
        raise ValidationError(tr("請選擇大分類"))
    template = None
    if template_id:
        template = session.get(SatTemplate, template_id)
        if template is None or template.category_id != category.id:
            raise ValidationError(tr("這個範本不屬於所選的大分類"))
    title = (title or "").strip() or (template.name if template else "")
    description = (description or "").strip() or ((template.description or "") if template else "")
    if not title:
        raise ValidationError(tr("請填寫測試名稱"))
    return {"tool_id": tool_id, "category_id": category.id, "template_id": template.id if template else None,
            "title": title, "description": description}


def create_test(session: Session, *, tool_id: str, category_id: int, title: str = "",
                description: str = "", template_id: Optional[int] = None, next_action: str = "",
                opened_at: Optional[str] = None, now: Optional[str] = None) -> SatTest:
    """開立一筆測試，並自動寫入第一筆紀錄（NULL → Open）。"""
    now = now or timeutil.now_iso()
    fields = _check_fields(session, tool_id, category_id, template_id, title, description)
    opened_at = wf.resolve_time(opened_at, now)
    test = SatTest(**fields, status=OPEN, result="", result_note="",
                   next_action=(next_action or "").strip(), created_at=opened_at, updated_at=now)
    session.add(test)
    session.flush()
    flow.start(session, test, opened_at, now)
    return test


def create_from_templates(session: Session, *, tool_id: str, category_id: int,
                          template_ids: Sequence[int], opened_at: Optional[str] = None,
                          now: Optional[str] = None) -> list[SatTest]:
    """批次新增：勾選的每個範本各開成一筆測試。"""
    if not template_ids:
        raise ValidationError(tr("請至少勾選一個範本"))
    now = now or timeutil.now_iso()
    return [create_test(session, tool_id=tool_id, category_id=category_id, template_id=template_id,
                        opened_at=opened_at, now=now) for template_id in template_ids]


def update_test(session: Session, test_id: int, *, tool_id: str, category_id: int, title: str,
                description: str = "", template_id: Optional[int] = None, next_action: str = "",
                opened_at: Optional[str] = None, now: Optional[str] = None) -> SatTest:
    """修改基本資料。狀態與結果要用 change_status 改，才會留下紀錄。opened_at 有給就一併更正開立時間。"""
    test = flow.get(session, test_id)
    fields = _check_fields(session, tool_id, category_id, template_id, title, description)
    for name, value in fields.items():
        setattr(test, name, value)
    test.next_action = (next_action or "").strip()
    test.updated_at = now or timeutil.now_iso()
    session.flush()
    flow.set_opened_at(session, test_id, opened_at, now)
    return test


def change_status(session: Session, test_id: int, new_status: str, *, result: Optional[str] = None,
                  result_note: Optional[str] = None, pending_reason_id: Optional[int] = None,
                  party_id: Optional[int] = None, note: str = "", changed_at: Optional[str] = None,
                  now: Optional[str] = None) -> SatTestLog:
    """改狀態、補充進度或填結果，每次都寫一筆紀錄。

    result / result_note 給 None 代表不動。關閉（Closed）前必須已有結果。
    結果有變動時，紀錄的說明會自動帶上「Result: …」。
    """
    test = flow.get(session, test_id)
    old_result, old_note = test.result or "", test.result_note or ""
    new_result = old_result if result is None else normalize_result(result)
    new_result_note = old_note if result_note is None else result_note.strip()
    if new_status == CLOSED and not new_result:
        raise ValidationError(tr("關閉測試前請先填寫結果"))

    tag = ""
    if (new_result, new_result_note) != (old_result, old_note):
        tag = "Result: " + (new_result or "-") + (f" ({new_result_note})" if new_result_note else "")
    log_note = wf.tagged_note(session, tag, note, new_status, pending_reason_id)

    log = flow.change_status(session, test_id, new_status, pending_reason_id=pending_reason_id,
                             party_id=party_id, note=log_note, changed_at=changed_at, now=now)
    test.result, test.result_note = new_result, new_result_note
    session.flush()
    return log


def add_note(session: Session, test_id: int, note: str, *, changed_at: Optional[str] = None,
             now: Optional[str] = None) -> SatTestLog:
    return flow.add_note(session, test_id, note, changed_at=changed_at, now=now)


def _require_result_if_closed(session: Session, log: SatTestLog) -> None:
    """更正紀錄之後，測試如果變成 Closed，一樣必須已經有結果。"""
    test = flow.get(session, log.test_id)
    if test.status == CLOSED and not test.result:
        raise ValidationError(tr("關閉測試前請先填寫結果"))


def edit_log(session: Session, log_id: int, *, changed_at: Optional[str] = None,
             note: Optional[str] = None, new_status: Optional[str] = None,
             pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
             now: Optional[str] = None) -> SatTestLog:
    """事後更正某筆紀錄：時間、說明、狀態、Pending 原因與對象。結果不在紀錄裡，要用 change_status 改。"""
    log = flow.edit_log(session, log_id, changed_at=changed_at, note=note, new_status=new_status,
                        pending_reason_id=pending_reason_id, party_id=party_id, now=now)
    _require_result_if_closed(session, log)
    return log


def delete_usage(session: Session, test_id: int) -> dict:
    return flow.usage(session, test_id)


def delete_test(session: Session, test_id: int) -> dict:
    """刪除整筆測試與它的全部狀態紀錄。由它開立的 issue 不會被刪除。"""
    return flow.delete(session, test_id)


def delete_log(session: Session, log_id: int, now: Optional[str] = None) -> SatTestLog:
    """刪除一筆紀錄（開立紀錄除外），狀態依剩下的紀錄重新整理。結果不會跟著變。"""
    last = flow.delete_log(session, log_id, now)
    _require_result_if_closed(session, last)
    return last


def undo_last_log(session: Session, test_id: int, now: Optional[str] = None) -> SatTestLog:
    """刪除最後一筆紀錄，狀態退回上一筆。結果沒有記在紀錄裡，所以不會跟著退回。"""
    return flow.undo_last(session, test_id, now)


def get_logs(session: Session, test_id: int) -> list[SatTestLog]:
    return flow.logs(session, test_id)


def link_issue(session: Session, test_id: int, issue_id: Optional[int]) -> SatTest:
    test = flow.get(session, test_id)
    test.issue_id = issue_id
    session.flush()
    return test


# ---------------------------------------------------------------- 查詢

def _row(test: SatTest, reasons: dict, parties: dict, categories: dict) -> dict:
    party = parties.get(test.party_id)
    return {
        "id": test.id, "tool_id": test.tool_id, "status": test.status,
        "category_id": test.category_id, "category": categories.get(test.category_id, ""),
        "template_id": test.template_id, "title": test.title, "description": test.description or "",
        "pending_reason_id": test.pending_reason_id,
        "pending_reason": reasons.get(test.pending_reason_id, ""),
        "party_id": test.party_id, "party": party.name if party else "",
        "result": test.result or "", "result_note": test.result_note or "",
        "next_action": test.next_action or "", "issue_id": test.issue_id,
        "created_at": test.created_at, "closed_at": test.closed_at, "updated_at": test.updated_at,
    }


def _category_names(session: Session) -> dict[int, str]:
    return {c.id: c.name for c in session.scalars(select(SatCategory))}


def list_tests(session: Session, *, view: str = "open", status: Optional[str] = None,
              tool_id: Optional[str] = None, category_id: Optional[int] = None,
              result: Optional[str] = None, keyword: str = "", stale_days: int = 7,
              now: Optional[str] = None) -> list[dict]:
    """追蹤清單。view：open 未關閉 / pending / stale 久未更新 / all 全部。

    result：Pass / Fail / NA，或 NO_RESULT 代表還沒填結果。
    """
    now = now or timeutil.now_iso()
    stmt = select(SatTest).order_by(SatTest.tool_id, SatTest.id)
    if tool_id:
        stmt = stmt.where(SatTest.tool_id == tool_id)
    if status:
        stmt = stmt.where(SatTest.status == status)
    if category_id:
        stmt = stmt.where(SatTest.category_id == category_id)
    tests = list(session.scalars(stmt))
    last_changed = flow.last_changed(session)
    reasons, parties, _types = wf.names(session)
    categories = _category_names(session)
    keyword = (keyword or "").strip().lower()

    rows = []
    for test in tests:
        if result == NO_RESULT and test.result:
            continue
        if result in RESULTS and test.result != result:
            continue
        last_at = last_changed.get(test.id, test.created_at)
        stale, idle = wf.staleness(test.status, last_at, now, stale_days)
        if not wf.in_view(view, test.status, stale):
            continue
        row = _row(test, reasons, parties, categories)
        row.update(last_changed_at=last_at, idle_seconds=idle, stale=stale)
        if keyword:
            haystack = " ".join(str(row[k]) for k in
                                ("id", "tool_id", "category", "title", "description", "result", "result_note",
                                 "next_action", "pending_reason", "party")).lower()
            if keyword not in haystack:
                continue
        rows.append(row)
    return rows


def get_detail(session: Session, test_id: int, now: Optional[str] = None) -> dict:
    """單一測試的資料、紀錄、時間軸區段與統計。"""
    test = flow.get(session, test_id)
    reasons, parties, _types = wf.names(session)
    return {"item": _row(test, reasons, parties, _category_names(session)),
            **flow.detail(session, test_id, now)}


# ---------------------------------------------------------------- 彙總統計

def aggregate_stats(session: Session, *, tool_id: Optional[str] = None,
                    category_id: Optional[int] = None, date_from: Optional[str] = None,
                    date_to: Optional[str] = None, now: Optional[str] = None) -> dict:
    """依條件彙總。Cancelled 的測試不列入。另外統計各結果的筆數。"""
    stmt = select(SatTest).where(SatTest.status != CANCELLED).order_by(SatTest.id)
    if tool_id:
        stmt = stmt.where(SatTest.tool_id == tool_id)
    if category_id:
        stmt = stmt.where(SatTest.category_id == category_id)
    if date_from:
        stmt = stmt.where(SatTest.created_at >= date_from)
    if date_to:
        stmt = stmt.where(SatTest.created_at < date_to)
    tests = list(session.scalars(stmt))

    all_stats, summary = flow.summarize(session, tests, now)
    categories = _category_names(session)
    summary["results"] = {name: sum(1 for t in tests if (t.result or "") == name) for name in [*RESULTS, ""]}
    summary["per_test"] = [{
        "id": test.id, "tool_id": test.tool_id, "category": categories.get(test.category_id, ""),
        "title": test.title, "status": test.status, "result": test.result or "",
        "created_at": test.created_at, "reopen_count": stats.reopen_count,
        **{name: getattr(stats, name) for name in METRICS},
    } for test, stats in zip(tests, all_stats)]
    return summary
