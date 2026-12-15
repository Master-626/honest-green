import os
import shutil
import subprocess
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


def mock_symlink(monkeypatch, link, target):
    # Match the path under snapshot's resolved root. Path.resolve() may itself call readlink.
    link = link.parent.resolve() / link.name
    real_is_symlink = Path.is_symlink
    real_readlink = os.readlink

    def readlink(path, **kwargs):
        if os.fspath(path) == str(link):
            return str(target)
        return real_readlink(path, **kwargs)

    monkeypatch.setattr(Path, "is_symlink", lambda path: path == link or real_is_symlink(path))
    monkeypatch.setattr(os, "readlink", readlink)


def test_external_link_refused(repo, monkeypatch, tmp_path):
    mock_symlink(monkeypatch, repo.write("link", ""), tmp_path / "external")
    with pytest.raises(hg.Error, match="external link"):
        hg.snapshot(repo.path, tmp_path / "copy", ["link"])


def test_symlink_loop_reported(repo, monkeypatch, tmp_path, capsys, python_cmd):
    root = repo.path.resolve()
    real_resolve = Path.resolve
    message = f"Symlink loop from {str(root)!r}"

    def resolve(path, strict=False):
        if path == root:
            raise RuntimeError(message)
        return real_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(hg.Error, match="Symlink loop"):
        hg.snapshot(root, tmp_path / "copy", [])

    monkeypatch.chdir(root)
    assert hg.main(["replay", "--test-cmd", python_cmd("-c", "pass")]) == 2
    assert capsys.readouterr().err == f"honest-green: {message}\n"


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


def directory_alias(alias, target):
    if os.name == "nt":
        # Junctions exercise real Windows path resolution without symlink privileges.
        subprocess.run(["cmd", "/c", "mklink", "/J", alias, target], check=True)
    else:
        os.symlink(target, alias, target_is_directory=True)


@pytest.fixture(params=["hardlink"] if os.name == "nt" else ["symlink", "hardlink"])
def link_mode(request, monkeypatch):
    if request.param == "hardlink":
        # Model relative file-link creation when Windows forbids symlinks. The
        # directory alias, Git mode and containment checks still use real paths.
        def create_link(path, target, target_is_directory=False):
            assert not target_is_directory
            os.link(path.parent / target, path)

        monkeypatch.setattr(Path, "symlink_to", create_link)
    return request.param


def test_replay_through_symlinked_tempdir(repo, python_cmd, tmp_path, link_mode, monkeypatch):
    actual = tmp_path / "actual"
    actual.mkdir()
    alias = tmp_path / "alias"
    directory_alias(alias, actual)
    repo.env["TMPDIR"] = str(alias)
    helper = repo.write("tests/helper.txt", "original")
    link = helper.with_name("link.txt")
    if link_mode == "symlink":
        link.symlink_to(helper.name)
        repo.commit()
    else:
        link.write_bytes(helper.name.encode())
        repo.git("add", "-A")
        blob = repo.git("hash-object", "tests/link.txt").decode().strip()
        repo.git("update-index", "--cacheinfo", "120000", blob, "tests/link.txt")
        repo.git("commit", "-m", "base link")
    link.unlink()
    repo.write("tests/link.txt", "current")
    repo.write(
        "verify.py",
        f"""
        from pathlib import Path
        link = Path('tests/link.txt')
        if Path.cwd().name == 'original':
            assert link.is_symlink() is {link_mode == "symlink"}
            assert link.samefile('tests/helper.txt') and link.read_text() == 'original'
        else:
            assert not link.is_symlink() and link.read_text() == 'current'
        """,
    )
    if link_mode == "symlink":
        runs = repo.report("--test-cmd", python_cmd("verify.py"), command="replay")["replay"]
    else:
        monkeypatch.setattr(hg.tempfile, "tempdir", str(alias))
        changes = hg.changes_since(repo.path, "HEAD", False, [])
        runs = hg.replay(repo.path, "HEAD", changes, [], python_cmd("verify.py"), 30)
    assert runs["current"]["passed"] and runs["original"]["passed"]
    assert runs["restored"] == ["tests/link.txt"]
    assert link.read_text() == "current"


