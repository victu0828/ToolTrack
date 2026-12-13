"""Actions 的規則：新增、貼多行、完成、修改、刪除、分類與自訂欄位、清單。"""

import pytest
from sqlalchemy import select

from tooltrack.actions import service
from tooltrack.actions.models import Action, ActionValue
from tooltrack.core.errors import ValidationError

NOW = "2026-12-11T06:00:00Z"            # 台北 12-11 14:00
TODAY = "2026-12-11"


@pytest.fixture
def setup(session, seeded):
    daily = service.save_category(session, None, "日常", 10)
    meeting = service.save_category(session, None, "會議追蹤", 20)
    lot = service.save_field(session, None, "Lot", 10)
    priority = service.save_field(session, None, "優先度", 20)
    session.commit()
    return {"daily": daily.id, "meeting": meeting.id, "lot": lot.id, "priority": priority.id}


def make(session, content="換 O-ring", **fields):
    fields.setdefault("now", NOW)
    return service.create_action(session, content=content, **fields)


# ---------------------------------------------------------------- 新增

def test_create_with_only_content(session, seeded):
    action = make(session, "  確認備品到貨  ")
    assert (action.content, action.tool_id, action.category_id, action.owner, action.due_date) == (
        "確認備品到貨", None, None, "", None)
    assert (action.done, action.done_at, action.created_at, action.updated_at) == (0, None, NOW, NOW)


def test_create_with_everything(session, setup):
    action = make(session, "校正 stage", tool_id="T01", category_id=setup["daily"], owner=" Amy ",
                  due_date="2026-12-15", values={setup["lot"]: " L123 ", setup["priority"]: ""})
    row = service.action_rows(session, today=TODAY)[0]
    assert (row["tool_id"], row["category"], row["owner"], row["due_date"]) == ("T01", "日常", "Amy", "2026-12-15")
    assert row["values"] == {setup["lot"]: "L123"}            # 空白的自訂欄位不存
    assert row["id"] == action.id and row["done"] is False and row["overdue"] is False


@pytest.mark.parametrize("fields, message", [
    ({"content": "   "}, "內容不可空白"),
    ({"content": "x", "tool_id": "NOPE"}, "找不到這台機台"),
    ({"content": "x", "category_id": 999}, "找不到這個分類"),
    ({"content": "x", "due_date": "12/15"}, "日期格式錯誤"),
    ({"content": "x", "values": {999: "a"}}, "找不到這個自訂欄位"),
    ({"content": "x", "created_at": "2026-12-12T00:00:00Z"}, "時間不可晚於現在"),
])
def test_create_rules(session, seeded, fields, message):
    with pytest.raises(ValidationError, match=message):
        service.create_action(session, now=NOW, **fields)


def test_inactive_category_cannot_be_chosen_for_new_actions(session, setup):
    service.save_category(session, setup["meeting"], "會議追蹤", 20, is_active=False)
    with pytest.raises(ValidationError, match="這個分類已停用"):
        make(session, category_id=setup["meeting"])


# ---------------------------------------------------------------- 一次貼多行

def test_split_lines_drops_blanks_and_bullets():
    text = "- 換 O-ring\r\n\r\n• 確認 recipe\n  * 清潔 chuck  \n1. 更新 SOP\n2) 通知 Fab\n3、回報客戶\n☐ 訂備品\n(4) 交接"
    assert service.split_lines(text) == ["換 O-ring", "確認 recipe", "清潔 chuck", "更新 SOP", "通知 Fab",
                                         "回報客戶", "訂備品", "交接"]
    # 數字開頭但不是編號的不會被吃掉
    assert service.split_lines("3 片重測\n2026-12-15 前回覆\n3.5 mm 治具\n-5 度測試") == [
        "3 片重測", "2026-12-15 前回覆", "3.5 mm 治具", "-5 度測試"]
    assert service.split_lines("") == [] and service.split_lines(None) == [] and service.split_lines(" \n \n") == []


def test_create_many_makes_one_action_per_line(session, setup):
    made = service.create_many(session, text="換 O-ring\n\n- 確認 recipe\n3. 更新 SOP", tool_id="T02",
                               category_id=setup["daily"], owner="Amy", due_date="2026-12-20",
                               values={setup["lot"]: "L9"}, now=NOW)
    assert [a.content for a in made] == ["換 O-ring", "確認 recipe", "更新 SOP"]
    rows = service.action_rows(session, today=TODAY)
    assert len(rows) == 3
    assert {(r["tool_id"], r["category"], r["owner"], r["due_date"], r["values"][setup["lot"]]) for r in rows} == {
        ("T02", "日常", "Amy", "2026-12-20", "L9")}


def test_create_many_is_all_or_nothing(session, seeded):
    with pytest.raises(ValidationError, match="請至少貼上一行內容"):
        service.create_many(session, text="\n  \n- \n", now=NOW)
    session.commit()
    with pytest.raises(ValidationError, match="找不到這台機台"):
        service.create_many(session, text="a\nb", tool_id="NOPE", now=NOW)
    session.rollback()
    assert service.action_rows(session, view="all", today=TODAY) == []


