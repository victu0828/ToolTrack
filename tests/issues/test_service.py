import pytest

from tooltrack.core import services as core
from tooltrack.core.errors import ValidationError
from tooltrack.issues import service
from tooltrack.issues.models import Issue

from ..conftest import FAB, R_ATE, R_FAB, R_OTHER, R_PARTS

T0 = "2026-12-01T00:00:00Z"
T1 = "2026-12-01T02:00:00Z"
T2 = "2026-12-01T05:00:00Z"
T3 = "2026-12-02T05:00:00Z"
NOW = "2026-12-10T00:00:00Z"


@pytest.fixture
def issue(session, seeded):
    return service.create_issue(session, tool_id="T01", description="Dry pump 過載", submodule="Pump",
                                category_id=seeded["leaf"], opened_at=T0, now=NOW)


# ---------------------------------------------------------------- 開立與修改

def test_create_writes_first_log(session, issue):
    logs = service.get_logs(session, issue.id)
    assert issue.status == "Open" and issue.created_at == T0
    assert [(l.old_status, l.new_status, l.changed_at, l.created_at) for l in logs] == [(None, "Open", T0, NOW)]


def test_create_requires_tool_and_description(session, seeded):
    with pytest.raises(ValidationError):
        service.create_issue(session, tool_id="", description="x")
    with pytest.raises(ValidationError):
        service.create_issue(session, tool_id="NOPE", description="x")
    with pytest.raises(ValidationError):
        service.create_issue(session, tool_id="T01", description="   ")


def test_update_changes_fields_but_not_status_or_log(session, issue, seeded):
    service.update_issue(session, issue.id, tool_id="T02", description="改過", submodule="Stage",
                         category_id=seeded["motion"], next_action="換料", now=NOW)
    assert (issue.tool_id, issue.description, issue.next_action, issue.status) == ("T02", "改過", "換料", "Open")
    assert len(service.get_logs(session, issue.id)) == 1


# ---------------------------------------------------------------- 改狀態

def test_status_change_writes_log(session, issue):
    service.change_status(session, issue.id, "In Progress", note="開始查", changed_at=T1, now=NOW)
    last = service.get_logs(session, issue.id)[-1]
    assert (last.old_status, last.new_status, last.changed_at, last.note) == ("Open", "In Progress", T1, "開始查")
    assert issue.status == "In Progress"


def test_changed_at_defaults_to_now(session, issue):
    log = service.change_status(session, issue.id, "In Progress", now=NOW)
    assert log.changed_at == NOW


def test_pending_requires_reason(session, issue):
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Pending", changed_at=T1, now=NOW)


def test_reason_linked_to_type_requires_matching_party(session, issue, seeded):
    with pytest.raises(ValidationError):   # 沒選對象
        service.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB, changed_at=T1, now=NOW)
    with pytest.raises(ValidationError):   # 類型不符：Fabless A 是 Fabless
        service.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB,
                              party_id=seeded["fabless_a"], changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB,
                          party_id=seeded["fab_a"], changed_at=T1, now=NOW)
    assert (issue.status, issue.pending_reason_id, issue.party_id) == ("Pending", R_FAB, seeded["fab_a"])
    last = service.get_logs(session, issue.id)[-1]
    assert (last.pending_reason_id, last.party_id) == (R_FAB, seeded["fab_a"])


def test_reason_without_type_ignores_party(session, issue, seeded):
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_PARTS,
                          party_id=seeded["fab_a"], changed_at=T1, now=NOW)
    assert issue.party_id is None


def test_other_reason_requires_note(session, issue):
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Pending", pending_reason_id=R_OTHER, changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_OTHER, note="等停電結束",
                          changed_at=T1, now=NOW)
    assert issue.pending_reason_id == R_OTHER


def test_disabled_reason_cannot_be_picked_for_new_records(session, issue):
    core.save_pending_reason(session, R_PARTS, "等料", sort_order=10, is_active=False)
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Pending", pending_reason_id=R_PARTS, changed_at=T1, now=NOW)


def test_leaving_pending_clears_reason_and_party(session, issue, seeded):
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_FAB,
                          party_id=seeded["fab_a"], changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "In Progress", changed_at=T2, now=NOW)
    assert (issue.pending_reason_id, issue.party_id) == (None, None)


def test_changing_reason_while_pending_writes_a_log(session, issue, seeded):
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_PARTS, changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "Pending", pending_reason_id=R_ATE,
                          party_id=seeded["ate_vendor_a"], changed_at=T2, now=NOW)
    logs = service.get_logs(session, issue.id)
    assert [(l.old_status, l.new_status, l.pending_reason_id) for l in logs[-2:]] == [
        ("Open", "Pending", R_PARTS), ("Pending", "Pending", R_ATE)]


def test_time_cannot_be_earlier_than_previous_log(session, issue):
    service.change_status(session, issue.id, "In Progress", changed_at=T2, now=NOW)
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Monitoring", changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "Monitoring", changed_at=T2, now=NOW)   # 同一時間可以


def test_time_cannot_be_in_the_future(session, issue):
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "In Progress", changed_at="2026-12-10T00:05:00Z", now=NOW)


