"""發版小工具 release.py：版本號只看 version.py，檢查都過了才 commit 並貼標籤。"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_tool", ROOT / "release.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="這台電腦沒有 git")


def run(folder, *args):
    result = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write_version(folder, version, notes="- 新功能：中文說明"):
    (folder / "src" / "tooltrack").mkdir(parents=True, exist_ok=True)
    (folder / "src" / "tooltrack" / "version.py").write_text(
        f'APP_NAME = "ToolTrack"\n__version__ = "{version}"\n', encoding="utf-8")
    log = folder / "CHANGELOG.md"
    old = log.read_text(encoding="utf-8").split("\n", 2)[2] if log.exists() else ""
    log.write_text(f"# 變更紀錄\n\n## {version}（2026-12-14）\n\n{notes}\n\n{old}", encoding="utf-8")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """一個剛 git init 的小專案，版本 0.5.2。作者資訊用環境變數給，不動到電腦上的 git 設定。"""
    for name, value in {"GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.com",
                        "GIT_CONFIG_GLOBAL": str(tmp_path / "no-global-config"),
                        "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(name, value)
    folder = tmp_path / "ToolTrack"
    folder.mkdir()
    write_version(folder, "0.5.2")
    run(folder, "init", "-q", "-b", "main")
    return folder


def release(folder, **options):
    said = []
    options.setdefault("run_tests", False)
    tag = tool.release(folder, say=said.append, **options)
    return tag, "\n".join(said)


def test_reads_the_real_project():
    from tooltrack.version import __version__
    assert tool.read_version(ROOT) == __version__               # 版本號只有 version.py 一個來源
    assert tool.changelog_section(ROOT, __version__)            # 這一版在 CHANGELOG 有說明


def test_first_release_commits_everything_and_tags(project):
    tag, said = release(project)
    assert tag == "v0.5.2"
    assert run(project, "tag", "--list") == "v0.5.2"
    assert run(project, "status", "--porcelain") == ""          # 全部存進去了
    assert run(project, "log", "--format=%s") == "ToolTrack v0.5.2"
    assert "新功能：中文說明" in run(project, "log", "-1", "--format=%b")      # 說明取自 CHANGELOG，中文沒有變亂碼
    assert run(project, "describe", "--tags") == "v0.5.2"
    assert "已貼上標籤 v0.5.2" in said and "git push -u origin HEAD --follow-tags" in said


def test_same_version_cannot_be_released_twice(project):
    release(project)
    (project / "new.txt").write_text("x", encoding="utf-8")
    with pytest.raises(tool.ReleaseError, match="標籤 v0.5.2 已經存在"):
        release(project)
    assert run(project, "log", "--format=%s") == "ToolTrack v0.5.2"            # 沒有多出 commit
    assert "new.txt" in run(project, "status", "--porcelain")


def test_next_version_makes_a_second_commit_and_tag(project):
    release(project)
    write_version(project, "0.5.3", "- 修正一個問題")
    tag, _said = release(project)
    assert tag == "v0.5.3"
    assert run(project, "tag", "--list").split() == ["v0.5.2", "v0.5.3"]
    assert run(project, "log", "--format=%s").splitlines() == ["ToolTrack v0.5.3", "ToolTrack v0.5.2"]
    body = run(project, "log", "-1", "--format=%b")
    assert "修正一個問題" in body and "新功能" not in body                     # 只帶這一版的說明
    assert "__version__ = \"0.5.2\"" in run(project, "show", "v0.5.2:src/tooltrack/version.py")


def test_already_committed_work_is_just_tagged(project):
    run(project, "add", "-A")
    run(project, "commit", "-q", "-m", "自己先 commit 了")
    tag, said = release(project)
    assert tag == "v0.5.2" and "沒有新的變更" in said
    assert run(project, "log", "--format=%s") == "自己先 commit 了"


def test_changelog_must_describe_the_version(project):
    (project / "src" / "tooltrack" / "version.py").write_text('__version__ = "0.5.20"\n', encoding="utf-8")
    with pytest.raises(tool.ReleaseError, match="還沒有 0.5.20 這一版的說明"):
        release(project)                                        # 0.5.2 的段落不會被當成 0.5.20
    assert run(project, "tag", "--list") == ""
    (project / "src" / "tooltrack" / "version.py").write_text('__version__ = "five"\n', encoding="utf-8")
    with pytest.raises(tool.ReleaseError, match="找不到版本號"):
        release(project)


def test_folder_must_be_a_git_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    folder = tmp_path / "plain"
    folder.mkdir()
    write_version(folder, "0.5.2")
    with pytest.raises(tool.ReleaseError, match="git init"):
        release(folder)


def test_failing_tests_stop_the_release(project):
    (project / "test_broken.py").write_text("def test_broken():\n    assert False\n", encoding="utf-8")
    with pytest.raises(tool.ReleaseError, match="測試沒有全部通過"):
        release(project, run_tests=True)
    assert run(project, "tag", "--list") == ""
    assert run(project, "status", "--porcelain") != ""          # 沒有 commit


def test_passing_tests_allow_the_release(project):
    (project / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    tag, said = release(project, run_tests=True)
    assert tag == "v0.5.2" and "跑測試" in said


def test_push_sends_the_commit_and_the_tag(project, tmp_path):
    remote = tmp_path / "remote.git"
    run(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    run(project, "remote", "add", "origin", str(remote))
    _tag, said = release(project, push=True)
    assert "已推送到 origin" in said
    assert run(remote, "tag", "--list") == "v0.5.2"
    assert run(remote, "log", "main", "--format=%s") == "ToolTrack v0.5.2"


def test_push_without_a_remote_explains_what_to_do(project):
    with pytest.raises(tool.ReleaseError, match="git remote add origin"):
        release(project, push=True)
    assert run(project, "tag", "--list") == "v0.5.2"            # 本機的版本與標籤已經建立，只差推送


def test_command_line(project, monkeypatch, capsys):
    monkeypatch.setattr(tool, "ROOT", project)
    assert tool.main(["--skip-tests"]) == 0
    assert "已貼上標籤 v0.5.2" in capsys.readouterr().out
    assert tool.main(["--skip-tests"]) == 1                     # 第二次：版本號沒改
    assert "沒有發版" in capsys.readouterr().err


def test_batch_files_keep_windows_line_endings():
    bats = sorted(ROOT.glob("*.bat"))
    assert [b.name for b in bats] == ["build_exe.bat", "release.bat", "run.bat", "run_tests.bat", "setup.bat"]
    for bat in bats:
        data = bat.read_bytes()
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b""), bat.name
    assert "*.bat text eol=crlf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
