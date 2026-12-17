"""可追蹤項目的共用規則：狀態、Pending 原因與等誰、每次變更的紀錄、時間檢查。

Issue 與測試（SAT 分頁）走的是同一套流程，所以規則放在共用核心。
兩個模組各自有自己的資料表，各建立一個 Workflow 來用，彼此不互相依賴。

資料表需要的欄位：
  項目表：id, status, pending_reason_id, party_id, created_at, updated_at, closed_at
  紀錄表：id, <指向項目的外鍵>, old_status, new_status, pending_reason_id, party_id,
          changed_at, note, created_at
"""

from __future__ import annotations

from typing import Callable, Iterable, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import timeutil
from .db import Base
from .errors import ValidationError
from .i18n import tr
from .models import Party, PartyType, PendingReason
from .statuses import CLOSED, OPEN, PENDING, STATUSES, TERMINAL
from .workflow_stats import METRICS, IssueStats, LogEntry, aggregate, build_segments, compute_stats

FUTURE_TOLERANCE_SECONDS = 60
VIEWS = ["open", "pending", "stale", "all"]


def resolve_time(value: Optional[str], now: str) -> str:
    """整理使用者輸入的時間；沒填就是現在，不可以是未來。"""
    if not value:
        return now
    value = timeutil.normalize_iso(value)
    if value > timeutil.add_seconds(now, FUTURE_TOLERANCE_SECONDS):
        raise ValidationError(tr("時間不可晚於現在"))
    return value


def names(session: Session) -> tuple[dict, dict, dict]:
    """(Pending 原因名稱, 往來對象, 類型名稱)，都以 id 為索引。"""
    reasons = {r.id: r.name for r in session.scalars(select(PendingReason))}
    parties = {p.id: p for p in session.scalars(select(Party))}
    types = {t.id: t.name for t in session.scalars(select(PartyType))}
    return reasons, parties, types


def staleness(status: str, last_changed_at: str, now: str, stale_days: int) -> tuple[bool, int]:
    """(是否久未更新, 距離最後一筆紀錄的秒數)。已結束的項目不算久未更新。"""
    idle = max(0, timeutil.seconds_between(last_changed_at, now))
    return status not in TERMINAL and idle > stale_days * 86400, idle


def in_view(view: str, status: str, stale: bool) -> bool:
    """清單的檢視：open 未關閉 / pending / stale 久未更新 / all 全部。"""
    if view == "open":
        return status not in TERMINAL
    if view == "pending":
        return status == PENDING
    if view == "stale":
        return stale
    return True


def tagged_note(session: Session, tag: str, note: str, new_status: str,
                pending_reason_id: Optional[int]) -> str:
    """把程式自動產生的註記（例如「Result: Pass」「Stage: A → B」）加在使用者的說明前面。

    自動產生的文字不能拿來充當「必填的備註」，所以這裡先檢查。tag 是空字串時原樣回傳說明。
    """
    note = (note or "").strip()
    if not tag:
        return note
    reason = session.get(PendingReason, pending_reason_id) if pending_reason_id else None
    if new_status == PENDING and reason is not None and reason.requires_note and not note:
        raise ValidationError(tr("這個原因必須填寫備註"))
    return f"{tag}. {note}" if note else tag


