"""探針卡模組的規則與查詢。不碰畫面，可單獨測試。

- 一張卡同一時間只在一個地方：裝在某台機台上，或閒置。
- 一台機台同一時間只裝一張卡：裝上新卡時，原本那張自動卸下變成閒置。
- 每次裝上、卸下、換到別台都寫一筆換卡紀錄，之後查得到某張卡什麼時候在哪一台。
- 探針卡的額外欄位由使用者自己定義，資料記在卡上，跟著卡走。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import timeutil
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Tool
from ..core.sorting import natural
from .models import ProbeCard, ProbeCardField, ProbeCardLog, ProbeCardValue

__all__ = ["ProbeCard", "ValidationError"]            # 畫面與測試會從這裡取用

VIEW_IDLE, VIEW_MOUNTED, VIEW_ALL, VIEW_INACTIVE = "idle", "mounted", "all", "inactive"


class CardNotFound(ValidationError):
    """打的卡號還沒建立。畫面收到這個會問要不要新增。"""

    def __init__(self, card_no: str):
        super().__init__(tr("還沒有探針卡 {card} 的資料").format(card=card_no))
        self.card_no = card_no


# ---------------------------------------------------------------- 自訂欄位

def list_fields(session: Session, active_only: bool = False) -> list[ProbeCardField]:
    stmt = select(ProbeCardField).order_by(ProbeCardField.sort_order, ProbeCardField.id)
    if active_only:
        stmt = stmt.where(ProbeCardField.is_active == 1)
    return list(session.scalars(stmt))


def save_field(session: Session, field_id: Optional[int], name: str, sort_order: int = 0,
               is_active: bool = True) -> ProbeCardField:
    """新增或修改自訂欄位。停用後清單不再顯示這一欄，已經填的內容仍然保留。"""
    field = session.get(ProbeCardField, field_id) if field_id else ProbeCardField()
    if field is None:
        raise ValidationError(tr("找不到這筆資料"))
    name = (name or "").strip()
    if not name:
        raise ValidationError(tr("名稱不可空白"))
    for other in session.scalars(select(ProbeCardField)):
        if other.id != field.id and other.name.lower() == name.lower():
            raise ValidationError(tr("已經有同名的項目：{name}").format(name=other.name))
    field.name, field.sort_order, field.is_active = name, int(sort_order or 0), 1 if is_active else 0
    session.add(field)
    session.flush()
    return field


# ---------------------------------------------------------------- 探針卡

def get_card(session: Session, card_id: int) -> ProbeCard:
    card = session.get(ProbeCard, card_id)
    if card is None:
        raise ValidationError(tr("找不到這張探針卡"))
    return card


def find_card(session: Session, card_no: Optional[str]) -> Optional[ProbeCard]:
    """依卡號找探針卡：不分大小寫，前後空白不算。找不到回傳 None。"""
    wanted = (card_no or "").strip().casefold()
    if not wanted:
        return None
    for card in session.scalars(select(ProbeCard)):
        if card.card_no.casefold() == wanted:
            return card
    return None


def _card_no(session: Session, card_no: Optional[str], current: Optional[ProbeCard] = None) -> str:
    text = " ".join((card_no or "").split())
    if not text:
        raise ValidationError(tr("探針卡號不可空白"))
    other = find_card(session, text)
    if other is not None and other is not current:
        raise ValidationError(tr("探針卡號 {card} 已經存在").format(card=other.card_no))
    return text


def _set_values(session: Session, card: ProbeCard, values: Optional[dict]) -> None:
    """values：{欄位 id: 文字}。空白代表清掉；沒列到的欄位不動。"""
    if not values:
        return
    current = {value.field_id: value for value in card.values}
    for field_id, text in values.items():
        field_id = int(field_id)
        if session.get(ProbeCardField, field_id) is None:
            raise ValidationError(tr("找不到這個自訂欄位"))
        text = (text or "").strip()
        existing = current.get(field_id)
        if text and existing is not None:
            existing.value = text
        elif text:
            card.values.append(ProbeCardValue(field_id=field_id, value=text))
        elif existing is not None:
            card.values.remove(existing)
    session.flush()


def create_card(session: Session, *, card_no: str, note: str = "", values: Optional[dict] = None,
                now: Optional[str] = None) -> ProbeCard:
    """新增一張探針卡。剛建立時是閒置的，裝到機台上另外用 mount。"""
    now = now or timeutil.now_iso()
    card = ProbeCard(card_no=_card_no(session, card_no), note=(note or "").strip(), tool_id=None, is_active=1,
                     created_at=now, updated_at=now)
    session.add(card)
    session.flush()
    _set_values(session, card, values)
    return card


def update_card(session: Session, card_id: int, *, card_no: str, note: str = "", values: Optional[dict] = None,
                is_active: bool = True, now: Optional[str] = None) -> ProbeCard:
    """修改卡號、備註、自訂欄位，或停用／重新啟用。還裝在機台上的卡要先卸下才能停用。"""
    card = get_card(session, card_id)
    card.card_no = _card_no(session, card_no, card)
    if not is_active and card.tool_id:
        raise ValidationError(tr("探針卡 {card} 還裝在 {tool} 上，請先卸下再停用").format(
            card=card.card_no, tool=card.tool_id))
    card.note = (note or "").strip()
    card.is_active = 1 if is_active else 0
    card.updated_at = now or timeutil.now_iso()
    _set_values(session, card, values)
    session.flush()
    return card


def delete_card(session: Session, card_id: int) -> dict:
    """刪除一張探針卡，連同它的全部換卡紀錄與自訂欄位內容。回傳刪掉了什麼。

    卡還裝在機台上也可以刪，那台機台就變成沒有卡。只是不再使用的卡，建議改用停用，歷史才會留著。
    """
    card = get_card(session, card_id)
    removed = {"card_no": card.card_no, "tool_id": card.tool_id or "", "moves": len(card.moves)}
    session.delete(card)
    session.flush()
    return removed


# ---------------------------------------------------------------- 裝上、卸下、換機台

def _on_tool(session: Session, tool_id: str) -> Optional[ProbeCard]:
    return session.scalars(select(ProbeCard).where(ProbeCard.tool_id == tool_id)).first()


def _when(card: ProbeCard, changed_at: Optional[str], now: str) -> str:
    """換卡時間：不能晚於現在，也不能早於這張卡的上一筆紀錄（歷史要照時間先後）。"""
    moment = timeutil.normalize_iso(changed_at) if changed_at else now
    if moment > timeutil.add_seconds(now, 60):
        raise ValidationError(tr("時間不可晚於現在"))
    if card.moves and moment < card.moves[-1].changed_at:
        raise ValidationError(tr("時間不可早於探針卡 {card} 的上一筆換卡紀錄").format(card=card.card_no))
    return moment


def _move(session: Session, card: ProbeCard, to_tool_id: Optional[str], moment: str, note: str,
          now: str) -> ProbeCardLog:
    log = ProbeCardLog(card_id=card.id, from_tool_id=card.tool_id, to_tool_id=to_tool_id, changed_at=moment,
                       note=(note or "").strip(), created_at=now)
    card.moves.append(log)
    card.tool_id = to_tool_id
    card.updated_at = now
    session.flush()
    return log


def mount(session: Session, tool_id: str, card_id: int, *, changed_at: Optional[str] = None, note: str = "",
          now: Optional[str] = None) -> ProbeCardLog:
    """把探針卡裝到機台上。

    機台上原本有別張卡：那張自動卸下變成閒置（同一個時間各記一筆）。
    這張卡原本裝在別台：直接記成從那一台換過來。
    """
    now = now or timeutil.now_iso()
    if session.get(Tool, tool_id) is None:
        raise ValidationError(tr("找不到這台機台"))
    card = get_card(session, card_id)
    if not card.is_active:
        raise ValidationError(tr("探針卡 {card} 已停用，不能裝上機台").format(card=card.card_no))
    if card.tool_id == tool_id:
        raise ValidationError(tr("探針卡 {card} 已經裝在 {tool} 上").format(card=card.card_no, tool=tool_id))
    moment = _when(card, changed_at, now)
    previous = _on_tool(session, tool_id)
    if previous is not None:
        _move(session, previous, None, _when(previous, moment, now), tr("換上 {card}").format(card=card.card_no), now)
    return _move(session, card, tool_id, moment, note, now)


def unmount(session: Session, card_id: int, *, changed_at: Optional[str] = None, note: str = "",
            now: Optional[str] = None) -> ProbeCardLog:
    """把探針卡從機台卸下，變成閒置。"""
    now = now or timeutil.now_iso()
    card = get_card(session, card_id)
    if not card.tool_id:
        raise ValidationError(tr("探針卡 {card} 本來就是閒置的").format(card=card.card_no))
    return _move(session, card, None, _when(card, changed_at, now), note, now)


def set_tool_card(session: Session, tool_id: str, card_no: Optional[str], *, create: bool = False,
                  changed_at: Optional[str] = None, note: str = "", now: Optional[str] = None) -> Optional[ProbeCard]:
    """在機台那一列直接填卡號：填了就裝上（或換卡），清空就卸下。回傳現在裝著的卡。

    卡號還沒建立時丟出 CardNotFound；create=True 則直接新增這張卡再裝上。
    """
    now = now or timeutil.now_iso()
    if session.get(Tool, tool_id) is None:
        raise ValidationError(tr("找不到這台機台"))
    current = _on_tool(session, tool_id)
    text = " ".join((card_no or "").split())
    if not text:
        if current is not None:
            unmount(session, current.id, changed_at=changed_at, note=note, now=now)
        return None
    card = find_card(session, text)
    if card is None:
        if not create:
            raise CardNotFound(text)
        card = create_card(session, card_no=text, now=now)
    if current is not None and current.id == card.id:
        return card                                   # 填的就是現在這張：沒有變動
    mount(session, tool_id, card.id, changed_at=changed_at, note=note, now=now)
    return card


# ---------------------------------------------------------------- 換卡紀錄的修改

def get_log(session: Session, log_id: int) -> ProbeCardLog:
    log = session.get(ProbeCardLog, log_id)
    if log is None:
        raise ValidationError(tr("找不到這筆換卡紀錄"))
    return log


def edit_log(session: Session, log_id: int, *, changed_at: str, note: str = "",
             now: Optional[str] = None) -> ProbeCardLog:
    """修改一筆換卡紀錄的時間與說明。時間要落在同一張卡的前一筆與後一筆之間。"""
    now = now or timeutil.now_iso()
    log = get_log(session, log_id)
    moment = timeutil.normalize_iso(changed_at)
    if moment > timeutil.add_seconds(now, 60):
        raise ValidationError(tr("時間不可晚於現在"))
    moves = log.card.moves
    index = moves.index(log)
    if index > 0 and moment < moves[index - 1].changed_at:
        raise ValidationError(tr("時間不可早於這張卡的前一筆紀錄"))
    if index < len(moves) - 1 and moment > moves[index + 1].changed_at:
        raise ValidationError(tr("時間不可晚於這張卡的後一筆紀錄"))
    log.changed_at, log.note = moment, (note or "").strip()
    log.card.updated_at = now
    session.flush()
    return log


def delete_log(session: Session, log_id: int, now: Optional[str] = None) -> dict:
    """刪除任何一筆換卡紀錄，這張卡其餘的紀錄自動接起來。回傳刪除後的情況。

    - 刪的是最新的一筆：卡回到換之前的地方（和復原一樣）。
    - 刪的是中間的一筆：後面那一筆的「從」改成接續前一筆的「到」。
      如果接起來之後變成「從 A 到 A」，代表那次根本沒有移動，那一筆也一併拿掉。
    - 卡最後所在的地方如果因此改變，而那台機台已經裝了別張卡，就不能刪（一台只能裝一張）。
    """
    log = get_log(session, log_id)
    card = log.card
    kept = [move for move in card.moves if move is not log]
    place: Optional[str] = None                # 依剩下的紀錄從頭走一遍，算出每一筆的「從」
    chain, dropped = [], [log]
    for move in kept:
        if move.to_tool_id == place:           # 接起來之後沒有移動
            dropped.append(move)
            continue
        chain.append((move, place))
        place = move.to_tool_id
    if place != card.tool_id and place:
        other = _on_tool(session, place)
        if other is not None and other.id != card.id:
            raise ValidationError(tr("刪除後 {card} 應該回到 {tool}，但 {tool} 現在裝著 {other}，請先卸下它").format(
                card=card.card_no, tool=place, other=other.card_no))
    for move, came_from in chain:
        move.from_tool_id = came_from
    for move in dropped:
        card.moves.remove(move)
    card.tool_id = place
    card.updated_at = now or timeutil.now_iso()
    session.flush()
    return {"card_no": card.card_no, "tool_id": place or "", "removed": len(dropped)}


def undo_last(session: Session, card_id: int, now: Optional[str] = None) -> Optional[str]:
    """復原這張卡最後一次換卡：刪掉那筆紀錄，卡回到換之前的地方。回傳復原後所在的機台。

    要回去的機台如果已經裝了別張卡，就不能復原（一台只能裝一張）。
    """
    card = get_card(session, card_id)
    if not card.moves:
        raise ValidationError(tr("探針卡 {card} 沒有換卡紀錄可以復原").format(card=card.card_no))
    last = card.moves[-1]
    if last.from_tool_id:
        other = _on_tool(session, last.from_tool_id)
        if other is not None and other.id != card.id:
            raise ValidationError(tr("{tool} 現在裝著 {card}，請先卸下它才能復原").format(
                tool=last.from_tool_id, card=other.card_no))
    card.moves.remove(last)
    card.tool_id = last.from_tool_id
    card.updated_at = now or timeutil.now_iso()
    session.flush()
    return card.tool_id


# ---------------------------------------------------------------- 查詢

def _since(card: ProbeCard) -> str:
    """這張卡從什麼時候開始待在現在的地方（裝上的時間，或變成閒置的時間）。"""
    return card.moves[-1].changed_at if card.moves else card.created_at


def _card_row(card: ProbeCard) -> dict:
    return {"id": card.id, "card_no": card.card_no, "tool_id": card.tool_id or "", "note": card.note or "",
            "is_active": bool(card.is_active), "since": _since(card), "created_at": card.created_at,
            "updated_at": card.updated_at, "moves": len(card.moves),
            "values": {value.field_id: value.value for value in card.values}}


def tool_rows(session: Session) -> list[dict]:
    """每台機台一列，依機台編號排（Tool2 在 Tool10 前面）。card 是裝著的那張卡，沒有就是 None。"""
    mounted = {card.tool_id: card for card in session.scalars(select(ProbeCard).where(ProbeCard.tool_id.is_not(None)))}
    rows = []
    for tool in session.scalars(select(Tool)):
        card = mounted.get(tool.tool_id)
        data = _card_row(card) if card is not None else None
        rows.append({"tool_id": tool.tool_id, "tool_note": tool.note or "", "card": data,
                     "card_no": data["card_no"] if data else "", "since": data["since"] if data else None,
                     "note": data["note"] if data else "", "values": data["values"] if data else {},
                     "updated_at": data["updated_at"] if data else None})
    return sorted(rows, key=lambda row: natural(row["tool_id"]))


def card_rows(session: Session, view: str = VIEW_IDLE, keyword: str = "") -> list[dict]:
    """探針卡清單，依卡號排。view：閒置（使用中而且沒裝在機台上）、裝機中、全部（不含停用）、已停用。"""
    rows = [_card_row(card) for card in session.scalars(select(ProbeCard))]
    if view == VIEW_IDLE:
        rows = [row for row in rows if row["is_active"] and not row["tool_id"]]
    elif view == VIEW_MOUNTED:
        rows = [row for row in rows if row["tool_id"]]
    elif view == VIEW_INACTIVE:
        rows = [row for row in rows if not row["is_active"]]
    else:
        rows = [row for row in rows if row["is_active"]]
    word = (keyword or "").strip().lower()
    if word:
        rows = [row for row in rows if word in " ".join(
            [row["card_no"], row["tool_id"], row["note"], *row["values"].values()]).lower()]
    return sorted(rows, key=lambda row: natural(row["card_no"]))


def idle_card_numbers(session: Session) -> list[str]:
    """閒置的探針卡號，依卡號排。"""
    return [row["card_no"] for row in card_rows(session, VIEW_IDLE)]


def history(session: Session, *, tool_id: Optional[str] = None, card_id: Optional[int] = None) -> list[dict]:
    """換卡紀錄，新的在前。給 tool_id 看那台機台的進出，給 card_id 看那張卡去過哪裡，都不給就是全部。"""
    stmt = select(ProbeCardLog)
    if card_id:
        stmt = stmt.where(ProbeCardLog.card_id == card_id)
    logs = list(session.scalars(stmt))
    if tool_id:
        logs = [log for log in logs if tool_id in (log.from_tool_id, log.to_tool_id)]
    logs.sort(key=lambda log: (log.changed_at, log.id), reverse=True)
    rows = []
    for log in logs:
        rows.append({"id": log.id, "card_id": log.card_id, "card_no": log.card.card_no, "changed_at": log.changed_at,
                     "from_tool_id": log.from_tool_id or "", "to_tool_id": log.to_tool_id or "",
                     "note": log.note or "", "created_at": log.created_at,
                     "is_last": log is log.card.moves[-1]})
    return rows
