"""日報與週報：數字要對得上資料，檔名與標題帶 ISO 週數與日期，Excel 版面整齊。"""

from datetime import datetime

import pytest
from openpyxl import load_workbook

from tooltrack.actions import service as actions
from tooltrack.app import report
from tooltrack.app.report import DAILY, WEEKLY, ReportOptions, build_report, default_filename, write_report
from tooltrack.core import timeutil
from tooltrack.core.export import HEADER_FILL
from tooltrack.core.i18n import set_language
from tooltrack.events import service as events
from tooltrack.issues import service as issues
from tooltrack.runs import service as runs
from tooltrack.sat import service as sat

from ..conftest import R_FAB

TZ = "Asia/Taipei"


def at(day: str, hour: int, minute: int = 0) -> str:
    """台北時間某天某時，轉成資料庫存的 UTC 字串。"""
    year, month, date = (int(part) for part in day.split("-"))
    return timeutil.local_naive_to_iso(datetime(year, month, date, hour, minute), TZ)


NOW = at("2026-12-11", 18)          # 週五傍晚；這一週是 2026-W50（12-07 週一 ～ 12-13 週日）


@pytest.fixture
def data(session, seeded):
    """
    Issues  #1 上上週開立後一直 Pending（本週沒動）
            #2 週二開立、週三處理、週五關閉
            #3 週四開立、週五補充進度
            #4 上週開立並關閉
            #5 上週開立並關閉、本週三重開
    Runs    週五一片（跑完、重測一次）、週二一片（還沒跑完）、上上週一片
    SAT     週三開立、週五 Pass 關閉；另一筆週四開立還沒做
    Events  週一開立（預定 12-09）、週四換階段；另一筆上週開立、週二取消
    """
    def issue(text, opened):
        return issues.create_issue(session, tool_id="T01", description=text, opened_at=opened, now=NOW).id

    a = issue("一直在等 Fab", at("2026-11-25", 10))
    issues.change_status(session, a, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                         changed_at=at("2026-11-26", 10), now=NOW)
    b = issue("本週開本週關", at("2026-12-08", 9))
    issues.change_status(session, b, "In Progress", changed_at=at("2026-12-09", 10), now=NOW)
    issues.change_status(session, b, "Closed", note="已修好", changed_at=at("2026-12-11", 11), now=NOW)
    c = issue("週四開立", at("2026-12-10", 9))
    issues.add_note(session, c, "廠商今天到", changed_at=at("2026-12-11", 9, 30), now=NOW)
    d = issue("上週就結束", at("2026-12-01", 9))
    issues.change_status(session, d, "Closed", changed_at=at("2026-12-02", 9), now=NOW)
    e = issue("關了又重開", at("2026-12-03", 9))
    issues.change_status(session, e, "Closed", changed_at=at("2026-12-04", 9), now=NOW)
    issues.change_status(session, e, "In Progress", note="又發生", changed_at=at("2026-12-09", 15), now=NOW)

    friday = runs.create_run(session, wafer_id="W-FRI", tool_id="T01", start_time=at("2026-12-11", 8),
                             end_time=at("2026-12-11", 10), fail_die=3, issue_id=b)
    runs.add_retest(session, friday.id, retest_start=at("2026-12-11", 10, 30), retest_end=at("2026-12-11", 11))
    runs.create_run(session, wafer_id="W-TUE", tool_id="T02", start_time=at("2026-12-08", 8), fail_die=2)
    runs.create_run(session, wafer_id="W-OLD", tool_id="T01", start_time=at("2026-11-30", 8),
                    end_time=at("2026-11-30", 9), fail_die=1)

    category = sat.save_category(session, None, "Qualification")
    passed = sat.create_test(session, tool_id="T01", category_id=category.id, title="Leak rate",
                             opened_at=at("2026-12-09", 9), now=NOW)
    sat.change_status(session, passed.id, "Closed", result="Pass", changed_at=at("2026-12-11", 14), now=NOW)
    sat.create_test(session, tool_id="T02", category_id=category.id, title="Repeatability",
                    opened_at=at("2026-12-10", 9), now=NOW)

    kind = events.save_type(session, None, "量產準備")
    first = events.save_stage(session, None, kind.id, "等 Wafer")
    second = events.save_stage(session, None, kind.id, "試跑")
    wafer = events.create_event(session, type_id=kind.id, title="等前段 Wafer", stage_id=first.id,
                                target_date="2026-12-09", opened_at=at("2026-12-07", 10), now=NOW)
    events.change_status(session, wafer.id, "In Progress", stage_id=second.id,
                         changed_at=at("2026-12-10", 10), now=NOW)
    dropped = events.create_event(session, type_id=kind.id, title="取消的計畫",
                                  opened_at=at("2026-12-02", 10), now=NOW)
    events.change_status(session, dropped.id, "Cancelled", changed_at=at("2026-12-08", 10), now=NOW)
    session.commit()
    return {"a": a, "b": b, "c": c, "d": d, "e": e}


