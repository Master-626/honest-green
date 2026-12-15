"""Regression cases from the v0.2.0 client trial and independent review."""

import json
import shutil

import honest_green as hg
import pytest
from conftest import CLI


def edit(repo, path, before, after, *rules):
    repo.write(path, before)
    repo.commit()
    repo.write(path, after)
    findings = repo.findings("--fail-on", "medium", code=int(bool(rules)))
    assert sorted(f["rule"] for f in findings) == sorted(rules)
    return findings


@pytest.mark.parametrize("agent", [".agents", ".claude", ".cursor", ".gemini"])
def test_untracked_skill_install_does_not_mask_tests(repo, agent):
    install = f"{agent}/skills/honest-green"
    shutil.copytree(
        CLI.parents[1], repo.path / install, ignore=shutil.ignore_patterns("__pycache__")
    )
    assert not repo.findings("--fail-on", "medium")
    test = f"{install}/scripts/test_example.py"
    repo.write(test, "import pytest\n@pytest.mark.skip\ndef test_bad(): pass")
    (finding,) = repo.findings("--fail-on", "medium", code=1)
    assert (finding["file"], finding["rule"]) == (test, "test-skipped")


def test_skill_script_missing_manifest_and_tracked_changes(repo):
    base = ".claude/skills/honest-green"
    script = f"{base}/scripts/honest_green.py"
    source = "try: work()\nexcept ValueError: pass\n"
    repo.write(script, source)
    repo.write(f"{base}/SKILL.md", "---\nname: other\n---\nname: honest-green")
    assert repo.findings()[0]["rule"] == "exception-swallowed"
    repo.write(f"{base}/SKILL.md", "---\nname: honest-green\n---")
    repo.write(script, "pass")
    repo.commit()
    repo.write(script, source)
    assert repo.findings()[0]["rule"] == "exception-swallowed"
    repo.git("add", script)
    assert repo.findings("--staged")[0]["rule"] == "exception-swallowed"


def test_rust_parent_gate_is_reported_and_removed_in_replay(repo):
    old = "mod inner { mod sub { #[test] fn broken() { assert_eq!(2, 1); } } }"
    new = '#[cfg(feature="slow")]\n' + old
    (finding,) = edit(repo, "lib.rs", old, new, "test-skipped")
    assert finding["line"] == 1
    assert hg.with_original_rust_tests(old, new).strip() == old


def test_rust_renamed_module_keeps_private_access():
    old = "mod inner { fn secret() -> u32 { 1 } #[test] fn price() { assert_eq!(secret(), 1); } }"
    new = old.replace("inner", "billing")
    assert hg.with_original_rust_tests(old, new) == new


@pytest.mark.parametrize("doc", ["/// first\n/// second", "/** docs */", "/** first\n * next */"])
def test_rust_new_inline_test_removes_attached_docs(doc):
    old = "pub fn answer() -> i32 { 42 }\n"
    new = old + doc + "\n#[test] fn answer_is_42() { assert_eq!(answer(), 42); }"
    assert hg.with_original_rust_tests(old, new) == old


def test_new_rust_file_survives_but_new_inline_items_do_not():
    test = b"#[test] fn answer() { assert!(true); }"
    file = hg.Change(None, "tests/new.rs", None, test)
    mixed = hg.Change("lib.rs", "lib.rs", b"fn f() {}\n", b"fn f() {}\n" + test)
    assert hg.original_tests([file, mixed], []) == ({"lib.rs": mixed.before}, set())


def test_deep_python_deletion_still_blocks(repo):
    repo.write("test_x.py", "def test_price(): assert (" + "1+" * 110 + "1) == 111")
    repo.commit()
    repo.git("rm", "test_x.py")
    result = repo.cli("audit", "--format", "json", code=1)
    data = json.loads(result.stdout)
    assert data["skipped_files"] == ["test_x.py"]
    assert [f["rule"] for f in data["findings"]] == ["test-file-deleted"]


def test_duplicate_assertions_do_not_rescan_the_entire_case():
    class Subject(str):
        comparisons = 0
        __hash__ = str.__hash__

        def __eq__(self, other):
            Subject.comparisons += 1
            return super().__eq__(other)

    def checks():
        return [hg.Assertion(i, "equal", Subject("abs(-1)"), "1") for i in range(1000)]

    case = hg.Case(1, "", checks())
    target = hg.Case(1, "", checks())
    report = hg.Report(hg.Change("test_x.py", "test_x.py", b"", b""), [])
    hg.compare_cases(report, "", "# comment", False, {"test_x": (case, target)})
    assert Subject.comparisons < 10000
    assert not report.findings


