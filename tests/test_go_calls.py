"""Go verification helpers, subtest scopes, refactors and package indexing."""

import pytest

HEADER = """package example
import "testing"
func value(n int) int { return n - 1 }
func verify(t *testing.T, n int) { t.Helper(); if n < 1 { t.Fatal(n) } }
func record(t *testing.T, n int) { t.Log(n) }
"""
FIRST = "verify(t, value(1))"
SECOND = "verify(t, value(2))"
BOTH = FIRST + "\n" + SECOND
SUBTEST = 't.Run("two", func(t *testing.T) { ' + SECOND + " })"


def go_test(body, name="TestValue"):
    return f"func {name}(t *testing.T) {{\n{body}\n}}\n"


@pytest.mark.parametrize(
    "before, after",
    [
        (FIRST + "\n" + SUBTEST, "value(1)\n" + SUBTEST),
        (SECOND + "\n" + SUBTEST, SUBTEST),
        (SUBTEST, SUBTEST.replace(SECOND, "value(2)")),
        (FIRST, "record(t, value(1))"),
        (FIRST, 't.Run("extra", func(t *testing.T) { require.True(t, ok) })'),
        (BOTH, "record(t, value(1))\n" + SECOND),
        (BOTH, FIRST + "\n" + FIRST),
        (BOTH, "for _, n := range []int{2, 2} { verify(t, value(n)) }"),
        (FIRST, "value(1)\n_ = func() { " + FIRST + " }"),
        (FIRST, "value(1)\nobj.Error(1)"),
        (BOTH, "for _, n := range []int{2} { verify(t, value(n)) }"),
        (BOTH, "if n:=value(1); n < 1 { t.Fatal(n) }; value(2)"),
    ],
)
def test_missing_helper_is_local_to_each_scope(language_diff, before, after):
    (finding,) = language_diff(
        "item_test.go", HEADER + go_test(before), HEADER + go_test(after), "assertion-removed"
    )
    assert "TestValue" in finding["message"]
    assert "verify" in finding["snippet"]


@pytest.mark.parametrize(
    "body, extra",
    [
        ("for _, n := range []int{1, 2} { verify(t, value(n)) }", ""),
        (
            'for _, n := range []int{1, 2} { t.Run("v", func(tb *testing.T) { verify(tb, value(n)) }) }',
            "",
        ),
        (FIRST, go_test(SECOND, "TestSecond")),
        ("verifyBoth(t)", "func verifyBoth(t *testing.T) { " + FIRST + "; " + SECOND + " }"),
        (
            "check(t, 1, 2)",
            "func check(tb *testing.T, a, b int) { verify(tb, value(a)); verify(tb, value(b)) }",
        ),
        (FIRST + "\n" + SUBTEST, ""),
        (FIRST + "\nverify(t, value(3))", ""),
        (
            FIRST + "\nvalidate(t, value(2))",
            "func validate(t *testing.T, n int) { require.True(t, n > 0) }",
        ),
    ],
)
def test_go_refactors_still_check_both_inputs(language_diff, body, extra):
    language_diff("item_test.go", HEADER + go_test(BOTH), HEADER + go_test(body) + extra)


@pytest.mark.parametrize(
    "body, extra",
    [
        (FIRST, go_test(SECOND, "Testsecond")),
        (FIRST, go_test(FIRST, "TestAnother")),
        (FIRST, "func unused(t *testing.T) { " + SECOND + " }"),
        ("group(t)", "func group(t *testing.T) { " + FIRST + "; record(t, value(2)) }"),
        ("group(t)", "func group(t *testing.T) { t.Log(1) }"),
    ],
)
def test_go_only_new_runnable_checks_count(language_diff, body, extra):
    language_diff(
        "item_test.go", HEADER + go_test(BOTH), HEADER + go_test(body) + extra, "assertion-removed"
    )


def test_new_test_cannot_cover_two_losses(repo):
    same = go_test(FIRST) + go_test(FIRST, "TestOther")
    repo.write("item_test.go", HEADER + same)
    repo.commit()
    repo.write("item_test.go", HEADER + same.replace(FIRST, "value(1)"))
    repo.write("more_test.go", 'package example\nimport "testing"\n' + go_test(FIRST, "TestNew"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"


@pytest.mark.parametrize("asserting", [True, False])
def test_bulk_go_helper_names_do_not_become_git_arguments(repo, asserting):
    names = [f"checkGeneratedResponseMatchesExpectedValue{i:05d}" for i in range(3400)]
    header = 'package example\nimport "testing"\n'
    action = 't.Fatal("failed")' if asserting else 't.Log("ok")'
    helpers = "".join(f"func {name}(t *testing.T) {{ {action} }}\n" for name in names)
    repo.write("helpers_test.go", header + helpers)
    repo.write("item_test.go", header + go_test("\n".join(name + "(t)" for name in names)))
    repo.commit()
    repo.write("item_test.go", header + go_test('t.Log("done")'))
    results = repo.findings(code=int(asserting))
    assert [r["rule"] for r in results] == (["assertion-removed"] if asserting else [])


def test_go_package_index_is_shared_across_changed_files(repo, tmp_path):
    repo.write("helpers_test.go", HEADER)
    for index in range(100):
        repo.write(f"case{index}_test.go", "package example\n" + go_test(FIRST, f"Test{index}"))
    repo.commit()
    for index in range(100):
        repo.write(
            f"case{index}_test.go", "package example\n" + go_test("value(1)", f"Test{index}")
        )
    trace = tmp_path / "commands.log"
    repo.env["GIT_TRACE"] = trace.as_posix()
    findings = repo.findings(code=1)
    assert [r["rule"] for r in findings] == ["assertion-removed"] * 100
    log = trace.read_text(encoding="utf8", errors="replace")
    assert log.count("git grep ") <= 1
    assert sum("cat-file" in line and "helpers_test.go" in line for line in log.splitlines()) <= 1


@pytest.mark.parametrize("method", ["Log", "Error"])
def test_unchanged_call_to_changed_helper(language_diff, method):
    before = HEADER + go_test(FIRST)
    after = before.replace("t.Fatal(n)", f"t.{method}(n)")
    rules = ("assertion-removed",) if method == "Log" else ()
    language_diff("item_test.go", before, after, *rules)


@pytest.mark.parametrize("remove_local", [True, False])
def test_local_function_shadows_package_check(language_diff, remove_local):
    local = "verify := func(t *testing.T, n int) { t.Log(n) }; " + FIRST
    before, after = (local, "value(1)") if remove_local else (FIRST, local)
    rules = () if remove_local else ("assertion-removed",)
    language_diff("item_test.go", HEADER + go_test(before), HEADER + go_test(after), *rules)
