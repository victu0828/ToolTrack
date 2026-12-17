"""清單排序的規則。不碰畫面，可單獨測試。

每張清單有三種排法，點欄位的標題輪流切換：
  1. 最後更動時間：最近改過的排最前面（預設）
  2. 升序：依點的那一欄由小到大（由早到晚）
  3. 降序：依點的那一欄由大到小（由晚到早）
沒有值的（例如還沒完成所以沒有完成時間）一律排在最後；
值相同的，彼此之間依最後更動時間，最近改過的在前。

每一欄怎麼比大小，由下面的取值函式決定：
  by       原值直接比：時間、日期、數字、時間長度
  text     文字：不分大小寫，裡面的數字當數字比（Tool2 在 Tool10 前面）
  ranked   有固定順序的：狀態照流程、結果照 Pass → Fail → NA
"""

from __future__ import annotations

import re
from typing import Any, Callable, Optional, Sequence

UPDATED, ASC, DESC = "updated", "asc", "desc"
MODES = (UPDATED, ASC, DESC)


def next_state(column: Optional[str], mode: str, clicked: str) -> tuple[Optional[str], str]:
    """點了某一欄的標題之後的排法：最後更動時間 → 升序 → 降序 → 最後更動時間。

    點的是另一欄時，從那一欄的升序開始。
    """
    if mode == UPDATED or column != clicked:
        return clicked, ASC
    if mode == ASC:
        return clicked, DESC
    return None, UPDATED


def _blank(value: Any) -> bool:
    return value is None or value == ""


_DIGITS = re.compile(r"(\d+)")


def natural(value: Any) -> Optional[tuple]:
    """文字的比較依據：不分大小寫、前後空白不算、裡面的數字當數字比。空白回傳 None。

    「Tool2」會排在「Tool10」前面，「PRB-03」和「prb-3」視為相同。
    中文依字元內碼排（不是筆畫或注音），相同的字會排在一起。
    """
    text = " ".join(str(value).split()).casefold() if value is not None else ""
    if not text:
        return None
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                 for part in _DIGITS.split(text) if part)


def named(name: str, get: Callable[[dict], Any]) -> Callable[[dict], Any]:
    """替取值函式掛上名稱。名稱用來在設定檔裡記住「依哪一欄排」。"""
    get.name = name
    return get


def by(name: str) -> Callable[[dict], Any]:
    """原值直接比：時間、日期、數字、時間長度。"""
    return named(name, lambda row: row[name])


def text(name: str) -> Callable[[dict], Any]:
    return named(name, lambda row: natural(row[name]))


def columns(getters: Sequence[Callable[[dict], Any]]) -> list[tuple]:
    """依畫面上由左到右的順序給取值函式，回傳 HeaderSort 要的 [(第幾欄, 名稱, 取值函式)]。"""
    return [(index, get.name, get) for index, get in enumerate(getters)]


def ranked(name: str, order: Sequence[Any]) -> Callable[[dict], Any]:
    """有固定順序的欄位：照 order 裡的先後排，不在裡面的排在已知項目之後。"""
    position = {value: index for index, value in enumerate(order)}

    def get(row: dict) -> Any:
        value = row[name]
        if _blank(value):
            return None
        return (position.get(value, len(position)), natural(value))
    return named(name, get)


def sort_rows(rows: Sequence[dict], mode: str, key: Optional[Callable[[dict], Any]],
              updated: Optional[Callable[[dict], Any]]) -> list[dict]:
    """回傳排好的新清單。沒有值的排最後；值相同的依最後更動時間，最近改過的在前。

    updated 給 None 代表這張清單的預設順序不是「最後更動時間」，而是資料原本的先後
    （例如機台對照表依機台編號）；這時值相同的就維持原本的先後。
    """
    if updated is None:
        recent = list(rows)
    else:
        recent = sorted((row for row in rows if not _blank(updated(row))), key=updated, reverse=True)
        recent += [row for row in rows if _blank(updated(row))]
    if mode == UPDATED or key is None:
        return recent
    filled = [row for row in recent if not _blank(key(row))]
    empty = [row for row in recent if _blank(key(row))]
    if mode == DESC:
        # 先反轉再做穩定排序，值相同的才會維持「最近改過的在前」
        return sorted(filled[::-1], key=key)[::-1] + empty
    return sorted(filled, key=key) + empty


def clean_state(saved: Any, columns: Sequence[str]) -> tuple[Optional[str], str]:
    """把設定檔裡記的排法還原；內容不對（欄位已經不存在等）就回到預設。"""
    if (isinstance(saved, (list, tuple)) and len(saved) == 2 and saved[0] in columns
            and saved[1] in (ASC, DESC)):
        return saved[0], saved[1]
    return None, UPDATED
