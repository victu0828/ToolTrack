"""整個資料庫匯出成 CSV、再匯入：內容要一模一樣，檔案不對時資料庫不能被動到。"""

import csv

import pytest
from sqlalchemy import select, text

from tooltrack.actions import service as actions
from tooltrack.core import services as core
from tooltrack.core import transfer
from tooltrack.core.db import Base
from tooltrack.core.errors import ValidationError
from tooltrack.events import service as events
from tooltrack.issues import service as issues
from tooltrack.probecards import service as probecards
from tooltrack.runs import service as runs
from tooltrack.sat import service as sat

from ..conftest import R_FAB

REV = "0006"


def dump(session) -> dict:
    """每張表的全部內容，用來比對匯入前後是否一模一樣。"""
    session.expire_all()
    return {table.name: [tuple(row) for row in session.execute(select(table).order_by(*table.primary_key.columns))]
            for table in Base.metadata.sorted_tables}


@pytest.fixture
def filled(session, seeded):
    """每個模組都有資料，而且包含容易出錯的內容：逗號、引號、換行、空字串、空值。"""
    issue = issues.create_issue(session, tool_id="T01", description='漏氣, "很嚴重"\n第二行', submodule="",
                                category_id=seeded["leaf"], opened_at="2026-12-01T01:00:00Z")
    issues.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                         note="等 Fab, 下週回覆", changed_at="2026-12-02T01:00:00Z")
    run = runs.create_run(session, wafer_id="W#01", tool_id="T01", start_time="2026-12-03T01:00:00Z",
                          end_time="2026-12-03T03:00:00Z", fail_die=7, issue_id=issue.id)
    runs.add_retest(session, run.id, retest_start="2026-12-03T04:00:00Z")
    category = sat.save_category(session, None, "Qualification")
    sat.create_test(session, tool_id="T02", category_id=category.id, title="\\N", description="#table",
                    opened_at="2026-12-04T01:00:00Z")
    kind = events.save_type(session, None, "量產準備")
    stage = events.save_stage(session, None, kind.id, "等 Wafer")
    events.create_event(session, type_id=kind.id, title="等前段 Wafer", stage_id=stage.id,
                        target_date="2026-12-20", opened_at="2026-12-05T01:00:00Z")
    category = actions.save_category(session, None, "日常")
    lot = actions.save_field(session, None, "Lot, #1")
    todo = actions.create_action(session, content="換 O-ring\n並確認", tool_id="T01", category_id=category.id,
                                 owner="", due_date="2026-12-20", values={lot.id: "\\N"},
                                 created_at="2026-12-06T01:00:00Z")
    actions.set_done(session, todo.id, True, done_at="2026-12-07T01:00:00Z")
    actions.create_action(session, content="沒有機台也沒有期限")
    model = probecards.save_field(session, None, "型號")
    mounted = probecards.create_card(session, card_no="PC-01", note="主力卡, #1", values={model.id: "V93K"},
                                     now="2026-12-06T01:00:00Z")
    probecards.create_card(session, card_no="PC-02", now="2026-12-06T01:00:00Z")
    probecards.mount(session, "T01", mounted.id, changed_at="2026-12-07T01:00:00Z", now="2026-12-08T01:00:00Z")
    probecards.mount(session, "T02", mounted.id, changed_at="2026-12-08T01:00:00Z", now="2026-12-08T01:00:00Z")
    session.commit()
    return dump(session)


def test_export_then_import_gives_identical_data(session, filled, tmp_path):
    path = tmp_path / "out" / "data.csv"
    counts = transfer.export_csv(session, path, REV, "0.5.1", now="2026-12-11T05:00:00Z")
    assert counts["issues"] == 1 and counts["issue_log"] == 2 and counts["retests"] == 1
    assert (counts["actions"], counts["action_values"], counts["action_fields"]) == (2, 1, 1)
    assert (counts["probe_cards"], counts["probe_card_values"], counts["probe_card_log"]) == (2, 1, 2)
    assert sum(counts.values()) == sum(len(rows) for rows in filled.values())

    for table in reversed(Base.metadata.sorted_tables):          # 模擬另一台電腦：先清成空的
        session.execute(table.delete())
    session.commit()
    assert not any(dump(session).values())

    assert transfer.import_csv(session, path, REV) == counts
    session.commit()
    assert dump(session) == filled
    assert session.execute(text("PRAGMA foreign_key_check")).first() is None


