"""Run 貨模組的資料表。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.db import Base


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wafer_id: Mapped[str] = mapped_column(Text, nullable=False)
    tool_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("tools.tool_id"))
    run_date: Mapped[str] = mapped_column(Text, nullable=False)        # 當地日期 YYYY-MM-DD
    start_time: Mapped[str] = mapped_column(Text, nullable=False)
    end_time: Mapped[Optional[str]] = mapped_column(Text)
    fail_die: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("issues.id"))
    note: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)            # 最後更動時間（含重測紀錄的增刪改）

    retests: Mapped[list["Retest"]] = relationship(
        back_populates="run", cascade="all, delete-orphan",
        order_by="Retest.retest_start, Retest.id")


class Retest(Base):
    """一片 wafer 可能重測多次，所以獨立成表。"""

    __tablename__ = "retests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer, ForeignKey("runs.id"), nullable=False)
    retest_start: Mapped[str] = mapped_column(Text, nullable=False)
    retest_end: Mapped[Optional[str]] = mapped_column(Text)
    note: Mapped[Optional[str]] = mapped_column(Text)

    run: Mapped[Run] = relationship(back_populates="retests")