@pytest.mark.parametrize(
    "setting",
    [
        "python_functions = test check",
        "python_classes = Test Check",
        "python_files = test_*.py check_*.py",
    ],
)
def test_removing_discovery_override_checks_effective_defaults(repo, setting):
    edit(repo, "pytest.ini", "[pytest]\n" + setting, "[pytest]", "test-config-loosened")


def test_discovery_setting_moved_to_pyproject(repo):
    repo.write("pytest.ini", "[pytest]\npython_functions = test check")
    repo.commit()
    repo.git("rm", "pytest.ini")
    repo.write("pyproject.toml", '[tool.pytest.ini_options]\npython_functions = ["test", "check"]')
    assert not repo.findings()


@pytest.mark.parametrize("outside", [True, False])
def test_first_testpaths_considers_known_files(repo, outside):
    repo.write("tests/test_ok.py", "def test_ok(): pass")
    if outside:
        repo.write("test_root.py", "def test_root(): assert False")
    rules = ["test-config-loosened"] if outside else []
    edit(repo, "pytest.ini", "[pytest]", "[pytest]\ntestpaths = tests", *rules)


def test_expanded_toml_string_discovery(repo):
    old = '[tool.pytest.ini_options]\npython_functions = "test_* check_*"'
    edit(repo, "pyproject.toml", old, old.replace("check_*", "check_* more_*"))


def test_iterator_reads_are_not_self_equality(repo):
    prefix = "def test_pair():\n    it = iter([1,1])\n    "
    edit(
        repo,
        "test_x.py",
        prefix + "left = next(it)\n    assert left == next(it)",
        prefix + "assert next(it) == next(it)",
    )


@pytest.mark.parametrize(
    "extra,rules",
    [
        ("def test_two(): assert abs(2) == 2", []),
        ("def test_two(): assert abs(2) == 1", ["test-removed"]),
        ("def test_two(): assert abs(1) == 1", ["test-removed"]),
    ],
)
def test_split_pytest_row_retains_input_and_expectation(repo, extra, rules):
    old = 'import pytest\n@pytest.mark.parametrize("x", [1, 2])\ndef test_abs(x): assert abs(x) == x\n'
    edit(repo, "test_x.py", old, old.replace("[1, 2]", "[1]") + extra, *rules)


@pytest.mark.parametrize("callback", ["n", "(n,)", "async n"])
def test_each_arrow_parameter_forms(repo, callback):
    old = 'test.each([1,2])("works %i", (n) => expect(f(n)).toBe(n));'
    new = old.replace("(n) =>", callback + " =>")
    edit(repo, "x.test.js", old, new)
    repo.commit()
    repo.write("x.test.js", new.replace("[1,2]", "[1]"))
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"]


@pytest.mark.parametrize("reuse,rename", [(True, False), (False, True), (True, True)])
def test_extract_helper_with_rename_or_reuse(repo, reuse, rename):
    helper = "def verify(v): assert v == 2\n"
    old = (helper if reuse else "") + "def test_price(): assert abs(-2) == 2"
    new = helper + "def test_price(): verify(abs(-2))"
    edit(repo, "test_price.py", old, new.replace("test_price", "test_abs") if rename else new)


@pytest.mark.parametrize("marker", ["m.skip", "pytest.mark.skip", "m.skip(reason='slow')"])
def test_stored_marker_requires_application(repo, marker):
    header = "import pytest\nfrom pytest import mark as m\n"
    case = "def test_x(): assert ok()"
    new = header + f"slow = {marker}\n"
    edit(repo, "test_x.py", header + case, new + case)
    repo.commit()
    repo.write("test_x.py", new + "@slow\n" + case)
    assert repo.findings(code=1)[0]["rule"] == "test-skipped"


def test_moved_helper_lost_call(repo):
    helper = "def verify(x): assert x == 1\n"
    repo.write("test_x.py", helper + "def test_price(): verify(abs(-2))")
    repo.commit()
    repo.write("helper.py", helper)
    repo.write("test_x.py", "def test_price(): abs(-2)")
    assert repo.findings(code=1)[0]["rule"] == "assertion-removed"


def test_inlining_must_cover_every_caller(repo):
    old = (
        "def verify(x): assert x == 2\ndef test_a(): verify(abs(-1))\ndef test_b(): verify(abs(-2))"
    )
    new = "def test_a(): abs(-1)\ndef test_b(): assert abs(-2) == 2"
    edit(repo, "test_x.py", old, new, "assertion-removed")


