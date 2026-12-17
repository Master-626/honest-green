"""Distinguish discarded failures from propagation, inspection and unrelated handlers."""

import pytest


@pytest.mark.parametrize(
    "path,template,check,swallow,control",
    [
        (
            "test_read.py",
            "def test_read():\n    %s",
            "assert read()",
            "try: assert read()\n    except AssertionError: return",
            "try: assert read()\n    except ValueError: return",
        ),
        (
            "read.test.js",
            "it('reads', () => { %s })",
            "expect(read()).toBe(2)",
            "try { expect(read()).toBe(2) } catch (e) { console.warn(e.message) }",
            "try { expect(read()).toBe(2) } catch (e) { console.warn(e.message); throw e }",
        ),
        (
            "ReadTests.cs",
            "[Fact] public void Check() { %s }",
            "Assert.True(Read());",
            "try { Assert.True(Read()); } catch (Exception e) { Console.WriteLine(e.Message); }",
            "try { Assert.True(Read()); } catch (Exception e) { Console.WriteLine(e); throw; }",
        ),
        (
            "ReadTest.java",
            "@Test void check() { %s }",
            "assertTrue(read());",
            "try { assertTrue(read()); } catch (AssertionError e) { System.err.println(e.getMessage()); }",
            "try { assertTrue(read()); } catch (Exception e) { System.err.println(e.getMessage()); }",
        ),
        (
            "ReadTest.kt",
            "@Test fun check() { %s }",
            "assertTrue(read())",
            "try { assertTrue(read()) } catch (e: AssertionError) { println(e) }",
            "try { assertTrue(read()) } catch (e: AssertionError) { println(e)\n throw e }",
        ),
        (
            "read.test.ts",
            "test('reads', () => { %s })",
            "assert.equal(read(), 2)",
            "try { assert.equal(read(), 2) } catch (e) { console.error(e) }",
            "try { assert.equal(read(), 2) } catch (e) { console.error(e)\n throw e }",
        ),
    ],
)
def test_discard_or_propagate(repo, path, template, check, swallow, control):
    repo.write(path, template % check)
    repo.commit()
    repo.write(path, template % control)
    assert not repo.findings("--fail-on", "low")
    repo.write(path, template % swallow)
    assert [f["rule"] for f in repo.findings(code=1)] == ["exception-swallowed"]
    repo.commit()
    repo.write(path, template % (swallow + "  "))
    assert not repo.findings("--fail-on", "low")


@pytest.mark.parametrize(
    "path,template,check,control",
    [
        (
            "test_read.py",
            "from contextlib import suppress as ignore\ndef test_read():\n    %s",
            "assert read()",
            "with ignore(OSError): assert read()",
        ),
        (
            "test_read.py",
            "import contextlib\ndef test_read():\n    %s",
            "assert read()",
            "with contextlib.suppress(Exception): close()\n    assert read()",
        ),
        (
            "ReadTest.kt",
            "@Test fun check() { for (k in keys) { %s } }",
            "assertTrue(read(k))",
            "try { assertTrue(read(k)) } catch (e: AssertionError) { throw e }",
        ),
        (
            "ReadTest.kt",
            "@Test fun check() { %s }",
            "assertTrue(read())",
            "runCatching { assertTrue(read()) }.onFailure { println(it.message) }.getOrThrow()",
        ),
        (
            "read_test.go",
            "func TestRead(t *testing.T) { %s\n read() }",
            "",
            "defer func() { if r := recover(); r != nil { panic(r) } }()",
        ),
        (
            "read_test.go",
            "func TestRead(t *testing.T) { %s\n read() }",
            "",
            "defer func() { if p := recover(); p != nil { t.Log(p); t.Fail() } }()",
        ),
        (
            "tests/read.rs",
            "#[test] fn read_data() { %s }",
            "assert!(read());",
            "std::panic::catch_unwind(|| { assert!(read()); }).unwrap();",
        ),
        (
            "tests/read.rs",
            "#[test] fn read_data() { %s }",
            "assert!(read());",
            'if std::panic::catch_unwind(|| assert!(read())).is_err() { panic!("oops"); }',
        ),
    ],
)
def test_checked_or_unrelated_handler(language_diff, path, template, check, control):
    language_diff(path, template % check, template % control)


def test_rejected_promise_replaced(repo):
    path = "read.test.ts"
    test = "test('bad input', async () => { await %s; })"
    repo.write(path, test % "expect(load()).rejects.toThrow()")
    repo.commit()
    repo.write(
        path, test % "expect(load()).rejects.toThrow(); await close().catch(() => undefined)"
    )
    assert not repo.findings("--fail-on", "low")
    repo.write(path, test % "load().catch(() => undefined)")
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]


def test_suppress_parameter_shadows_import(language_diff):
    prefix = "from contextlib import suppress\ndef test_read(suppress):\n    "
    language_diff(
        "test_read.py",
        prefix + "assert ready()",
        prefix + "with suppress(AssertionError): assert ready()",
    )


@pytest.mark.parametrize("handler", ["(err) => null", "err => undefined", "() => {}"])
def test_promise_discard_forms(repo, handler):
    path = "read.test.ts"
    template = "test('bad input', async () => { await %s; })"
    repo.write(path, template % "expect(load()).rejects.toThrow()")
    repo.commit()
    repo.write(path, template % f"load().catch({handler})")
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]


@pytest.mark.parametrize(
    "path,before,after",
    [
        (
            "test_something.py",
            "def test_x():\n    try: assert x\n    except Exception: return",
            "def test_x():\n    try: assert x\n    except Exception: pass",
        ),
        (
            "PollTests.cs",
            "[Fact] public void Poll() { try { Assert.True(x); } catch (Exception e) { Console.WriteLine(e); } }",
            "[Fact] public void Poll() { try { Assert.True(x); } catch (Exception e) {} }",
        ),
    ],
)
def test_log_or_return_cannot_cancel_empty_handler_finding(language_diff, path, before, after):
    language_diff(path, before, after, "exception-swallowed")


def test_multiline_handler_and_waiver(repo):
    path = "test_read.py"
    old = "def test_read():\n    assert ready()"
    repo.write(path, old)
    repo.commit()
    wrapper = "    try:\n        assert ready()\n    except BaseException:\n        return"
    repo.write(path, old.replace("    assert ready()", wrapper))
    (finding,) = repo.findings(code=1)
    assert finding["line"] == 4
    assert finding["rule"] == "exception-swallowed"
    reason = "fixture documents the old behavior"
    allowed = wrapper.replace(
        "BaseException:", f"BaseException:  # honest-green: allow exception-swallowed -- {reason}"
    )
    repo.write(path, old.replace("    assert ready()", allowed))
    assert repo.findings() == [
        dict(finding, suppressed=True, reason=reason, snippet=allowed.splitlines()[2].strip())
    ]
