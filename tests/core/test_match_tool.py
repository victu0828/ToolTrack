"""機台欄位只打號碼就能帶出機台：比對規則，以及畫面上的機台輸入欄。"""

import pytest

from tooltrack.core import qt_helpers as qh
from tooltrack.core.errors import ValidationError
from tooltrack.core.services import match_tool

TOOLS = ["PRB-01", "PRB-02", "PRB-03", "PRB-12", "CP-03B", "T7", "ETCH2-A"]


@pytest.mark.parametrize("text, expected", [
    ("1", "PRB-01"), ("01", "PRB-01"), ("001", "PRB-01"),      # 只打號碼，前面的 0 不影響
    ("12", "PRB-12"), ("7", "T7"),
    ("2", None),                                               # PRB-02 與 ETCH2-A 最後一組數字都是 2
    ("prb-03", "PRB-03"), ("PRB-03", "PRB-03"),                # 完整編號，不分大小寫
    ("t7", "T7"), ("t", "T7"),                                 # 開頭符合而且只有一台
    ("etch", "ETCH2-A"), ("cp", "CP-03B"), ("03b", "CP-03B"),  # 開頭或中間的一段
    ("  12  ", "PRB-12"),
])
def test_matching(text, expected):
    if expected is None:
        with pytest.raises(ValidationError):
            match_tool(TOOLS, text)
    else:
        assert match_tool(TOOLS, text) == expected


def test_blank_means_no_tool():
    assert match_tool(TOOLS, "") is None and match_tool(TOOLS, "   ") is None and match_tool(TOOLS, None) is None


def test_ambiguous_number_lists_the_candidates():
    with pytest.raises(ValidationError) as caught:
        match_tool(TOOLS, "3")                                 # PRB-03 與 CP-03B
    assert "CP-03B、PRB-03" in str(caught.value) and "3" in str(caught.value)
    with pytest.raises(ValidationError, match="PRB-01、PRB-02、PRB-03、PRB-12"):
        match_tool(TOOLS, "prb")


def test_unknown_tool_is_reported_not_guessed():
    with pytest.raises(ValidationError, match="找不到機台：99"):
        match_tool(TOOLS, "99")
    with pytest.raises(ValidationError, match="找不到機台：XYZ"):
        match_tool(TOOLS, "XYZ")
    with pytest.raises(ValidationError):
        match_tool([], "1")


def test_exact_id_wins_over_number_matching():
    assert match_tool(["3", "PRB-03"], "3") == "3"
    assert match_tool(["PRB-1", "PRB-10", "PRB-100"], "10") == "PRB-10"       # 不會把 100 也算進來
    assert match_tool(["PRB-1", "PRB-10"], "prb-1") == "PRB-1"


# ---------------------------------------------------------------- 機台輸入欄

@pytest.fixture
def picker(qtbot):
    widget = qh.ToolPicker()
    qtbot.addWidget(widget)
    widget.set_tools(["PRB-01", "PRB-02", "T7"])
    return widget


def test_picker_starts_blank(picker):
    assert picker.currentText() == "" and picker.value() is None
    assert [picker.itemText(i) for i in range(picker.count())] == ["PRB-01", "PRB-02", "T7"]


def test_picker_turns_a_number_into_the_tool(picker):
    picker.setEditText("2")
    assert picker.value() == "PRB-02"
    picker.tidy()                                             # 離開欄位時換成完整編號
    assert picker.currentText() == "PRB-02" and picker.currentData() == "PRB-02"


def test_picker_keeps_what_was_typed_when_it_does_not_match(picker):
    picker.setEditText("9")
    picker.tidy()
    assert picker.currentText() == "9"
    with pytest.raises(ValidationError, match="找不到機台：9"):
        picker.value()


def test_picker_choose_from_list_and_preset(picker):
    picker.setCurrentIndex(2)
    assert picker.value() == "T7"
    picker.set_value("PRB-01")
    assert picker.value() == "PRB-01"
    picker.set_value(None)
    assert picker.currentText() == "" and picker.value() is None


def test_picker_keeps_typing_when_the_tool_list_is_reloaded(picker):
    picker.setEditText("7")
    picker.set_tools(["PRB-01", "PRB-02", "T7", "T8"])
    assert picker.currentText() == "7" and picker.value() == "T7"
    picker.set_value("T8")
    picker.set_tools(["PRB-01", "T8"])
    assert picker.value() == "T8"
