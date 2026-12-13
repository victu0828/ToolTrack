import pytest

from tooltrack.core.errors import ValidationError
from tooltrack.sat import service

from ..conftest import R_FAB, R_OTHER, R_PARTS

SAT, QUAL, VERIF, CASE = 1, 2, 3, 4            # 預設大分類的 id
H = 3600
NOW = "2026-12-10T00:00:00Z"


def t(hours):
    """2026-12-01 00:00 UTC 之後第幾個小時。"""
    day, hour = divmod(hours, 24)
    return f"2026-12-{1 + day:02d}T{hour:02d}:00:00Z"


@pytest.fixture
def templates(session, seeded):
    leak = service.save_template(session, None, QUAL, "Leak rate", "抽到底壓後關閥，量 10 分鐘壓升", 10)
    repeat = service.save_template(session, None, QUAL, "Stage repeatability", "同一點來回 30 次", 20)
    other = service.save_template(session, None, VERIF, "Alarm 清單核對", "", 10)
    session.commit()
    return {"leak": leak.id, "repeat": repeat.id, "other": other.id}


@pytest.fixture
def test(session, templates):
    return service.create_test(session, tool_id="T01", category_id=QUAL, template_id=templates["leak"],
                               opened_at=t(0), now=NOW)


# ---------------------------------------------------------------- 大分類與範本

def test_default_categories_and_adding_your_own(session):
    assert [c.name for c in service.list_categories(session)] == ["SAT", "Qualification", "Verification", "Test case"]
    mine = service.save_category(session, None, "客戶指定測試", 50)
    service.save_category(session, mine.id, "客戶指定", 50, is_active=False)
    assert "客戶指定" in [c.name for c in service.list_categories(session)]
    assert "客戶指定" not in [c.name for c in service.list_categories(session, active_only=True)]
    with pytest.raises(ValidationError):
        service.save_category(session, None, "  ")


def test_templates_belong_to_a_category(session, templates):
    assert [x.name for x in service.list_templates(session, QUAL)] == ["Leak rate", "Stage repeatability"]
    assert [x.name for x in service.list_templates(session, CASE)] == []
    service.save_template(session, templates["leak"], QUAL, "Leak rate", "改過", 10, is_active=False)
    assert [x.name for x in service.list_templates(session, QUAL, active_only=True)] == ["Stage repeatability"]
    with pytest.raises(ValidationError):
        service.save_template(session, None, None, "沒有大分類")
    with pytest.raises(ValidationError):
        service.save_template(session, None, QUAL, " ")


# ---------------------------------------------------------------- 新增與修改

def test_template_fills_name_and_description(session, test, templates):
    assert (test.title, test.description, test.template_id) == ("Leak rate", "抽到底壓後關閥，量 10 分鐘壓升",
                                                                templates["leak"])
    assert (test.status, test.result, test.created_at) == ("Open", "", t(0))
    logs = service.get_logs(session, test.id)
    assert [(l.old_status, l.new_status, l.changed_at) for l in logs] == [(None, "Open", t(0))]


def test_template_can_be_overridden_with_your_own_text(session, templates):
    test = service.create_test(session, tool_id="T01", category_id=QUAL, template_id=templates["leak"],
                               title="Leak rate（高溫）", description="加熱到 80 度後再量")
    assert (test.title, test.description) == ("Leak rate（高溫）", "加熱到 80 度後再量")


def test_custom_test_without_template(session, seeded):
    test = service.create_test(session, tool_id="T02", category_id=CASE, title="客戶臨時要求的 soak test",
                               description="連續跑 48 小時，每 4 小時記一次")
    assert test.template_id is None and test.title == "客戶臨時要求的 soak test"


def test_create_validation(session, templates):
    with pytest.raises(ValidationError):   # 沒選機台
        service.create_test(session, tool_id="", category_id=QUAL, title="x")
    with pytest.raises(ValidationError):   # 沒選大分類
        service.create_test(session, tool_id="T01", category_id=None, title="x")
    with pytest.raises(ValidationError):   # 自訂卻沒寫名稱
        service.create_test(session, tool_id="T01", category_id=QUAL, title="  ")
    with pytest.raises(ValidationError):   # 範本屬於別的大分類
        service.create_test(session, tool_id="T01", category_id=QUAL, template_id=templates["other"])


def test_batch_create_from_templates(session, templates):
    made = service.create_from_templates(session, tool_id="T02", category_id=QUAL,
                                         template_ids=[templates["leak"], templates["repeat"]],
                                         opened_at=t(0), now=NOW)
    assert [(x.tool_id, x.title, x.status) for x in made] == [
        ("T02", "Leak rate", "Open"), ("T02", "Stage repeatability", "Open")]
    assert all(len(service.get_logs(session, x.id)) == 1 for x in made)
    with pytest.raises(ValidationError):
        service.create_from_templates(session, tool_id="T02", category_id=QUAL, template_ids=[])


