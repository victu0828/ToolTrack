# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包設定（onedir：產生一個資料夾，啟動較快，也較不容易被防毒誤判）
#
# 使用方式：在 Windows 上雙擊 build_exe.bat，或執行
#     pyinstaller --noconfirm --clean tooltrack.spec
# 成品在 dist\ToolTrack\ToolTrack.exe，整個 dist\ToolTrack 資料夾一起複製才能用。

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH)
APP_NAME = "ToolTrack"

# 版本號只讀 src/tooltrack/version.py，這裡不另外寫
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"',
                    (ROOT / "src" / "tooltrack" / "version.py").read_text(encoding="utf-8")).group(1)

datas = [
    # migration 檔是由 Alembic 在執行時依路徑載入的，必須當成資料檔一起帶走
    (str(ROOT / "src" / "tooltrack" / "core" / "migrations"), "tooltrack/core/migrations"),
]
datas += collect_data_files("tzdata")          # Windows 沒有內建時區資料庫

hiddenimports = ["sqlalchemy.dialects.sqlite", "tzdata", "logging.config"]
hiddenimports += collect_submodules("alembic")

a = Analysis(
    [str(ROOT / "run_tooltrack.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # 用不到的大型套件：就算這台電腦剛好有裝，也不要包進去
    excludes=["tkinter", "pytest", "pytestqt", "PyInstaller", "numpy", "pandas", "PIL", "lxml",
              "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    strip=False,
    upx=False,                 # 不壓縮：壓縮過的 exe 比較容易被防毒軟體誤判
    console=False,             # 視窗程式，不顯示黑色命令列視窗
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

print(f"Building {APP_NAME} {VERSION}")
