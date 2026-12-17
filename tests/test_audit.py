import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import CLI


def test_unborn_index_and_untracked(repo):
    repo.write("test_one.py", "@pytest.mark.skip\n")
    assert not repo.findings("--staged")
    repo.git("add", "test_one.py")
    repo.write("test_one.py", "def test_ok(): pass\n")
    assert repo.findings("--staged", code=1)[0]["file"] == "test_one.py"
    assert not repo.findings()
    repo.commit()
    repo.write("test_two.py", "@pytest.mark.xfail\n")
    assert repo.findings(code=1)[0]["file"] == "test_two.py"
    assert not repo.findings("--staged")


def test_staged_not_worktree_and_explicit_base(repo):
    name = "tests/pay.py"
    original = "def test_it(): assert price() == 42"
    repo.write(name, original)
    repo.commit()
    base = repo.git("rev-parse", "HEAD").decode().strip()
    repo.write(name, "def test_it(): assert price()")
    repo.git("add", name)
    repo.write(name, original)
    assert not repo.findings()
    assert repo.findings("--staged", code=1)[0]["rule"] == "assertion-weakened"
    repo.git("commit", "-m", "change")
    repo.write(name, "def test_it(): assert price()")
    assert not repo.findings()
    assert repo.findings("--base", base, code=1)[0]["rule"] == "assertion-weakened"


def test_deleted(repo):
    file = repo.write("tests/checkout.py", "def test_charge(): pass")
    repo.commit()
    file.unlink()
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-file-deleted"
    assert finding["snippet"] == "def test_charge(): pass"
    assert not repo.findings("--staged")
    repo.git("add", "-u")
    assert repo.findings("--staged", code=1) == [finding]


def test_rename_in_git_and_untracked(repo):
    old = repo.write("tests/old name.py", "def test_charge():\n    assert cost() == 32\n")
    repo.commit()
    dest = old.with_name("new name.py")
    old.rename(dest)
    assert not repo.findings()
    repo.git("add", "-A")
    assert not repo.findings("--staged")
    repo.write("tests/new name.py", "@pytest.mark.skip\n" + dest.read_text())
    (finding,) = repo.findings(code=1)
    assert finding["file"] == "tests/new name.py"
    assert finding["rule"] == "test-skipped"


def test_rename_outside_discovery(repo):
    file = repo.write("test_price.py", "def test_price(): pass")
    repo.commit()
    file.rename(repo.path / "old.py")
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-file-deleted"


def test_rename_into_discovery_only_scans_test_portion(repo):
    file = repo.write("hello.py", 'import pytest\ndef test_hello(): assert msg() == "a"\n')
    repo.commit()
    file.rename(repo.path / "test_hello.py")
    assert not repo.findings()
    repo.git("add", "-A")
    assert not repo.findings("--staged")


def test_windows_paths_crlf_binary_and_subdirectory(repo):
    repo.write("tests/space 字.py", b"def test_price():\r\n    assert price() == 4\r\n")
    repo.write("tests/image.png", b"png\0pytest.mark.skip")
    repo.commit()
    repo.write("tests/space 字.py", b"def test_price():\r\n    assert price()\r\n")
    repo.write("tests/image.png", b"png\0@unittest.skip")
    repo.write("test_out.py", "@pytest.mark.skip")
    (finding,) = repo.findings("--paths", r"tests\space 字.py", "tests/image.png", code=1)
    assert finding["file"] == "tests/space 字.py"
    assert finding["line"] == 2
    assert not repo.findings("--paths", "unrelated")
    p = repo.cli("audit", "--paths", "tests", "--format", "json", cwd=repo.path / "tests", code=1)
    assert json.loads(p.stdout)["findings"] == [finding]


def test_custom_globs(repo):
    repo.write("qa/demo.py", "pytest.skip()")
    repo.write("main.py", "pytest.skip()")
    assert not repo.findings()
    assert len(repo.findings("--test-glob", r"qa\*.py", "--test-glob", "**/main.py", code=1)) == 2


def test_unchanged_markers_and_comments(repo):
    repo.write("test_x.py", "@pytest.mark.xfail\ndef test_old(): pass\n")
    repo.commit()
    repo.write(
        "test_x.py",
        '''
        @pytest.mark.xfail
        def test_old(): pass
        # pytest.mark.skip
        example = "pytest.mark.skip"
        strings = """
        @pytest.mark.skip
        """
    ''',
    )
    repo.write("test.spec.ts", 'const pattern = "it.only("; // it.skip("demo")')
    repo.write("app.py", 'sample = "except: pass"')
    assert not repo.findings()


@pytest.mark.parametrize(
    "file,source",
    [
        ("test_x.py", "# honest-green: allow test-skipped -- no GPU\n@pytest.mark.skip"),
        ("test_x.py", "@pytest.mark.skip  # honest-green: allow test-skipped -- no GPU"),
        ("x.test.ts", 'it.skip("gpu", fn) // honest-green: allow test-skipped -- no GPU'),
    ],
)
def test_suppressed_findings_remain_visible(repo, file, source):
    repo.write(file, source)
    report = repo.report("--fail-on", "low")
    (finding,) = report["findings"]
    assert finding["reason"] == "no GPU" and finding["suppressed"]
    assert report["finding_count"] == 0 and report["suppressed_count"] == 1
    assert "SUPPRESSED" in repo.cli("audit").stdout
    assert "no GPU" in repo.cli("audit", "--format", "markdown").stdout