def test_update_changes_fields_but_not_status_result_or_log(session, test):
    service.change_status(session, test.id, "In Progress", result="Pass", changed_at=t(1), now=NOW)
    service.update_test(session, test.id, tool_id="T02", category_id=VERIF, title="改名", description="改描述",
                        next_action="排機台時間", now=NOW)
    assert (test.tool_id, test.category_id, test.title, test.template_id) == ("T02", VERIF, "改名", None)
    assert (test.status, test.result, test.next_action) == ("In Progress", "Pass", "排機台時間")
    assert len(service.get_logs(session, test.id)) == 2


# ---------------------------------------------------------------- 狀態與結果

def test_status_rules_are_the_same_as_issues(session, test, seeded):
    with pytest.raises(ValidationError):   # Pending 要選原因
        service.change_status(session, test.id, "Pending", changed_at=t(1), now=NOW)
    with pytest.raises(ValidationError):   # 有連結類型的原因要選對象
        service.change_status(session, test.id, "Pending", pending_reason_id=R_FAB, changed_at=t(1), now=NOW)
    service.change_status(session, test.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["titan"],
                          changed_at=t(1), now=NOW)
    assert (test.status, test.pending_reason_id, test.party_id) == ("Pending", R_FAB, seeded["titan"])
    with pytest.raises(ValidationError):   # 時間不可早於上一筆
        service.change_status(session, test.id, "In Progress", changed_at=t(0), now=NOW)
    with pytest.raises(ValidationError):   # 狀態沒變又沒寫說明
        service.change_status(session, test.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["titan"],
                              changed_at=t(2), now=NOW)
    service.add_note(session, test.id, "已排 12/5", changed_at=t(2), now=NOW)
    assert service.get_logs(session, test.id)[-1].note == "已排 12/5"


def test_closing_requires_a_result(session, test):
    with pytest.raises(ValidationError):
        service.change_status(session, test.id, "Closed", changed_at=t(1), now=NOW)
    service.change_status(session, test.id, "Cancelled", changed_at=t(1), now=NOW)   # 取消不需要結果
    service.change_status(session, test.id, "Closed", result="pass", result_note="1.2e-6 Torr",
                          changed_at=t(2), now=NOW)
    assert (test.status, test.result, test.result_note, test.closed_at) == ("Closed", "Pass", "1.2e-6 Torr", t(2))


def test_result_is_normalised_and_checked(session, test):
    assert [service.normalize_result(x) for x in ["pass", " FAIL ", "n/a", "ng", "ok", ""]] == [
        "Pass", "Fail", "NA", "Fail", "Pass", ""]
    with pytest.raises(ValidationError):
        service.change_status(session, test.id, "In Progress", result="大概可以", changed_at=t(1), now=NOW)
    assert test.status == "Open"


def test_result_change_is_recorded_in_the_log(session, test):
    service.change_status(session, test.id, "In Progress", changed_at=t(1), now=NOW)
    # 狀態不變、只填結果：不用另外寫說明，紀錄自動帶上結果
    service.change_status(session, test.id, "In Progress", result="Fail", result_note="壓升超標",
                          changed_at=t(2), now=NOW)
    service.change_status(session, test.id, "Closed", result="Pass", result_note="", note="換 O-ring 後重測",
                          changed_at=t(3), now=NOW)
    notes = [l.note for l in service.get_logs(session, test.id)]
    assert notes == ["", "", "Result: Fail (壓升超標)", "Result: Pass. 換 O-ring 後重測"]
    # 結果沒變時不動結果，也不自動加註
    service.add_note(session, test.id, "報告已寄出", changed_at=t(4), now=NOW)
    assert (test.result, service.get_logs(session, test.id)[-1].note) == ("Pass", "報告已寄出")


def test_auto_result_note_does_not_satisfy_a_required_note(session, test):
    with pytest.raises(ValidationError):
        service.change_status(session, test.id, "Pending", pending_reason_id=R_OTHER, result="Fail",
                              changed_at=t(1), now=NOW)
    service.change_status(session, test.id, "Pending", pending_reason_id=R_OTHER, result="Fail",
                          note="等停電結束", changed_at=t(1), now=NOW)
    assert test.pending_reason_id == R_OTHER


def test_result_is_kept_when_reopened(session, test):
    service.change_status(session, test.id, "Closed", result="Pass", changed_at=t(1), now=NOW)
    service.change_status(session, test.id, "In Progress", note="客戶要求重做", changed_at=t(2), now=NOW)
    assert (test.status, test.result, test.closed_at) == ("In Progress", "Pass", None)


