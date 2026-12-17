"""探針卡的規則：建卡、裝上、卸下、換卡、閒置清單、換卡紀錄、自訂欄位。"""

import pytest
from sqlalchemy import select

from tooltrack.core import services as core
from tooltrack.core.errors import ValidationError
from tooltrack.probecards import service
from tooltrack.probecards.models import ProbeCard, ProbeCardLog, ProbeCardValue

T1, T2, T3 = "2026-12-10T01:00:00Z", "2026-12-11T01:00:00Z", "2026-12-12T01:00:00Z"
NOW = "2026-12-15T01:00:00Z"


@pytest.fixture
def cards(session, seeded):
    """機台 T01、T02；探針卡 PC-01、PC-02、PC-10，一開始都閒置。"""
    made = {no: service.create_card(session, card_no=no, now=T1).id for no in ("PC-01", "PC-02", "PC-10")}
    session.commit()
    return made


def where(session):
    return {row["tool_id"]: row["card_no"] for row in service.tool_rows(session)}


def moves(session, **filters):
    return [(row["card_no"], row["from_tool_id"], row["to_tool_id"], row["changed_at"])
            for row in service.history(session, **filters)]


# ---------------------------------------------------------------- 探針卡

def test_new_cards_are_idle(session, cards):
    assert service.idle_card_numbers(session) == ["PC-01", "PC-02", "PC-10"]
    assert where(session) == {"T01": "", "T02": ""}
    row = service.card_rows(session)[0]
    assert (row["card_no"], row["tool_id"], row["is_active"], row["since"], row["moves"]) == (
        "PC-01", "", True, T1, 0)


def test_card_numbers_are_unique_whatever_the_case(session, cards):
    with pytest.raises(ValidationError, match="探針卡號 PC-01 已經存在"):
        service.create_card(session, card_no=" pc-01 ")
    with pytest.raises(ValidationError, match="探針卡號不可空白"):
        service.create_card(session, card_no="   ")
    assert service.find_card(session, "pc-10").id == cards["PC-10"]
    assert service.find_card(session, "PC-99") is None and service.find_card(session, "") is None
    assert service.create_card(session, card_no="  PC   20 ").card_no == "PC 20"


def test_idle_list_is_in_number_order(session, cards):
    service.create_card(session, card_no="PC-3")
    assert service.idle_card_numbers(session) == ["PC-01", "PC-02", "PC-3", "PC-10"]       # 3 在 10 前面


# ---------------------------------------------------------------- 裝上與卸下

def test_mount_and_unmount(session, cards):
    log = service.mount(session, "T01", cards["PC-02"], changed_at=T2, note="量產用", now=NOW)
    assert (log.from_tool_id, log.to_tool_id, log.changed_at, log.note) == (None, "T01", T2, "量產用")
    assert where(session) == {"T01": "PC-02", "T02": ""}
    assert service.idle_card_numbers(session) == ["PC-01", "PC-10"]
    row = service.tool_rows(session)[0]
    assert (row["card_no"], row["since"], row["card"]["id"]) == ("PC-02", T2, cards["PC-02"])

    service.unmount(session, cards["PC-02"], changed_at=T3, now=NOW)
    assert where(session) == {"T01": "", "T02": ""}
    assert service.idle_card_numbers(session) == ["PC-01", "PC-02", "PC-10"]
    assert service.card_rows(session)[1]["since"] == T3                         # 從卸下的時間開始閒置
    assert moves(session) == [("PC-02", "T01", "", T3), ("PC-02", "", "T01", T2)]


