"""Credit concrete executions once and only within the relevant test scope."""

import pytest


def check_refactor(repo, path, old, new, *losses):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    assert not repo.findings("--fail-on", "low")
    for loss in losses:
        repo.write(path, loss)
        assert {f["rule"] for f in repo.findings(code=1)} & {"assertion-removed", "test-removed"}


def test_pytest_boolean_rows(repo):
    old = """\
def test_positive():
    assert valid('A')
    assert valid('B')
def test_negative():
    assert not valid('C')
"""
    new = """\
import pytest
@pytest.mark.parametrize("word, ok", [('A', True), ('B', True), ('C', False)])
def test_letters(word, ok):
    assert valid(word) is ok
"""
    check_refactor(
        repo,
        "test_words.py",
        old,
        new,
        new.replace("('B', True), ", ""),
        new.replace("False", "True"),
        new.replace("'A'", "'B'"),
    )


def test_pytest_local_per_row(repo):
    old = """\
def test_text():
    x = parse(1)
    assert str(x) == '1'
    x = parse('1')
    assert str(x) == '1'
"""
    new = """\
import pytest
@pytest.mark.parametrize("item", [1, '1'])
def test_text(item):
    assert str(parse(item)) == '1'
"""
    check_refactor(
        repo,
        "test_text.py",
        old,
        new,
        new.replace("[1, '1']", "[1]"),
        new.replace("parse(item)", "parse(1)"),
    )


def test_combined_checks_cannot_be_spent_twice(repo):
    old = "def test_a(): assert poll() == 3\ndef test_b(): assert poll() == 3"
    new = "def test_a(): assert poll() == 3; assert poll() == 3"
    check_refactor(
        repo,
        "test_poll.py",
        old,
        new,
        "def test_a(): assert poll() == 3",
        new.replace("; assert poll() == 3", "; assert poll() == 4"),
    )


@pytest.mark.parametrize("static", [True, False])
def test_helper_must_run_with_original_binding(repo, static):
    old = "def test_flags():\n    item = fetch()\n    assert item.a\n    assert item.b"
    helper = "def check(item):\n    assert item.a\n    assert item.b"
    if static:
        old = "class TestFlags:\n    " + old.replace("flags()", "flags(self)").replace(
            "\n", "\n    "
        )
        new = (
            "class TestFlags:\n    @staticmethod\n    "
            + helper.replace("\n", "\n    ")
            + "\n    def test_flags(self):\n        item = fetch()\n        self.check(item)"
        )
        call = "self.check(item)"
    else:
        call = "check(fetch())"
        new = helper + "\ndef test_flags():\n    " + call
    check_refactor(
        repo,
        "test_flags.py",
        old,
        new,
        new.replace(call, "pass"),
        new.replace(call, "check(other)"),
        new.replace("assert item.b", "assert item.a"),
    )


def test_inline_data_must_reconstruct_each_fact(repo):
    old = """\
[Fact] public void A() { Run(1, 4).ShouldBeTrue(); }
[Fact] public void B() { Run(2, 5).ShouldBeTrue(); }
"""
    new = """\
[Theory]
[InlineData(1, 4)]
[InlineData(2, 5)]
public void Bounds(int first, int last) { Run(first, last).ShouldBeTrue(); }
"""
    check_refactor(
        repo,
        "BoundsTests.cs",
        old,
        new,
        new.replace("[InlineData(2, 5)]", ""),
        new.replace("2, 5", "1, 4"),
        new.replace("True", "False"),
    )


def test_value_source_consumes_only_extracted_checks(repo):
    old = '@Test void colors() { assertTrue(ok("red")); assertTrue(ok("green")); assertFalse(ok("gray")); }'
    new = """\
@ParameterizedTest
@ValueSource(strings = {"red", "green"})
void valid(String s) { assertTrue(ok(s)); }
@Test void colors() { assertFalse(ok("gray")); }
"""
    check_refactor(
        repo,
        "ColorsTest.java",
        old,
        new,
        new.replace(', "green"', ""),
        new.replace('assertFalse(ok("gray"));', ""),
        new.replace("True", "False"),
        new.replace("ok(s)", 'ok("red")'),
    )


