"""清單依時間欄位排序的規則。不碰畫面，可單獨測試。

每張清單有三種排法，點時間相關欄位的標題輪流切換：
  1. 最後更動時間：最近改過的排最前面（預設）
  2. 升序：依點的那一欄由早到晚（由小到大）
  3. 降序：依點的那一欄由晚到早（由大到小）
沒有值的（例如還沒完成所以沒有完成時間）一律排在最後。
"""

from __future__ import annotations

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


def sort_rows(rows: Sequence[dict], mode: str, key: Optional[Callable[[dict], Any]],
              updated: Callable[[dict], Any]) -> list[dict]:
    """回傳排好的新清單。值相同的維持原本的先後；沒有值的排最後。"""
    if mode == UPDATED or key is None:
        key, reverse = updated, True
    else:
        reverse = mode == DESC
    filled = [row for row in rows if not _blank(key(row))]
    empty = [row for row in rows if _blank(key(row))]
    return sorted(filled, key=key, reverse=reverse) + empty


def clean_state(saved: Any, columns: Sequence[str]) -> tuple[Optional[str], str]:
    """把設定檔裡記的排法還原；內容不對（欄位已經不存在等）就回到預設。"""
    if (isinstance(saved, (list, tuple)) and len(saved) == 2 and saved[0] in columns
            and saved[1] in (ASC, DESC)):
        return saved[0], saved[1]
    return None, UPDATED