def test_same_status_needs_a_note(session, issue):
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Open", changed_at=T1, now=NOW)
    service.add_note(session, issue.id, "已通知廠商", changed_at=T1, now=NOW)
    last = service.get_logs(session, issue.id)[-1]
    assert (last.old_status, last.new_status, last.note) == ("Open", "Open", "已通知廠商")


def test_closed_at_is_set_and_cleared_on_reopen(session, issue):
    service.change_status(session, issue.id, "Closed", changed_at=T1, now=NOW)
    assert issue.closed_at == T1
    service.add_note(session, issue.id, "補充結案說明", changed_at=T2, now=NOW)
    assert issue.closed_at == T1                      # 結案後補備註不改結案時間
    service.change_status(session, issue.id, "In Progress", changed_at=T3, now=NOW)
    assert issue.closed_at is None
    service.change_status(session, issue.id, "Cancelled", changed_at=T3, now=NOW)
    assert issue.closed_at is None                    # Cancelled 不算解決


def test_any_transition_is_allowed(session, issue):
    for status in ["Monitoring", "Open", "Cancelled", "In Progress", "Closed", "Monitoring"]:
        service.change_status(session, issue.id, status, changed_at=T1, now=NOW)
    assert issue.status == "Monitoring"
    with pytest.raises(ValidationError):
        service.change_status(session, issue.id, "Done", changed_at=T1, now=NOW)


# ---------------------------------------------------------------- 修改紀錄

def test_edit_log_must_stay_between_neighbours(session, issue):
    service.change_status(session, issue.id, "In Progress", changed_at=T1, now=NOW)
    service.change_status(session, issue.id, "Closed", changed_at=T3, now=NOW)
    middle = service.get_logs(session, issue.id)[1]
    with pytest.raises(ValidationError):
        service.edit_log(session, middle.id, changed_at="2026-11-30T00:00:00Z", now=NOW)
    with pytest.raises(ValidationError):
        service.edit_log(session, middle.id, changed_at="2026-12-03T00:00:00Z", now=NOW)
    service.edit_log(session, middle.id, changed_at=T2, note="時間補正", now=NOW)
    assert (middle.changed_at, middle.note) == (T2, "時間補正")
    assert middle.created_at == NOW                   # 輸入時間不變


def test_edit_first_and_closing_log_updates_issue(session, issue):
    service.change_status(session, issue.id, "Closed", changed_at=T2, now=NOW)
    first, closing = service.get_logs(session, issue.id)
    service.edit_log(session, first.id, changed_at=T1, now=NOW)
    service.edit_log(session, closing.id, changed_at=T3, now=NOW)
    assert (issue.created_at, issue.closed_at) == (T1, T3)


# ---------------------------------------------------------------- 追蹤清單

@pytest.fixture
def several(session, seeded):
    a = service.create_issue(session, tool_id="T01", description="A 真空異常", opened_at=T0, now=NOW)
    b = service.create_issue(session, tool_id="T02", description="B stage 卡住", opened_at=T0, now=NOW)
    c = service.create_issue(session, tool_id="T02", description="C 已解決", opened_at=T0, now=NOW)
    d = service.create_issue(session, tool_id="T01", description="D 最近才開", opened_at="2026-12-09T00:00:00Z", now=NOW)
    service.change_status(session, b.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["fab_a"],
                          changed_at=T1, now=NOW)
    service.change_status(session, c.id, "Closed", changed_at=T1, now=NOW)
    return a, b, c, d


def test_open_view_hides_closed(session, several):
    a, b, c, d = several
    assert [r["id"] for r in service.issue_rows(session, view="open", now=NOW)] == [a.id, d.id, b.id]
    assert len(service.issue_rows(session, view="all", now=NOW)) == 4


def test_pending_view_shows_reason_and_party(session, several):
    rows = service.issue_rows(session, view="pending", now=NOW)
    assert [(r["pending_reason"], r["party"]) for r in rows] == [("等客戶（Fab）", "Fab A")]


def test_stale_view_uses_threshold(session, several):
    a, b, c, d = several
    stale = service.issue_rows(session, view="stale", stale_days=7, now=NOW)
    assert [r["id"] for r in stale] == [a.id, b.id]     # C 已關閉、D 才開一天
    assert service.issue_rows(session, view="stale", stale_days=30, now=NOW) == []
    flags = {r["id"]: r["stale"] for r in service.issue_rows(session, view="all", now=NOW)}
    assert flags == {a.id: True, b.id: True, c.id: False, d.id: False}


def test_filters_by_tool_status_and_keyword(session, several):
    a, b, c, d = several
    assert [r["id"] for r in service.issue_rows(session, view="all", tool_id="T02", now=NOW)] == [b.id, c.id]
    assert [r["id"] for r in service.issue_rows(session, view="all", status="Closed", now=NOW)] == [c.id]
    assert [r["id"] for r in service.issue_rows(session, view="all", keyword="STAGE", now=NOW)] == [b.id]
    assert [r["id"] for r in service.issue_rows(session, view="all", keyword="fab a", now=NOW)] == [b.id]


def test_choices_and_submodules(session, issue):
    assert service.issue_choices(session) == [(issue.id, f"#{issue.id} [T01] Dry pump 過載")]
    assert service.list_submodules(session) == ["Pump"]
    assert isinstance(session.get(Issue, issue.id), Issue)
    assert FAB == 1