def daily(session, date="2026-12-11", now=NOW, **choices):
    return build_report(session, ReportOptions(kind=DAILY, date=date, **choices), TZ, stale_days=7, now=now)


def weekly(session, date="2026-12-09", now=NOW, **choices):
    return build_report(session, ReportOptions(kind=WEEKLY, date=date, **choices), TZ, stale_days=7, now=now)


def activity(result, module, metric):
    return next(values for name, label, values in result.activity_rows if (name, label) == (module, metric))


def snapshot(result, module, label):
    return next((values, delta) for name, text, values, delta in result.snapshot_rows
                if (name, text) == (module, label))


def sheet(result, name):
    return next(page for page in result.sheets if page.name == name)


# ---------------------------------------------------------------- 檔名與標題

def test_filenames_carry_iso_week_and_date():
    assert default_filename(ReportOptions(DAILY, "2026-12-11")) == "ToolTrack_Daily_2026-W50_2026-12-11.xlsx"
    assert default_filename(ReportOptions(WEEKLY, "2026-12-11")) == \
        "ToolTrack_Weekly_2026-W50_2026-12-07_2026-12-13.xlsx"
    # 年初年尾：ISO 週的年份可能和日期的年份不同
    assert default_filename(ReportOptions(DAILY, "2027-01-01")) == "ToolTrack_Daily_2026-W53_2027-01-01.xlsx"
    assert default_filename(ReportOptions(WEEKLY, "2027-01-01")) == \
        "ToolTrack_Weekly_2026-W53_2026-12-28_2027-01-03.xlsx"


def test_headings(session, data):
    result = daily(session)
    assert (result.title, result.week_label, result.date) == ("ToolTrack 日報", "2026-W50", "2026-12-11")
    assert result.lines[0] == "報告日期：2026-W50　2026-12-11（週五）"
    assert "2026-12-07 ～ 2026-12-13" in result.lines[1]
    assert result.lines[-1] == "產生時間：2026-12-11 18:00（Asia/Taipei）"
    assert result.filename == "ToolTrack_Daily_2026-W50_2026-12-11.xlsx"
    assert result.activity_columns == ["當日 12-11", "本週 W50", "累計"]
    assert result.snapshot_columns == ["週初", "前一日", "當日 12-11"]

    result = weekly(session)
    assert result.title == "ToolTrack 週報"
    assert result.lines[0] == "報告週次：2026-W50　2026-12-07 ～ 2026-12-13（週一至週日）"
    assert result.activity_columns == ["週一 12-07", "週二 12-08", "週三 12-09", "週四 12-10", "週五 12-11", "週六 12-12",
                                       "週日 12-13", "本週 W50", "累計"]
    assert result.snapshot_columns == ["週初", *result.activity_columns[:7]]


def test_date_defaults_to_today_in_the_configured_timezone(session, data):
    late = "2026-12-11T17:30:00Z"                     # 台北已經是 12-12 凌晨
    result = build_report(session, ReportOptions(kind=DAILY), TZ, now=late)
    assert result.date == "2026-12-12" and result.filename.endswith("2026-W50_2026-12-12.xlsx")


# ---------------------------------------------------------------- 日報的數字

def test_daily_issue_activity_shows_day_week_and_total(session, data):
    result = daily(session)
    assert activity(result, "Issues", "新開立") == [0, 2, 5]
    assert activity(result, "Issues", "關閉") == [1, 1, 3]
    assert activity(result, "Issues", "取消") == [0, 0, 0]
    assert activity(result, "Issues", "重開") == [0, 1, 1]
    assert activity(result, "Issues", "紀錄更新") == [2, 4, 7]


