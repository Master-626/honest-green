"""Go verification helpers, subtest scopes, refactors and package indexing."""

import honest_green as hg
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


@pytest.mark.parametrize("guard", ["return", "if value(1) == 0 { return }"])
@pytest.mark.parametrize("where", ["same", "new", "wrapper", "subtest"])
def test_go_unreachable_checks(language_diff, guard, where):
    guarded = guard + "\n" + FIRST
    extra = ""
    if where == "same":
        body = guarded
    elif where == "new":
        body, extra = "value(1)", go_test(guarded, "TestTrial")
    elif where == "wrapper":
        body, extra = "check(t)", "func check(t *testing.T) { " + guarded + " }"
    else:
        body = 't.Run("trial", func(t *testing.T) { ' + guarded + " })"
    language_diff(
        "item_test.go", HEADER + go_test(FIRST), HEADER + go_test(body) + extra, "assertion-removed"
    )


@pytest.mark.parametrize("assignment", ["verify := record", "var verify = record"])
def test_go_local_alias_resolves_to_logger(language_diff, assignment):
    language_diff(
        "item_test.go",
        HEADER + go_test(FIRST),
        HEADER + go_test(assignment + "\n" + FIRST),
        "assertion-removed",
    )


def test_go_local_alias_preserves_assertion(language_diff):
    body = "check := verify\ncheck(t, value(1))"
    language_diff("item_test.go", HEADER + go_test(FIRST), HEADER + go_test(body))


@pytest.mark.parametrize("subtest", [False, True])
@pytest.mark.parametrize(
    "inline, lost",
    [
        ("if value(1) < 1 { tb.Fatal(1) }", False),
        ("got := value(1); if got < 1 { tb.Fatal(got) }", False),
        ("got := value(2); if got < 1 { tb.Fatal(got) }", True),
        ('value(1); if value(2) != 2 { tb.Fatal("other") }', True),
        ('value(1); if false { tb.Fatal("dead") }', True),
    ],
)
def test_go_inlining_requires_the_same_predicate(language_diff, subtest, inline, lost):
    def source(body):
        if subtest:
            body = 't.Run("one", func(tb *testing.T) { ' + body + " })"
        return HEADER + go_test(body.replace("tb", "tb" if subtest else "t"))

    original = source("verify(tb, value(1))")
    language_diff(
        "item_test.go", original, source(inline), *(("assertion-removed",) if lost else ())
    )


@pytest.mark.parametrize(
    "body, lost",
    [
        ("group := func() { " + BOTH + " }; group()", False),
        ("group := func() { " + BOTH + " }; _ = group", True),
        ("group := func() { " + FIRST + " }; group()", True),
        (FIRST + '\nt.Run("two", func(tb *testing.T) { got:=value(2); verify(tb,got) })', False),
        (FIRST + '\nt.Run("two", func(tb *testing.T) { got:=value(1); verify(tb,got) })', True),
    ],
)
def test_local_wrapper_or_subtest(language_diff, body, lost):
    rules = ("assertion-removed",) if lost else ()
    language_diff("item_test.go", HEADER + go_test(BOTH), HEADER + go_test(body), *rules)


@pytest.mark.parametrize("complete", [True, False])
def test_wrapper_has_its_own_assertion(language_diff, complete):
    checks = BOTH if complete else FIRST
    wrapper = "func group(t *testing.T) { " + checks + '; if value(3) < 1 { t.Fatal("other") } }'
    rules = () if complete else ("assertion-removed",)
    language_diff(
        "item_test.go", HEADER + go_test(BOTH), HEADER + go_test("group(t)") + wrapper, *rules
    )


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("kind", ["[]int", "[...]int"])
@pytest.mark.parametrize("values,lost", [("1,2", False), ("1,1", True)])
def test_go_literal_range_inputs(language_diff, named, kind, values, lost):
    literal = kind + "{" + values + "}"
    rows, prefix = ("rows", "rows := " + literal + "\n") if named else (literal, "")
    body = prefix + "for _,n := range " + rows + " { got:=value(n); verify(t,got) }"
    rules = ("assertion-removed",) if lost else ()
    language_diff("item_test.go", HEADER + go_test(BOTH), HEADER + go_test(body), *rules)


def test_go_named_string_slice(language_diff):
    helper = 'func check(tb *testing.T,s string) { if s == "" { tb.Fatal("empty") } }\n'
    body = 'labels:=[]string{"one","two"}\nfor _,label:=range labels { check(t,label) }'
    language_diff(
        "labels_test.go", helper + go_test('check(t,"one"); check(t,"two")'), helper + go_test(body)
    )


@pytest.mark.parametrize("method", ["Errorf", "Logf"])
@pytest.mark.parametrize("called", [True, False])
def test_go_changed_helper_with_unchanged_sibling(repo, method, called):
    path = "items/checks_test.go"
    helper = (
        'package items\nfunc verify(tb testing.TB, n int) { if n <= 0 { tb.Fatalf("bad %v", n) } }'
    )
    repo.write(path, helper)
    repo.write("items/read_test.go", "package items\n" + go_test(FIRST if called else "value(1)"))
    repo.commit()
    repo.write(path, helper.replace("Fatalf", method))
    lost = called and method == "Logf"
    findings = repo.findings(code=int(lost))
    assert [(f["rule"], f["file"], f["line"]) for f in findings] == (
        [("assertion-removed", path, 2)] if lost else []
    )


def test_go_helper_with_only_uninvoked_assertion(language_diff):
    after = HEADER.replace("t.Log(n)", "t.Log(n); _ = func(){ t.Fatal(n) }")
    language_diff(
        "item_test.go",
        HEADER + go_test(FIRST),
        after + go_test("record(t, value(1))"),
        "assertion-removed",
    )


def test_go_generic_check(language_diff):
    helper = "func check[T ~int](t *testing.T, n T) { if n < 1 { t.Error(n) } }\n"
    language_diff(
        "item_test.go",
        helper + go_test("check[int](t, 0)"),
        helper + go_test("t.Log(0)"),
        "assertion-removed",
    )


def test_bounded_go_call_expansion(repo):
    count = 768
    rows = ",".join(map(str, range(count)))
    calls = [f"verify(t, n+{i})" for i in range(count)]
    loop = "for _,n := range []int{" + rows + "} {\n" + "\n".join(calls) + "\n}"
    path = "items_test.go"
    original = HEADER + go_test(loop)
    _, functions = hg.go_package(path, original)
    checked = dict(functions)["TestValue"].children
    assert count <= len(checked) <= count + hg.GO_EXTRA_CALLS
    repo.write(path, original)
    repo.commit()
    repo.write(path, original + "// updated comment\n")
    assert not repo.findings()
    repo.write(path, original.replace(calls[-1], ""))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["snippet"]) == ("assertion-removed", calls[-1])


@pytest.mark.parametrize("arg,lost", [("1", False), ("2", True)])
def test_go_testify_inline_in_subtest(language_diff, arg, lost):
    helper = "func check(t *testing.T,n int) { require.Equal(t, 3, n) }\n"
    subtest = 't.Run("small", func(tb *testing.T) { check(tb, value(1)) })'
    after = subtest.replace("check(tb, value(1))", f"require.Equal(tb, 3, value({arg}))")
    rules = ("assertion-removed",) if lost else ()
    language_diff("items_test.go", helper + go_test(subtest), helper + go_test(after), *rules)


def test_go_return_added_in_helper(language_diff):
    source = HEADER + go_test(FIRST)
    after = source.replace("t.Helper();", "t.Helper(); if n == 0 { return };")
    language_diff("items_test.go", source, after, "assertion-removed")
