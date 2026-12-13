from datetime import datetime

import pytest

from tooltrack.core import timeutil
from tooltrack.core.errors import ValidationError
from tooltrack.core.i18n import set_language


def test_storage_format_is_iso_utc():
    text = timeutil.now_iso()
    assert text.endswith("Z") and len(text) == 20
    assert timeutil.normalize_iso(text) == text


def test_taipei_local_time_is_stored_as_utc():
    # 台北 20:47 = UTC 12:47
    assert timeutil.local_naive_to_iso(datetime(2026, 12, 7, 20, 47), "Asia/Taipei") == "2026-12-07T12:47:00Z"


def test_same_instant_shows_differently_in_taipei_and_tokyo():
    stored = "2026-12-07T12:47:00Z"
    assert timeutil.format_local(stored, "Asia/Taipei") == "2026-12-07 20:47"
    assert timeutil.format_local(stored, "Asia/Tokyo") == "2026-12-07 21:47"


def test_roundtrip_keeps_the_local_time():
    naive = datetime(2026, 1, 2, 3, 4, 5)
    stored = timeutil.local_naive_to_iso(naive, "Asia/Tokyo")
    assert timeutil.iso_to_local_naive(stored, "Asia/Tokyo") == naive


def test_parse_accepts_offsets():
    assert timeutil.normalize_iso("2026-12-07T20:47:00+08:00") == "2026-12-07T12:47:00Z"


def test_local_date_crosses_midnight():
    # UTC 17:00 在台北已經是隔天
    assert timeutil.local_date_of("2026-12-07T17:00:00Z", "Asia/Taipei") == "2026-12-08"
    assert timeutil.local_date_start_iso("2026-12-08", "Asia/Taipei") == "2026-12-07T16:00:00Z"
    assert timeutil.local_date_start_iso("2026-12-08", "Asia/Taipei", add_days=1) == "2026-12-08T16:00:00Z"


def test_invalid_inputs_are_rejected():
    with pytest.raises(ValidationError):
        timeutil.normalize_iso("not a time")
    with pytest.raises(ValidationError):
        timeutil.get_zone("Mars/Olympus")


def test_duration_under_a_day_shows_hours_and_minutes():
    assert timeutil.format_duration(3 * 3600 + 25 * 60 + 59) == "3 小時 25 分"
    assert timeutil.format_duration(0) == "0 小時 0 分"


def test_duration_over_a_day_shows_days_and_hours():
    assert timeutil.format_duration(86400) == "1 天 0 小時"
    assert timeutil.format_duration(2 * 86400 + 5 * 3600 + 59 * 60) == "2 天 5 小時"


def test_duration_in_english():
    set_language("en")
    assert timeutil.format_duration(3 * 3600 + 25 * 60) == "3 h 25 min"
    assert timeutil.format_duration(2 * 86400 + 5 * 3600) == "2 d 5 h"


def test_duration_none_and_hours():
    assert timeutil.format_duration(None) == ""
    assert timeutil.hours(5400) == 1.5
    assert timeutil.hours(None) is None


# ---------------------------------------------------------------- 日期與 ISO 週

def test_today_follows_the_configured_timezone():
    assert timeutil.today_local("Asia/Taipei", "2026-12-11T15:59:59Z") == "2026-12-11"
    assert timeutil.today_local("Asia/Taipei", "2026-12-11T16:00:00Z") == "2026-12-12"
    assert timeutil.today_local("America/Los_Angeles", "2026-12-11T05:00:00Z") == "2026-12-10"


def test_add_days_crosses_months_and_years():
    assert timeutil.add_days("2026-12-31", 1) == "2027-01-01"
    assert timeutil.add_days("2024-03-01", -1) == "2024-02-29"
    assert timeutil.add_days("2026-12-11", 0) == "2026-12-11"


@pytest.mark.parametrize("day, label, weekday, monday", [
    ("2026-12-11", "2026-W50", 5, "2026-12-07"),
    ("2026-12-07", "2026-W50", 1, "2026-12-07"),
    ("2026-12-13", "2026-W50", 7, "2026-12-07"),
    ("2026-01-01", "2026-W01", 4, "2025-12-29"),      # 年初：那一週的週一還在前一年
    ("2027-01-01", "2026-W53", 5, "2026-12-28"),      # 年初卻算進前一年的第 53 週
    ("2024-12-30", "2025-W01", 1, "2024-12-30"),      # 年尾卻算進下一年的第 1 週
    ("2026-02-02", "2026-W06", 1, "2026-02-02"),      # 週數補零成兩位
])
def test_iso_week(day, label, weekday, monday):
    assert timeutil.iso_week_label(day) == label
    assert timeutil.iso_week(day)[2] == weekday
    assert timeutil.week_start(day) == monday


def test_weekday_names_follow_the_language():
    days = [timeutil.add_days("2026-12-07", offset) for offset in range(7)]
    assert [timeutil.weekday_name(day) for day in days] == ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
    set_language("en")
    assert [timeutil.weekday_name(day) for day in days] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
