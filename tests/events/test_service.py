import pytest

from tooltrack.core import services as core
from tooltrack.core.errors import ValidationError
from tooltrack.events import service

from ..conftest import FAB, R_FAB, R_OTHER, R_PARTS

READY, MOVE_IN, PRE_SAT, SAT, OTHER = 1, 2, 3, 4, 5      # 預設事件類型的 id
H = 3600
NOW = "2026-12-10T00:00:00Z"
TODAY = "2026-12-10"


def t(hours):
    """2026-12-01 00:00 UTC 之後第幾個小時。"""
    day, hour = divmod(hours, 24)
    return f"2026-12-{1 + day:02d}T{hour:02d}:00:00Z"


@pytest.fixture
def stages(session):
    return {s.name: s.id for s in service.list_stages(session, MOVE_IN)}


@pytest.fixture
def move_in(session, seeded, stages):
    return service.create_event(session, type_id=MOVE_IN, title="PRB-03 move-in", description="新機台進廠",
                                stage_id=stages["規劃"], related_party_id=seeded["fab_a"],
                                target_date="2026-12-20", opened_at=t(0), now=NOW)


# ---------------------------------------------------------------- 類型與階段

def test_default_types_and_move_in_stages(session):
    assert [x.name for x in service.list_types(session)] == ["量產準備", "Move-in", "pre-SAT", "SAT", "其他"]
    assert [x.name for x in service.list_stages(session, MOVE_IN)] == [
        "規劃", "到廠", "安裝", "pre-SAT", "SAT", "交機"]
    assert service.list_stages(session, READY) == []


def test_types_and_stages_can_be_added_renamed_and_disabled(session):
    audit = service.save_type(session, None, "客戶稽核", 60)
    service.save_stage(session, None, audit.id, "準備文件", 10)
    late = service.save_stage(session, None, audit.id, "現場稽核", 20)
    service.save_stage(session, late.id, audit.id, "到廠稽核", 20, is_active=False)
    assert [x.name for x in service.list_stages(session, audit.id)] == ["準備文件", "到廠稽核"]
    assert [x.name for x in service.list_stages(session, audit.id, active_only=True)] == ["準備文件"]
    service.save_type(session, audit.id, "稽核", 60, is_active=False)
    assert "稽核" not in [x.name for x in service.list_types(session, active_only=True)]
    with pytest.raises(ValidationError):
        service.save_type(session, None, " ")
    with pytest.raises(ValidationError):
        service.save_stage(session, None, None, "沒有類型")


def test_stage_in_use_cannot_move_to_another_type(session, move_in, stages):
    with pytest.raises(ValidationError):
        service.save_stage(session, stages["規劃"], READY, "規劃", 10)
    service.save_stage(session, stages["交機"], READY, "交機", 10)      # 沒人用的可以搬


# ---------------------------------------------------------------- 新增與修改

def test_event_does_not_need_a_tool(session, seeded):
    event = service.create_event(session, type_id=READY, title="等 Fab 前段 wafer 準備量產", opened_at=t(0), now=NOW)
    assert (event.tool_id, event.related_party_id, event.target_date, event.stage_id) == (None, None, None, None)
    assert (event.status, event.created_at) == ("Open", t(0))
    logs = service.get_logs(session, event.id)
    assert [(l.old_status, l.new_status, l.changed_at, l.stage_id) for l in logs] == [(None, "Open", t(0), None)]


def test_create_with_all_optional_fields(session, move_in, seeded, stages):
    assert (move_in.related_party_id, move_in.target_date, move_in.stage_id) == (
        seeded["fab_a"], "2026-12-20", stages["規劃"])
    assert service.get_logs(session, move_in.id)[0].stage_id == stages["規劃"]
    linked = service.create_event(session, type_id=OTHER, title="T01 搬遷", tool_id="T01")
    assert linked.tool_id == "T01"


def test_create_validation(session, seeded, stages):
    with pytest.raises(ValidationError):   # 沒選類型
        service.create_event(session, type_id=None, title="x")
    with pytest.raises(ValidationError):   # 沒寫標題
        service.create_event(session, type_id=READY, title="  ")
    with pytest.raises(ValidationError):   # 階段屬於別的類型
        service.create_event(session, type_id=READY, title="x", stage_id=stages["規劃"])
    with pytest.raises(ValidationError):   # 機台不存在
        service.create_event(session, type_id=READY, title="x", tool_id="NOPE")
    with pytest.raises(ValidationError):   # 對象不存在
        service.create_event(session, type_id=READY, title="x", related_party_id=999)
    with pytest.raises(ValidationError):   # 日期格式
        service.create_event(session, type_id=READY, title="x", target_date="12/20")