# ---------------------------------------------------------------- 完成

def test_mark_done_and_undo(session, seeded):
    action = make(session)
    later = "2026-12-11T08:00:00Z"
    service.set_done(session, action.id, True, now=later)
    assert (action.done, action.done_at, action.updated_at) == (1, later, later)
    service.set_done(session, action.id, False, now="2026-12-11T09:00:00Z")
    assert (action.done, action.done_at) == (0, None)


def test_done_time_can_be_given_but_must_make_sense(session, seeded):
    action = make(session, created_at="2026-12-10T00:00:00Z")
    service.set_done(session, action.id, True, done_at="2026-12-10T05:00:00Z", now=NOW)
    assert action.done_at == "2026-12-10T05:00:00Z"
    with pytest.raises(ValidationError, match="完成時間不可早於建立時間"):
        service.set_done(session, action.id, True, done_at="2026-12-09T00:00:00Z", now=NOW)
    with pytest.raises(ValidationError, match="時間不可晚於現在"):
        service.set_done(session, action.id, True, done_at="2026-12-12T00:00:00Z", now=NOW)
    with pytest.raises(ValidationError, match="找不到這筆 Action"):
        service.set_done(session, 999, True, now=NOW)


# ---------------------------------------------------------------- 修改與刪除

def test_every_field_can_be_edited(session, setup):
    action = make(session, "舊內容", tool_id="T01", category_id=setup["daily"], owner="Amy",
                  due_date="2026-12-15", values={setup["lot"]: "L1", setup["priority"]: "高"},
                  created_at="2026-12-10T00:00:00Z")
    later = "2026-12-11T08:00:00Z"
    service.update_action(session, action.id, content="新內容", tool_id="T02", category_id=setup["meeting"],
                          owner="Bob", due_date=None, values={setup["lot"]: "L2", setup["priority"]: ""},
                          done=True, done_at="2026-12-11T07:00:00Z", created_at="2026-12-09T00:00:00Z", now=later)
    row = service.action_rows(session, view="all", today=TODAY)[0]
    assert (row["content"], row["tool_id"], row["category"], row["owner"], row["due_date"]) == (
        "新內容", "T02", "會議追蹤", "Bob", "")
    assert row["values"] == {setup["lot"]: "L2"}              # 清空的自訂欄位被移除
    assert (row["done"], row["done_at"], row["created_at"], row["updated_at"]) == (
        True, "2026-12-11T07:00:00Z", "2026-12-09T00:00:00Z", later)
    assert session.scalars(select(ActionValue)).all()[0].value == "L2"


def test_edit_keeps_what_is_not_mentioned(session, setup):
    action = make(session, tool_id="T01", values={setup["lot"]: "L1"})
    service.set_done(session, action.id, True, now=NOW)
    service.update_action(session, action.id, content="改內容", tool_id="T01", now=NOW)
    assert (action.done, action.done_at, action.created_at) == (1, NOW, NOW)       # done 與時間沒給就不動
    assert [v.value for v in action.values] == ["L1"]                               # 沒列到的自訂欄位不動
    service.update_action(session, action.id, content="改內容", done=True, now="2026-12-11T09:00:00Z")
    assert action.done_at == NOW                                                    # 本來就完成的，完成時間保留
    service.update_action(session, action.id, content="改內容", done=False, now=NOW)
    assert (action.done, action.done_at) == (0, None)


def test_edit_rules(session, setup):
    action = make(session, category_id=setup["meeting"], created_at="2026-12-10T00:00:00Z")
    service.set_done(session, action.id, True, done_at="2026-12-10T05:00:00Z", now=NOW)
    with pytest.raises(ValidationError, match="內容不可空白"):
        service.update_action(session, action.id, content="", now=NOW)
    with pytest.raises(ValidationError, match="完成時間不可早於建立時間"):
        service.update_action(session, action.id, content="x", created_at="2026-12-10T06:00:00Z", now=NOW)
    session.rollback()
    with pytest.raises(ValidationError, match="找不到這筆 Action"):
        service.update_action(session, 999, content="x", now=NOW)


def test_inactive_category_can_stay_on_an_existing_action(session, setup):
    action = make(session, category_id=setup["meeting"])
    service.save_category(session, setup["meeting"], "會議追蹤", 20, is_active=False)
    service.update_action(session, action.id, content="改內容", category_id=setup["meeting"], now=NOW)
    assert action.category_id == setup["meeting"]


def test_delete_removes_the_action_and_its_custom_values(session, setup):
    action = make(session, values={setup["lot"]: "L1"})
    keep = make(session, "留著", values={setup["lot"]: "L2"})
    session.commit()
    service.delete_action(session, action.id)
    session.commit()
    assert [a.id for a in session.scalars(select(Action))] == [keep.id]
    assert [v.value for v in session.scalars(select(ActionValue))] == ["L2"]
    with pytest.raises(ValidationError, match="找不到這筆 Action"):
        service.delete_action(session, action.id)


# ---------------------------------------------------------------- 分類與自訂欄位

