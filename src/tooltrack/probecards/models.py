"""探針卡模組的資料表。只使用標準型別 INTEGER / TEXT，布林用 INTEGER 0 / 1。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.db import Base


class ProbeCardField(Base):
    """自己定義的欄位（例如型號、針數、廠商）。記在探針卡上，卡換到別台機台時跟著卡走。"""

    __tablename__ = "probe_card_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ProbeCard(Base):
    __tablename__ = "probe_cards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    card_no: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    # 目前裝在哪一台機台；空的代表閒置。一台機台同一時間只裝一張卡（由 service 保證）
    tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))
    note: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)   # 0 = 停用（報廢、送修不回來）
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    values: Mapped[list["ProbeCardValue"]] = relationship(
        back_populates="card", cascade="all, delete-orphan")
    moves: Mapped[list["ProbeCardLog"]] = relationship(
        back_populates="card", cascade="all, delete-orphan", order_by="ProbeCardLog.changed_at, ProbeCardLog.id")


class ProbeCardValue(Base):
    """某張探針卡在某個自訂欄位填的內容。沒填就沒有這一列。"""

    __tablename__ = "probe_card_values"

    card_id: Mapped[int] = mapped_column(Integer, ForeignKey("probe_cards.id"), primary_key=True)
    field_id: Mapped[int] = mapped_column(Integer, ForeignKey("probe_card_fields.id"), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    card: Mapped[ProbeCard] = relationship(back_populates="values")


class ProbeCardLog(Base):
    """換卡紀錄：某張卡在 changed_at 從 from_tool_id 換到 to_tool_id。

    from 空的 = 原本閒置（裝上）；to 空的 = 變成閒置（卸下）；兩邊都有 = 直接換到另一台。
    """

    __tablename__ = "probe_card_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    card_id: Mapped[int] = mapped_column(Integer, ForeignKey("probe_cards.id"), nullable=False)
    from_tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))
    to_tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))
    changed_at: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    card: Mapped[ProbeCard] = relationship(back_populates="moves")