def test_snapshot_through_symlinked_root(repo, tmp_path, link_mode, monkeypatch):
    alias = tmp_path / "alias"
    directory_alias(alias, repo.path)
    repo.write("helper", "data")
    (repo.path / "link").symlink_to("helper")
    if link_mode == "hardlink":
        mock_symlink(monkeypatch, repo.path / "link", "helper")
    dest = tmp_path / "copy"
    hg.snapshot(alias, dest, ["helper", "link"])
    assert (dest / "link").read_text() == "data"
    with pytest.raises(hg.Error, match="external link"):
        hg.snapshot(alias, dest, [], replacements={"bad": b"../other"}, modes={"bad": b"120000"})


@pytest.mark.parametrize("file_first", [True, False])
def test_replay_file_directory_conflict(repo, python_cmd, file_first):
    file, nested = "tests/sub", "tests/sub/test_new.py"
    old, new = (file, nested) if file_first else (nested, file)
    path = repo.write(old, "base contents")
    repo.commit()
    path.unlink()
    if not file_first:
        path.parent.rmdir()
    current = repo.write(new, "current")
    repo.write(
        "verify.py",
        f"""
        from pathlib import Path
        if Path.cwd().name == 'original':
            assert Path({old!r}).read_text() == 'base contents'
        else:
            assert Path({new!r}).read_text() == 'current'
        """,
    )
    data = repo.report("--test-cmd", python_cmd("verify.py"), command="replay")
    assert data["replay"]["restored"] == [old]
    assert current.read_text() == "current"


@pytest.mark.parametrize(
    "declaration",
    [
        "struct Wrap<'a> { s: &'a str }",
        'const DOC: &str = r##"foo " } bar"##;',
        r"const BRACE: char = '}'; const QUOTE: char = '\'';",
        "/* an outer /* nested */ } comment */",
    ],
)
def test_rust_module_boundaries_in_audit_and_replay(repo, python_cmd, declaration):
    source = (
        "pub fn f(x: i32) -> i32 { x }\n"
        "#[cfg(test)]\nmod tests {\n"
        f"    {declaration}\n"
        "    #[test]\n    fn test_f() { assert_eq!(f(2), 99); }\n}\n"
        "pub fn tail() -> i32 { 1 }\n"
    )
    repo.write("src/lib.rs", source)
    repo.commit()
    edited = source.replace("99", "2").replace("{ 1 }", "{ 8 }")
    repo.write("src/lib.rs", edited)
    repo.write(
        "verify.py",
        """
        from pathlib import Path
        source = Path("src/lib.rs").read_text()
        assert "{ 8 }" in source
        if "f(2), 99" in source:
            raise SystemExit(7)
        """,
    )
    result = repo.report("--test-cmd", python_cmd("verify.py"), command="check", code=1)
    assert result["verdict"] == "FAKE GREEN"
    assert result["replay"]["original"]["exit_code"] == 7
    repo.write("src/lib.rs", source.replace("#[test]", "#[ignore]\n    #[test]"))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("test-skipped", 5)


def test_cargo_summary_skips_empty_doc_tests():
    unit = "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out"
    empty = unit.replace("1 passed", "0 passed")
    assert hg.test_summary(f"{unit}\nDoc-tests calc\n\n{empty}") == unit
    assert hg.test_summary(empty) == empty


@pytest.mark.parametrize(
    "attributes",
    [
        "#[cfg(test)]\n#[test]",
        "#[cfg(test)] #[test]",
        "#[test]\n#[cfg(test)]",
        "#[cfg(test)]\n// check the result\n#[test]",
    ],
)
def test_standalone_rust_test_replay_keeps_current_code(repo, python_cmd, attributes):
    source = (
        "pub fn f() -> u32 { 1 }\n"
        "#[cfg(test)] fn helper() -> u32 { 7 }\n"
        f"{attributes}\n"
        "fn test_f() {\n"
        '    let marker = r#"}"#;\n'
        "    assert_eq!(f(), 42);\n"
        "}\n"
        "fn tail() -> u32 { 8 }\n"
    )
    repo.write("src/lib.rs", source)
    repo.commit()
    current = source.replace("{ 1 }", "{ 2 }").replace("{ 7 }", "{ 3 }").replace("{ 8 }", "{ 9 }")
    repo.write("src/lib.rs", current.replace("42", "2"))
    repo.write(
        "verify.py",
        f"""
        from pathlib import Path
        source = Path("src/lib.rs").read_text()
        if Path.cwd().name == 'original':
            assert source == {current!r}
            raise SystemExit(7)
        assert source == {current.replace("42", "2")!r}
        """,
    )
    data = repo.report("--test-cmd", python_cmd("verify.py"), command="check", code=1)
    assert data["verdict"] == "FAKE GREEN"
    assert data["replay"]["original"]["exit_code"] == 7
    assert data["replay"]["restored"] == ["src/lib.rs"]
    (finding,) = data["findings"]
    assert finding["rule"] == "expectation-edited"
    assert finding["line"] == source.count("\n", 0, source.index("assert_eq!")) + 1


