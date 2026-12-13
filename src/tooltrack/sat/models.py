"""SAT 分頁（測試）的資料表。"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base

RESULTS = ["Pass", "Fail", "NA"]


class SatCategory(Base):
    """測試大分類：SAT / Qualification / Verification / Test case…，可在設定頁自行增改。"""

    __tablename__ = "sat_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SatTemplate(Base):
    """預先定義的標準測試。新增測試時挑選，自動帶入名稱與描述。"""

    __tablename__ = "sat_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int] = mapped_column(Integer, ForeignKey("sat_categories.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SatTest(Base):
    """一筆測試紀錄：一個測試項目、一個結果。狀態流程與 issue 相同。"""

    __tablename__ = "sat_tests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_id: Mapped[str] = mapped_column(Text, ForeignKey("tools.tool_id"), nullable=False)
    category_id: Mapped[int] = mapped_column(Integer, ForeignKey("sat_categories.id"), nullable=False)
    template_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("sat_templates.id"))
    title: Mapped[str] = mapped_column(Text, nullable=False)              # 測試名稱
    description: Mapped[Optional[str]] = mapped_column(Text)              # 要做什麼
    status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))
    result: Mapped[Optional[str]] = mapped_column(Text)                   # Pass / Fail / NA，未填為空字串
    result_note: Mapped[Optional[str]] = mapped_column(Text)              # 量測值或結論
    next_action: Mapped[Optional[str]] = mapped_column(Text)
    issue_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("issues.id"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)         # 開立時間
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[Optional[str]] = mapped_column(Text)


class SatTestLog(Base):
    """測試的狀態變更紀錄，時間統計的唯一資料來源。"""

    __tablename__ = "sat_test_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    test_id: Mapped[int] = mapped_column(Integer, ForeignKey("sat_tests.id"), nullable=False)
    old_status: Mapped[Optional[str]] = mapped_column(Text)
    new_status: Mapped[str] = mapped_column(Text, nullable=False)
    pending_reason_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("pending_reasons.id"))
    party_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("parties.id"))
    changed_at: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


# ---------------------------------------------------------------- 舊版資料表
# 0.1 版的 SAT 表格（場次＋項目）。0.2.0 起不再使用，內容已在升級時複製到 sat_tests。
# 依「MINOR 版本只做新增、不刪不改」的規則保留，預計在下一個 MAJOR 版本移除。

class LegacySatSession(Base):
    __tablename__ = "sat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_id: Mapped[str] = mapped_column(Text, ForeignKey("tools.tool_id"), nullable=False)
    sat_date: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)


class LegacySatItem(Base):
    __tablename__ = "sat_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("sat_sessions.id"), nullable=False)
    item_no: Mapped[Optional[str]] = mapped_column(Text)
    result: Mapped[Optional[str]] = mapped_column(Text)
    value: Mapped[Optional[str]] = mapped_column(Text)
    issue_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("issues.id"))
    note: Mapped[Optional[str]] = mapped_column(Text)
