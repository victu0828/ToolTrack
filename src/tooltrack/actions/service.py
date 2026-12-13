"""Actions 模組的規則與查詢。不碰畫面，可單獨測試。

一筆 action = 一件要做的事：機台（可不指定）、分類、內容、負責人、期限、是否完成。
分類與額外的欄位都由使用者自己定義。完成時記下完成時間，取消完成就清掉。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import timeutil
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Tool
from .models import Action, ActionCategory, ActionField, ActionValue

VIEW_OPEN, VIEW_DONE, VIEW_ALL = "open", "done", "all"
# 貼上清單時常見的行首符號與編號：「- 」「• 」「☐ 」「1. 」「2) 」「(3) 」「4、」。
# 「-」「*」與數字編號後面要有空白才算，這樣「-5 度」「3.5 mm」「3 片重測」不會被誤刪。
_BULLET = re.compile(r"^\s*(?:[-*]\s+|[•‧·▪■□☐☑✓✔]+\s*|\(?\d{1,3}[.)]\s+|\d{1,3}、\s*)")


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


# ---------------------------------------------------------------- 分類與自訂欄位

def list_categories(session: Session, active_only: bool = False) -> list[ActionCategory]:
    stmt = select(ActionCategory).order_by(ActionCategory.sort_order, ActionCategory.id)
    if active_only:
        stmt = stmt.where(ActionCategory.is_active == 1)
    return list(session.scalars(stmt))


def list_fields(session: Session, active_only: bool = False) -> list[ActionField]:
    stmt = select(ActionField).order_by(ActionField.sort_order, ActionField.id)
    if active_only:
        stmt = stmt.where(ActionField.is_active == 1)
    return list(session.scalars(stmt))


def _save_named(session: Session, model, record_id: Optional[int], name: str, sort_order: int,  # noqa: ANN001
                is_active: bool):  # noqa: ANN202
    obj = session.get(model, record_id) if record_id else model()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    name = _name(name)
    for other in session.scalars(select(model)):
        if other.id != obj.id and other.name.lower() == name.lower():
            raise ValidationError(tr("已經有同名的項目：{name}").format(name=other.name))
    obj.name = name
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


def save_category(session: Session, category_id: Optional[int], name: str, sort_order: int = 0,
                  is_active: bool = True) -> ActionCategory:
    return _save_named(session, ActionCategory, category_id, name, sort_order, is_active)


def save_field(session: Session, field_id: Optional[int], name: str, sort_order: int = 0,
               is_active: bool = True) -> ActionField:
    """新增或修改自訂欄位。停用後清單不再顯示這一欄，已經填的內容仍然保留。"""
    return _save_named(session, ActionField, field_id, name, sort_order, is_active)


# ---------------------------------------------------------------- 新增與修改

def _check_fields(session: Session, content: str, tool_id: Optional[str], category_id: Optional[int],
                  due_date: Optional[str], current_category: Optional[int] = None) -> dict:
    content = (content or "").strip()
    if not content:
        raise ValidationError(tr("內容不可空白"))
    tool_id = (tool_id or "").strip() or None
    if tool_id and session.get(Tool, tool_id) is None:
        raise ValidationError(tr("找不到這台機台"))
    if category_id:
        category = session.get(ActionCategory, category_id)
        if category is None:
            raise ValidationError(tr("找不到這個分類"))
        if not category.is_active and category.id != current_category:
            raise ValidationError(tr("這個分類已停用，請選擇其他分類"))
    return {"content": content, "tool_id": tool_id, "category_id": category_id or None, "due_date": _date(due_date)}


def _set_values(session: Session, action: Action, values: Optional[dict]) -> None:
    """values：{欄位 id: 文字}。空白代表清掉；沒列到的欄位不動。"""
    if not values:
        return
    current = {value.field_id: value for value in action.values}
    for field_id, text in values.items():
        field_id = int(field_id)
        if session.get(ActionField, field_id) is None:
            raise ValidationError(tr("找不到這個自訂欄位"))
        text = (text or "").strip()
        existing = current.get(field_id)
        if text and existing is not None:
            existing.value = text
        elif text:
            action.values.append(ActionValue(field_id=field_id, value=text))
        elif existing is not None:
            action.values.remove(existing)
    session.flush()


def _time(value: Optional[str], now: str) -> str:
    if not value:
        return now
    value = timeutil.normalize_iso(value)
    if value > timeutil.add_seconds(now, 60):
        raise ValidationError(tr("時間不可晚於現在"))
    return value


def get_action(session: Session, action_id: int) -> Action:
    action = session.get(Action, action_id)
    if action is None:
        raise ValidationError(tr("找不到這筆 Action"))
    return action


def create_action(session: Session, *, content: str, tool_id: Optional[str] = None,
                  category_id: Optional[int] = None, owner: str = "", due_date: Optional[str] = None,
                  values: Optional[dict] = None, created_at: Optional[str] = None,
                  now: Optional[str] = None) -> Action:
    now = now or timeutil.now_iso()
    fields = _check_fields(session, content, tool_id, category_id, due_date)
    action = Action(**fields, owner=(owner or "").strip(), done=0, done_at=None,
                    created_at=_time(created_at, now), updated_at=now)
    session.add(action)
    session.flush()
    _set_values(session, action, values)
    return action


def split_lines(text: Optional[str]) -> list[str]:
    """把貼上的多行文字拆成一行一筆：空行略過，行首的「-」「•」「1.」這類符號拿掉。"""
    lines = []
    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _BULLET.sub("", line, count=1).strip()
        if line:
            lines.append(line)
    return lines


def create_many(session: Session, *, text: str, tool_id: Optional[str] = None,
                category_id: Optional[int] = None, owner: str = "", due_date: Optional[str] = None,
                values: Optional[dict] = None, now: Optional[str] = None) -> list[Action]:
    """一次貼多行，每一行變成一筆 action，其他欄位都相同。"""
    lines = split_lines(text)
    if not lines:
        raise ValidationError(tr("請至少貼上一行內容"))
    now = now or timeutil.now_iso()
    return [create_action(session, content=line, tool_id=tool_id, category_id=category_id, owner=owner,
                          due_date=due_date, values=values, now=now) for line in lines]


def set_done(session: Session, action_id: int, done: bool = True, *, done_at: Optional[str] = None,
             now: Optional[str] = None) -> Action:
    """標記完成（記下完成時間）或取消完成（清掉完成時間）。"""
    now = now or timeutil.now_iso()
    action = get_action(session, action_id)
    if done:
        moment = _time(done_at, now)
        if moment < action.created_at:
            raise ValidationError(tr("完成時間不可早於建立時間"))
        action.done, action.done_at = 1, moment
    else:
        action.done, action.done_at = 0, None
    action.updated_at = now
    session.flush()
    return action


def update_action(session: Session, action_id: int, *, content: str, tool_id: Optional[str] = None,
                  category_id: Optional[int] = None, owner: str = "", due_date: Optional[str] = None,
                  values: Optional[dict] = None, done: Optional[bool] = None, done_at: Optional[str] = None,
                  created_at: Optional[str] = None, now: Optional[str] = None) -> Action:
    """修改一筆 action 的任何欄位。done / created_at 給 None 代表不動。"""
    now = now or timeutil.now_iso()
    action = get_action(session, action_id)
    fields = _check_fields(session, content, tool_id, category_id, due_date, action.category_id)
    for name, value in fields.items():
        setattr(action, name, value)
    action.owner = (owner or "").strip()
    if created_at:
        action.created_at = _time(created_at, now)
    action.updated_at = now
    _set_values(session, action, values)
    if done is None:
        if action.done and action.done_at < action.created_at:
            raise ValidationError(tr("完成時間不可早於建立時間"))
    else:
        set_done(session, action_id, done, done_at=(done_at or action.done_at) if done else None, now=now)
    session.flush()
    return action


def delete_action(session: Session, action_id: int) -> None:
    session.delete(get_action(session, action_id))
    session.flush()


# ---------------------------------------------------------------- 查詢

def is_overdue(due_date: Optional[str], done: object, today: str) -> bool:
    """還沒完成、而且期限已經過了（期限當天不算）。"""
    return bool(due_date) and not done and due_date < today


def _row(action: Action, categories: dict, today: str) -> dict:
    return {
        "id": action.id, "tool_id": action.tool_id or "", "category_id": action.category_id,
        "category": categories.get(action.category_id, ""), "content": action.content,
        "owner": action.owner or "", "due_date": action.due_date or "", "done": bool(action.done),
        "done_at": action.done_at, "created_at": action.created_at, "updated_at": action.updated_at,
        "overdue": is_overdue(action.due_date, action.done, today),
        "values": {value.field_id: value.value for value in action.values},
    }


def action_rows(session: Session, *, view: str = VIEW_OPEN, tool_id: Optional[str] = None,
                category_id: Optional[int] = None, keyword: str = "", today: Optional[str] = None,
                tz: str = "Asia/Taipei") -> list[dict]:
    """清單。未完成的排前面（期限近的先、沒期限的在後），已完成的依完成時間新到舊。

    keyword 會找內容、負責人、機台與自訂欄位。
    """
    today = today or timeutil.today_local(tz)
    stmt = select(Action)
    if view == VIEW_OPEN:
        stmt = stmt.where(Action.done == 0)
    elif view == VIEW_DONE:
        stmt = stmt.where(Action.done == 1)
    if tool_id:
        stmt = stmt.where(Action.tool_id == tool_id)
    if category_id:
        stmt = stmt.where(Action.category_id == category_id)
    categories = {c.id: c.name for c in session.scalars(select(ActionCategory))}
    rows = [_row(action, categories, today) for action in session.scalars(stmt)]
    word = (keyword or "").strip().lower()
    if word:
        rows = [row for row in rows if word in " ".join(
            [row["content"], row["owner"], row["tool_id"], row["category"], *row["values"].values()]).lower()]
    opened = sorted((row for row in rows if not row["done"]),
                    key=lambda row: (row["due_date"] == "", row["due_date"], row["id"]))
    finished = sorted((row for row in rows if row["done"]), key=lambda row: (row["done_at"], row["id"]), reverse=True)
    return opened + finished


def list_owners(session: Session) -> list[str]:
    """用過的負責人，輸入時當作建議。"""
    names = session.scalars(select(Action.owner).where(Action.owner != "").distinct())
    return sorted({name for name in names if name}, key=str.lower)


def counts(session: Session, today: Optional[str] = None, tz: str = "Asia/Taipei") -> dict:
    today = today or timeutil.today_local(tz)
    actions = list(session.scalars(select(Action)))
    return {"open": sum(1 for a in actions if not a.done), "done": sum(1 for a in actions if a.done),
            "overdue": sum(1 for a in actions if is_overdue(a.due_date, a.done, today))}
