"""事件模組的資料表。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base


class EventType(Base):
    """事件類型：量產準備 / Move-in / pre-SAT / SAT / 其他…，可在設定頁自行增改。"""

    __tablename__ = "event_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class EventStage(Base):
    """某個類型底下的階段，例如 Move-in 的「規劃 → 到廠 → 安裝」。"""

    __tablename__ = "event_stages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type_id: Mapped[int] = mapped_column(Integer, ForeignKey("event_types.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Event(Base):
    """一筆事件。不一定屬於哪一台機台。"""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type_id: Mapped[int] = mapped_column(Integer, ForeignKey("event_types.id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))   # Pending 時等的是誰
    stage_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("event_stages.id"))
    related_party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))  # 這件事跟誰有關
    tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))           # 相關機台，可不填
    target_date: Mapped[Optional[str]] = mapped_column(Text)                # 預定日期，當地日期 YYYY-MM-DD
    next_action: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)           # 開立時間
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[Optional[str]] = mapped_column(Text)


class EventLog(Base):
    """事件的狀態與階段變更紀錄，時間統計的唯一資料來源。"""

    __tablename__ = "event_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, ForeignKey("events.id"), nullable=False)
    old_status: Mapped[Optional[str]] = mapped_column(Text)
    new_status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))
    stage_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("event_stages.id"))  # 這筆紀錄之後所在的階段
    changed_at: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
