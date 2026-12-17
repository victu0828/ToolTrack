"""主視窗：把 Issues / Runs / SAT / Events / Actions 六個模組的分頁組在一起。

模組彼此不互相匯入。Run 貨與 SAT 需要開 issue 時，
透過這裡交給它們的 issue_api（也就是 Issues 分頁）去做。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QMainWindow, QTabWidget, QWidget

from ..actions.ui.tab import ActionsTab
from ..core import qt_helpers as qh
from ..core import transfer
from ..core.backup import backup_database
from ..core.db import session_scope
from ..core.errors import ValidationError
from ..core import timeutil
from ..core.config import AppConfig, save_config
from ..core.export import stamped_name
from ..core.i18n import tr
from ..events.ui.tab import EventsTab
from ..issues.ui.tab import IssuesTab
from ..runs.ui.tab import RunsTab
from ..sat.ui.tab import SatTab
from ..version import APP_NAME, __version__
from . import report
from ..probecards.ui.tab import ProbeCardTab
from .report_dialog import ReportDialog
from .settings import SettingsDialog


class MainWindow(QMainWindow):
    def __init__(self, cfg: AppConfig, Session, schema_revision: str = "",  # noqa: ANN001
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.cfg, self.Session, self.schema_revision = cfg, Session, schema_revision
        self.setWindowTitle(f"{APP_NAME} v{__version__}")

        self.issues_tab = IssuesTab(cfg, Session)
        self.runs_tab = RunsTab(cfg, Session, issue_api=self.issues_tab)
        self.sat_tab = SatTab(cfg, Session, issue_api=self.issues_tab)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.issues_tab, tr("Issues 問題紀錄"))
        self.tabs.addTab(self.runs_tab, tr("Runs 量產追蹤"))
        self.tabs.addTab(self.sat_tab, tr("SAT 測試"))
        self.events_tab = EventsTab(cfg, Session)
        self.tabs.addTab(self.events_tab, tr("Events 事件"))
        self.actions_tab = ActionsTab(cfg, Session)
        self.tabs.addTab(self.actions_tab, tr("Actions 待辦"))
        self.probe_tab = ProbeCardTab(cfg, Session)
        self.tabs.addTab(self.probe_tab, tr("Probe Card 探針卡"))
        self.tabs.currentChanged.connect(lambda _index: self.tabs.currentWidget().refresh())
        self.setCentralWidget(self.tabs)

        file_menu = self.menuBar().addMenu(tr("檔案(&F)"))
        self.backup_action = QAction(tr("立即備份"), self)
        self.settings_action = QAction(tr("設定"), self)
        self.quit_action = QAction(tr("結束程式"), self)
        self.export_data_action = QAction(tr("匯出資料（CSV）…"), self)
        self.import_data_action = QAction(tr("匯入資料（CSV）…"), self)
        file_menu.addAction(self.backup_action)
        file_menu.addAction(self.settings_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_data_action)
        file_menu.addAction(self.import_data_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)
        report_menu = self.menuBar().addMenu(tr("報告(&R)"))
        self.daily_action = QAction(tr("匯出日報…"), self)
        self.weekly_action = QAction(tr("匯出週報…"), self)
        report_menu.addAction(self.daily_action)
        report_menu.addAction(self.weekly_action)
        help_menu = self.menuBar().addMenu(tr("說明(&H)"))
        self.about_action = QAction(tr("關於"), self)
        help_menu.addAction(self.about_action)
        self.backup_action.triggered.connect(self.backup_now)
        self.settings_action.triggered.connect(self.open_settings)
        self.quit_action.triggered.connect(self.close)
        self.about_action.triggered.connect(self.show_about)
        self.export_data_action.triggered.connect(self.export_data)
        self.import_data_action.triggered.connect(self.import_data)
        self.daily_action.triggered.connect(lambda: self.export_report(report.DAILY))
        self.weekly_action.triggered.connect(lambda: self.export_report(report.WEEKLY))

        self.status_label = QLabel()
        self.statusBar().addPermanentWidget(self.status_label, 1)
        self._update_status()

        # 視窗可自由縮放；大小與位置下次開啟時還原
        self.setMinimumSize(640, 420)
        self.resize(1360, 820)
        if cfg.window_geometry:
            self.restoreGeometry(QByteArray.fromHex(cfg.window_geometry.encode("ascii")))

    def _update_status(self) -> None:
        self.status_label.setText(tr("資料庫：{path}　　時區：{tz}").format(
            path=self.cfg.resolved_db_path(), tz=self.cfg.timezone))

    def about_text(self) -> str:
        return "\n".join([
            f"{APP_NAME} v{__version__}",
            tr("機台問題與量產追蹤系統"),
            "",
            tr("資料庫結構版本：{rev}").format(rev=self.schema_revision),
            tr("資料庫：{path}").format(path=self.cfg.resolved_db_path()),
            tr("備份資料夾：{path}").format(path=self.cfg.resolved_backup_dir()),
            tr("設定與記錄檔：{path}").format(path=self.cfg.home),
        ])

    def show_about(self) -> None:
        qh.info(self, self.about_text())

    def backup_now(self) -> None:
        try:
            path = backup_database(self.cfg.resolved_db_path(), self.cfg.resolved_backup_dir(), "manual")
        except Exception as exc:  # noqa: BLE001
            qh.error(self, tr("備份失敗：{detail}").format(detail=exc))
            return
        qh.info(self, tr("已備份到：{path}").format(path=path))

    # ------------------------------------------------------------ 日報與週報

    def export_report(self, kind: str) -> Optional[str]:
        """問選項與存檔位置，匯出日報或週報。回傳檔案路徑；取消回傳 None。"""
        dialog = ReportDialog(self.cfg, kind, self)
        if not qh.run_dialog(dialog):
            return None
        options = dialog.options()
        self.cfg.report_options[options.kind] = options.to_dict()      # 日報、週報各自記住勾選
        try:
            save_config(self.cfg)
        except OSError:
            pass
        path = qh.ask_save_file(self, tr("匯出報告"), report.default_filename(options), "Excel (*.xlsx)")
        if not path:
            return None
        try:
            with session_scope(self.Session) as s:
                data = report.build_report(s, options, self.cfg.timezone, self.cfg.stale_days)
            report.write_report(path, data)
        except OSError as exc:
            qh.error(self, tr("無法寫入檔案：{detail}").format(detail=exc))
            return None
        qh.info(self, tr("已匯出：{path}").format(path=path))
        return path

    # ------------------------------------------------------------ 資料轉移

    def export_data(self) -> Optional[str]:
        """把整個資料庫匯出成一個 CSV 檔，轉移到別台電腦用。"""
        name = stamped_name(f"{APP_NAME}_data.csv", timeutil.today_local(self.cfg.timezone))
        path = qh.ask_save_file(self, tr("匯出資料（CSV）"), name, "CSV (*.csv)")
        if not path:
            return None
        try:
            with session_scope(self.Session) as s:
                counts = transfer.export_csv(s, path, self.schema_revision, __version__)
        except OSError as exc:
            qh.error(self, tr("無法寫入檔案：{detail}").format(detail=exc))
            return None
        qh.info(self, tr("已匯出 {n} 筆資料到：\n{path}\n\n"
                         "在另一台電腦用相同版本的 {app}，從「檔案 → 匯入資料（CSV）」匯入。").format(
                             n=sum(counts.values()), path=path, app=APP_NAME))
        return path

    def import_data(self) -> bool:
        """從 CSV 檔匯入，取代目前的全部資料。匯入前先備份。"""
        path = qh.ask_open_file(self, tr("匯入資料（CSV）"), "CSV (*.csv)")
        if not path:
            return False
        if not qh.confirm(self, tr("匯入會用檔案的內容取代目前資料庫的全部資料。\n"
                                   "匯入前會先自動備份目前的資料庫。\n\n確定要匯入嗎？")):
            return False
        try:
            backup = backup_database(self.cfg.resolved_db_path(), self.cfg.resolved_backup_dir(), "pre-import")
        except Exception as exc:  # noqa: BLE001  備份不成功就不匯入
            qh.error(self, tr("備份失敗：{detail}").format(detail=exc))
            return False
        try:
            with session_scope(self.Session) as s:
                counts = transfer.import_csv(s, path, self.schema_revision)
        except ValidationError as exc:
            qh.warn(self, str(exc) + "\n\n" + tr("資料庫沒有被更動。"))
            return False
        except Exception as exc:  # noqa: BLE001
            qh.error(self, tr("匯入失敗，資料庫沒有被更動：{detail}").format(detail=exc))
            return False
        for index in range(self.tabs.count()):
            self.tabs.widget(index).refresh()
        qh.info(self, tr("已匯入 {n} 筆資料。\n匯入前的備份：{path}").format(n=sum(counts.values()), path=backup))
        return True

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.cfg, self.Session, self)
        qh.run_dialog(dialog)
        self._update_status()
        self.tabs.currentWidget().refresh()

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802
        self.cfg.window_geometry = bytes(self.saveGeometry().toHex()).decode("ascii")
        try:
            save_config(self.cfg)
        except OSError:
            pass
        super().closeEvent(event)
