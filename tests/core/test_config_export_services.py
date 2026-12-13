import csv
import re

import pytest
from openpyxl import load_workbook

from tooltrack.core import services as core
from tooltrack.core.config import AppConfig, load_config, save_config
from tooltrack.core.errors import ValidationError
from tooltrack.core.export import HEADER_FILL, stamped_name, text_width, write_table

from ..conftest import FAB


# ---------------------------------------------------------------- 設定檔

def test_config_defaults(tmp_path):
    cfg = load_config(tmp_path)
    assert (cfg.timezone, cfg.language, cfg.stale_days, cfg.backup_keep) == ("Asia/Taipei", "zh", 7, 10)
    assert cfg.resolved_db_path() == tmp_path / "ToolTrack.db"
    assert cfg.resolved_backup_dir() == tmp_path / "backups"


def test_config_roundtrip(tmp_path):
    cfg = AppConfig(home=tmp_path, timezone="Asia/Tokyo", language="en", stale_days=3,
                    db_path=str(tmp_path / "x" / "my.db"))
    save_config(cfg)
    loaded = load_config(tmp_path)
    assert loaded == cfg
    assert loaded.resolved_backup_dir() == tmp_path / "x" / "backups"


def test_column_widths_roundtrip(tmp_path):
    cfg = AppConfig(home=tmp_path)
    cfg.column_widths["runs.list"] = [50, 120, 80]
    save_config(cfg)
    assert load_config(tmp_path).column_widths == {"runs.list": [50, 120, 80]}
    assert AppConfig(home=tmp_path).column_widths == {}       # 每份設定各自獨立


def test_broken_config_falls_back_to_defaults(tmp_path):
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    assert load_config(tmp_path).timezone == "Asia/Taipei"
    (tmp_path / "config.json").write_text('{"stale_days": "many", "language": "en"}', encoding="utf-8")
    cfg = load_config(tmp_path)
    assert (cfg.stale_days, cfg.language) == (7, "en")


# ---------------------------------------------------------------- 匯出

def test_export_csv(tmp_path):
    path = write_table(tmp_path / "out.csv", ["機台", "時數"], [["T01", 1.5], ["T02", 2]])
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert list(csv.reader(handle)) == [["機台", "時數"], ["T01", "1.5"], ["T02", "2"]]


def test_export_xlsx(tmp_path):
    path = write_table(tmp_path / "out.xlsx", ["機台", "時數"], [["T01", 1.5]])
    sheet = load_workbook(path).active
    assert [[c.value for c in row] for row in sheet.iter_rows()] == [["機台", "時數"], ["T01", 1.5]]


def test_report_options_roundtrip(tmp_path):
    cfg = AppConfig(home=tmp_path)
    cfg.report_options["daily"] = {"runs": False, "log": True}
    save_config(cfg)
    assert load_config(tmp_path).report_options == {"daily": {"runs": False, "log": True}}
    assert AppConfig(home=tmp_path).report_options == {}


def test_xlsx_is_laid_out_neatly(tmp_path):
    long_text = "很長的說明" * 20
    rows = [["T01", 1.5, "短", "第一行\n第二行"], ["PRB-0000000002", 12, long_text, ""]]
    path = write_table(tmp_path / "out.xlsx", ["機台", "時數", "說明", "備註"], rows)
    sheet = load_workbook(path).active
    header = sheet["A1"]
    assert header.font.bold and header.font.color.rgb.endswith("FFFFFF")
    assert header.fill.start_color.rgb.endswith(HEADER_FILL) and header.alignment.horizontal == "center"
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:D3"
    assert sheet["A2"].border.left.style == "thin" and sheet["D3"].border.bottom.style == "thin"
    assert sheet["B2"].alignment.horizontal == "right" and sheet["A2"].alignment.horizontal is None
    widths = [sheet.column_dimensions[letter].width for letter in "ABCD"]
    assert widths[0] >= text_width("PRB-0000000002")                     # 欄寬依內容調整
    assert widths[2] == 62 and sheet["C3"].alignment.wrap_text            # 太長的欄有上限，並自動換行
    assert sheet["D2"].alignment.wrap_text and not sheet["A2"].alignment.wrap_text
    assert [cell.value for cell in sheet[3]] == ["PRB-0000000002", 12, long_text, None]


