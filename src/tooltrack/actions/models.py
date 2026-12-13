"""Actions 模組的資料表。只使用標準型別 INTEGER / TEXT，布林用 INTEGER 0 / 1。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.db import Base


class ActionCategory(Base):
    """自己定義的分類，可新增、改名、停用。"""

    __tablename__ = "action_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ActionField(Base):
    """自己定義的欄位（例如 Lot、優先度）。每個欄位在清單上多一欄，內容是文字。"""

    __tablename__ = "action_fields"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Action(Base):
    __tablename__ = "actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))
    category_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("action_categories.id"))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[Optional[str]] = mapped_column(Text)
    due_date: Mapped[Optional[str]] = mapped_column(Text)               # 當地日期 YYYY-MM-DD
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done_at: Mapped[Optional[str]] = mapped_column(Text)                # 完成時間，未完成是空的
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    values: Mapped[list["ActionValue"]] = relationship(
        back_populates="action", cascade="all, delete-orphan")


class ActionValue(Base):
    """某一筆 action 在某個自訂欄位填的內容。沒填就沒有這一列。"""

    __tablename__ = "action_values"

    action_id: Mapped[int] = mapped_column(Integer, ForeignKey("actions.id"), primary_key=True)
    field_id: Mapped[int] = mapped_column(Integer, ForeignKey("action_fields.id"), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    action: Mapped[Action] = relationship(back_populates="values")