def test_update_changes_fields_but_not_status_stage_or_log(session, move_in, seeded, stages):
    service.update_event(session, move_in.id, type_id=MOVE_IN, title="PRB-03 move-in（改期）", description="延後",
                         related_party_id=seeded["fabless_a"], tool_id="T02", target_date="2027-01-05",
                         next_action="跟廠務確認", now=NOW)
    assert (move_in.title, move_in.related_party_id, move_in.tool_id, move_in.target_date, move_in.next_action) == (
        "PRB-03 move-in（改期）", seeded["fabless_a"], "T02", "2027-01-05", "跟廠務確認")
    assert (move_in.status, move_in.stage_id) == ("Open", stages["規劃"])
    assert len(service.get_logs(session, move_in.id)) == 1
    service.update_event(session, move_in.id, type_id=MOVE_IN, title="x", target_date=None, tool_id=None, now=NOW)
    assert (move_in.target_date, move_in.tool_id, move_in.related_party_id) == (None, None, None)


def test_changing_type_clears_the_stage_and_logs_it(session, move_in):
    service.update_event(session, move_in.id, type_id=OTHER, title="PRB-03 move-in", now=NOW)
    assert (move_in.type_id, move_in.stage_id, move_in.status) == (OTHER, None, "Open")
    last = service.get_logs(session, move_in.id)[-1]
    assert (last.old_status, last.new_status, last.stage_id) == ("Open", "Open", None)
    assert last.note == "Type: Move-in → 其他. Stage: 規劃 → -"


# ---------------------------------------------------------------- 狀態與階段

def test_status_rules_are_the_same_as_issues(session, move_in, seeded):
    with pytest.raises(ValidationError):   # Pending 要選原因
        service.change_status(session, move_in.id, "Pending", changed_at=t(1), now=NOW)
    with pytest.raises(ValidationError):   # 有連結類型的原因要選對象
        service.change_status(session, move_in.id, "Pending", pending_reason_id=R_FAB, changed_at=t(1), now=NOW)
    service.change_status(session, move_in.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                          changed_at=t(1), now=NOW)
    assert (move_in.status, move_in.pending_reason_id, move_in.party_id) == ("Pending", R_FAB, seeded["fab_a"])
    with pytest.raises(ValidationError):   # 時間不可早於上一筆
        service.change_status(session, move_in.id, "In Progress", changed_at=t(0), now=NOW)
    with pytest.raises(ValidationError):   # 什麼都沒變又沒寫說明
        service.change_status(session, move_in.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                              changed_at=t(2), now=NOW)
    service.change_status(session, move_in.id, "Closed", changed_at=t(3), now=NOW)
    assert move_in.closed_at == t(3)
    service.change_status(session, move_in.id, "In Progress", note="重開", changed_at=t(4), now=NOW)
    assert move_in.closed_at is None


def test_stage_change_alone_is_logged_without_a_note(session, move_in, stages):
    log = service.change_status(session, move_in.id, "Open", stage_id=stages["到廠"], changed_at=t(5), now=NOW)
    assert (log.old_status, log.new_status, log.stage_id, log.note) == ("Open", "Open", stages["到廠"],
                                                                        "Stage: 規劃 → 到廠")
    assert move_in.stage_id == stages["到廠"]


def test_status_and_stage_can_change_together(session, move_in, stages):
    log = service.change_status(session, move_in.id, "In Progress", stage_id=stages["安裝"],
                                note="機台已定位", changed_at=t(5), now=NOW)
    assert (log.new_status, log.stage_id, log.note) == ("In Progress", stages["安裝"], "Stage: 規劃 → 安裝. 機台已定位")


def test_stage_is_kept_unless_given_and_can_be_cleared(session, move_in, stages):
    service.change_status(session, move_in.id, "In Progress", changed_at=t(1), now=NOW)       # 沒給階段：不動
    assert move_in.stage_id == stages["規劃"]
    assert service.get_logs(session, move_in.id)[-1].stage_id == stages["規劃"]
    service.add_note(session, move_in.id, "廠務確認中", changed_at=t(2), now=NOW)
    assert service.get_logs(session, move_in.id)[-1].stage_id == stages["規劃"]
    service.change_status(session, move_in.id, "In Progress", stage_id=None, changed_at=t(3), now=NOW)
    assert move_in.stage_id is None
    assert service.get_logs(session, move_in.id)[-1].note == "Stage: 規劃 → -"


