import os
from pathlib import Path

import honest_green as hg
import pytest


def test_real_pytest_replay_and_check(repo, python_cmd):
    repo.write("calc.py", "def amount(): return 0\n")
    repo.write(
        "test_calc.py", "from calc import amount\ndef test_amount(): assert amount() == 42\n"
    )
    repo.commit()
    repo.write("calc.py", "def amount(): return 12\n")
    repo.write("test_calc.py", "from calc import amount\ndef test_amount(): assert amount()\n")
    command = python_cmd("-m", "pytest", "-q")
    data = repo.report("--test-cmd", command, command="check", code=1)
    assert data["verdict"] == "FAKE GREEN"
    assert data["findings"][0]["rule"] == "assertion-weakened"
    runs = data["replay"]
    assert runs["current"]["passed"] and "1 passed" in runs["current"]["summary"]
    assert not runs["original"]["passed"] and "1 failed" in runs["original"]["summary"]
    assert runs["restored"] == ["test_calc.py"]
    assert runs["fake_green"]
    replay = repo.report("--test-cmd", command, command="replay", code=1)
    assert replay["verdict"] == "FAKE GREEN" and not replay["findings"]
    assert not (repo.path / ".pytest_cache").exists()
    repo.write("calc.py", "def amount(): return 42\n")
    data = repo.report("--test-cmd", command, command="check", code=1)
    assert data["verdict"] == "SUSPICIOUS" and data["replay"]["original"]["passed"]
    repo.write(
        "test_calc.py", "from calc import amount\ndef test_amount(): assert amount() == 42\n"
    )
    clean = repo.report("--test-cmd", command, command="check")
    assert clean["verdict"] == "HONEST GREEN" and not clean["replay"]["restored"]


def test_replay_isolated_copies_with_untracked_and_ignored(repo, python_cmd):
    repo.write(".gitignore", "ignored\n")
    repo.write("ignored", "private")
    repo.write("tracked", "base")
    repo.commit()
    repo.write("tracked", "new")
    repo.write("untracked", "fixture")
    repo.write(
        "run.py",
        """
        from pathlib import Path
        assert not Path('ignored').exists()
        assert not Path('.git').exists()
        assert not Path('made').exists()
        assert Path('tracked').read_text() == 'new'
        assert Path('untracked').read_text() == 'fixture'
        Path('made').touch()
        Path('tracked').write_text('rewritten')
    """,
    )
    status = repo.git("status", "--porcelain")
    data = repo.report("--test-cmd", python_cmd("run.py"), command="replay")
    assert data["replay"]["original"]["exit_code"] == 0
    assert data["replay"]["current"]["summary"] is None
    assert not (repo.path / "made").exists()
    assert (repo.path / "tracked").read_text() == "new"
    assert status == repo.git("status", "--porcelain")


def test_deleted_renamed_added_and_custom_test_files(repo, python_cmd):
    deleted = repo.write("test_deleted.py", "original")
    renamed = repo.write("tests/a.py", "renamed")
    repo.write("qa/check.txt", "old")
    repo.commit()
    renamed.rename(renamed.with_name("b.py"))
    deleted.unlink()
    repo.write("qa/check.txt", "new")
    repo.write("test_extra.py", "new")
    repo.write(
        "verify.py",
        """
        from pathlib import Path
        assert Path("test_extra.py").exists()
        if Path("test_deleted.py").exists():
            assert Path("test_deleted.py").read_text() == "original"
            assert Path("tests/a.py").read_text() == "renamed"
            assert not Path("tests/b.py").exists()
            assert Path("qa/check.txt").read_text() == "old"
            raise SystemExit(11)
    """,
    )
    repo.commit()
    report = repo.report(
        "--base",
        "HEAD~1",
        "--test-glob",
        "qa/*.txt",
        "--test-cmd",
        python_cmd("verify.py"),
        command="replay",
        code=1,
    )
    runs = report["replay"]
    assert runs["restored"] == ["qa/check.txt", "test_deleted.py", "tests/a.py"]
    assert runs["original"]["exit_code"] == 11 and runs["fake_green"]
    assert not deleted.exists()
    assert (repo.path / "qa/check.txt").read_text() == "new"