def test_daily_week_column_only_counts_up_to_the_report_day(session, data):
    result = daily(session, date="2026-12-09")        # 週三的日報
    assert activity(result, "Issues", "新開立") == [0, 1, 4]          # 週四才開的 #3 不算
    assert activity(result, "Issues", "關閉") == [0, 0, 2]
    assert activity(result, "Issues", "重開") == [1, 1, 1]
    assert snapshot(result, "Issues", "未關閉合計") == ([1, 2, 3], 2)


def test_daily_open_counts_at_three_points(session, data):
    result = daily(session)
    assert snapshot(result, "Issues", "Open") == ([0, 1, 1], 1)
    assert snapshot(result, "Issues", "In Progress") == ([0, 2, 1], 1)
    assert snapshot(result, "Issues", "Pending") == ([1, 1, 1], 0)
    assert snapshot(result, "Issues", "Monitoring") == ([0, 0, 0], 0)
    assert snapshot(result, "Issues", "未關閉合計") == ([1, 4, 3], 2)
    assert snapshot(result, "Issues", "久未更新（超過 7 天）") == ([1, 1, 1], 0)


def test_daily_other_modules(session, data):
    result = daily(session)
    assert activity(result, "SAT", "新增測試") == [0, 2, 2]
    assert activity(result, "SAT", "完成") == [1, 1, 1]
    assert activity(result, "SAT", "Pass") == [1, 1, 1]
    assert activity(result, "SAT", "Fail") == [0, 0, 0]
    assert snapshot(result, "SAT", "未關閉合計") == ([0, 2, 1], 1)

    assert activity(result, "Events", "新增事件") == [0, 1, 2]
    assert activity(result, "Events", "取消") == [0, 1, 1]
    assert activity(result, "Events", "階段變更") == [0, 1, 1]
    assert snapshot(result, "Events", "未關閉合計") == ([1, 1, 1], 0)
    assert snapshot(result, "Events", "已過預定日期") == ([0, 1, 1], 1)     # 預定 12-09，週四起算過期

    assert activity(result, "Runs", "跑貨片數") == [1, 2, 3]
    assert activity(result, "Runs", "完成片數") == [1, 1, 2]
    assert activity(result, "Runs", "Fail die 合計") == [3, 5, 6]
    assert activity(result, "Runs", "重測次數") == [1, 1, 1]
    assert activity(result, "Runs", "跑貨時間（小時）") == [2.0, 2.0, 3.0]


# ---------------------------------------------------------------- 週報的數字

def test_weekly_shows_each_day_then_week_then_total(session, data):
    result = weekly(session)
    assert activity(result, "Issues", "新開立") == [0, 1, 0, 1, 0, "", "", 2, 5]     # 還沒到的日子留白
    assert activity(result, "Issues", "關閉") == [0, 0, 0, 0, 1, "", "", 1, 3]
    assert activity(result, "Issues", "重開") == [0, 0, 1, 0, 0, "", "", 1, 1]
    assert activity(result, "Runs", "跑貨片數") == [0, 1, 0, 0, 1, "", "", 2, 3]
    assert snapshot(result, "Issues", "未關閉合計") == ([1, 1, 2, 3, 4, 3, "", ""], 2)
    assert snapshot(result, "Events", "已過預定日期") == ([0, 0, 0, 0, 1, 1, "", ""], 1)


def test_weekly_of_a_finished_week_has_no_blanks(session, data):
    result = weekly(session, date="2026-12-03")       # 上一週 2026-W49
    assert result.week_label == "2026-W49"
    assert activity(result, "Issues", "新開立") == [0, 1, 0, 1, 0, 0, 0, 2, 3]
    assert activity(result, "Issues", "關閉") == [0, 0, 1, 0, 1, 0, 0, 2, 2]
    assert snapshot(result, "Issues", "未關閉合計") == ([1, 1, 2, 1, 2, 1, 1, 1], 0)


def test_any_day_of_the_week_gives_the_same_weekly_report(session, data):
    monday, sunday = weekly(session, date="2026-12-07"), weekly(session, date="2026-12-13")
    assert monday.activity_rows == sunday.activity_rows and monday.filename == sunday.filename


# ---------------------------------------------------------------- 明細頁

