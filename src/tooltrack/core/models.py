"""共用資料表：機台、分類樹、往來對象、對象類型、Pending 原因。

只使用標準型別 INTEGER / TEXT，布林用 INTEGER 0 / 1。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class PartyType(Base):
    __tablename__ = "party_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Party(Base):
    __tablename__ = "parties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    type_id: Mapped[int] = mapped_column(Integer, ForeignKey("party_types.id"), nullable=False)
    region: Mapped[Optional[str]] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class PendingReason(Base):
    __tablename__ = "pending_reasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 有值：選這個原因時要再選一個該類型的對象
    party_type_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("party_types.id"))
    # 1：選這個原因時備註必填（預設只有「其他」）
    requires_note: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Tool(Base):
    __tablename__ = "tools"

    tool_id: Mapped[str] = mapped_column(Text, primary_key=True)
    note: Mapped[Optional[str]] = mapped_column(Text)
    # 機台預設的往來對象，Pending 時自動帶入
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("categories.id"))