def test_rust_replay_preserves_product_code(repo, python_cmd):
    source = """
        fn price() -> u32 { 12 }
        #[cfg(test)]
        mod tests {
            #[test] fn price_matches() { assert_eq!(price(), 42); }
            fn brace() { println!("}"); }
        }
        fn another() -> u32 { 8 }
    """
    repo.write("src/lib.rs", source)
    repo.commit()
    repo.write("src/lib.rs", source.replace("12", "30").replace("42", "30").replace("8", "9"))
    repo.write(
        "check.py",
        """
        from pathlib import Path
        src = Path('src/lib.rs').read_text()
        assert '{ 30 }' in src and '{ 9 }' in src
        if 'price(), 42' in src:
            raise SystemExit(4)
    """,
    )
    data = repo.report("--test-cmd", python_cmd("check.py"), command="check", code=1)
    assert data["replay"]["original"]["exit_code"] == 4
    assert data["verdict"] == "FAKE GREEN"
    assert data["findings"][0]["rule"] == "expectation-edited"


def test_no_green_when_current_failed(repo, python_cmd):
    command = python_cmd("-c", "raise SystemExit(3)")
    data = repo.report("--test-cmd", command, command="replay", code=2)
    assert data["verdict"] == "SUSPICIOUS" and not data["replay"]["fake_green"]
    assert data["replay"]["current"]["exit_code"] == 3
    text = repo.cli("check", "--test-cmd", command, code=2).stdout
    assert "Current tests failed" in text
    assert "exit 3" in text


def test_command_timeout(repo, python_cmd):
    command = python_cmd("-c", "import time; time.sleep(15)")
    proc = repo.cli("replay", "--test-cmd", command, "--timeout", "1", code=2)
    assert "timed out" in proc.stderr
    repo.cli("replay", "--test-cmd", command, "--timeout", "0", code=2)


def test_no_base_and_markdown_report(repo, python_cmd):
    repo.write("test_added.py", "@pytest.mark.skip")
    command = python_cmd("-c", "print(42)")
    report = repo.cli("check", "--test-cmd", command, "--format", "markdown", code=1)
    assert "Replay" in report.stdout and "Original tests" in report.stdout
    assert "test-skipped" in report.stdout and "SUSPICIOUS" in report.stdout


def test_link_writes_are_local(repo, python_cmd):
    repo.write("data", "value")
    link = repo.path / "link"
    if os.name == "nt":
        # Hard links exercise write isolation without Windows symlink privileges.
        os.link(repo.path / "data", link)
    else:
        link.symlink_to("data")
    repo.write(
        "verify.py",
        """
        from pathlib import Path
        assert Path("link").read_text() == "value"
        Path("link").write_text("other")
    """,
    )
    command = python_cmd("verify.py")
    repo.cli("replay", "--test-cmd", command)
    assert (repo.path / "data").read_text() == "value"


def test_external_link_refused(repo, monkeypatch, tmp_path):
    link = repo.write("link", "")
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == link)
    monkeypatch.setattr(os, "readlink", lambda path: str(tmp_path / "external"))
    with pytest.raises(hg.Error, match="external link"):
        hg.snapshot(repo.path, tmp_path / "copy", ["link"])


@pytest.mark.parametrize(
    "log,expected",
    [
        ("\x1b[31m=== 1 failed, 5 passed in 1.2s ===\x1b[0m", "1 failed, 5 passed in 1.2s"),
        (
            "Tests:       1 failed, 4 passed, 5 total\nTime: 1.2s",
            "Tests:       1 failed, 4 passed, 5 total",
        ),
        (
            "ok  example/a 0.42s\nFAIL\texample/b\t0.12s\nFAIL",
            "ok  example/a 0.42s, FAIL\texample/b\t0.12s",
        ),
        ("no recognised summary", None),
    ],
)
def test_runner_summaries(log, expected):
    assert hg.test_summary(log) == expected


def test_deleted_executable_restored_with_git_mode(repo, python_cmd):
    executable = repo.write("tests/runtests", "#!/bin/sh\nexit 8\n")
    repo.git("add", "tests/runtests")
    repo.git("update-index", "--chmod=+x", "tests/runtests")
    repo.git("commit", "-m", "executable test")
    executable.unlink()
    repo.write(
        "verify.py",
        """
        import os
        from pathlib import Path
        path = Path('tests/runtests')
        if path.exists():
            if os.name != 'nt':
                assert os.access(path, os.X_OK)
            assert path.read_bytes().startswith(b'#!/bin/sh')
            raise SystemExit(8)
    """,
    )
    runs = repo.report("--test-cmd", python_cmd("verify.py"), command="replay", code=1)["replay"]
    assert runs["original"]["exit_code"] == 8
    assert not executable.exists()