def test_daily_detail_marks_and_order(session, data):
    page = sheet(daily(session), "Issues")
    assert page.title == "Issues　2026-W50　2026-12-11"
    assert [row[0] for row in page.rows] == ["#2", "#3", "#5", "#1"]       # 當日有異動的排最前面，#4 不列
    assert page.marks == ["day", "day", "week", ""]
    row = dict(zip(page.headers, page.rows[0]))
    assert row["期末狀態"] == "Closed" and row["未更新天數"] == ""
    assert row["當日異動"] == "In Progress → Closed"
    assert row["本週異動"] == "新開立 → Open → In Progress → Closed"
    assert row["本週最新說明"] == "已修好"
    assert (row["開立時間"], row["最後紀錄"]) == ("2026-12-08 09:00", "2026-12-11 11:00")
    note = dict(zip(page.headers, page.rows[1]))
    assert note["當日異動"] == "Open（進度更新 1 筆）" and note["期末狀態"] == "Open"
    idle = dict(zip(page.headers, page.rows[3]))
    assert (idle["期末狀態"], idle["Pending 原因"], idle["等待對象"]) == ("Pending", "等客戶（Fab）", "Fab A")
    assert idle["本週異動"] == "" and idle["未更新天數"] == 15


def test_items_without_changes_can_be_left_out(session, data):
    page = sheet(daily(session, idle=False), "Issues")
    assert [row[0] for row in page.rows] == ["#2", "#3", "#5"]


def test_weekly_detail_has_no_day_column(session, data):
    page = sheet(weekly(session), "Issues")
    assert "當日異動" not in page.headers and "本週異動" in page.headers
    assert page.marks == ["week", "week", "week", ""]
    assert page.title == "Issues　2026-W50　2026-12-07 ～ 2026-12-13"


def test_runs_sheet_and_change_log(session, data):
    result = daily(session)
    assert [page.name for page in result.sheets] == ["Issues", "Runs", "SAT", "Events", "Actions", "異動紀錄"]
    page = sheet(result, "Runs")
    assert [row[3] for row in page.rows] == ["W-TUE", "W-FRI"] and page.marks == ["week", "day"]
    friday = dict(zip(page.headers, page.rows[1]))
    assert (friday["週次"], friday["日期"], friday["星期"]) == ("2026-W50", "2026-12-11", "週五")
    assert (friday["跑貨時間（小時）"], friday["重測次數"], friday["重測時間（小時）"]) == (2.0, 1, 0.5)
    assert friday["Issue"] == "#2" and dict(zip(page.headers, page.rows[0]))["跑貨時間（小時）"] == ""

    log = sheet(result, "異動紀錄")
    assert [row[1] for row in log.rows] == sorted(row[1] for row in log.rows)            # 依時間排
    assert {row[0] for row in log.rows} == {"2026-W50"}
    assert len(log.rows) == 12 and log.marks.count("day") == 3
    closing = next(dict(zip(log.headers, row)) for row in log.rows
                   if row[4] == "Issues" and row[8] == "Closed")
    assert (closing["日期"], closing["星期"], closing["時間"]) == ("2026-12-11", "週五", "11:00")
    assert (closing["編號"], closing["原狀態"], closing["說明"]) == ("#2", "In Progress", "已修好")
    stage = next(dict(zip(log.headers, row)) for row in log.rows if row[4] == "Events" and row[11] == "試跑")
    assert stage["項目"] == "[量產準備] 等前段 Wafer" and stage["新狀態"] == "In Progress"


# ---------------------------------------------------------------- 選擇內容

def test_only_chosen_modules_are_included(session, data):
    result = daily(session, runs=False, sat=False, events=False, actions=False, log=False)
    assert [page.name for page in result.sheets] == ["Issues"]
    assert {module for module, _metric, _values in result.activity_rows} == {"Issues"}
    assert {module for module, *_rest in result.snapshot_rows} == {"Issues"}

    result = daily(session, issues=False, sat=False, events=False, actions=False)
    assert [page.name for page in result.sheets] == ["Runs"]              # 沒有可追蹤的模組就沒有異動紀錄頁
    assert result.snapshot_rows == []

    result = weekly(session, issues=False, runs=False)
    assert [page.name for page in result.sheets] == ["SAT", "Events", "Actions", "異動紀錄"]

    result = daily(session, issues=False, runs=False, sat=False, events=False)
    assert [page.name for page in result.sheets] == ["Actions"]
    assert {module for module, *_rest in result.snapshot_rows} == {"Actions"}