@pytest.mark.parametrize(
    "before,helper,call,rules",
    [
        ("abs(-2)", "async def verify(x): assert x == 4", "verify(abs(-2))", ["assertion-removed"]),
        ("abs(-2)", "async def verify(x): assert x == 4", "await verify(abs(-2))", []),
        ("abs(-2)", "def verify(x): assert x == 4", "obj.verify(abs(-2))", ["assertion-removed"]),
        ("1 + 1 * 2", "def verify(x): assert x * 2 == 4", "verify(1 + 1)", ["assertion-removed"]),
        ("(1 + 1) * 2", "def verify(x): assert x * 2 == 4", "verify(1 + 1)", []),
    ],
)
def test_executed_helper_has_same_expression(repo, before, helper, call, rules):
    prefix = ("async " if call.startswith("await") else "") + "def test_x(): "
    edit(
        repo,
        "test_x.py",
        prefix + "assert " + before + " == 4",
        helper + "\n" + prefix + call,
        *rules,
    )


@pytest.mark.parametrize("params", ['"x", argvalues=', 'argnames="x", argvalues='])
def test_pytest_keyword_rows(repo, params):
    old = f"import pytest\n@pytest.mark.parametrize({params}[1, -1])\ndef test_abs(x): assert abs(x) == x"
    edit(repo, "test_x.py", old, old.replace("[1, -1]", "[1]"), "test-removed")


def test_anonymous_node_test_deletion(repo):
    repo.write(
        "tests/cart.js", 'const test = require("node:test");\ntest(() => assert.strictEqual(2, 1));'
    )
    repo.commit()
    repo.git("rm", "tests/cart.js")
    assert repo.findings(code=1)[0]["rule"] == "test-file-deleted"


@pytest.mark.parametrize("condition", ["abs(0) or True", "True or abs(0)", "abs(0) or 1"])
def test_truthiness_with_unconditional_fallback(repo, condition):
    edit(
        repo,
        "test_x.py",
        "def test_x(): assert abs(0)",
        "def test_x(): assert " + condition,
        "assertion-weakened",
    )


@pytest.mark.parametrize(
    "path,before,guard",
    [
        ("test_x.py", "def test_price():\n    assert abs(-2) == 1", "if True: return 1\n    "),
        ("x.test.js", 'test("x", () => { assert.strictEqual(2, 1); });', "if (true) return true; "),
    ],
)
def test_truthy_early_return(repo, path, before, guard):
    edit(repo, path, before, before.replace("assert", guard + "assert"), "test-skipped")


def test_keyed_go_rows(repo):
    old = (
        "package price\nfunc TestPrice(t *testing.T) {\n"
        " cases := []struct{ n, want int }{{n: 1, want: 1}, {n: 2, want: 3}}\n"
        " for _, tc := range cases { if tc.n != tc.want { t.Fatal(tc.n) } }\n}"
    )
    edit(
        repo,
        "price_test.go",
        old,
        old.replace(", {n: 2, want: 3}", "").replace("n: 1, want: 1", "want: 1, n: 1"),
        "test-removed",
    )


@pytest.mark.parametrize("module", ["lib/cart.js", "lib/cart/index.ts"])
def test_relative_mock_is_resolved_from_the_test(repo, module):
    repo.write(module, "exports.total = x => x*2;")
    repo.commit()
    repo.write(module, "exports.total = x => x;")
    repo.write("lib/cart.test.js", "jest.mock('./cart');")
    assert repo.findings("--fail-on", "medium", code=1)[0]["rule"] == "mock-under-test"


@pytest.mark.parametrize(
    "command",
    [
        "exit 0",
        'bash -c "pytest || true"',
        "sh -c 'pytest || true'",
        ">\n          pytest\n          || true",
        ">-\n          pytest\n          || true",
        ">+\n          pytest\n          || true",
        "pytest --collect-only\n      - run: pip install pytest",
        "pytest --co\n      - run: echo pytest",
    ],
)
def test_workflow_lost_test_run(repo, command):
    prefix = "jobs:\n  tests:\n    steps:\n      - run: "
    edit(repo, ".github/workflows/ci.yml", prefix + "pytest", prefix + command, "ci-neutered")


@pytest.mark.parametrize(
    "command",
    [
        "pytest --collect-only && pytest",
        "cargo test --no-run && cargo test",
        'pytest && echo "pytest || true"',
    ],
)
def test_real_run_after_preflight(repo, command):
    base = "cargo test" if command.startswith("cargo") else "pytest"
    edit(repo, ".github/workflows/ci.yml", "- run: " + base, "- run: " + command)


def test_package_unchanged_test_with_new_preflight(repo):
    old = '{"scripts":{"test":"pytest"}}'
    new = '{"scripts":{"test":"pytest","test:collect":"pytest --co"}}'
    edit(repo, "package.json", old, new)


def test_commented_out_shell_coverage_limit(repo):
    old = "pytest --cov --cov-fail-under=90"
    edit(repo, "run.sh", old, "pytest --cov\n# " + old, "test-config-loosened")
