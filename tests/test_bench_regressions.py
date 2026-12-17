"""Small counterexamples from the historical and mutation benchmarks."""

import pytest


@pytest.mark.parametrize(
    "command, change",
    [
        ("MODE=ci PATH=$HOME/bin:$PATH make smoketest", " || true"),
        ("make -s integration_tests", "; true"),
        ("make -C backend unit-tests", " || exit 0"),
        ("make -j 4 alltests", " || true"),
        ("npm run api:test", " || exit 0"),
        ("./scripts/e2e-tests.sh", " || true"),
        ("./ci/runtests", " || true"),
        ("make unit-test", "\n  continue-on-error: true"),
        ("timeout 300 make test", " || true"),
        ("sudo ./scripts/test.sh", " || true"),
        ("docker compose exec -T api npm test", " || true"),
        ("docker run --rm app npm run smoketest", " || true"),
    ],
)
def test_ci_ignores_custom_test_target(language_diff, command, change):
    run = "- run: " + command
    language_diff(".github/workflows/build.yml", run, run + change, "ci-neutered")


@pytest.mark.parametrize(
    "command",
    [
        "make docs || true",
        "make publish-latest || true",
        "npm run attest || true",
        "make upload-test-results || true",
        "echo make smoketest || true",
        "cat scripts/e2e-tests.sh || true",
        "cat scripts/system-tests.sh || true",
        "timeout 60 echo make smoketest || true",
        "docker run --rm app cat scripts/system-tests.sh || true",
        "make smoketest; make clean || true",
        "make clean || true; make smoketest",
        "make smoketest\n- run: make docs\n  continue-on-error: true",
    ],
)
def test_ci_ignores_only_a_non_test_command(language_diff, command):
    language_diff(".github/workflows/build.yml", "", "- run: " + command)


