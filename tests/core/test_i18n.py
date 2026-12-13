"""中英文：每一句介面文字都要有英文，而且格式參數要一致。"""

import ast
import re
from pathlib import Path

from tooltrack.core import i18n
from tooltrack.core.i18n_en import EN

SRC = Path(__file__).resolve().parents[2] / "src" / "tooltrack"


def _tr_calls():
    """掃過所有原始碼，找出 tr(...) 的每個呼叫。"""
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr":
                yield path, node


def test_tr_is_only_called_with_literal_text():
    bad = [f"{path.name}:{node.lineno}" for path, node in _tr_calls()
           if not (node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str))]
    assert bad == []


def test_every_text_has_an_english_translation():
    texts = {node.args[0].value for _path, node in _tr_calls()}
    assert len(texts) > 200
    assert sorted(texts - set(EN)) == []


def test_no_unused_or_duplicated_translations():
    texts = {node.args[0].value for _path, node in _tr_calls()}
    assert sorted(set(EN) - texts) == []
    tree = ast.parse((SRC / "core" / "i18n_en.py").read_text(encoding="utf-8"))
    table = next(node.value for node in ast.walk(tree) if isinstance(node, ast.AnnAssign))
    keys = [key.value for key in table.keys]
    assert sorted(k for k in set(keys) if keys.count(k) > 1) == []


def test_placeholders_match_in_both_languages():
    pattern = re.compile(r"\{(\w*)\}")
    for chinese, english in EN.items():
        assert sorted(pattern.findall(chinese)) == sorted(pattern.findall(english)), chinese


def test_switching_language():
    assert i18n.tr("設定") == "設定"
    i18n.set_language("en")
    assert i18n.tr("設定") == "Settings"
    assert i18n.tr("沒有翻譯的文字") == "沒有翻譯的文字"
    i18n.set_language("xx")                            # 不認得的語言退回中文
    assert i18n.get_language() == "zh"


def test_english_ui_has_no_chinese_left(qtbot, cfg, Session, seeded):
    """英文模式下，主視窗上固定的介面文字不應再出現中文。"""
    from PySide6.QtWidgets import (
        QAbstractButton, QComboBox, QGroupBox, QLabel, QTableWidget, QTabWidget, QTreeWidget,
    )

    from tooltrack.app.main_window import MainWindow

    i18n.set_language("en")
    window = MainWindow(cfg, Session, "0004")
    qtbot.addWidget(window)
    texts = [window.windowTitle()]
    for widget in window.findChildren(QAbstractButton) + window.findChildren(QLabel):
        texts.append(widget.text())
    for box in window.findChildren(QGroupBox):
        texts.append(box.title())
    for tabs in window.findChildren(QTabWidget) + [window.tabs]:
        texts += [tabs.tabText(i) for i in range(tabs.count())]
    for table in window.findChildren(QTableWidget):
        texts += [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    for combo in window.findChildren(QComboBox):
        texts += [combo.itemText(i) for i in range(combo.count())]
    trees = window.findChildren(QTreeWidget)
    assert len(trees) == 3                              # Issues、SAT、Events 的清單
    for tree in trees:
        texts += [tree.headerItem().text(c) for c in range(tree.columnCount())]
    texts += [action.text() for action in window.menuBar().actions()]
    # 預設的事件類型是使用者可以改名的資料，不是介面文字，不會跟著語言切換
    data_names = {"量產準備", "其他"}
    chinese = [t for t in texts if re.search(r"[一-鿿]", t) and t not in data_names]
    assert chinese == []
