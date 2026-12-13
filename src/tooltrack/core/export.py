"""匯出成 CSV 或 Excel。副檔名決定格式。

Excel 的版面統一在這裡處理：標題列深色粗體、凍結、可篩選、細框線、
欄寬依內容決定（中文字算兩格）、太長的文字自動換行。
"""

from __future__ import annotations

import csv
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .errors import ValidationError
from .i18n import tr

HEADER_FILL = "1F4E78"       # 標題列底色
MAX_WIDTH = 60               # 欄寬上限，超過就換行
MIN_WIDTH = 6


def text_width(value) -> int:  # noqa: ANN001
    """顯示寬度：中日韓全形字算兩格。多行文字取最長的一行。"""
    if value is None:
        return 0
    longest = 0
    for line in str(value).split("\n"):
        width = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in line)
        longest = max(longest, width)
    return longest


def stamped_name(name: str, date_text: Optional[str] = None) -> str:
    """在檔名後面加上 ISO 週數與日期：issues.xlsx → issues_2026-W50_2026-12-11.xlsx。"""
    from .timeutil import iso_week_label

    date_text = date_text or datetime.now().strftime("%Y-%m-%d")
    path = Path(name)
    return f"{path.stem}_{iso_week_label(date_text)}_{date_text}{path.suffix}"


def format_table(sheet, top: int, columns: int, rows: int, left: int = 1,  # noqa: ANN001
                 autofilter: bool = True, freeze: bool = True) -> None:
    """把工作表上的一塊表格排整齊。top 是標題列的列號，rows 是資料列數（不含標題）。"""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    fill = PatternFill("solid", start_color=HEADER_FILL, end_color=HEADER_FILL)
    for offset in range(columns):
        column = left + offset
        letter = get_column_letter(column)
        header = sheet.cell(row=top, column=column)
        header.font = Font(bold=True, color="FFFFFF")
        header.fill = fill
        header.border = border
        header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        widest = text_width(header.value)
        for row in range(top + 1, top + rows + 1):
            cell = sheet.cell(row=row, column=column)
            cell.border = border
            widest = max(widest, text_width(cell.value))
        wrap = widest > MAX_WIDTH
        for row in range(top + 1, top + rows + 1):
            cell = sheet.cell(row=row, column=column)
            number = isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
            cell.alignment = Alignment(vertical="top", wrap_text=wrap or "\n" in str(cell.value or ""),
                                       horizontal="right" if number else None)
        current = sheet.column_dimensions[letter].width or 0
        sheet.column_dimensions[letter].width = max(current, min(MAX_WIDTH, max(MIN_WIDTH, widest)) + 2)
    sheet.row_dimensions[top].height = 22
    if freeze:
        sheet.freeze_panes = sheet.cell(row=top + 1, column=left)
    if autofilter and rows:
        last = get_column_letter(left + columns - 1)
        sheet.auto_filter.ref = f"{get_column_letter(left)}{top}:{last}{top + rows}"


def write_table(path: str | Path, headers: Sequence[str], rows: Iterable[Sequence]) -> Path:
    path = Path(path)
    rows = [list(row) for row in rows]
    suffix = path.suffix.lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".csv":
        # utf-8-sig：Excel 直接開啟中文不會變亂碼
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(rows)
    elif suffix == ".xlsx":
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.append(list(headers))
        for row in rows:
            sheet.append(row)
        # 每一列的欄數可能不同（例如統計匯出裡有好幾段），以最寬的為準
        columns = max([len(headers)] + [len(row) for row in rows])
        format_table(sheet, top=1, columns=columns, rows=len(rows), autofilter=columns == len(headers))
        book.save(path)
    else:
        raise ValidationError(tr("只支援 .csv 或 .xlsx"))
    return path