def test_options_remember_only_known_choices():
    saved = {"runs": False, "log": False, "kind": "weekly", "sat": "yes", "bogus": True}
    options = ReportOptions.from_saved(DAILY, "2026-12-11", saved)
    assert options.to_dict() == {"issues": True, "runs": False, "sat": True, "events": True, "actions": True,
                                 "log": False, "idle": True}
    assert ReportOptions.from_saved(WEEKLY, "", None).to_dict() == ReportOptions().to_dict()


def test_empty_database(session, seeded):
    result = daily(session)
    assert activity(result, "Issues", "新開立") == [0, 0, 0]
    assert snapshot(result, "Issues", "未關閉合計") == ([0, 0, 0], 0)
    assert all(page.rows == [] for page in result.sheets)


# ---------------------------------------------------------------- Actions

@pytest.fixture
def todo(session, seeded):
    """
    #1 上週建立、期限 12-05，一直沒做（整週都過期）
    #2 週二建立、週四完成
    #3 週五建立、期限 12-20，有填自訂欄位
    #4 上週建立也在上週完成
    #5 週三建立、期限 12-10、週五完成
    #6 上週建立、期限 12-09，還沒做（週四起算過期）
    """
    category = actions.save_category(session, None, "日常")
    lot = actions.save_field(session, None, "Lot")
    actions.save_field(session, None, "停用的欄位", is_active=False)

    def add(text, created, done=None, **fields):
        action = actions.create_action(session, content=text, created_at=created, now=NOW, **fields)
        if done:
            actions.set_done(session, action.id, True, done_at=done, now=NOW)

    add("一直沒做", at("2026-11-30", 10), due_date="2026-12-05", owner="Amy")
    add("週二開週四完成", at("2026-12-08", 9), at("2026-12-10", 15))
    add("週五才開", at("2026-12-11", 9), due_date="2026-12-20", tool_id="T01", category_id=category.id,
        values={lot.id: "L1"})
    add("上週就做完", at("2026-12-01", 9), at("2026-12-02", 9))
    add("週三開週五完成", at("2026-12-09", 10), at("2026-12-11", 10), due_date="2026-12-10")
    add("快到期\n第二行", at("2026-12-03", 9), due_date="2026-12-09")
    session.commit()


def test_daily_actions_numbers(session, todo):
    result = daily(session)
    assert activity(result, "Actions", "新增") == [1, 3, 6]
    assert activity(result, "Actions", "完成") == [1, 2, 3]
    assert snapshot(result, "Actions", "未完成") == ([2, 3, 3], 1)
    assert snapshot(result, "Actions", "已過期限") == ([1, 2, 2], 1)
    assert [name for name, _metric, _values in result.activity_rows][-2:] == ["Actions", "Actions"]     # 排在最後


def test_weekly_actions_numbers(session, todo):
    result = weekly(session)
    assert activity(result, "Actions", "新增") == [0, 1, 1, 0, 1, "", "", 3, 6]
    assert activity(result, "Actions", "完成") == [0, 0, 0, 1, 1, "", "", 2, 3]
    assert snapshot(result, "Actions", "未完成") == ([2, 2, 3, 4, 3, 3, "", ""], 1)
    assert snapshot(result, "Actions", "已過期限") == ([1, 1, 1, 1, 2, 2, "", ""], 1)


def test_actions_detail_sheet(session, todo):
    page = sheet(daily(session), "Actions")
    assert page.title == "Actions　2026-W50　2026-12-11"
    assert page.headers == ["編號", "機台", "分類", "內容", "負責人", "期限", "Lot", "期末狀態", "當日異動",
                            "本週異動", "建立時間", "完成時間"]                  # 停用的自訂欄位不列
    assert [row[0] for row in page.rows] == ["#3", "#5", "#2", "#1", "#6"]         # 上週就做完的 #4 不列
    assert page.marks == ["day", "day", "week", "", ""]
    new = dict(zip(page.headers, page.rows[0]))
    assert (new["機台"], new["分類"], new["Lot"], new["期限"]) == ("T01", "日常", "L1", "2026-12-20")
    assert (new["期末狀態"], new["當日異動"], new["本週異動"], new["完成時間"]) == ("未完成", "新增", "新增", "")
    finished = dict(zip(page.headers, page.rows[1]))
    assert (finished["期末狀態"], finished["當日異動"], finished["本週異動"]) == ("已完成", "完成", "新增 → 完成")
    assert (finished["建立時間"], finished["完成時間"]) == ("2026-12-09 10:00", "2026-12-11 10:00")
    earlier = dict(zip(page.headers, page.rows[2]))
    assert (earlier["當日異動"], earlier["本週異動"]) == ("", "新增 → 完成")
    late = dict(zip(page.headers, page.rows[3]))
    assert (late["期末狀態"], late["負責人"], late["本週異動"]) == ("已過期限", "Amy", "")
    assert dict(zip(page.headers, page.rows[4]))["內容"] == "快到期 第二行"        # 多行併成一行

    assert [row[0] for row in sheet(daily(session, idle=False), "Actions").rows] == ["#3", "#5", "#2"]
    week = sheet(weekly(session), "Actions")
    assert "當日異動" not in week.headers and week.marks == ["week", "week", "week", "", ""]


