"""發版小工具：把目前的內容存成一個 git 版本，並貼上版本標籤（例如 v0.5.2）。

版本號只看 src/tooltrack/version.py，這支程式不會自己改版本號。用法：

    python release.py              跑測試 → commit → 貼標籤
    python release.py --push       同上，最後推到遠端（origin）
    python release.py --skip-tests 不跑測試

發版前要先做兩件事：改 version.py 的版本號、在 CHANGELOG.md 寫這一版的變更。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parent
VERSION_FILE = Path("src") / "tooltrack" / "version.py"
CHANGELOG = "CHANGELOG.md"


class ReleaseError(Exception):
    """不能發版的原因，訊息直接給使用者看。"""


def read_version(root: Path) -> str:
    text = (root / VERSION_FILE).read_text(encoding="utf-8")
    found = re.search(r'^__version__\s*=\s*"(\d+\.\d+\.\d+)"', text, flags=re.M)
    if not found:
        raise ReleaseError(f"在 {VERSION_FILE} 找不到版本號（格式要像 0.5.2）")
    return found.group(1)


def changelog_section(root: Path, version: str) -> str:
    """CHANGELOG.md 裡這一版的那一段（不含標題），沒有就報錯。"""
    lines = (root / CHANGELOG).read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines)
                  if re.match(rf"^##\s+{re.escape(version)}(?!\d|\.\d)", line)), None)
    if start is None:
        raise ReleaseError(f"{CHANGELOG} 還沒有 {version} 這一版的說明，請先補上「## {version}」這一段")
    stop = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:stop]).strip()


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
    except FileNotFoundError as exc:
        raise ReleaseError("找不到 git，請先安裝 Git for Windows（https://git-scm.com）") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ReleaseError(f"git {' '.join(args)} 失敗：\n{detail}")
    return result


def release(root: Path = ROOT, *, run_tests: bool = True, push: bool = False,
            say=print) -> str:  # noqa: ANN001
    """做一次發版，回傳標籤名稱。任何一步不對就丟出 ReleaseError，不會做到一半。"""
    version = read_version(root)
    tag = f"v{version}"
    notes = changelog_section(root, version)

    if git(root, "rev-parse", "--is-inside-work-tree", check=False).returncode != 0:
        raise ReleaseError("這個資料夾還不是 git 倉庫，請先在這裡執行一次：git init")
    if git(root, "tag", "--list", tag).stdout.strip():
        raise ReleaseError(f"標籤 {tag} 已經存在。要發新版，請先改 {VERSION_FILE} 的版本號，"
                           f"並在 {CHANGELOG} 補上那一版的說明")

    if run_tests:
        say("[release] 跑測試…")
        if subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=root).returncode != 0:
            raise ReleaseError("測試沒有全部通過，先修好再發版（確定要略過可加 --skip-tests）")

    git(root, "add", "-A")
    if git(root, "diff", "--cached", "--quiet", check=False).returncode != 0:
        with tempfile.TemporaryDirectory() as folder:           # 用檔案傳說明，中文不會變亂碼
            message = Path(folder) / "message.txt"
            message.write_text(f"ToolTrack {tag}\n\n{notes}\n", encoding="utf-8")
            git(root, "commit", "-F", str(message))
        say(f"[release] 已存成一個版本（commit）：ToolTrack {tag}")
    else:
        if git(root, "rev-parse", "--verify", "HEAD", check=False).returncode != 0:
            raise ReleaseError("資料夾裡沒有任何檔案可以存")
        say("[release] 沒有新的變更，直接在目前的版本貼標籤")
    git(root, "tag", "-a", tag, "-m", f"ToolTrack {tag}")
    say(f"[release] 已貼上標籤 {tag}")

    if push:
        if not git(root, "remote").stdout.split():
            raise ReleaseError(f"標籤 {tag} 已經建立，但還沒有設定遠端，所以沒有推送。"
                               "請先執行：git remote add origin <倉庫網址>，再執行：git push -u origin HEAD --follow-tags")
        git(root, "push", "-u", "origin", "HEAD", "--follow-tags")
        say("[release] 已推送到 origin")
    else:
        say("[release] 還沒有推到遠端。要推送請執行：git push -u origin HEAD --follow-tags")
    return tag


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):                     # 主控台編碼不支援的字不要讓程式中斷
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="把目前的內容存成一個 git 版本並貼上版本標籤")
    parser.add_argument("--push", action="store_true", help="完成後推送到遠端 origin")
    parser.add_argument("--skip-tests", action="store_true", help="不跑測試")
    options = parser.parse_args(argv)
    try:
        release(ROOT, run_tests=not options.skip_tests, push=options.push)
    except ReleaseError as exc:
        print(f"[release] 沒有發版：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
