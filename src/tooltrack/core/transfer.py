"""整個資料庫匯出成一個 CSV 檔，以及從這種檔案匯入。換電腦或轉移資料時用。

檔案格式（UTF-8，Excel 可以直接開）：

    #ToolTrack-data,1
    #schema,0006
    #app,0.5.1
    #exported_at,2026-12-11T05:00:00Z
    #table,party_types
    id,name,sort_order,is_active
    1,Fab,10,1
    #table,parties
    ...

每張資料表一段：「#table,表名」一列、欄位名稱一列、之後是資料。
空值（NULL）寫成 \\N，和空字串分開，匯入後才會和原本一模一樣。
文字如果剛好以 \\ 或 # 開頭，前面會多加一個 \\，才不會和空值或「#table」這種標記搞混。

匯入會取代目前資料庫的全部資料，而且只接受相同資料庫結構版本的檔案。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Optional

from sqlalchemy import Float, Integer, select, text
from sqlalchemy.orm import Session

from . import timeutil
from .db import Base
from .errors import ValidationError
from .i18n import tr

FORMAT = "#ToolTrack-data"
FORMAT_VERSION = "1"
NULL = "\\N"


def _tables() -> list:
    return list(Base.metadata.sorted_tables)


def _write(value):  # noqa: ANN001, ANN202
    if value is None:
        return NULL
    if isinstance(value, str) and value[:1] in ("\\", "#"):
        return "\\" + value
    return value


def _read(value: str, kind):  # noqa: ANN001, ANN202
    if value == NULL:
        return None
    if kind is not None:
        return kind(value)
    return value[1:] if value.startswith("\\") else value


def export_csv(session: Session, path: str | Path, schema_revision: str, app_version: str,
               now: Optional[str] = None) -> dict[str, int]:
    """把所有資料表寫進一個 CSV 檔。回傳 {表名: 筆數}。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([FORMAT, FORMAT_VERSION])
        writer.writerow(["#schema", schema_revision])
        writer.writerow(["#app", app_version])
        writer.writerow(["#exported_at", now or timeutil.now_iso()])
        for table in _tables():
            columns = [column.name for column in table.columns]
            rows = session.execute(select(table).order_by(*table.primary_key.columns)).all()
            writer.writerow(["#table", table.name])
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_write(value) for value in row])
            counts[table.name] = len(rows)
    return counts


def read_csv(path: str | Path) -> tuple[dict[str, str], dict[str, tuple[list[str], list[list[str]]]]]:
    """讀回檔案。回傳 (檔頭資訊, {表名: (欄位, 資料列)})。格式不對就報錯。"""
    try:
        with Path(path).open("r", newline="", encoding="utf-8-sig") as handle:
            lines = [line for line in csv.reader(handle) if line]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise ValidationError(tr("無法讀取檔案：{detail}").format(detail=exc)) from exc
    if not lines or lines[0][0] != FORMAT:
        raise ValidationError(tr("這不是 ToolTrack 匯出的資料檔"))
    if len(lines[0]) < 2 or lines[0][1] != FORMAT_VERSION:
        raise ValidationError(tr("這個資料檔的格式版本不支援"))

    meta: dict[str, str] = {}
    tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    current: Optional[str] = None
    for line in lines[1:]:
        if line[0] == "#table":
            current = line[1] if len(line) > 1 else ""
            tables[current] = ([], [])
        elif current is None:
            if line[0].startswith("#") and len(line) > 1:
                meta[line[0][1:]] = line[1]
        elif not tables[current][0]:
            tables[current] = (line, [])
        else:
            tables[current][1].append(line)
    return meta, tables


def import_csv(session: Session, path: str | Path, schema_revision: str) -> dict[str, int]:
    """用檔案內容取代資料庫的全部資料。回傳 {表名: 筆數}。

    任何一步失敗都會拋出例外，呼叫端取消整個交易後，資料庫維持原狀。
    """
    meta, data = read_csv(path)
    if meta.get("schema") != schema_revision:
        raise ValidationError(tr("資料檔的資料庫結構版本是 {theirs}，這個程式是 {ours}。"
                                 "請在兩邊使用相同版本的程式。").format(
                                     theirs=meta.get("schema", "?"), ours=schema_revision))
    tables = _tables()
    expected = {table.name for table in tables}
    if set(data) != expected:
        odd = sorted(set(data) ^ expected)
        raise ValidationError(tr("資料檔的資料表與這個程式不符：{names}").format(names=", ".join(odd)))

    prepared = []
    for table in tables:
        columns, rows = data[table.name]
        names = [column.name for column in table.columns]
        if columns != names:
            raise ValidationError(tr("資料表 {name} 的欄位與這個程式不符").format(name=table.name))
        kinds = [int if isinstance(column.type, Integer) else float if isinstance(column.type, Float) else None
                 for column in table.columns]
        records = []
        for number, row in enumerate(rows, start=1):
            if len(row) != len(names):
                raise ValidationError(tr("資料表 {name} 第 {n} 筆的欄位數不對").format(name=table.name, n=number))
            record = {}
            for name, kind, value in zip(names, kinds, row):
                try:
                    record[name] = _read(value, kind)
                except ValueError as exc:
                    raise ValidationError(tr("資料表 {name} 第 {n} 筆的 {column} 不是數字").format(
                        name=table.name, n=number, column=name)) from exc
            records.append(record)
        prepared.append((table, records))

    # 外鍵檢查延到交易結束再做，這樣就不用管資料表與列的先後順序（分類樹會自己指向自己）
    session.execute(text("PRAGMA defer_foreign_keys=ON"))
    for table in reversed(tables):
        session.execute(table.delete())
    counts: dict[str, int] = {}
    for table, records in prepared:
        if records:
            session.execute(table.insert(), records)
        counts[table.name] = len(records)
    session.flush()
    broken = session.execute(text("PRAGMA foreign_key_check")).first()
    if broken is not None:
        raise ValidationError(tr("資料檔的內容不一致：資料表 {name} 參照了不存在的資料").format(name=broken[0]))
    session.expire_all()
    return counts