def test_text_width_counts_chinese_as_two():
    assert (text_width("abc"), text_width("機台"), text_width("機台 T1"), text_width(None)) == (3, 4, 7, 0)
    assert text_width("短\n比較長的一行") == 12 and text_width(12.5) == 4


def test_stamped_name_adds_iso_week_and_date():
    assert stamped_name("issues.xlsx", "2026-12-11") == "issues_2026-W50_2026-12-11.xlsx"
    assert stamped_name("ToolTrack_data.csv", "2027-01-01") == "ToolTrack_data_2026-W53_2027-01-01.csv"
    assert re.fullmatch(r"runs_\d{4}-W\d{2}_\d{4}-\d{2}-\d{2}\.xlsx", stamped_name("runs.xlsx"))


def test_list_exports_suggest_a_stamped_name(qtbot, monkeypatch):
    from tooltrack.core import qt_helpers as qh
    asked = []
    monkeypatch.setattr(qh, "ask_save_path", lambda parent, name: asked.append(name) or "")
    assert qh.export_rows(None, "issues.xlsx", ["a"], [[1]]) is None
    assert re.fullmatch(r"issues_\d{4}-W\d{2}_\d{4}-\d{2}-\d{2}\.xlsx", asked[0])


def test_export_rejects_other_formats(tmp_path):
    with pytest.raises(ValidationError):
        write_table(tmp_path / "out.txt", ["a"], [])


# ---------------------------------------------------------------- 共用資料

def test_tool_id_must_be_unique_and_filled(session):
    core.add_tool(session, " T01 ")
    assert [t.tool_id for t in core.list_tools(session)] == ["T01"]
    with pytest.raises(ValidationError):
        core.add_tool(session, "T01")
    with pytest.raises(ValidationError):
        core.add_tool(session, "  ")


def test_tool_in_use_cannot_be_deleted(session, seeded):
    from tooltrack.issues import service as issues

    issues.create_issue(session, tool_id="T01", description="x")
    with pytest.raises(ValidationError):
        core.delete_tool(session, "T01")
    core.delete_tool(session, "T02")
    assert [t.tool_id for t in core.list_tools(session)] == ["T01"]


def test_category_tree_paths_and_descendants(session, seeded):
    paths = core.category_paths(session)
    assert paths[seeded["leaf"]] == "Vacuum / Pump / Dry pump overload"
    assert paths[seeded["motion"]] == "Motion"
    assert core.descendant_ids(session, seeded["vacuum"]) == {seeded["vacuum"], seeded["pump"], seeded["leaf"]}


def test_category_with_children_cannot_be_deleted(session, seeded):
    with pytest.raises(ValidationError):
        core.delete_category(session, seeded["pump"])
    core.delete_category(session, seeded["leaf"])
    core.delete_category(session, seeded["pump"])
    core.rename_category(session, seeded["vacuum"], "真空")
    assert core.category_paths(session)[seeded["vacuum"]] == "真空"


def test_lookup_tables_can_be_added_renamed_and_disabled(session, seeded):
    new_type = core.save_party_type(session, None, "代理商", 50)
    core.save_party_type(session, new_type.id, "代理商 A", 50, is_active=False)
    assert "代理商 A" not in [t.name for t in core.list_party_types(session, active_only=True)]
    assert "代理商 A" in [t.name for t in core.list_party_types(session)]

    core.save_party(session, seeded["fab_a"], "Fab A", FAB, "TW", is_active=False)
    assert [p.name for p in core.list_parties(session, type_id=FAB, active_only=True)] == []

    reason = core.save_pending_reason(session, None, "等代理商", party_type_id=new_type.id, sort_order=55)
    assert reason.party_type_id == new_type.id
    with pytest.raises(ValidationError):
        core.save_pending_reason(session, None, " ")
    with pytest.raises(ValidationError):
        core.save_party(session, None, "無類型", None)