@pytest.mark.parametrize(
    "check",
    [
        'if err != nil { tb.Errorf("failed: %v", err) }',
        'if err == nil { tb.Fatal("missing error") }',
        "require.NoError(tb, err)",
    ],
)
def test_go_dropped_helper_call_leaves_execution(repo, check):
    path = "client_test.go"
    source = f"""
        package client
        func verify(err error, tb *testing.T) {{ {check} }}
        func TestSend(t *testing.T) {{
            err := send()
            verify(err, t)
        }}
        func TestReceive(t *testing.T) {{ verify(receive(), t) }}
    """
    repo.write(path, source)
    repo.commit()
    repo.write(path, source.replace("err := send()\n            verify(err, t)", "send()"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"
    assert finding["snippet"] == "verify(err, t)"
    assert "TestSend" in finding["message"]


@pytest.mark.parametrize(
    "folder, package, lost",
    [("", "client", True), ("pkg/", "client", True), ("pkg/", "client_test", False)],
)
def test_go_sibling_helper_stays_in_its_package(repo, folder, package, lost):
    helper = folder + "check_test.go"
    repo.write(
        helper,
        f"package {package}\nfunc verify(t *testing.T, n int) {{ if n < 1 {{ t.Fatal(n) }} }}",
    )
    path = folder + "client_test.go"
    source = """
        package client
        func TestSizes(t *testing.T) {
            verify(t, size(a))
            verify(t, size(b))
        }
    """
    repo.write(path, source)
    repo.commit()
    repo.write(path, source.replace("verify(t, size(a))", "size(a)"))
    repo.git("add", path)
    repo.write(helper, "package client\nfunc verify(t *testing.T, n int) { t.Log(n) }")
    findings = repo.findings("--staged", code=int(lost))
    assert [(f["rule"], f["snippet"]) for f in findings] == (
        [("assertion-removed", "verify(t, size(a))")] if lost else []
    )


@pytest.mark.parametrize(
    "body, before, after",
    [
        ('t.Helper(); t.Log("t.Error()") /* t.Fatal() */', "record(t, n)", "log(n)"),
        ("if n != 1 { t.Error(n) }", "obj.record(t, n)", "log(n)"),
        ("if n != 1 { t.Error(n) }", "record(t, n)", "if n != 1 { t.Error(n) }"),
        ("if n == 0 { t.Fatal(n) }", "record(t, n)", "if n == 0 { t.Fatal(n) }"),
        ("t.Error(n)", "record(t, n)", 't.Run("value", func(t *testing.T) { record(t, n) })'),
    ],
)
def test_go_helper_call_without_lost_check(language_diff, body, before, after):
    helper = f"func record(t *testing.T, n int) {{ {body} }}\n"
    case = f"func TestSize(t *testing.T) {{ n := size(); {before} }}"
    language_diff("size_test.go", helper + case, helper + case.replace(before, after))


def test_go_renamed_caller_retains_helper_check(language_diff):
    helper = "func check(t *testing.T, n int) { if n < 1 { t.Fatal(n) } }\n"
    case = "func TestSize(t *testing.T) { check(t, size()) }"
    added = "func TestSize(t *testing.T) { size() }\n"
    language_diff("size_test.go", helper + case, helper + added + case.replace("Size", "Count"))


@pytest.mark.parametrize("file", ["response.test.js", "response.spec.ts"])
def test_lost_http_response_expectation(language_diff, file):
    original = """
        it('sends data', done => {
          client.post('/items')
            .set('Accept', mime())
            .expect(201)
            .expect({items: [1, 2]}, done);
        });
    """
    after = original.replace(".expect({items: [1, 2]}, done)", ".end(done)")
    (finding,) = language_diff(file, original, after, "assertion-removed")
    assert finding["snippet"] == ".expect({items: [1, 2]}, done);"


@pytest.mark.parametrize(
    "before, after",
    [
        ("agent.get('/')", "agent.get('/').end(done)"),
        ("agent.get('/').expect(200, done)", "agent.get('/').expect(200).end(done)"),
        ("agent.get('/').expect(200).expect('ok', done)", "agent.get('/').expect(200, 'ok', done)"),
        ("agent.get('/'); parser.expect(token)", "agent.get('/').end(done)"),
        ("mock().expect(call)", "mock().end(done)"),
    ],
)
def test_end_without_lost_response_check(language_diff, before, after):
    source = f"it('request', done => {{ {before} }})"
    language_diff("api.test.js", source, source.replace(before, after))


def test_wrapped_request_keeps_status_and_regex_check(language_diff):
    source = "it('path', done => agent.get('/').expect(302, /page/, done))"
    wrapped = source.replace("agent.get('/')", "fetchPage(agent)").replace("/page/", r"/page\//")
    language_diff("api.test.js", source, wrapped)


def test_response_loses_body_but_keeps_status(language_diff):
    source = "it('reads', done => agent.get('/').expect(200, 'ok', done))"
    language_diff("api.test.js", source, source.replace("'ok', ", ""), "assertion-removed")


def test_renamed_response_test_with_extra_header_check(language_diff):
    source = "it('path', done => { agent.get('/').expect(200, 'ok', done) })"
    extra = source.replace("'path'", "'path and headers'").replace(
        ".expect", ".expect('Content-Type', /text/).expect"
    )
    language_diff("api.test.js", source, extra)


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


@pytest.mark.parametrize(
    "attribute,skipped",
    [
        ("[JsonObject(MissingMemberHandling = MissingMemberHandling.Ignore)]", False),
        ("[Options(Mode.Explicit)]", False),
        ('[TestCase(1, Ignore = "offline")]', True),
        ('[Test, NUnit.Framework.IgnoreAttribute("offline")]', True),
    ],
)
def test_csharp_ignore_attribute_or_enum(language_diff, attribute, skipped):
    original = "[Test] public void Read() { Assert.AreEqual(1, ReadValue()); }"
    edit = (
        original.replace("[Test]", attribute)
        if skipped
        else original + "\n" + attribute + " class Model {}"
    )
    rules = ["test-skipped"] if skipped else []
    language_diff("ParserTests.cs", original, edit, *rules)


def test_rspec_duplicate_titles_keep_their_context(repo):
    path = "spec/values_spec.rb"
    first = 'context "strings" do\n  it "matches" do\n    expect(text).to eq("a")\n  end\nend\n'
    second = 'context "arrays" do\n  it "matches" do\n    expect(values).to eq([1])\n  end\nend\n'
    repo.write(path, first + second)
    repo.commit()
    renamed = first.replace('"matches"', '"matches text"').replace(
        'eq("a")', 'eq("a")\n    expect(text.size).to eq(1)'
    )
    repo.write(path, renamed + second)
    assert not repo.findings()
    repo.write(path, renamed)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-removed"


def test_rspec_new_group_does_not_reintroduce_old_constant_check(repo):
    path = "spec/matcher_spec.rb"
    original = (
        'describe "falsy" do\n  it "accepts false" do\n    expect(false).to be_falsy\n  end\nend\n'
    )
    extra = original.replace('"falsy"', '"truthy"').replace("to be_falsy", "not_to be_truthy")
    repo.write(path, original)
    repo.commit()
    repo.write(path, extra + original)
    assert not repo.findings()
    repo.write(path, extra.replace("not_to be_truthy", "to be_falsy") + original)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"


def test_nunit_rename_and_swap_expected_actual(repo):
    path = "MergeTests.cs"
    original = (
        "[Test] public void Merge() { var a = Build(); Assert.AreEqual(a, new List { 1, 2 }); }"
    )
    repo.write(path, original)
    repo.commit()
    renamed = original.replace("Merge()", "MergeList()").replace(
        "a, new List { 1, 2 }", "new List { 1, 2 }, a"
    )
    repo.write(path, renamed)
    assert not repo.findings()
    repo.write(path, renamed.replace("1, 2", "1"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-removed"


@pytest.mark.parametrize(
    "body,after,flag",
    [
        ("trigger();", "$this->assertSame(3, $trace[0]);", False),
        ("$this->assertTrue(run());", "$this->assertSame(3, $trace[0]);", True),
        ("trigger();", "$this->assertSame(3, $other[0]);", True),
        ("trigger();", "$trace = other(); $this->assertSame(3, $trace[0]);", True),
    ],
)
def test_php_captured_exception_supplies_checked_value(language_diff, body, after, flag):
    source = (
        "public function testTrace() { try { " + body + " } catch (\\Throwable $e) {} "
        "$trace = format(['error' => $e]); " + after + " }"
    )
    rules = ["exception-swallowed"] if flag else []
    language_diff("TraceTest.php", "", source, *rules)


def test_rspec_move_and_rename_described_class(repo):
    source = """
        RSpec.describe OldMatcher do
          it "renders" do
            expect(render()).to eq("ok")
          end
        end
    """
    retained = 'it "matches" do\n  expect(value).to eq(1)\nend\n'
    repo.write("spec/old_spec.rb", retained + source)
    repo.commit()
    repo.write("spec/old_spec.rb", retained)
    repo.write("spec/new_spec.rb", source.replace("OldMatcher", "NewMatcher"))
    assert not repo.findings()
