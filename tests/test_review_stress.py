"""Bounded CLI probes for the inputs that exposed slow or unsafe matching."""

import time

import pytest


@pytest.mark.parametrize("size", [128, 256, 512, 1024, 2048])
def test_padded_go_closure(repo, size):
    # Both comments become long whitespace runs. A nested diagnostic used to
    # make the failing comparison regex retry every pair of whitespace splits.
    pad = "/*" + "a" * size + "*/"

    def check(arg):
        return (
            f'if got := {pad} read({arg}); got != {pad} "abc" {{ t.Error(strings.TrimSpace(got)) }}'
        )

    path = "score_test.go"
    prefix = 'package score\nimport ("testing"; "strings")\nfunc TestRead(t *testing.T) {\n'
    repo.write(path, prefix + check('"a"') + "\n" + check('"b"') + "\n}")
    repo.commit()
    repo.write(
        path,
        prefix + "check := func(key string) { " + check("key") + ' }\ncheck("a")\ncheck("b")\n}',
    )
    start = time.monotonic()
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]
    assert time.monotonic() - start < 5


@pytest.mark.parametrize(
    "tests,rows,depth,width",
    [(2, 20_000, 1, 0), (500, 3000, 1, 0), (2, 2, 85, 0), (2, 200, 1, 2000)],
)
def test_large_pytest_rewrites(repo, tests, rows, depth, width):
    def value(i):
        return repr("a" * width) if width else str(i)

    def expr(arg):
        return "f(" * depth + arg + ")" * depth

    old = "\n".join(f"def test_{i}(): assert {expr(value(i))} == {i}" for i in range(tests))
    table = ", ".join(f"({value(i)}, {i})" for i in range(rows))
    new = f"import pytest\n@pytest.mark.parametrize('x, y', [{table}])\ndef test_all(x, y): assert {expr('x')} == y"
    repo.write("test_big.py", old)
    repo.commit()
    repo.write("test_big.py", new)
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"] * tests


def test_deep_python_is_reported(repo):
    repo.write("test_deep.py", "def test_x(): assert f(1)")
    repo.commit()
    repo.write("test_deep.py", "def test_x(): assert " + "not " * 500 + "f(1)")
    assert repo.report()["skipped_files"] == ["test_deep.py"]


def test_large_inline_data(repo):
    before = "\n".join(
        f"[Fact] public void T{i}() {{ Assert.Equal({i}, F({i})); }}" for i in range(200)
    )
    rows = "\n".join(f"[InlineData({i})]" for i in range(500))
    repo.write("TTests.cs", "public class T {\n" + before + "\n}")
    repo.commit()
    repo.write(
        "TTests.cs",
        "public class T {\n[Theory]\n"
        + rows
        + "\npublic void All(int x) { Assert.Equal(x, F(x)); } }",
    )
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"] * 200


def test_malformed_declarations_and_large_loops(repo):
    repo.write("A.cs", "public class Bad {}")
    repo.write("BTest.kt", "@Test fun old() {}")
    repo.write("c_test.go", "package p\nfunc TestX(t *testing.T) {}")
    repo.commit()
    repo.write(
        "A.cs",
        "public class Bad { [Theory] [InlineData(1)] public void M(int , ) { Assert.True(true); } }",
    )
    repo.write(
        "BTest.kt", "@Test fun f() { for (x in listOf(" + ", ".join(["1"] * 5000) + ")) { g(x) } }"
    )
    repo.write(
        "c_test.go",
        "package p\nfunc TestX(t *testing.T) {\n"
        + "if a := f(); a != 1 { t.Fatal(a) }\n" * 500
        + "}",
    )
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"]


def test_many_go_closure_calls(repo):
    prefix = 'package p\nimport "testing"\nfunc TestBig(t *testing.T) {\n'
    checks = "\n".join(
        f'if _, got := fetch("{i}"); got != 8 {{ t.Fatal(got) }}' for i in range(100)
    )
    calls = "\n".join(f'verify("{i}")' for i in range(100))
    repo.write("big_test.go", prefix + checks + "\n}")
    repo.commit()
    repo.write(
        "big_test.go",
        prefix
        + 'verify := func(s string) {\n t.Helper()\n if _, got := fetch(s); got != 8 { t.Errorf("bad", got) }\n}\n'
        + calls
        + "\n}",
    )
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]


def test_large_inline_go_table(repo):
    rows = "".join(f'    {{"k{i}", "k{i}"}},\n' for i in range(10_000))
    before = (
        'package p\nimport "testing"\nfunc TestKeys(t *testing.T) {\n'
        "  for _, x := range []struct{ k, want string }{\n"
        + rows
        + "  } { if get(x.k) != x.want { t.Error(x) } }\n}"
    )
    repo.write("keys_test.go", before)
    repo.write("keys.go", "package p\nfunc get(k string) string { return k }")
    repo.commit()
    repo.write("keys_test.go", before.replace('    {"k1", "k1"},\n', ""))
    repo.write("keys.go", 'package p\nfunc get(k string) string { return k + "" }')
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"]


def test_many_js_edits(language_diff):
    old = "".join(f'test("q{i}", () => {{ expect(work({i})).toBe({i}); }});\n' for i in range(2000))
    language_diff("many.test.js", old, old.replace("work(", "read("))


@pytest.mark.parametrize("files", [1500, 3500])
def test_selector_prefixes_skip_unrelated_paths(files, monkeypatch):
    from pathlib import PurePosixPath

    import honest_green as hg

    name = "vitest.config.js"
    paths = [PurePosixPath(f"src/data/{i}.js") for i in range(files)]
    paths.append(PurePosixPath("src/test/a.test.js"))
    template = "export default { test: { include: [%s] } }"
    extra = ", ".join(repr(f"pkg/{i}/**/*.test.js") for i in range(files // 5))
    old = template % (extra + ", 'src/test/**/*.test.js'")
    new = template % "'src/test/**/*.test.js'"
    report = hg.Report(hg.Change(name, name, old.encode(), new.encode()), [])
    # A full path x pattern scan would invoke the matcher millions of times.
    calls = 0
    match = hg.component_match

    def counted(parts, pattern):
        nonlocal calls
        calls += 1
        return match(parts, pattern)

    monkeypatch.setattr(hg, "component_match", counted)
    hg.audit_selectors(report, name, old, new, paths)
    assert not report.findings
    assert calls < files
    paths.append(PurePosixPath("pkg/1/a.test.js"))
    hg.audit_selectors(report, name, old, new, paths)
    assert [f.rule for f in report.findings] == ["test-config-loosened"]


def test_large_vitest_tree_and_empty_includes(repo):
    name = "vitest.config.js"
    template = "export default { test: { include: [%s] } }"
    repo.write(name, template % "'spec/**/*.test.js'")
    for i in range(2000):
        repo.write(f"spec/unit/f{i}.test.js", "")
    repo.write("spec/extra.test.js", "")
    repo.commit()
    for selector in ("'spec/unit/**/*.test.js'", ""):
        repo.write(name, template % selector)
        (finding,) = repo.findings()
        assert finding["rule"] == "test-config-loosened"
        assert "spec/extra.test.js" in finding["message"]
