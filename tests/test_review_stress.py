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


def test_many_js_edits(language_diff):
    old = "".join(f'test("q{i}", () => {{ expect(work({i})).toBe({i}); }});\n' for i in range(2000))
    language_diff("many.test.js", old, old.replace("work(", "read("))


def test_large_vitest_comment(language_diff):
    name = "vitest.config.js"
    old = "export default { test: { include: ['spec/**/*.test.js'] } }"
    new = old.replace("['spec", "[/*" + "x" * 1_600_000 + "*/ 'spec")
    language_diff(name, old, new)