def test_stage_must_belong_to_the_type_and_be_active(session, move_in, stages):
    other = service.save_stage(session, None, READY, "試產", 10)
    with pytest.raises(ValidationError):
        service.change_status(session, move_in.id, "Open", stage_id=other.id, changed_at=t(1), now=NOW)
    service.save_stage(session, stages["到廠"], MOVE_IN, "到廠", 20, is_active=False)
    with pytest.raises(ValidationError):   # 停用的階段不能新選
        service.change_status(session, move_in.id, "Open", stage_id=stages["到廠"], changed_at=t(1), now=NOW)
    service.save_stage(session, stages["規劃"], MOVE_IN, "規劃", 10, is_active=False)
    service.change_status(session, move_in.id, "In Progress", stage_id=stages["規劃"], changed_at=t(1), now=NOW)
    assert move_in.stage_id == stages["規劃"]                # 原本就在的階段停用後仍可保留


def test_auto_stage_note_does_not_satisfy_a_required_note(session, move_in, stages):
    with pytest.raises(ValidationError):
        service.change_status(session, move_in.id, "Pending", pending_reason_id=R_OTHER, stage_id=stages["到廠"],
                              changed_at=t(1), now=NOW)
    service.change_status(session, move_in.id, "Pending", pending_reason_id=R_OTHER, stage_id=stages["到廠"],
                          note="等海關放行", changed_at=t(1), now=NOW)
    assert move_in.pending_reason_id == R_OTHER


def test_edit_log(session, move_in, stages):
    service.change_status(session, move_in.id, "In Progress", stage_id=stages["到廠"], changed_at=t(4), now=NOW)
    first, second = service.get_logs(session, move_in.id)
    service.edit_log(session, second.id, changed_at=t(2), note="時間補正", now=NOW)
    assert (second.changed_at, second.note, second.stage_id) == (t(2), "時間補正", stages["到廠"])
    with pytest.raises(ValidationError):
        service.edit_log(session, first.id, changed_at=t(3), now=NOW)


# ---------------------------------------------------------------- 階段時間

def test_stage_durations_accumulate_from_the_log(session, move_in, stages, seeded):
    service.change_status(session, move_in.id, "In Progress", changed_at=t(2), now=NOW)                # 還在規劃
    service.change_status(session, move_in.id, "In Progress", stage_id=stages["到廠"], changed_at=t(10), now=NOW)
    service.change_status(session, move_in.id, "Pending", pending_reason_id=R_PARTS, changed_at=t(12), now=NOW)
    service.change_status(session, move_in.id, "In Progress", stage_id=stages["安裝"], changed_at=t(20), now=NOW)
    service.change_status(session, move_in.id, "In Progress", stage_id=stages["到廠"], changed_at=t(24),
                          note="退回重新點收", now=NOW)
    detail = service.get_detail(session, move_in.id, today=TODAY, now=t(30))
    assert detail["stage_times"] == [("規劃", 10 * H), ("到廠", 16 * H), ("安裝", 4 * H)]   # 到廠 10 + 6
    stats = detail["stats"]
    assert (stats.open_seconds, stats.pending_seconds, stats.total_seconds) == (2 * H, 8 * H, 30 * H)

    service.change_status(session, move_in.id, "Closed", changed_at=t(26), now=NOW)
    service.add_note(session, move_in.id, "結案後補充", changed_at=t(40), now=NOW)
    closed = service.get_detail(session, move_in.id, today=TODAY, now=t(100))
    assert closed["stage_times"] == [("規劃", 10 * H), ("到廠", 12 * H), ("安裝", 4 * H)]   # 結束後不再累計
    assert closed["stats"].total_seconds == 26 * H


def test_time_without_a_stage_is_not_counted(session, seeded, stages):
    event = service.create_event(session, type_id=MOVE_IN, title="x", opened_at=t(0), now=NOW)
    service.change_status(session, event.id, "Open", stage_id=stages["規劃"], changed_at=t(5), now=NOW)
    assert service.get_detail(session, event.id, now=t(8))["stage_times"] == [("規劃", 3 * H)]


# ---------------------------------------------------------------- 清單