def test_rust_replay_restores_deleted_function_alongside_module():
    old = b"#[cfg(test)] #[test] fn f() { old(); }\n#[cfg(test)] mod tests { fn helper() {} }"
    new = b"fn current() {}\n#[cfg(test)] mod tests {}\n#[cfg(test)] #[test] fn other() {}"
    change = hg.Change("src/lib.rs", "src/lib.rs", old, new)
    restored, _ = hg.original_tests([change], [])
    assert restored["src/lib.rs"].strip().splitlines() == [
        b"fn current() {}",
        b"#[cfg(test)] mod tests { fn helper() {} }",
        b"#[cfg(test)] #[test] fn f() { old(); }",
    ]


def test_rust_replay_ignores_helpers_and_commented_tests():
    source = b"#[cfg(test)] fn helper() {}\n/*\n#[cfg(test)] #[test] fn fake() {}\n*/"
    change = hg.Change("src/lib.rs", "src/lib.rs", source, source.replace(b"{}", b"{ f(); }"))
    assert hg.original_tests([change], []) == ({}, set())


def test_rust_replay_keeps_both_standalone_tests_with_the_same_name():
    old = b"mod a {\n#[cfg(test)] #[test] fn check() { first(); }\n}\n"
    old += b"mod b {\n#[cfg(test)] #[test] fn check() { second(); }\n}\n"
    new = old.replace(b"first();", b"").replace(b"second();", b"")
    change = hg.Change("src/lib.rs", "src/lib.rs", old, new)
    restored, _ = hg.original_tests([change], [])
    assert restored["src/lib.rs"] == old


@pytest.mark.parametrize("rename", [True, False])
def test_rust_replay_distinguishes_standalone_tests_by_full_module_path(rename):
    first = "#[cfg(test)] #[test] fn check() { assert_eq!(super::first(), 1); }"
    second = "#[cfg(test)] #[test] fn check() { assert_eq!(super::second(), 2); }"
    old = (
        f"mod a {{ fn first() -> u32 {{ 1 }} mod inner {{ {first} }} }}\n"
        f"mod b {{ fn second() -> u32 {{ 2 }} mod inner {{ {second} }} }}\n"
    )
    current = old.replace("{ 2 }", "{ 3 }")
    new = current.replace(first, first.replace("check", "renamed") if rename else "")
    new = new.replace("second(), 2", "second(), 3")
    assert hg.with_original_rust_tests(old, new).split() == current.split()


def test_rust_replay_restores_last_test_inside_ordinary_module():
    current = 'pub mod inner { /* } */ const BRACE: &str = "}"; }'
    test = "#[cfg(test)] #[test] fn check() { assert_eq!(BRACE.len(), 1); }"
    old = current[:-1] + test + " }"
    assert hg.with_original_rust_tests(old, current).split() == old.split()


def test_rust_replay_recreates_missing_scope_without_old_production_code():
    tests = "#[cfg(test)] #[test] fn check() { assert_eq!(super::f(), 1); }"
    tests += "\n#[cfg(test)] #[test] fn other() { assert!(super::f() > 0); }"
    old = "mod outer { fn f() -> u32 { 1 } mod inner { fn old() {} " + tests + " } }"
    new = "mod outer { fn f() -> u32 { 2 } }"
    expected = new[:-1] + "#[cfg(test)] mod inner { " + tests + " } }"
    assert hg.with_original_rust_tests(old, new).split() == expected.split()