def test_kotlin_list_of_calls(repo):
    old = """\
@Test fun low() { exercise(Int.SIZE_BITS - 1) }
@Test fun high() { exercise(Int.SIZE_BITS + 1) }
"""
    new = """\
@Test fun both() {
    val n = Int.SIZE_BITS
    for (count in listOf(n - 1, n, n + 1)) { exercise(count) }
}
"""
    check_refactor(
        repo,
        "WidthsTest.kt",
        old,
        new,
        new.replace("n - 1, ", ""),
        new.replace("exercise(count)", "exercise(n)"),
    )


def test_phpunit_identity_constraint(language_diff):
    old = "public function testRef() { self::assertSame($a, $b); }"
    new = "public function testRef() { self::assertThat($b, self::identicalTo($a)); }"
    language_diff("RefTest.php", old, new)


def test_phpunit_weaker_constraint(language_diff):
    old = "public function testRef() { self::assertSame($a, $b); }"
    new = "public function testRef() { self::assertThat($b, self::isInstanceOf(Ref::class)); }"
    language_diff("RefTest.php", old, new, "assertion-weakened")


def test_go_local_check_requires_every_call(repo):
    start = "func TestFetch(t *testing.T) {\n setup()\n"
    old = (
        start
        + "\n".join(
            f'if _, got := fetch("{key}"); got != 8 {{ t.Fatal(got) }}' for key in ("p", "q")
        )
        + "\n}"
    )
    new = (
        start
        + """\
 verify := func(name string) {
   t.Helper()
   if _, got := fetch(name); got != 8 { t.Errorf("bad %d", got) }
 }
 verify("p")
 verify("q")
}"""
    )
    check_refactor(
        repo,
        "fetch_test.go",
        old,
        new,
        new.replace('verify("p")', ""),
        new.replace('verify("q")', 'verify("p")'),
        new.replace("!= 8", "!= 7"),
        new.replace('verify("p")', 'return\n verify("p")'),
    )


def test_inline_string_rows_include_input_and_output(repo):
    start = "func TestParse(t *testing.T) {\n"
    old = (
        start
        + """\
 if a := parse("ok"); a != "yes" { t.Fatal(a) }
 if a := parse("bad"); a != "no" { t.Fatal(a) }
}"""
    )
    new = (
        start
        + """\
 for _, x := range []struct{ arg, result string }{
   {"ok", "yes"},
   {"bad", "no"},
 } {
   if b := parse(x.arg); b != x.result { t.Error(b) }
 }
}"""
    )
    check_refactor(
        repo,
        "parse_test.go",
        old,
        new,
        new.replace('{"bad", "no"},', ""),
        new.replace('"no"', '"yes"'),
        new.replace("parse(x.arg)", "parse(x.result)"),
    )


def test_rust_closure_preserves_order(repo):
    old = '#[test]\nfn items() { assert_eq!(read(), "a"); assert_eq!(read(), "b"); }'
    new = """\
#[test]
fn items() {
    let mut check = |value: &str| { assert_eq!(read(), value); };
    check("a");
    check("b");
}"""
    check_refactor(
        repo,
        "tests/items.rs",
        old,
        new,
        new.replace('check("b");', ""),
        new.replace('check("a");', 'check("b");'),
        new.replace("read()", "other()"),
    )


def test_kotlin_extracted_loop_is_called_with_same_arguments(repo):
    checks = """\
for (n in 0 until count) { assertEquals(n, stream.next()) }
assertEquals(-1, stream.next())
"""
    start = "@Test fun data() { val stream = open(); val count = 3; "
    new = (
        start
        + "verifyAll(stream, count) }\nprivate fun verifyAll(stream: Source, count: Int) { "
        + checks
        + "}"
    )
    check_refactor(
        repo,
        "StreamTest.kt",
        start + checks + "}",
        new,
        new.replace("verifyAll(stream, count)", ""),
        new.replace("stream, count)", "stream, 0)"),
        new.replace("0 until", "1 until"),
    )


@pytest.mark.parametrize("operand", ["$different", "$actual"])
def test_phpunit_changed_identity_is_not_a_refactor(language_diff, operand):
    old = "public function testRef() { self::assertSame($original, $actual); }"
    new = old.replace(
        "assertSame($original, $actual)", f"assertThat($actual, self::identicalTo({operand}))"
    )
    language_diff("RefTest.php", old, new, "assertion-weakened")