class Workflow:
    def __init__(self, item_model, log_model, log_fk: str, missing: Callable[[], str]):  # noqa: ANN001
        self.item_model = item_model
        self.log_model = log_model
        self.log_fk = log_fk                # 紀錄表上指向項目的欄位名稱，例如 "issue_id"
        self._missing = missing             # 找不到項目時的訊息

    # ------------------------------------------------------------ 讀取

    def get(self, session: Session, item_id: int):  # noqa: ANN201
        item = session.get(self.item_model, item_id)
        if item is None:
            raise ValidationError(self._missing())
        return item

    def logs(self, session: Session, item_id: int) -> list:
        fk = getattr(self.log_model, self.log_fk)
        stmt = select(self.log_model).where(fk == item_id).order_by(self.log_model.changed_at, self.log_model.id)
        return list(session.scalars(stmt))

    def logs_for(self, session: Session, item_ids: Iterable[int]) -> dict[int, list]:
        """一次取出多個項目的紀錄。"""
        grouped: dict[int, list] = {item_id: [] for item_id in item_ids}
        stmt = select(self.log_model).order_by(self.log_model.changed_at, self.log_model.id)
        for log in session.scalars(stmt):
            owner = getattr(log, self.log_fk)
            if owner in grouped:
                grouped[owner].append(log)
        return grouped

    def last_changed(self, session: Session) -> dict[int, str]:
        """每個項目最後一筆紀錄的時間。"""
        fk = getattr(self.log_model, self.log_fk)
        return dict(session.execute(select(fk, func.max(self.log_model.changed_at)).group_by(fk)).all())

    @staticmethod
    def entries(logs: list) -> list[LogEntry]:
        return [LogEntry(l.new_status, l.changed_at, l.old_status, l.pending_reason_id, l.party_id) for l in logs]

    # ------------------------------------------------------------ 寫入

    def start(self, session: Session, item, opened_at: str, now: str):  # noqa: ANN001, ANN201
        """開立時自動寫入第一筆紀錄（NULL → Open），並回傳這筆紀錄。"""
        log = self.log_model(**{self.log_fk: item.id}, old_status=None, new_status=OPEN,
                             changed_at=opened_at, note="", created_at=now)
        session.add(log)
        session.flush()
        return log

    @staticmethod
    def _check_pending(session: Session, new_status: str, pending_reason_id: Optional[int],
                       party_id: Optional[int], note: str, current_reason: Optional[int],
                       current_party: Optional[int]) -> tuple[Optional[int], Optional[int]]:
        """檢查 Pending 的原因與對象，回傳整理後的 (原因 id, 對象 id)。不是 Pending 就都是 None。

        current_reason / current_party：原本就選的原因與對象；它們即使已停用也可以保留。
        """
        if new_status not in STATUSES:
            raise ValidationError(tr("狀態無效"))
        if new_status != PENDING:
            return None, None
        reason = session.get(PendingReason, pending_reason_id) if pending_reason_id else None
        if reason is None:
            raise ValidationError(tr("狀態為 Pending 時必須選擇原因"))
        keeping = reason.id == current_reason
        if not reason.is_active and not keeping:
            raise ValidationError(tr("這個 Pending 原因已停用，請選擇其他原因"))
        if reason.party_type_id:
            party = session.get(Party, party_id) if party_id else None
            if party is None:
                raise ValidationError(tr("這個原因必須選擇等待的對象"))
            if party.type_id != reason.party_type_id:
                raise ValidationError(tr("所選對象的類型與 Pending 原因不符"))
            if not party.is_active and not (keeping and party.id == current_party):
                raise ValidationError(tr("這個對象已停用，請選擇其他對象"))
        else:
            party_id = None
        if reason.requires_note and not note:
            raise ValidationError(tr("這個原因必須填寫備註"))
        return reason.id, party_id

    def change_status(self, session: Session, item_id: int, new_status: str, *,
                      pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
                      note: str = "", changed_at: Optional[str] = None, now: Optional[str] = None):  # noqa: ANN201
        """改狀態或補充進度，每次都寫一筆紀錄。"""
        now = now or timeutil.now_iso()
        item = self.get(session, item_id)
        note = (note or "").strip()
        pending_reason_id, party_id = self._check_pending(
            session, new_status, pending_reason_id, party_id, note,
            item.pending_reason_id if item.status == PENDING else None, item.party_id)

        unchanged = (new_status == item.status and pending_reason_id == item.pending_reason_id
                     and party_id == item.party_id)
        if unchanged and not note:
            raise ValidationError(tr("狀態沒有改變時，請填寫進度說明"))

        changed_at = resolve_time(changed_at, now)
        logs = self.logs(session, item_id)
        if logs and changed_at < logs[-1].changed_at:
            raise ValidationError(tr("時間不可早於上一筆紀錄"))

        log = self.log_model(**{self.log_fk: item.id}, old_status=item.status, new_status=new_status,
                             pending_reason_id=pending_reason_id, party_id=party_id,
                             changed_at=changed_at, note=note, created_at=now)
        session.add(log)
        if new_status == CLOSED:
            if item.status != CLOSED:
                item.closed_at = changed_at
        else:
            item.closed_at = None
        item.status = new_status
        item.pending_reason_id = pending_reason_id
        item.party_id = party_id
        item.updated_at = now
        session.flush()
        return log

    def add_note(self, session: Session, item_id: int, note: str, *, changed_at: Optional[str] = None,
                 now: Optional[str] = None):  # noqa: ANN201
        """只補充進度，不改狀態。"""
        item = self.get(session, item_id)
        return self.change_status(session, item_id, item.status, pending_reason_id=item.pending_reason_id,
                                  party_id=item.party_id, note=note, changed_at=changed_at, now=now)

    # ------------------------------------------------------------ 事後更正紀錄

    @staticmethod
    def _closed_at(logs: list) -> Optional[str]:
        """依紀錄推算結案時間：目前是 Closed 時，回傳最近一次進入 Closed 的時間。"""
        if not logs or logs[-1].new_status != CLOSED:
            return None
        index = len(logs) - 1
        while index > 0 and logs[index - 1].new_status == CLOSED:
            index -= 1
        return logs[index].changed_at

    def _resync(self, session: Session, item, logs: list, now: str) -> None:  # noqa: ANN001
        """紀錄被改過或刪過之後，讓整串紀錄與項目本身重新一致。

        每一筆的「原狀態」等於前一筆的新狀態；項目目前的狀態、Pending 原因與對象
        等於最後一筆紀錄；開立時間是第一筆的時間；結案時間依紀錄推算。
        """
        for index, log in enumerate(logs):
            log.old_status = logs[index - 1].new_status if index else None
        last = logs[-1]
        item.status = last.new_status
        item.pending_reason_id = last.pending_reason_id
        item.party_id = last.party_id
        item.created_at = logs[0].changed_at
        item.closed_at = self._closed_at(logs)
        item.updated_at = now
        session.flush()

    def edit_log(self, session: Session, log_id: int, *, changed_at: Optional[str] = None,
                 note: Optional[str] = None, new_status: Optional[str] = None,
                 pending_reason_id: Optional[int] = None, party_id: Optional[int] = None,
                 now: Optional[str] = None):  # noqa: ANN201
        """事後更正某筆紀錄：時間、說明、狀態、Pending 原因與對象都可以改。

        changed_at、note、new_status 給 None 代表那一項不動。給了 new_status 時，
        Pending 原因與對象以傳入的為準（規則和改狀態時相同）。
        時間必須維持在前後兩筆之間。改完之後，後面紀錄的「原狀態」與項目目前的狀態會跟著更新。
        """
        now = now or timeutil.now_iso()
        log = session.get(self.log_model, log_id)
        if log is None:
            raise ValidationError(tr("找不到這筆紀錄"))
        item_id = getattr(log, self.log_fk)
        item = self.get(session, item_id)
        logs = self.logs(session, item_id)
        index = [l.id for l in logs].index(log.id)
        new_note = log.note or "" if note is None else note.strip()
        if new_status is not None:
            reason_id, party_id = self._check_pending(
                session, new_status, pending_reason_id, party_id, new_note,
                log.pending_reason_id if log.new_status == PENDING else None, log.party_id)
            log.new_status, log.pending_reason_id, log.party_id = new_status, reason_id, party_id
        if changed_at:
            changed_at = resolve_time(changed_at, now)
            if index > 0 and changed_at < logs[index - 1].changed_at:
                raise ValidationError(tr("時間不可早於上一筆紀錄"))
            if index < len(logs) - 1 and changed_at > logs[index + 1].changed_at:
                raise ValidationError(tr("時間不可晚於下一筆紀錄"))
            log.changed_at = changed_at
        log.note = new_note
        self._resync(session, item, logs, now)
        return log

    def delete_log(self, session: Session, log_id: int, now: Optional[str] = None):  # noqa: ANN201
        """刪除一筆紀錄（開立紀錄除外），其餘紀錄與項目的狀態重新整理。回傳刪除後的最後一筆紀錄。"""
        log = session.get(self.log_model, log_id)
        if log is None:
            raise ValidationError(tr("找不到這筆紀錄"))
        item_id = getattr(log, self.log_fk)
        item = self.get(session, item_id)
        logs = self.logs(session, item_id)
        index = [l.id for l in logs].index(log.id)
        if index == 0:
            raise ValidationError(tr("開立紀錄不能刪除"))
        session.delete(logs.pop(index))
        self._resync(session, item, logs, now or timeutil.now_iso())
        return logs[-1]

    # ------------------------------------------------------------ 刪除整筆項目

    def _references(self):  # noqa: ANN202
        """其他資料表裡指向這種項目的欄位（例如跑貨紀錄的 issue_id），不含自己的紀錄表。"""
        item_table = self.item_model.__table__
        found = []
        for table in Base.metadata.tables.values():
            if table is self.log_model.__table__ or table is item_table:
                continue
            for column in table.columns:
                if any(fk.column.table is item_table for fk in column.foreign_keys):
                    found.append((table, column))
        return found

    def usage(self, session: Session, item_id: int) -> dict:
        """刪除前給使用者看的數字：有幾筆狀態紀錄、有幾筆其他資料連結到它。"""
        self.get(session, item_id)
        links = sum(session.scalar(select(func.count()).select_from(table).where(column == item_id)) or 0
                    for table, column in self._references())
        return {"logs": len(self.logs(session, item_id)), "links": links}

    def delete(self, session: Session, item_id: int) -> dict:
        """刪除整筆項目，連同它的全部狀態紀錄。回傳 usage() 那樣的數字。

        其他資料連結到它的（例如由它開立的跑貨紀錄）不會被刪除，只是把連結解除。
        """
        item = self.get(session, item_id)
        counts = self.usage(session, item_id)
        for table, column in self._references():
            if not column.nullable and session.scalar(
                    select(func.count()).select_from(table).where(column == item_id)):
                raise ValidationError(tr("還有其他資料用到這一筆，不能刪除"))
            session.execute(update(table).where(column == item_id).values({column.name: None}))
        session.execute(delete(self.log_model).where(getattr(self.log_model, self.log_fk) == item_id))
        session.delete(item)
        session.flush()
        session.expire_all()                   # 上面直接下 SQL 改了別的資料表，讓已經讀進來的物件重新讀取
        return counts

    def undo_last(self, session: Session, item_id: int, now: Optional[str] = None):  # noqa: ANN201
        """刪除最後一筆紀錄，狀態、Pending 原因與對象退回上一筆紀錄的樣子。"""
        logs = self.logs(session, item_id)
        if len(logs) < 2:
            self.get(session, item_id)
            raise ValidationError(tr("只有開立紀錄，沒有可以刪除的紀錄"))
        return self.delete_log(session, logs[-1].id, now)

    def set_opened_at(self, session: Session, item_id: int, opened_at: Optional[str],
                      now: Optional[str] = None) -> None:
        """改開立時間（也就是第一筆紀錄的時間）。沒給或沒變就不動；不可晚於第二筆紀錄。"""
        if not opened_at:
            return
        item = self.get(session, item_id)
        if timeutil.normalize_iso(opened_at) == item.created_at:
            return
        self.edit_log(session, self.logs(session, item_id)[0].id, changed_at=opened_at, now=now)

    # ------------------------------------------------------------ 詳細與統計

    def detail(self, session: Session, item_id: int, now: Optional[str] = None) -> dict:
        """單一項目的紀錄、時間軸區段與統計。統計一律由紀錄即時計算。"""
        now = now or timeutil.now_iso()
        logs = self.logs(session, item_id)
        reasons, parties, _types = names(session)
        entries = self.entries(logs)
        return {
            "logs": [{
                "id": l.id, "old_status": l.old_status or "", "new_status": l.new_status,
                "pending_reason_id": l.pending_reason_id,
                "pending_reason": reasons.get(l.pending_reason_id, ""),
                "party_id": l.party_id,
                "party": parties[l.party_id].name if l.party_id in parties else "",
                "changed_at": l.changed_at, "note": l.note or "", "created_at": l.created_at,
            } for l in logs],
            "segments": build_segments(entries, now),
            "stats": compute_stats(entries, now),
            "reason_names": reasons,
            "party_names": {pid: p.name for pid, p in parties.items()},
        }

    def summarize(self, session: Session, items: list, now: Optional[str] = None) -> tuple[list[IssueStats], dict]:
        """多個項目的彙總。回傳 (每個項目的統計, 彙總結果)。"""
        now = now or timeutil.now_iso()
        logs = self.logs_for(session, [item.id for item in items])
        all_stats = [compute_stats(self.entries(logs[item.id]), now) for item in items]
        summary = aggregate(all_stats)
        reasons, parties, types = names(session)
        by_reason = sorted(((reasons.get(rid, ""), seconds, count)
                            for rid, (seconds, count) in summary["pending_by_reason"].items()),
                           key=lambda entry: entry[1], reverse=True)
        by_party = sorted(((parties[pid].name, types.get(parties[pid].type_id, ""), seconds, count)
                           for pid, (seconds, count) in summary["pending_by_party"].items() if pid in parties),
                          key=lambda entry: entry[2], reverse=True)
        return all_stats, {
            "count": summary["count"],
            "reopen_total": summary["reopen_total"],
            "metrics": [(name, *summary["metrics"][name]) for name in METRICS],
            "pending_by_reason": by_reason,
            "pending_by_party": by_party,
        }