def test_edit_log_and_link_issue(session, test):
    from tooltrack.issues import service as issues

    service.change_status(session, test.id, "In Progress", changed_at=t(4), now=NOW)
    first, second = service.get_logs(session, test.id)
    service.edit_log(session, second.id, changed_at=t(2), note="時間補正", now=NOW)
    assert (second.changed_at, second.note) == (t(2), "時間補正")
    with pytest.raises(ValidationError):
        service.edit_log(session, first.id, changed_at=t(3), now=NOW)   # 不可晚於下一筆
    issue = issues.create_issue(session, tool_id="T01", description="Leak rate Fail")
    service.link_issue(session, test.id, issue.id)
    assert service.get_detail(session, test.id)["item"]["issue_id"] == issue.id


# ---------------------------------------------------------------- 清單

@pytest.fixture
def several(session, templates, seeded):
    a = service.create_test(session, tool_id="T01", category_id=QUAL, template_id=templates["leak"],
                            opened_at=t(0), now=NOW)
    b = service.create_test(session, tool_id="T02", category_id=VERIF, title="Alarm 核對",
                            opened_at=t(0), now=NOW)
    c = service.create_test(session, tool_id="T02", category_id=QUAL, title="做完的", opened_at=t(0), now=NOW)
    d = service.create_test(session, tool_id="T01", category_id=CASE, title="最近才開",
                            description="客戶要的 soak test", opened_at=t(200), now=NOW)
    service.change_status(session, b.id, "Pending", pending_reason_id=R_PARTS, result="Fail",
                          changed_at=t(1), now=NOW)
    service.change_status(session, c.id, "Closed", result="Pass", changed_at=t(1), now=NOW)
    return a, b, c, d


def test_views(session, several):
    a, b, c, d = several
    assert [r["id"] for r in service.list_tests(session, view="open", now=NOW)] == [a.id, d.id, b.id]
    assert [r["id"] for r in service.list_tests(session, view="pending", now=NOW)] == [b.id]
    assert [r["id"] for r in service.list_tests(session, view="stale", stale_days=7, now=NOW)] == [a.id, b.id]
    assert len(service.list_tests(session, view="all", now=NOW)) == 4


def test_filters(session, several):
    a, b, c, d = several
    ids = lambda **kw: [r["id"] for r in service.list_tests(session, view="all", now=NOW, **kw)]  # noqa: E731
    assert ids(category_id=QUAL) == [a.id, c.id]
    assert ids(tool_id="T02") == [b.id, c.id]
    assert ids(status="Closed") == [c.id]
    assert ids(result="Fail") == [b.id]
    assert ids(result=service.NO_RESULT) == [a.id, d.id]
    assert ids(keyword="SOAK") == [d.id]
    assert ids(keyword="qualification") == [a.id, c.id]


def test_row_content(session, several):
    row = service.list_tests(session, view="pending", now=NOW)[0]
    assert (row["category"], row["title"], row["result"], row["pending_reason"]) == (
        "Verification", "Alarm 核對", "Fail", "等料")
    assert row["stale"] and row["last_changed_at"] == t(1)


# ---------------------------------------------------------------- 時間統計

def test_detail_statistics_come_from_the_log(session, test, seeded):
    service.change_status(session, test.id, "In Progress", changed_at=t(2), now=NOW)
    service.change_status(session, test.id, "Pending", pending_reason_id=R_FAB, party_id=seeded["titan"],
                          changed_at=t(5), now=NOW)
    service.change_status(session, test.id, "In Progress", changed_at=t(15), now=NOW)
    service.change_status(session, test.id, "Closed", result="Pass", changed_at=t(16), now=NOW)
    detail = service.get_detail(session, test.id, now=NOW)
    stats = detail["stats"]
    assert (stats.open_seconds, stats.in_progress_seconds, stats.pending_seconds, stats.total_seconds) == (
        2 * H, 4 * H, 10 * H, 16 * H)
    assert stats.pending_by_party == {seeded["titan"]: 10 * H}
    assert [s.status for s in detail["segments"]] == ["Open", "In Progress", "Pending", "In Progress"]
    assert detail["item"]["category"] == "Qualification"


def test_aggregate_counts_results_and_excludes_cancelled(session, several):
    a, b, c, d = several
    service.change_status(session, d.id, "Cancelled", changed_at=t(201), now=NOW)
    result = service.aggregate_stats(session, now=NOW)
    assert result["count"] == 3
    assert result["results"] == {"Pass": 1, "Fail": 1, "NA": 0, "": 1}
    assert result["pending_by_reason"][0][0] == "等料"
    assert [x["id"] for x in result["per_test"]] == [a.id, b.id, c.id]
    assert service.aggregate_stats(session, category_id=QUAL, now=NOW)["count"] == 2
    assert service.aggregate_stats(session, tool_id="T01", now=NOW)["count"] == 1
    assert service.aggregate_stats(session, date_from=t(100), now=NOW)["count"] == 0