def test_mounting_on_a_busy_tool_swaps_the_cards(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T01", cards["PC-02"], changed_at=T3, note="換針", now=NOW)
    assert where(session) == {"T01": "PC-02", "T02": ""}                        # 一台只裝一張
    assert service.idle_card_numbers(session) == ["PC-01", "PC-10"]             # 原本那張自動變閒置
    assert moves(session, tool_id="T01") == [
        ("PC-02", "", "T01", T3), ("PC-01", "T01", "", T3), ("PC-01", "", "T01", T2)]
    swapped_out = service.history(session, card_id=cards["PC-01"])[0]
    assert swapped_out["note"] == "換上 PC-02"


def test_card_moves_straight_from_one_tool_to_another(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T02", cards["PC-01"], changed_at=T3, now=NOW)
    assert where(session) == {"T01": "", "T02": "PC-01"}                        # 一張卡只在一個地方
    assert moves(session, card_id=cards["PC-01"]) == [("PC-01", "T01", "T02", T3), ("PC-01", "", "T01", T2)]
    assert moves(session, tool_id="T01") == moves(session, tool_id="T02")[:1] + [("PC-01", "", "T01", T2)]


@pytest.mark.parametrize("action, message", [
    (lambda s, c: service.mount(s, "NOPE", c["PC-01"], now=NOW), "找不到這台機台"),
    (lambda s, c: service.mount(s, "T01", 999, now=NOW), "找不到這張探針卡"),
    (lambda s, c: service.mount(s, "T01", c["PC-01"], changed_at="2026-12-16T00:00:00Z", now=NOW), "時間不可晚於現在"),
    (lambda s, c: service.unmount(s, c["PC-01"], now=NOW), "探針卡 PC-01 本來就是閒置的"),
    (lambda s, c: service.mount(s, "T02", c["PC-02"], now=NOW), "探針卡 PC-02 已經裝在 T02 上"),
    (lambda s, c: service.mount(s, "T01", c["PC-02"], changed_at=T1, now=NOW), "時間不可早於探針卡 PC-02 的上一筆換卡紀錄"),
    (lambda s, c: service.mount(s, "T02", c["PC-01"], changed_at=T2, now=NOW), "時間不可早於探針卡 PC-02 的上一筆換卡紀錄"),
])
def test_rules(session, cards, action, message):
    service.mount(session, "T02", cards["PC-02"], changed_at=T3, now=NOW)
    session.commit()
    with pytest.raises(ValidationError, match=message):
        action(session, cards)
    session.rollback()
    assert where(session) == {"T01": "", "T02": "PC-02"}                        # 被拒絕的動作不會留下任何變動
    assert len(moves(session)) == 1


# ---------------------------------------------------------------- 在機台那一列直接填卡號

def test_typing_a_card_number_on_a_tool_row(session, cards):
    card = service.set_tool_card(session, "T01", " pc-10 ", changed_at=T2, now=NOW)
    assert card.card_no == "PC-10" and where(session)["T01"] == "PC-10"
    assert service.set_tool_card(session, "T01", "PC-10", now=NOW).id == card.id           # 填一樣的：沒有變動
    assert len(moves(session)) == 1
    service.set_tool_card(session, "T01", "PC-01", changed_at=T3, now=NOW)                  # 填別張：換卡
    assert where(session)["T01"] == "PC-01" and "PC-10" in service.idle_card_numbers(session)
    assert service.set_tool_card(session, "T01", "", now=NOW) is None                       # 清空：卸下
    assert where(session)["T01"] == "" and len(moves(session)) == 4
    assert service.set_tool_card(session, "T01", "  ", now=NOW) is None                     # 本來就沒卡：沒事
    assert len(moves(session)) == 4


def test_unknown_card_number_is_not_created_silently(session, cards):
    with pytest.raises(service.CardNotFound) as caught:
        service.set_tool_card(session, "T01", "PC-77", now=NOW)
    assert caught.value.card_no == "PC-77" and "還沒有探針卡 PC-77 的資料" in str(caught.value)
    assert service.find_card(session, "PC-77") is None
    card = service.set_tool_card(session, "T01", "PC-77", create=True, now=NOW)             # 確認後才新增並裝上
    assert card.card_no == "PC-77" and where(session)["T01"] == "PC-77"
    with pytest.raises(ValidationError, match="找不到這台機台"):
        service.set_tool_card(session, "NOPE", "PC-01", now=NOW)


# ---------------------------------------------------------------- 修改、停用、刪除

def test_edit_card_and_custom_fields(session, cards):
    model = service.save_field(session, None, "型號", 10)
    pins = service.save_field(session, None, "針數", 20)
    service.update_card(session, cards["PC-01"], card_no="PC-001", note="主力卡",
                        values={model.id: " V93K ", pins.id: "512"}, now=T2)
    row = service.card_rows(session)[0]
    assert (row["card_no"], row["note"], row["updated_at"]) == ("PC-001", "主力卡", T2)
    assert row["values"] == {model.id: "V93K", pins.id: "512"}
    service.update_card(session, cards["PC-01"], card_no="PC-001", values={pins.id: ""}, now=T3)
    assert service.card_rows(session)[0]["values"] == {model.id: "V93K"}        # 清空的移除，沒列到的不動
    with pytest.raises(ValidationError, match="探針卡號 PC-02 已經存在"):
        service.update_card(session, cards["PC-01"], card_no="pc-02")
    with pytest.raises(ValidationError, match="找不到這個自訂欄位"):
        service.update_card(session, cards["PC-01"], card_no="PC-001", values={999: "x"})


def test_custom_fields_travel_with_the_card(session, cards):
    model = service.save_field(session, None, "型號")
    service.update_card(session, cards["PC-01"], card_no="PC-01", values={model.id: "V93K"}, now=T1)
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    assert service.tool_rows(session)[0]["values"] == {model.id: "V93K"}
    service.mount(session, "T02", cards["PC-01"], changed_at=T3, now=NOW)
    rows = service.tool_rows(session)
    assert rows[0]["values"] == {} and rows[1]["values"] == {model.id: "V93K"}  # 資料跟著卡到 T02


def test_field_names_and_deactivation(session, cards):
    model = service.save_field(session, None, "型號", 10)
    with pytest.raises(ValidationError, match="已經有同名的項目：型號"):
        service.save_field(session, None, "型號")
    with pytest.raises(ValidationError, match="名稱不可空白"):
        service.save_field(session, None, " ")
    service.update_card(session, cards["PC-01"], card_no="PC-01", values={model.id: "V93K"})
    service.save_field(session, model.id, "Model", 10, is_active=False)
    assert service.list_fields(session, active_only=True) == []
    assert [f.name for f in service.list_fields(session)] == ["Model"]
    assert session.scalars(select(ProbeCardValue)).one().value == "V93K"        # 停用後內容還在


def test_retired_cards_leave_the_idle_list(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    with pytest.raises(ValidationError, match="探針卡 PC-01 還裝在 T01 上，請先卸下再停用"):
        service.update_card(session, cards["PC-01"], card_no="PC-01", is_active=False)
    service.update_card(session, cards["PC-02"], card_no="PC-02", is_active=False)
    assert service.idle_card_numbers(session) == ["PC-10"]
    assert [r["card_no"] for r in service.card_rows(session, service.VIEW_INACTIVE)] == ["PC-02"]
    assert [r["card_no"] for r in service.card_rows(session, service.VIEW_ALL)] == ["PC-01", "PC-10"]
    assert [r["card_no"] for r in service.card_rows(session, service.VIEW_MOUNTED)] == ["PC-01"]
    with pytest.raises(ValidationError, match="探針卡 PC-02 已停用，不能裝上機台"):
        service.mount(session, "T02", cards["PC-02"], now=NOW)
    with pytest.raises(service.ValidationError):
        service.set_tool_card(session, "T02", "PC-02", now=NOW)
    service.update_card(session, cards["PC-02"], card_no="PC-02", is_active=True)          # 可以重新啟用
    assert "PC-02" in service.idle_card_numbers(session)


def test_any_card_can_be_deleted_with_its_history(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.unmount(session, cards["PC-01"], changed_at=T3, now=NOW)
    model = service.save_field(session, None, "型號")
    service.update_card(session, cards["PC-01"], card_no="PC-01", values={model.id: "V93K"})
    service.mount(session, "T02", cards["PC-02"], changed_at=T2, now=NOW)
    session.commit()

    removed = service.delete_card(session, cards["PC-01"])                      # 有紀錄的卡：連紀錄一起刪
    assert removed == {"card_no": "PC-01", "tool_id": "", "moves": 2}
    assert moves(session) == [("PC-02", "", "T02", T2)]                         # 別張卡的紀錄不受影響
    assert session.scalars(select(ProbeCardValue)).all() == []

    removed = service.delete_card(session, cards["PC-02"])                      # 還裝在機台上的卡：機台變成沒有卡
    assert removed == {"card_no": "PC-02", "tool_id": "T02", "moves": 1}
    assert where(session) == {"T01": "", "T02": ""} and session.scalars(select(ProbeCardLog)).all() == []
    service.delete_card(session, cards["PC-10"])                                # 從沒用過的
    assert session.scalars(select(ProbeCard)).all() == []
    with pytest.raises(ValidationError, match="找不到這張探針卡"):
        service.delete_card(session, cards["PC-10"])
    service.create_card(session, card_no="PC-01")                               # 刪掉之後卡號可以重新使用


def test_search_cards(session, cards):
    model = service.save_field(session, None, "型號")
    service.update_card(session, cards["PC-02"], card_no="PC-02", note="送修中", values={model.id: "V93K"})
    assert [r["card_no"] for r in service.card_rows(session, keyword="v93k")] == ["PC-02"]
    assert [r["card_no"] for r in service.card_rows(session, keyword="送修")] == ["PC-02"]
    assert [r["card_no"] for r in service.card_rows(session, keyword="pc-1")] == ["PC-10"]


# ---------------------------------------------------------------- 換卡紀錄

def test_history_of_a_tool_and_of_a_card(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T02", cards["PC-02"], changed_at=T2, now=NOW)
    service.mount(session, "T02", cards["PC-01"], changed_at=T3, now=NOW)       # PC-01 換到 T02，擠掉 PC-02
    assert moves(session, card_id=cards["PC-02"]) == [("PC-02", "T02", "", T3), ("PC-02", "", "T02", T2)]
    assert [m[0] for m in moves(session, tool_id="T01")] == ["PC-01", "PC-01"]
    assert len(moves(session, tool_id="T02")) == 3 and len(moves(session)) == 4
    last = [row["is_last"] for row in service.history(session, card_id=cards["PC-01"])]
    assert last == [True, False]                                                # 只有最新那筆可以復原


def test_edit_a_record_within_its_neighbours(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)
    middle = service.unmount(session, cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T02", cards["PC-01"], changed_at=T3, now=NOW)
    service.edit_log(session, middle.id, changed_at="2026-12-11T05:00:00Z", note="補記", now=NOW)
    assert (middle.changed_at, middle.note) == ("2026-12-11T05:00:00Z", "補記")
    with pytest.raises(ValidationError, match="時間不可早於這張卡的前一筆紀錄"):
        service.edit_log(session, middle.id, changed_at="2026-12-09T00:00:00Z", now=NOW)
    with pytest.raises(ValidationError, match="時間不可晚於這張卡的後一筆紀錄"):
        service.edit_log(session, middle.id, changed_at="2026-12-13T00:00:00Z", now=NOW)
    last = service.history(session, card_id=cards["PC-01"])[0]
    with pytest.raises(ValidationError, match="時間不可晚於現在"):
        service.edit_log(session, last["id"], changed_at="2026-12-16T00:00:00Z", now=NOW)
    with pytest.raises(ValidationError, match="找不到這筆換卡紀錄"):
        service.edit_log(session, 999, changed_at=T2, now=NOW)


def test_undo_the_last_move(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T02", cards["PC-01"], changed_at=T3, now=NOW)
    assert service.undo_last(session, cards["PC-01"]) == "T01"                  # 回到 T01
    assert where(session) == {"T01": "PC-01", "T02": ""} and len(moves(session)) == 1
    assert service.undo_last(session, cards["PC-01"]) is None                   # 再復原一次：回到閒置
    assert service.idle_card_numbers(session) == ["PC-01", "PC-02", "PC-10"]
    assert session.scalars(select(ProbeCardLog)).all() == []
    with pytest.raises(ValidationError, match="沒有換卡紀錄可以復原"):
        service.undo_last(session, cards["PC-01"])


def test_undo_is_refused_when_the_old_tool_is_taken(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T2, now=NOW)
    service.unmount(session, cards["PC-01"], changed_at=T3, now=NOW)
    service.mount(session, "T01", cards["PC-02"], changed_at=T3, now=NOW)
    with pytest.raises(ValidationError, match="T01 現在裝著 PC-02，請先卸下它才能復原"):
        service.undo_last(session, cards["PC-01"])
    assert where(session)["T01"] == "PC-02"


def test_tools_are_listed_in_natural_order(session, cards):
    for tool in ("Tool10", "Tool2", "Tool1"):
        core.add_tool(session, tool)
    assert [row["tool_id"] for row in service.tool_rows(session)] == ["T01", "T02", "Tool1", "Tool2", "Tool10"]


# ---------------------------------------------------------------- 刪除任何一筆換卡紀錄

def chain(session, card_id):
    """這張卡的紀錄，由舊到新：[(從, 到)]。"""
    return [(row["from_tool_id"], row["to_tool_id"]) for row in reversed(service.history(session, card_id=card_id))]


def test_deleting_the_latest_record_puts_the_card_back(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)
    last = service.mount(session, "T02", cards["PC-01"], changed_at=T2, now=NOW)
    result = service.delete_log(session, last.id)
    assert result == {"card_no": "PC-01", "tool_id": "T01", "removed": 1}
    assert where(session) == {"T01": "PC-01", "T02": ""} and chain(session, cards["PC-01"]) == [("", "T01")]
    only = service.history(session, card_id=cards["PC-01"])[0]
    service.delete_log(session, only["id"])                                     # 連第一筆也刪：回到閒置
    assert service.idle_card_numbers(session) == ["PC-01", "PC-02", "PC-10"]
    assert chain(session, cards["PC-01"]) == []


def test_deleting_a_middle_record_joins_the_rest(session, cards):
    core.add_tool(session, "T03")
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)       # 閒置 → T01
    middle = service.mount(session, "T02", cards["PC-01"], changed_at=T2, now=NOW)   # T01 → T02
    service.mount(session, "T03", cards["PC-01"], changed_at=T3, now=NOW)       # T02 → T03
    result = service.delete_log(session, middle.id)
    assert result == {"card_no": "PC-01", "tool_id": "T03", "removed": 1}
    assert chain(session, cards["PC-01"]) == [("", "T01"), ("T01", "T03")]      # 後面那筆改成從 T01 接過來
    assert where(session)["T03"] == "PC-01"                                     # 現在的位置不變


def test_deleting_the_first_record_keeps_the_card_where_it_is(session, cards):
    first = service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)
    service.mount(session, "T02", cards["PC-01"], changed_at=T2, now=NOW)
    service.delete_log(session, first.id)
    assert chain(session, cards["PC-01"]) == [("", "T02")] and where(session) == {"T01": "", "T02": "PC-01"}


def test_a_move_that_becomes_no_move_is_dropped_too(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)       # 閒置 → T01
    off = service.unmount(session, cards["PC-01"], changed_at=T2, now=NOW)      # T01 → 閒置
    service.mount(session, "T01", cards["PC-01"], changed_at=T3, now=NOW)       # 閒置 → T01
    result = service.delete_log(session, off.id)                                # 刪掉「卸下」：等於從沒離開過 T01
    assert result == {"card_no": "PC-01", "tool_id": "T01", "removed": 2}
    assert chain(session, cards["PC-01"]) == [("", "T01")] and where(session)["T01"] == "PC-01"
    assert service.history(session, card_id=cards["PC-01"])[0]["changed_at"] == T1


def test_delete_is_refused_when_the_card_would_land_on_a_busy_tool(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)
    off = service.unmount(session, cards["PC-01"], changed_at=T2, now=NOW)
    service.mount(session, "T01", cards["PC-02"], changed_at=T3, now=NOW)       # T01 後來裝了別張
    session.commit()
    with pytest.raises(ValidationError, match="刪除後 PC-01 應該回到 T01，但 T01 現在裝著 PC-02，請先卸下它"):
        service.delete_log(session, off.id)
    session.rollback()
    assert chain(session, cards["PC-01"]) == [("", "T01"), ("T01", "")] and where(session)["T01"] == "PC-02"
    with pytest.raises(ValidationError, match="找不到這筆換卡紀錄"):
        service.delete_log(session, 999)


def test_deleting_one_cards_record_leaves_other_cards_alone(session, cards):
    service.mount(session, "T01", cards["PC-01"], changed_at=T1, now=NOW)
    service.mount(session, "T01", cards["PC-02"], changed_at=T2, now=NOW)       # PC-01 被換下來
    session.commit()
    swapped_out = service.history(session, card_id=cards["PC-01"])[0]
    with pytest.raises(ValidationError, match="T01 現在裝著 PC-02"):             # PC-01 想回 T01，但 T01 有 PC-02
        service.delete_log(session, swapped_out["id"])
    session.rollback()
    mounted = service.history(session, card_id=cards["PC-02"])[0]
    service.delete_log(session, mounted["id"])                                  # 刪掉 PC-02 的裝上：T01 空出來
    assert where(session)["T01"] == "" and chain(session, cards["PC-01"]) == [("", "T01"), ("T01", "")]
    service.delete_log(session, swapped_out["id"])                              # 這時 PC-01 就能回去了
    assert where(session)["T01"] == "PC-01" and chain(session, cards["PC-01"]) == [("", "T01")]