def test_file_layout_is_readable(session, filled, tmp_path):
    path = tmp_path / "data.csv"
    transfer.export_csv(session, path, REV, "0.5.1", now="2026-12-11T05:00:00Z")
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")                 # Excel 直接開中文不會亂碼
    with path.open(newline="", encoding="utf-8-sig") as handle:
        lines = list(csv.reader(handle))
    assert lines[:4] == [["#ToolTrack-data", "1"], ["#schema", REV], ["#app", "0.5.1"],
                         ["#exported_at", "2026-12-11T05:00:00Z"]]
    names = [line[1] for line in lines if line[0] == "#table"]
    assert names == [table.name for table in Base.metadata.sorted_tables]
    start = lines.index(["#table", "tools"])
    assert lines[start + 1][0] == "tool_id" and lines[start + 2][0] == "T01"

    meta, tables = transfer.read_csv(path)
    assert meta == {"schema": REV, "app": "0.5.1", "exported_at": "2026-12-11T05:00:00Z"}
    columns, rows = tables["sat_tests"]
    record = dict(zip(columns, rows[0]))
    assert record["title"] == "\\\\N" and record["description"] == "\\#table"   # 加了跳脫，不會被當成空值或標記
    columns, rows = tables["issues"]
    record = dict(zip(columns, rows[0]))
    assert record["submodule"] == "" and record["closed_at"] == "\\N"            # 空字串與空值分得開


def test_import_replaces_everything(session, filled, tmp_path):
    path = tmp_path / "data.csv"
    transfer.export_csv(session, path, REV, "0.5.1")
    issues.create_issue(session, tool_id="T02", description="匯出之後才加的")
    core.add_tool(session, "T99")
    session.commit()
    transfer.import_csv(session, path, REV)
    session.commit()
    assert dump(session) == filled                    # 之後加的資料不會留下來


def _rewrite(path, change):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        lines = list(csv.reader(handle))
    lines = change(lines)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        csv.writer(handle).writerows(lines)


def _drop_table(name):
    def change(lines):
        start = lines.index(["#table", name])
        stop = next((i for i in range(start + 1, len(lines)) if lines[i][0] == "#table"), len(lines))
        return lines[:start] + lines[stop:]
    return change


def _edit_row(table, column, value):
    def change(lines):
        start = lines.index(["#table", table])
        lines[start + 2][lines[start + 1].index(column)] = value
        return lines
    return change


@pytest.mark.parametrize("change, message", [
    (lambda lines: [["#schema", "0005"] if line[0] == "#schema" else line for line in lines], "資料庫結構版本是 0005"),
    (lambda lines: [["#ToolTrack-data", "9"], *lines[1:]], "格式版本不支援"),
    (lambda lines: [["機台", "時數"], ["T01", "1.5"]], "不是 ToolTrack 匯出的資料檔"),
    (_drop_table("retests"), "資料表與這個程式不符：retests"),
    (lambda lines: [*lines, ["#table", "extra"], ["id"], ["1"]], "資料表與這個程式不符：extra"),
    (_edit_row("runs", "fail_die", "many"), "資料表 runs 第 1 筆的 fail_die 不是數字"),
    (_edit_row("issue_log", "issue_id", "999"), "資料表 issue_log 參照了不存在的資料"),
    (lambda lines: [line[:-1] if line[0] == "T01" else line for line in lines], "資料表 tools 第 1 筆的欄位數不對"),
    (lambda lines: [["nope", *line[1:]] if line[0] == "tool_id" else line for line in lines],
     "資料表 tools 的欄位與這個程式不符"),
])
def test_bad_files_are_rejected_and_nothing_changes(session, filled, tmp_path, change, message):
    path = tmp_path / "data.csv"
    transfer.export_csv(session, path, REV, "0.5.1")
    _rewrite(path, change)
    session.commit()
    with pytest.raises(ValidationError) as caught:
        transfer.import_csv(session, path, REV)
    assert message in str(caught.value)
    session.rollback()                                # 呼叫端取消交易後，資料庫維持原狀
    assert dump(session) == filled


def test_missing_or_unreadable_file(session, filled, tmp_path):
    with pytest.raises(ValidationError, match="無法讀取檔案"):
        transfer.import_csv(session, tmp_path / "none.csv", REV)
    binary = tmp_path / "binary.csv"
    binary.write_bytes(b"\xff\xfe\x00\x01 not text")
    with pytest.raises(ValidationError):
        transfer.import_csv(session, binary, REV)
    session.rollback()
    assert dump(session) == filled


def test_empty_database_roundtrip(session, tmp_path):
    before = dump(session)                            # 只有內建的預設資料
    path = tmp_path / "data.csv"
    transfer.export_csv(session, path, REV, "0.5.1")
    transfer.import_csv(session, path, REV)
    session.commit()
    assert dump(session) == before