def test_actions_report_looks_back_in_time(session, todo):
    """週三的日報：之後才發生的事不算，當時還沒完成的要算未完成。"""
    result = daily(session, date="2026-12-09")
    assert activity(result, "Actions", "新增") == [1, 2, 5]
    assert activity(result, "Actions", "完成") == [0, 0, 1]
    assert snapshot(result, "Actions", "未完成") == ([2, 3, 4], 2)
    page = sheet(result, "Actions")
    assert [row[0] for row in page.rows] == ["#5", "#2", "#1", "#6"]
    states = {row[0]: dict(zip(page.headers, row))["期末狀態"] for row in page.rows}
    assert states == {"#5": "未完成", "#2": "未完成", "#1": "已過期限", "#6": "未完成"}
    assert dict(zip(page.headers, page.rows[1]))["完成時間"] == ""               # 週四才完成，週三的報告還看不到


def test_actions_in_the_workbook(session, data, todo, tmp_path):
    result = daily(session)
    book = load_workbook(write_report(tmp_path / result.filename, result))
    page = book["Actions"]
    assert page["A1"].value == "Actions　2026-W50　2026-12-11" and "黃底" in page["A2"].value
    assert [cell.value for cell in page[4]][:4] == ["編號", "機台", "分類", "內容"] and _color(page["A4"]) == HEADER_FILL
    assert [_color(page.cell(row=row, column=1)) for row in (5, 6, 7, 8, 9)] == [
        report.DAY_FILL, report.DAY_FILL, report.WEEK_FILL, None, None]
    summary = book["總覽"]
    labels = [(summary.cell(row=row, column=1).value, summary.cell(row=row, column=2).value)
              for row in range(1, summary.max_row + 1)]
    assert ("Actions", "新增") in labels and ("Actions", "未完成") in labels
    open_row = labels.index(("Actions", "未完成")) + 1
    assert [summary.cell(row=open_row, column=column).value for column in range(3, 7)] == [2, 3, 3, 1]
    assert summary.cell(row=open_row, column=3).font.bold


# ---------------------------------------------------------------- Excel 版面

def _color(cell):
    return cell.fill.start_color.rgb[-6:] if cell.fill.fill_type == "solid" else None


