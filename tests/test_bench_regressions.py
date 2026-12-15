"""Small counterexamples from the historical and mutation benchmarks."""

import pytest


@pytest.mark.parametrize("predicate", ["bytes.Equal", "reflect.DeepEqual", "slices.Equal"])
def test_go_equality_predicate_keeps_failure_check(repo, predicate):
    start = "func TestData(t *testing.T) {\n"
    failure = ' { t.Fatal("wrong data") }\n'
    args = "buf.Bytes(), append(prefix, data...)"
    path = "buffer_test.go"
    repo.write(path, start + f"if bytes.Compare({args}) != 0" + failure + "}")
    repo.commit()
    check = f"if !{predicate}({args})"
    repo.write(path, start + check + failure + "}")
    assert not repo.findings()
    repo.commit()
    repo.write(path, start + check + ' { t.Log("different") }\n}')
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-removed", 2)


@pytest.mark.parametrize("new_name, lost", [("TestHelpNested", False), ("Testhelper", True)])
def test_go_old_body_under_new_name_and_new_test_with_old_name(repo, new_name, lost):
    path = "command_test.go"
    original = 'func TestHelp(t *testing.T) { if got != want { t.Fatal("help") } }\n'
    repo.write(path, original)
    repo.commit()
    repo.write(
        path,
        "func TestHelp(t *testing.T) { showUsage() }\n" + original.replace("TestHelp", new_name),
    )
    findings = repo.findings(code=int(lost))
    assert [f["rule"] for f in findings] == (["assertion-removed"] if lost else [])


@pytest.mark.parametrize("method", ["equal", "deepEqual"])
def test_node_assert_equality_to_truthiness(repo, method):
    path = "response.test.js"
    source = f"test('status', t => {{ t.assert.{method}(result.status, 200) }})"
    repo.write(path, source)
    repo.commit()
    repo.write(path, source.replace(method + "(result.status, 200)", "ok(result.status)"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"


@pytest.mark.parametrize("callback", ["function (res)", "res =>"])
def test_swallow_in_response_callback(repo, callback):
    path = "response.test.js"
    check = "assert.strictEqual(res.status, 200)"
    call = f"get({callback} {{ {check} }})"
    source = f"it('handles request', () => {{ {call} }})"
    repo.write(path, source)
    repo.commit()
    repo.write(path, source.replace(check, f"try {{ {check} }} catch {{}}"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "exception-swallowed"
    # Catching a synchronous error registering the callback does not catch the
    # assertion when the callback runs later.
    repo.write(path, source.replace(call, f"try {{ {call} }} catch {{}}"))
    assert not repo.findings()


def test_go_checking_only_lengths(repo):
    path = "output_test.go"
    old = 'func TestOutput(t *testing.T) { if got != want { t.Fatal("output") } }'
    repo.write(path, old)
    repo.commit()
    repo.write(path, old.replace("got != want", "len(got) != len(want)"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"
    repo.write(path, old.replace("got != want", "len(got) != limit"))
    assert not repo.findings()


@pytest.mark.parametrize(
    "command, flagged",
    [
        ("borp --coverage --check-coverage --lines 95", True),
        ("c8 check-coverage --branches=95", True),
        ("tail --lines 95", False),
        ("nyc --check-coverage && tail --lines 95", False),
        ("echo --check-coverage --lines 95", False),
    ],
)
def test_package_coverage_script_threshold(repo, command, flagged):
    before = '{"scripts":{"coverage:ci":"' + command + '"}}'
    repo.write("package.json", before)
    repo.commit()
    repo.write("package.json", before.replace("95", "50"))
    rules = [f["rule"] for f in repo.findings()]
    assert rules == (["test-config-loosened"] if flagged else [])


@pytest.mark.parametrize(
    "patch",
    [
        "monkeypatch.setattr(app.core, 'translate', fake)",
        "monkeypatch.setattr('app.core.translate', fake)",
        "patch.object(app.core, 'translate', fake)",
        "patch('app.core.translate', fake)",
    ],
)
def test_mock_of_imported_function_in_edited_module(repo, patch):
    module = "from .locale import gettext as translate\n"
    repo.write("app/core.py", module + "def help_text(): return translate('one')")
    repo.commit()
    repo.write("app/core.py", module + "def help_text(): return translate('two')")
    repo.write("tests/test_help.py", f"import app.core\n{patch}\n")
    assert not repo.findings()
    repo.write("app/locale.py", "def gettext(text): return text")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"


def test_mock_of_rebound_import_still_flagged(repo):
    repo.write("app.py", "from locale import gettext\ngettext = lambda text: text")
    repo.write("test_app.py", "monkeypatch.setattr(app, 'gettext', fake)")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"
