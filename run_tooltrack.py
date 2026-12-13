"""啟動程式用的小檔案（PyInstaller 打包時的進入點，也可以直接執行）。"""

import sys
from pathlib import Path

# 直接從原始碼資料夾執行時，讓 Python 找得到 src 底下的套件
_src = Path(__file__).resolve().parent / "src"
if _src.is_dir() and str(_src) not in sys.path:
    sys.path.insert(0, str(_src))

from tooltrack.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
