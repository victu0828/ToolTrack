"""Issue 模組的資料表。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base

# 狀態定義在共用核心，這裡轉出讓 Issue 模組內部沿用原本的寫法
from ..core.statuses import (  # noqa: E402, F401
    CANCELLED, CLOSED, IN_PROGRESS, MONITORING, OPEN, PENDING, STATUSES, TERMINAL,
)


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_id: Mapped[str] = mapped_column(Text, ForeignKey("tools.tool_id"), nullable=False)
    submodule: Mapped[Optional[str]] = mapped_column(Text)
    category_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("categories.id"))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))
    next_action: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)   # 開立時間
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[Optional[str]] = mapped_column(Text)


class IssueLog(Base):
    """狀態時間統計的唯一資料來源。"""

    __tablename__ = "issue_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issue_id: Mapped[int] = mapped_column(Integer, ForeignKey("issues.id"), nullable=False)
    old_status: Mapped[Optional[str]] = mapped_column(Text)
    new_status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))
    changed_at: Mapped[str] = mapped_column(Text, nullable=False)   # 狀態實際改變的時間，可手動改
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)   # 這筆紀錄的輸入時間，不可改