@pytest.fixture
def several(session, seeded, stages):
    a = service.create_event(session, type_id=READY, title="等 Fab 前段 wafer", related_party_id=seeded["fab_a"],
                             target_date="2026-12-05", opened_at=t(0), now=NOW)
    b = service.create_event(session, type_id=MOVE_IN, title="PRB-03 move-in", stage_id=stages["到廠"],
                             target_date="2026-12-20", opened_at=t(0), now=NOW)
    c = service.create_event(session, type_id=MOVE_IN, title="PRB-02 move-in", stage_id=stages["交機"],
                             tool_id="T02", target_date="2026-12-01", opened_at=t(0), now=NOW)
    d = service.create_event(session, type_id=PRE_SAT, title="PRB-03 pre-SAT", opened_at=t(200), now=NOW)
    service.change_status(session, a.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                          changed_at=t(1), now=NOW)
    service.change_status(session, c.id, "Closed", changed_at=t(1), now=NOW)
    return a, b, c, d


def _ids(session, **kw):
    return [r["id"] for r in service.list_events(session, today=TODAY, now=NOW, **kw)]


def test_views(session, several):
    a, b, c, d = several
    assert _ids(session, view="open") == [a.id, b.id, d.id]
    assert _ids(session, view="pending") == [a.id]
    assert _ids(session, view="stale", stale_days=7) == [a.id, b.id]
    assert _ids(session, view="all") == [a.id, b.id, c.id, d.id]


def test_overdue_needs_a_past_target_date_and_an_unfinished_event(session, several):
    a, b, c, d = several
    assert _ids(session, view=service.OVERDUE) == [a.id]        # c 也過期但已關閉；b 還沒到；d 沒設日期
    rows = {r["id"]: r for r in service.list_events(session, view="all", today=TODAY, now=NOW)}
    assert (rows[a.id]["overdue"], rows[a.id]["days_overdue"]) == (True, 5)
    assert [rows[x.id]["overdue"] for x in (b, c, d)] == [False, False, False]
    # 預定日期當天還不算過期
    assert service.list_events(session, view=service.OVERDUE, today="2026-12-05", now=NOW) == []


def test_filters_and_row_content(session, several, seeded):
    a, b, c, d = several
    assert _ids(session, view="all", type_id=MOVE_IN) == [b.id, c.id]
    assert _ids(session, view="all", tool_id="T02") == [c.id]
    assert _ids(session, view="all", status="Closed") == [c.id]
    assert _ids(session, view="all", keyword="WAFER") == [a.id]
    assert _ids(session, view="all", keyword="fab a") == [a.id]
    assert _ids(session, view="all", keyword="pre-sat") == [d.id]
    row = service.list_events(session, view="pending", today=TODAY, now=NOW)[0]
    assert (row["type"], row["title"], row["pending_reason"], row["party"], row["related_party"], row["tool"]) == (
        "量產準備", "等 Fab 前段 wafer", "等客戶（Fab）", "Fab A", "Fab A", "")
    rows = service.list_events(session, view="all", type_id=MOVE_IN, today=TODAY, now=NOW)
    assert [r["stage"] for r in rows] == ["到廠", "交機"]
    assert rows[0]["stage_rank"] < rows[1]["stage_rank"]        # 照設定頁的排序，不是照名稱


def test_aggregate(session, several):
    a, b, c, d = several
    service.change_status(session, d.id, "Cancelled", changed_at=t(201), now=NOW)
    result = service.aggregate_stats(session, today=TODAY, now=NOW)
    assert (result["count"], result["overdue"]) == (3, 1)
    assert result["pending_by_reason"][0][0] == "等客戶（Fab）"
    assert result["pending_by_party"][0][:2] == ("Fab A", "Fab")
    assert [x["id"] for x in result["per_event"]] == [a.id, b.id, c.id]
    assert result["per_event"][1]["stage"] == "到廠"
    assert service.aggregate_stats(session, type_id=MOVE_IN, today=TODAY, now=NOW)["count"] == 2
    assert service.aggregate_stats(session, tool_id="T02", today=TODAY, now=NOW)["count"] == 1
    assert service.aggregate_stats(session, date_from=t(100), today=TODAY, now=NOW)["count"] == 0
    assert FAB == 1


def test_tool_linked_to_an_event_cannot_be_deleted(session, several):
    with pytest.raises(ValidationError):
        core.delete_tool(session, "T02")
