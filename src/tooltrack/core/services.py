"""共用資料的維護：機台、分類樹、往來對象、對象類型、Pending 原因。"""

from __future__ import annotations

import re
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .errors import ValidationError
from .i18n import tr
from .models import Category, Party, PartyType, PendingReason, Tool


def _name(value: Optional[str]) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(tr("名稱不可空白"))
    return text


def _delete(session: Session, obj) -> None:  # noqa: ANN001
    """刪除；若已被其他資料引用（外鍵擋下）就改報錯。"""
    try:
        with session.begin_nested():
            session.delete(obj)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError(tr("這筆資料已被使用，無法刪除")) from exc


# ---------------------------------------------------------------- 機台

def list_tools(session: Session) -> list[Tool]:
    return list(session.scalars(select(Tool).order_by(Tool.tool_id)))


def match_tool(tool_ids: Sequence[str], text: Optional[str]) -> Optional[str]:
    """把使用者打的字對應到一台機台，讓人只打號碼就好。空白回傳 None。

    依序嘗試：
      1. 和機台編號完全相同（不分大小寫）
      2. 只打數字：找編號裡最後一組數字等於它的機台，例如 3 → PRB-03、T03
      3. 是某一台編號的開頭，或包含在某一台的編號裡
    找不到、或同時符合好幾台，就報錯並列出是哪幾台，不會自己猜。
    """
    text = (text or "").strip()
    if not text:
        return None
    lowered = text.lower()
    for tool_id in tool_ids:
        if tool_id.lower() == lowered:
            return tool_id
    found: list[str] = []
    if text.isdigit():
        number = int(text)
        for tool_id in tool_ids:
            runs = re.findall(r"\d+", tool_id)
            if runs and int(runs[-1]) == number:
                found.append(tool_id)
    if not found:
        found = [t for t in tool_ids if t.lower().startswith(lowered)] or [t for t in tool_ids if lowered in t.lower()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ValidationError(tr("找不到機台：{text}").format(text=text))
    raise ValidationError(tr("「{text}」同時符合好幾台機台：{names}。請多打幾個字。").format(
        text=text, names="、".join(sorted(found))))


def add_tool(session: Session, tool_id: str, note: str = "",
             customer_id: Optional[int] = None) -> Tool:
    tool_id = (tool_id or "").strip()
    if not tool_id:
        raise ValidationError(tr("機台編號不可空白"))
    if session.get(Tool, tool_id) is not None:
        raise ValidationError(tr("機台編號已存在"))
    tool = Tool(tool_id=tool_id, note=note or "", customer_id=customer_id)
    session.add(tool)
    session.flush()
    return tool


def update_tool(session: Session, tool_id: str, note: str = "",
                customer_id: Optional[int] = None) -> Tool:
    tool = session.get(Tool, tool_id)
    if tool is None:
        raise ValidationError(tr("找不到這台機台"))
    tool.note = note or ""
    tool.customer_id = customer_id
    session.flush()
    return tool


def delete_tool(session: Session, tool_id: str) -> None:
    tool = session.get(Tool, tool_id)
    if tool is not None:
        _delete(session, tool)


# ---------------------------------------------------------------- 分類樹

def list_categories(session: Session) -> list[Category]:
    return list(session.scalars(select(Category).order_by(Category.name, Category.id)))


def add_category(session: Session, name: str, parent_id: Optional[int] = None) -> Category:
    if parent_id is not None and session.get(Category, parent_id) is None:
        raise ValidationError(tr("找不到上層分類"))
    cat = Category(name=_name(name), parent_id=parent_id)
    session.add(cat)
    session.flush()
    return cat


def rename_category(session: Session, category_id: int, name: str) -> Category:
    cat = session.get(Category, category_id)
    if cat is None:
        raise ValidationError(tr("找不到這個分類"))
    cat.name = _name(name)
    session.flush()
    return cat


def delete_category(session: Session, category_id: int) -> None:
    cat = session.get(Category, category_id)
    if cat is None:
        return
    has_child = session.scalar(select(Category.id).where(Category.parent_id == category_id).limit(1))
    if has_child is not None:
        raise ValidationError(tr("請先刪除底下的子分類"))
    _delete(session, cat)


def category_paths(session: Session) -> dict[int, str]:
    """每個分類的完整路徑，例如 {3: 'Vacuum / Pump / Dry pump overload'}。"""
    cats = {c.id: c for c in list_categories(session)}
    paths: dict[int, str] = {}

    def build(cid: int, seen: frozenset = frozenset()) -> str:
        if cid in paths:
            return paths[cid]
        cat = cats[cid]
        if cat.parent_id in cats and cat.parent_id not in seen:
            text = build(cat.parent_id, seen | {cid}) + " / " + cat.name
        else:
            text = cat.name
        paths[cid] = text
        return text

    for cid in cats:
        build(cid)
    return paths


def descendant_ids(session: Session, category_id: int) -> set[int]:
    """這個分類與底下所有子分類的 id。"""
    children: dict[Optional[int], list[int]] = {}
    for cat in list_categories(session):
        children.setdefault(cat.parent_id, []).append(cat.id)
    result, stack = set(), [category_id]
    while stack:
        cid = stack.pop()
        if cid in result:
            continue
        result.add(cid)
        stack.extend(children.get(cid, []))
    return result


# ---------------------------------------------------------------- 對象類型

def list_party_types(session: Session, active_only: bool = False) -> list[PartyType]:
    stmt = select(PartyType).order_by(PartyType.sort_order, PartyType.id)
    if active_only:
        stmt = stmt.where(PartyType.is_active == 1)
    return list(session.scalars(stmt))


def save_party_type(session: Session, type_id: Optional[int], name: str,
                    sort_order: int = 0, is_active: bool = True) -> PartyType:
    obj = session.get(PartyType, type_id) if type_id else PartyType()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    obj.name = _name(name)
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


# ---------------------------------------------------------------- 往來對象

def list_parties(session: Session, type_id: Optional[int] = None,
                 active_only: bool = False) -> list[Party]:
    stmt = select(Party).order_by(Party.sort_order, Party.name, Party.id)
    if type_id is not None:
        stmt = stmt.where(Party.type_id == type_id)
    if active_only:
        stmt = stmt.where(Party.is_active == 1)
    return list(session.scalars(stmt))


def save_party(session: Session, party_id: Optional[int], name: str, type_id: Optional[int],
               region: str = "", sort_order: int = 0, is_active: bool = True) -> Party:
    obj = session.get(Party, party_id) if party_id else Party()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    if not type_id or session.get(PartyType, type_id) is None:
        raise ValidationError(tr("請選擇類型"))
    obj.name = _name(name)
    obj.type_id = type_id
    obj.region = (region or "").strip()
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj


# ---------------------------------------------------------------- Pending 原因

def list_pending_reasons(session: Session, active_only: bool = False) -> list[PendingReason]:
    stmt = select(PendingReason).order_by(PendingReason.sort_order, PendingReason.id)
    if active_only:
        stmt = stmt.where(PendingReason.is_active == 1)
    return list(session.scalars(stmt))


def save_pending_reason(session: Session, reason_id: Optional[int], name: str,
                        party_type_id: Optional[int] = None, requires_note: bool = False,
                        sort_order: int = 0, is_active: bool = True) -> PendingReason:
    obj = session.get(PendingReason, reason_id) if reason_id else PendingReason()
    if obj is None:
        raise ValidationError(tr("找不到這筆資料"))
    if party_type_id and session.get(PartyType, party_type_id) is None:
        raise ValidationError(tr("找不到這個類型"))
    obj.name = _name(name)
    obj.party_type_id = party_type_id or None
    obj.requires_note = 1 if requires_note else 0
    obj.sort_order = int(sort_order or 0)
    obj.is_active = 1 if is_active else 0
    session.add(obj)
    session.flush()
    return obj
