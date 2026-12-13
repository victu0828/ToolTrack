"""時間處理：全程式只有這裡負責時區轉換。

儲存：ISO 8601 UTC 字串，固定格式 2026-12-07T12:47:00Z（可直接用字串比大小）。
顯示：轉成設定頁選的時區。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ValidationError
from .i18n import tr

UTC = timezone.utc
ISO_FMT = "%Y-%m-%dT%H:%M:%SZ"
COMMON_ZONES = ["Asia/Taipei", "Asia/Tokyo", "UTC"]


def get_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationError(tr("時區名稱無效：{name}").format(name=name)) from exc


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime is not allowed")
    return dt.astimezone(UTC).replace(microsecond=0).strftime(ISO_FMT)


def now_iso() -> str:
    return to_iso(datetime.now(UTC))


def parse_iso(text: str) -> datetime:
    """讀回 UTC 時間。接受結尾 Z 或 +00:00 等偏移。"""
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def normalize_iso(text: str) -> str:
    try:
        return to_iso(parse_iso(text))
    except (ValueError, AttributeError) as exc:
        raise ValidationError(tr("時間格式錯誤")) from exc


def local_naive_to_iso(naive: datetime, tz_name: str) -> str:
    """把「設定時區的牆上時間」轉成 UTC 字串。"""
    return to_iso(naive.replace(tzinfo=get_zone(tz_name)))


def iso_to_local_naive(text: str, tz_name: str) -> datetime:
    return parse_iso(text).astimezone(get_zone(tz_name)).replace(tzinfo=None)


def format_local(text: str | None, tz_name: str, seconds: bool = False) -> str:
    if not text:
        return ""
    fmt = "%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M"
    return iso_to_local_naive(text, tz_name).strftime(fmt)


def format_short(text: str | None, tz_name: str) -> str:
    """清單用的短格式（月-日 時:分），完整時間看詳細頁或匯出檔。"""
    if not text:
        return ""
    return iso_to_local_naive(text, tz_name).strftime("%m-%d %H:%M")


def local_date_of(text: str, tz_name: str) -> str:
    return iso_to_local_naive(text, tz_name).strftime("%Y-%m-%d")


def local_date_start_iso(date_text: str, tz_name: str, add_days: int = 0) -> str:
    """當地某日 00:00 對應的 UTC 字串，用來做日期區間篩選。"""
    day = datetime.strptime(date_text, "%Y-%m-%d") + timedelta(days=add_days)
    return local_naive_to_iso(day, tz_name)


def seconds_between(start: str, end: str) -> int:
    return int((parse_iso(end) - parse_iso(start)).total_seconds())


def add_seconds(text: str, seconds: int) -> str:
    return to_iso(parse_iso(text) + timedelta(seconds=seconds))


def format_duration(seconds: float | None) -> str:
    """小於一天顯示「X 小時 Y 分」，超過一天顯示「X 天 Y 小時」。"""
    if seconds is None:
        return ""
    total = max(0, int(seconds))
    minutes = total // 60
    if minutes < 24 * 60:
        return tr("{h} 小時 {m} 分").format(h=minutes // 60, m=minutes % 60)
    hours = minutes // 60
    return tr("{d} 天 {h} 小時").format(d=hours // 24, h=hours % 24)


def hours(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / 3600, 2)


# ---------------------------------------------------------------- 日期與 ISO 週

DATE_FMT = "%Y-%m-%d"


def today_local(tz_name: str, now: str | None = None) -> str:
    """設定時區的今天（YYYY-MM-DD）。"""
    return local_date_of(now or now_iso(), tz_name)


def add_days(date_text: str, days: int) -> str:
    return (datetime.strptime(date_text, DATE_FMT) + timedelta(days=days)).strftime(DATE_FMT)


def iso_week(date_text: str) -> tuple[int, int, int]:
    """(ISO 年, ISO 週, 星期幾 1=週一 … 7=週日)。ISO 週從週一開始，年初年尾可能算進相鄰的年。"""
    year, week, weekday = datetime.strptime(date_text, DATE_FMT).isocalendar()
    return year, week, weekday


def iso_week_label(date_text: str) -> str:
    """例如 2026-W50。"""
    year, week, _weekday = iso_week(date_text)
    return f"{year}-W{week:02d}"


def week_start(date_text: str) -> str:
    """那一週的週一。"""
    return add_days(date_text, 1 - iso_week(date_text)[2])


def weekday_name(date_text: str) -> str:
    names = [tr("週一"), tr("週二"), tr("週三"), tr("週四"), tr("週五"), tr("週六"), tr("週日")]
    return names[iso_week(date_text)[2] - 1]