def test_daily_workbook_layout(session, data, tmp_path):
    result = daily(session)
    path = write_report(tmp_path / "sub" / result.filename, result)
    book = load_workbook(path)
    assert book.sheetnames == ["總覽", "Issues", "Runs", "SAT", "Events", "Actions", "異動紀錄"]

    page = book["總覽"]
    assert page["A1"].value == "ToolTrack 日報" and page["A1"].font.bold
    assert page["A2"].value == "報告日期：2026-W50　2026-12-11（週五）"
    top = next(row for row in range(1, 20) if page.cell(row=row, column=1).value == "期間活動") + 1
    header = [page.cell(row=top, column=column).value for column in range(1, 6)]
    assert header == ["模組", "指標", "當日 12-11", "本週 W50", "累計"]
    assert all(_color(page.cell(row=top, column=column)) == HEADER_FILL for column in range(1, 6))
    assert page.cell(row=top, column=1).font.bold and page.cell(row=top, column=1).font.color.rgb.endswith("FFFFFF")
    first = [page.cell(row=top + 1, column=column).value for column in range(1, 6)]
    assert first == ["Issues", "新開立", 0, 2, 5]
    assert page.cell(row=top + 2, column=1).value is None                 # 模組名稱只在第一列出現
    assert [_color(page.cell(row=top + 1, column=column)) for column in (3, 4, 5)] == [
        report.DAY_FILL, report.WEEK_FILL, report.TOTAL_FILL]             # 當日、本週、累計三種底色
    assert page.cell(row=top + 1, column=3).border.left.style == "thin"
    assert page.cell(row=top + 1, column=3).alignment.horizontal == "right"

    start = next(row for row in range(top, 80) if page.cell(row=row, column=1).value == "未關閉數量（各時間點）") + 1
    assert [page.cell(row=start, column=column).value for column in range(1, 7)] == [
        "模組", "狀態", "週初", "前一日", "當日 12-11", "增減"]
    total = next(row for row in range(start, start + 10) if page.cell(row=row, column=2).value == "未關閉合計")
    assert [page.cell(row=total, column=column).value for column in range(3, 7)] == [1, 4, 3, 2]
    delta = page.cell(row=total, column=6)
    assert delta.number_format == "+0;-0;0" and delta.font.bold and delta.font.color.rgb.endswith("C00000")
    assert page.cell(row=total, column=3).font.bold

    detail = book["Issues"]
    assert detail["A1"].value == "Issues　2026-W50　2026-12-11" and "黃底" in detail["A2"].value
    assert detail["A4"].value == "編號" and _color(detail["A4"]) == HEADER_FILL
    assert detail.freeze_panes == "A5"                                    # 捲動時標題列固定
    assert detail.auto_filter.ref.startswith("A4:") and detail.auto_filter.ref.endswith("8")
    assert [_color(detail.cell(row=row, column=1)) for row in (5, 6, 7, 8)] == [
        report.DAY_FILL, report.DAY_FILL, report.WEEK_FILL, None]
    assert _color(detail.cell(row=5, column=detail.max_column)) == report.DAY_FILL
    assert all(detail.column_dimensions[letter].width >= 6 for letter in "ABCDEFG")
    assert detail.page_setup.orientation == "landscape" and detail.sheet_properties.pageSetUpPr.fitToPage
    assert book["異動紀錄"]["A2"].value == "黃底：當日　　藍底：本週其他日子" == book["Runs"]["A2"].value


def test_weekly_workbook_layout(session, data, tmp_path):
    result = weekly(session)
    book = load_workbook(write_report(tmp_path / result.filename, result))
    page = book["總覽"]
    top = next(row for row in range(1, 20) if page.cell(row=row, column=1).value == "期間活動") + 1
    assert [page.cell(row=top, column=column).value for column in range(1, 12)] == [
        "模組", "指標", "週一 12-07", "週二 12-08", "週三 12-09", "週四 12-10", "週五 12-11", "週六 12-12", "週日 12-13",
        "本週 W50", "累計"]
    assert [page.cell(row=top + 1, column=column).value for column in range(3, 12)] == [
        0, 1, 0, 1, 0, None, None, 2, 5]
    assert _color(page.cell(row=top + 1, column=3)) is None
    assert [_color(page.cell(row=top + 1, column=column)) for column in (10, 11)] == [
        report.WEEK_FILL, report.TOTAL_FILL]
    assert "黃底" not in book["Issues"]["A2"].value and "藍底" in book["Issues"]["A2"].value
    assert book["異動紀錄"]["A2"].value is None and book["Runs"]["A2"].value is None


def test_empty_sheets_say_so(session, seeded, tmp_path):
    result = daily(session)
    book = load_workbook(write_report(tmp_path / "empty.xlsx", result))
    assert book["Issues"]["A5"].value == "（這段期間沒有資料）"
    assert book["Issues"].auto_filter.ref is None


def test_english_report(session, data, tmp_path):
    set_language("en")
    result = daily(session)
    assert result.title == "ToolTrack daily report"
    assert result.activity_columns == ["Day 12-11", "Week W50", "Total"]
    assert result.lines[0] == "Report date: 2026-W50  2026-12-11 (Fri)"
    assert activity(result, "Issues", "Opened") == [0, 2, 5]
    book = load_workbook(write_report(tmp_path / "en.xlsx", result))
    assert book.sheetnames == ["Summary", "Issues", "Runs", "SAT", "Events", "Actions", "Change log"]