def test_categories_and_fields_are_user_defined(session, setup):
    assert [c.name for c in service.list_categories(session)] == ["日常", "會議追蹤"]
    assert [f.name for f in service.list_fields(session)] == ["Lot", "優先度"]
    service.save_category(session, setup["daily"], "例行", 30)                    # 改名、改順序
    service.save_field(session, setup["lot"], "Lot ID", 30, is_active=False)      # 改名並停用
    assert [c.name for c in service.list_categories(session)] == ["會議追蹤", "例行"]
    assert [f.name for f in service.list_fields(session)] == ["優先度", "Lot ID"]
    assert [f.name for f in service.list_fields(session, active_only=True)] == ["優先度"]
    assert [c.name for c in service.list_categories(session, active_only=True)] == ["會議追蹤", "例行"]


def test_names_must_be_filled_and_unique(session, setup):
    with pytest.raises(ValidationError, match="名稱不可空白"):
        service.save_field(session, None, "  ")
    with pytest.raises(ValidationError, match="已經有同名的項目：Lot"):
        service.save_field(session, None, "lot")
    with pytest.raises(ValidationError, match="已經有同名的項目：日常"):
        service.save_category(session, setup["meeting"], "日常")
    with pytest.raises(ValidationError, match="找不到這筆資料"):
        service.save_category(session, 999, "x")
    service.save_field(session, setup["lot"], "LOT")                               # 自己改大小寫可以
    service.save_category(session, None, "Lot")                                    # 分類與欄位各自獨立


def test_deactivated_field_keeps_its_values(session, setup):
    action = make(session, values={setup["lot"]: "L1"})
    service.save_field(session, setup["lot"], "Lot", 10, is_active=False)
    assert service.action_rows(session, today=TODAY)[0]["values"] == {setup["lot"]: "L1"}
    service.save_field(session, setup["lot"], "Lot", 10, is_active=True)
    assert [v.value for v in action.values] == ["L1"]


# ---------------------------------------------------------------- 清單

@pytest.fixture
def several(session, setup):
    ids = {}
    ids["late"] = make(session, "已過期限", tool_id="T01", due_date="2026-12-10", owner="Amy").id
    ids["today"] = make(session, "今天到期", tool_id="T01", due_date="2026-12-11",
                        category_id=setup["daily"]).id
    ids["none"] = make(session, "沒有期限", tool_id="T02", values={setup["lot"]: "L777"}).id
    ids["far"] = make(session, "下週到期", due_date="2026-12-18", category_id=setup["meeting"]).id
    ids["done1"] = make(session, "早完成的", tool_id="T01", due_date="2026-12-01",
                        created_at="2026-12-10T00:00:00Z").id
    ids["done2"] = make(session, "晚完成的", tool_id="T02", created_at="2026-12-10T00:00:00Z").id
    service.set_done(session, ids["done1"], True, done_at="2026-12-11T01:00:00Z", now=NOW)
    service.set_done(session, ids["done2"], True, done_at="2026-12-11T05:00:00Z", now=NOW)
    session.commit()
    return ids


def test_views_and_order(session, several):
    def ids(**filters):
        return [row["id"] for row in service.action_rows(session, today=TODAY, **filters)]

    assert ids() == [several["late"], several["today"], several["far"], several["none"]]   # 期限近的先，沒期限的最後
    assert ids(view="done") == [several["done2"], several["done1"]]                         # 新完成的在前
    assert ids(view="all") == ids() + ids(view="done")


def test_overdue_means_past_the_due_date_and_not_done(session, several):
    rows = {row["id"]: row for row in service.action_rows(session, view="all", today=TODAY)}
    assert rows[several["late"]]["overdue"] is True
    assert rows[several["today"]]["overdue"] is False                 # 期限當天還不算過期
    assert rows[several["none"]]["overdue"] is False
    assert rows[several["done1"]]["overdue"] is False                 # 完成了就不算
    assert service.counts(session, today=TODAY) == {"open": 4, "done": 2, "overdue": 1}
    assert service.counts(session, today="2026-12-19")["overdue"] == 3


def test_filters(session, several, setup):
    def contents(**filters):
        return [row["content"] for row in service.action_rows(session, today=TODAY, **filters)]

    assert contents(tool_id="T01") == ["已過期限", "今天到期"]
    assert contents(tool_id="T02", view="all") == ["沒有期限", "晚完成的"]
    assert contents(category_id=setup["meeting"]) == ["下週到期"]
    assert contents(keyword="到期") == ["今天到期", "下週到期"]
    assert contents(keyword="amy") == ["已過期限"]                    # 負責人，不分大小寫
    assert contents(keyword="l777") == ["沒有期限"]                   # 自訂欄位
    assert contents(keyword="t02") == ["沒有期限"]                    # 機台
    assert contents(keyword="日常") == ["今天到期"]                   # 分類
    assert contents(keyword="沒有這個字") == []


def test_owner_suggestions(session, several):
    make(session, owner="bob")
    make(session, owner="Amy")
    assert service.list_owners(session) == ["Amy", "bob"]