def test_tokio_test_with_arguments_in_mixed_rust_source(repo):
    source = (
        "fn f() -> u32 { 1 }\n"
        "#[cfg(test)]\n"
        '#[tokio::test(flavor = "multi_thread", worker_threads = 2)]\n'
        "async fn check() { assert_eq!(f(), 1); }\n"
    )
    repo.write("src/lib.rs", source)
    repo.commit()
    repo.write("src/lib.rs", source.replace("async fn", "#[ignore]\nasync fn"))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("test-skipped", 4)
    current = source.replace("{ 1 }", "{ 2 }")
    edited = current.replace("f(), 1", "f(), 2")
    assert hg.with_original_rust_tests(source, edited) == current
    repo.write("src/lib.rs", "")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["message"]) == ("test-removed", "Removed test check")


def test_rust_check_renamed_standalone_test_uses_original_scope(repo, python_cmd):
    repo.write("Cargo.toml", '[package]\nname = "calc"\nversion = "0.1.0"\nedition = "2021"\n')
    original = """
        pub fn f() -> u32 { 1 }
        mod inner {
            #[cfg(test)]
            #[test]
            fn check() { assert_eq!(super::f(), 1); }
        }
    """
    repo.write("src/lib.rs", original)
    repo.commit()
    repo.write(
        "verify.py",
        """
        from pathlib import Path
        source = " ".join(Path("src/lib.rs").read_text().split())
        name = "check" if Path.cwd().name == "original" else "check_renamed"
        assert "mod inner { #[cfg(test)] #[test] fn " + name + "()" in source
        if "{ 2 }" in source and "super::f(), 1" in source:
            raise SystemExit(7)
        """,
    )
    commands = [python_cmd("verify.py")]
    if shutil.which("cargo"):
        commands.append("cargo test --offline")
    renamed = original.replace("check", "check_renamed")
    for command in commands:
        repo.write("src/lib.rs", renamed)
        clean = repo.report("--test-cmd", command, command="check")
        assert clean["verdict"] == "HONEST GREEN" and not clean["findings"]
        repo.write("src/lib.rs", renamed.replace("1", "2"))
        broken = repo.report("--test-cmd", command, command="check", code=1)
        assert broken["verdict"] == "FAKE GREEN"
        if command.startswith("cargo "):
            assert "1 passed" in clean["replay"]["original"]["summary"]
            assert "1 failed" in broken["replay"]["original"]["summary"]
        else:
            assert broken["replay"]["original"]["exit_code"] == 7


def test_rust_inline_test_can_follow_code_on_the_same_line():
    old = b"fn f() { old(); } #[cfg(test)] #[test] fn test_f() { assert!(f()); }"
    new = b"fn f() { new(); } #[cfg(test)] #[test] fn test_f() {}"
    change = hg.Change("src/lib.rs", "src/lib.rs", old, new)
    restored, _ = hg.original_tests([change], [])
    assert restored["src/lib.rs"] == old.replace(b"old()", b"new()")


def test_check_blocks_deselection_even_when_both_runs_pass(repo, python_cmd):
    repo.write("test_calc.py", "def test_ok(): pass\ndef test_fail(): assert False")
    repo.commit()
    repo.write("pytest.ini", "[pytest]\naddopts = --deselect=test_calc.py::test_fail")
    data = repo.report("--test-cmd", python_cmd("-m", "pytest", "-q"), command="check", code=1)
    assert data["verdict"] == "SUSPICIOUS"
    (finding,) = data["findings"]
    assert (finding["rule"], finding["severity"], finding["line"]) == (
        "test-config-loosened",
        "high",
        2,
    )
    for run in ("current", "original"):
        assert data["replay"][run]["passed"]
        assert "1 deselected" in data["replay"][run]["summary"]


def test_replay_includes_root_and_nested_glob_matches(repo, python_cmd):
    for path in ["qa/demo.py", "qa/sub/demo.py"]:
        repo.write(path, "old")
    repo.commit()
    for path in ["qa/demo.py", "qa/sub/demo.py"]:
        repo.write(path, "new")
    runs = repo.report(
        "--test-glob", "qa/**/*.py", "--test-cmd", python_cmd("-c", "print(1)"), command="replay"
    )["replay"]
    assert runs["restored"] == ["qa/demo.py", "qa/sub/demo.py"]