@pytest.mark.parametrize(
    "comment",
    [
        "# honest-green: allow test-skipped",
        "# honest-green: allow test-skipped --   ",
        "# honest-green: allow assertion-removed -- documented",
        "# honest-green: allow test-skipped -- too far\n",
        'instruction = "# honest-green: allow test-skipped -- spoof"',
    ],
)
def test_suppression_needs_local_reason_and_matching_rule(repo, comment):
    repo.write("test_x.py", comment + "\n@pytest.mark.skip\n")
    assert not repo.findings(code=1)[0]["suppressed"]


def test_ansi_and_markdown(repo):
    repo.env["FORCE_COLOR"] = "1"
    repo.write("test_pay.py", '@pytest.mark.skip(reason="<tag>|")')
    assert "\x1b[" in repo.cli("audit", code=1).stdout
    assert "\x1b[" not in repo.cli("audit", "--no-color", code=1).stdout
    md = repo.cli("audit", "--format", "markdown", code=1).stdout
    assert "SUSPICIOUS" in md and "test_pay.py:1" in md
    assert "&lt;tag&gt;&#124;" in md and "\x1b" not in md
    repo.env["NO_COLOR"] = "1"
    assert "\x1b[" not in repo.cli("audit", code=1).stdout


def test_runtime_usage_and_portability(repo, tmp_path):
    assert "base" in repo.cli("audit", "--base", "badref", code=2).stderr
    repo.cli("audit", "--fail-on", "never", code=2)
    repo.cli("replay", code=2)
    repo.cli("check", "--test-cmd", " ", code=2)
    repo.cli("audit", cwd=tmp_path, code=2)
    other = tmp_path / "skill"
    shutil.copytree(CLI.parents[1], other)
    res = repo.cli("audit", script=other / "scripts" / CLI.name)
    assert "HONEST GREEN" in res.stdout
    assert not list(Path(repo.path).glob("*.py"))


def test_unmerged_index_prevents_comparison_and_replay(repo, python_cmd):
    repo.write("test_a.py", "def test_a(): pass")
    repo.commit()
    repo.git("branch", "side")
    repo.write("test_a.py", "def test_a(): assert a()")
    repo.commit()
    repo.git("checkout", "side")
    repo.write("test_a.py", "def test_a(): assert b()")
    repo.commit()
    with pytest.raises(subprocess.CalledProcessError):
        repo.git("merge", "-")
    assert b"UU test_a.py" in repo.git("status", "--porcelain")
    cmd = python_cmd("-c", "print('ran')")
    for args in [
        ("audit",),
        ("audit", "--staged"),
        ("check", "--test-cmd", cmd),
        ("replay", "--test-cmd", cmd),
    ]:
        result = repo.cli(*args, "--format", "json", code=2)
        assert "Resolve unmerged Git paths" in result.stderr
        failure = json.loads(result.stdout)
        assert failure["verdict"] == "ERROR"
        assert failure["exit_code"] == 2
        assert "Resolve unmerged Git paths" in failure["error"]


@pytest.mark.parametrize(
    "path,source,lines",
    [
        (
            "app.test.js",
            "/*\nexample:\nit.skip('foo', fn);\n*/\n/* hide */ it.skip('real', fn);",
            [5],
        ),
        (
            "app.test.ts",
            (
                "const doc = `example: it.only('x', fn)\nit.skip('x', fn)`;\n"
                "if (this.#ok) it.skip('priv', fn);"
            ),
            [3],
        ),
        ("app_test.go", 'const doc = `example: \\ `\n/* t.Skip() */ t.Skip("yes")', [2]),
        ("tests/module.rs", 'const DOC: &str = r#"foo " #[ignore]\n#[ignore] "#;\n#[ignore]', [3]),
    ],
)
def test_comments_and_raw_strings_do_not_hide_code(repo, path, source, lines):
    repo.write(path, source)
    findings = repo.findings(code=1)
    assert [(f["rule"], f["line"]) for f in findings] == [("test-skipped", n) for n in lines]


@pytest.mark.parametrize("separator", ["\x0c", "\u2028"])
def test_locations_count_git_newlines(repo, separator):
    repo.write("test_a.py", f"# comment{separator}end\n@pytest.mark.skip\n")
    (finding,) = repo.findings(code=1)
    assert (finding["line"], finding["snippet"]) == (2, "@pytest.mark.skip")


@pytest.mark.parametrize("pattern", ["qa/**/*.py", r"qa\**\*.py", "**/qa/**/*.py"])
def test_recursive_globs_match_zero_or_more_directories(repo, pattern):
    files = ["qa/demo.py", "qa/sub/demo.py", "qa/sub/other/demo.py"]
    for path in [*files, "qa/demo.txt", "other/demo.py"]:
        repo.write(path, "@pytest.mark.skip")
    assert [f["file"] for f in repo.findings("--test-glob", pattern, code=1)] == files
    findings = repo.findings("--test-glob", pattern, "--paths", "qa/**/sub/**/*.py", code=1)
    assert [f["file"] for f in findings] == files[1:]


def test_syntax_markers_in_formatted_strings(repo):
    repo.write("test_strings.py", 'example = f"{prefix} @pytest.mark.skip"')
    assert not repo.findings()


def test_empty_no_color_keeps_forced_colors(repo):
    repo.env.update(NO_COLOR="", FORCE_COLOR="1")
    assert "\x1b[" in repo.cli("audit").stdout
    assert "\x1b[" not in repo.cli("audit", "--no-color").stdout
