import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

import tooltrack.all_models  # noqa: F401  讓跨模組外鍵互相找得到
from tooltrack.core import services as core
from tooltrack.core.config import AppConfig
from tooltrack.core.db import make_engine, make_session_factory
from tooltrack.core.i18n import set_language
from tooltrack.core.startup import prepare_database

FAB, FABLESS, ATE, VENDOR = 1, 2, 3, 4            # 預設類型的 id
R_PARTS, R_FAB, R_FABLESS, R_ATE, R_VENDOR, R_OTHER = 1, 2, 3, 4, 5, 6   # 預設 Pending 原因的 id


@pytest.fixture(autouse=True)
def _chinese():
    set_language("zh")
    yield
    set_language("zh")


@pytest.fixture(autouse=True)
def _steady_clock(monkeypatch):
    """同一個測試裡，程式看到的「現在」固定不動。

    清單預設依最後更動時間排，接連建立的幾筆資料如果剛好跨過整秒，先後就會跟平常不一樣，
    測試會偶爾失敗。把時間固定在測試開始的那一刻，結果才每次都相同。
    """
    from tooltrack.core import timeutil

    fixed = timeutil.now_iso()
    monkeypatch.setattr(timeutil, "now_iso", lambda: fixed)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "data" / "ToolTrack.db"


@pytest.fixture
def backup_dir(tmp_path):
    return tmp_path / "data" / "backups"


@pytest.fixture
def engine(db_path, backup_dir):
    prepare_database(db_path, backup_dir)
    engine = make_engine(db_path)
    yield engine
    engine.dispose()


@pytest.fixture
def Session(engine):
    return make_session_factory(engine)


@pytest.fixture
def session(Session):
    with Session() as s:
        yield s


@pytest.fixture
def seeded(session):
    """兩台機台、三個往來對象、一棵小分類樹。"""
    fab_a = core.save_party(session, None, "Fab A", FAB, "TW")
    fabless_a = core.save_party(session, None, "Fabless A", FABLESS, "TW")
    ate_vendor_a = core.save_party(session, None, "ATE Vendor A", ATE, "JP")
    core.add_tool(session, "T01", "第一台", fab_a.id)
    core.add_tool(session, "T02")
    vacuum = core.add_category(session, "Vacuum")
    pump = core.add_category(session, "Pump", vacuum.id)
    leaf = core.add_category(session, "Dry pump overload", pump.id)
    motion = core.add_category(session, "Motion")
    session.commit()
    return {"fab_a": fab_a.id, "fabless_a": fabless_a.id, "ate_vendor_a": ate_vendor_a.id,
            "vacuum": vacuum.id, "pump": pump.id, "leaf": leaf.id, "motion": motion.id}


@pytest.fixture
def cfg(tmp_path, db_path):
    return AppConfig(home=tmp_path / "home", db_path=str(db_path))


@pytest.fixture
def dialogs(monkeypatch):
    """畫面測試不能真的跳出對話框：改成記錄訊息，確認一律回答「是」。"""
    from tooltrack.core import qt_helpers as qh

    seen = {"info": [], "warn": [], "error": []}
    monkeypatch.setattr(qh, "info", lambda parent, text: seen["info"].append(text))
    monkeypatch.setattr(qh, "warn", lambda parent, text: seen["warn"].append(text))
    monkeypatch.setattr(qh, "error", lambda parent, text: seen["error"].append(text))
    monkeypatch.setattr(qh, "confirm", lambda parent, text: True)
    return seen
