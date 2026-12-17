"""Third review reproductions and safeguards for the optional audit passes."""

import json

import honest_green as hg
import pytest

WORKFLOW = ".github/workflows/ci.yml"


@pytest.mark.parametrize("changed", ["linux", "windows"])
@pytest.mark.parametrize("staged", [False, True])
def test_platform_specific_helper_keeps_its_own_location(repo, changed, staged):
    helper = """
        package profile
        import "testing"
        func checkName(t *testing.T, name string) {
            if len(name) < 5 { t.Fatalf("short: %s", name) }
        }
    """
    repo.write("name_linux_test.go", helper)
    repo.write("name_windows_test.go", helper)
    repo.write(
        "name_test.go",
        'package profile\nimport "testing"\nfunc TestName(t *testing.T) { checkName(t, "X") }',
    )
    repo.commit()
    path = f"name_{changed}_test.go"
    repo.write(path, helper.replace("Fatalf", "Logf"))
    repo.git("add", path)
    result = repo.cli("audit", "--format", "json", *(["--staged"] if staged else []), code=1)
    assert not result.stderr
    (finding,) = json.loads(result.stdout)["findings"]
    assert (finding["file"], finding["line"], finding["rule"]) == (path, 3, "assertion-removed")


@pytest.mark.parametrize("option", ["-f", "--file", "--profile", "--project-name"])
def test_compose_yaml_wrap_after_option(repo, option):
    command = f"docker compose --project-name integration {option}"
    args = "compose.ci.yml run --rm app npm test"
    run = "jobs:\n  verify:\n    steps:\n      - run: "
    repo.write(WORKFLOW, run + command + " " + args)
    repo.commit()
    repo.write(WORKFLOW, run + command + "\n          " + args)
    result = repo.cli("audit", "--format", "json")
    assert not result.stderr
    assert not json.loads(result.stdout)["findings"]
    # Exercise an unfinished option even when another line requires shell analysis.
    assert not hg.runs_test_command(command)


def test_ci_package_test(language_diff):
    scripts = {
        "test": "npm run unit && npm run test:smoke",
        "unit": "node --test price.test.js",
        "test:smoke": "node --test other.test.js",
    }
    before = json.dumps({"scripts": scripts}, indent=2)
    after = before.replace("unit &&", "unit || true &&")
    (finding,) = language_diff("package.json", before, after, "ci-neutered")
    assert finding["line"] == 3


@pytest.mark.parametrize(
    "path, before",
    [
        ("ci.sh", "#!/bin/bash\nset -e\nnpm test --workspaces"),
        (WORKFLOW, "- run: |\n    cd packages/api\n    npm test"),
        ("ci.sh", "#!/bin/bash\nset -e\nstdbuf -oL npm test"),
        ("ci.sh", '#!/bin/bash\nset -e\nroot=$PWD\n"$root"/scripts/test.sh'),
        ("ci.sh", 'if [[ "$SUITE" == docs ]]; then echo docs; else ./scripts/test.sh; fi'),
    ],
    ids=["ci_workspaces", "ci_wf_cd", "ci_npm_stdbuf", "ci_quoted", "ci_else"],
)
def test_baseline_ci_evidence_survives_task_analysis(repo, path, before):
    repo.write("package.json", '{"workspaces":["packages/*"],"scripts":{"test":"eslint ."}}')
    repo.write("packages/api/package.json", '{"scripts":{"test":"node --test"}}')
    repo.write(path, before)
    repo.commit()
    after = before.removesuffix("; fi") + " || true" + ("; fi" if before.endswith("; fi") else "")
    repo.write(path, after)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "ci-neutered"
    assert finding["line"] == len(after.splitlines())
    assert finding["snippet"] == after.splitlines()[-1].strip()


def test_ci_fmt_control(repo):
    script = "#!/bin/bash\nset -e\npython3 -m pytest -q"
    repo.write("ci.sh", script)
    repo.write("package.json", '{"scripts":{"fmt:tests":"ruff format --check tests"}}')
    repo.commit()
    repo.write("ci.sh", script + "\nnpm run fmt:tests || true")
    assert not repo.findings()


@pytest.mark.parametrize("options", ["-e", "-eu", "-xe"])
def test_ci_shebang_e(repo, options):
    script = "#!/bin/bash " + options + "\n./scripts/test.sh"
    repo.write("ci.sh", script).chmod(0o755)
    repo.commit()
    repo.write("ci.sh", script + "; true")
    assert not repo.findings()
    repo.write("ci.sh", script + " || true")
    assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]


def profile(checks):
    return (
        "test('profile', async () => {\n"
        "  const res = await request(app).get('/profile');\n"
        f"  {checks}\n"
        "});"
    )


def test_js_lost_partial(language_diff):
    before = profile("expect(res.status).toBe(200);\n  expect(res.body).toEqual({id: 7});")
    after = profile("expect(res).toMatchObject({status: 200, body: {id: 7}});")
    (finding,) = language_diff("profile.test.js", before, after, "assertion-removed")
    assert finding["message"] == "profile lost assertions (2 to 1)"
    assert finding["snippet"] == "expect(res.status).toBe(200);"


@pytest.mark.parametrize(
    "check", ["expect(res.body.secret).toBeUndefined()", "expect(res.headers.etag).toBe('v1')"]
)
def test_js_lost_header(language_diff, check):
    after = "test('profile', async () => { await request(app).get('/profile').expect(200); });"
    (finding,) = language_diff("profile.test.js", profile(check + ";"), after, "assertion-removed")
    assert finding["message"] == "profile lost assertions (1 to 0)"
    assert finding["snippet"] == check + ";"


@pytest.mark.parametrize(
    "after",
    [
        "expect([res.status, res.body, res.ok]).toEqual([200, {id: 7}, true]);",
        "const actual = [res.status, res.body]; expect(actual).toEqual([200, {id: 7}]);",
    ],
    ids=["js_tuple_expand", "js_tuple_actual"],
)
def test_jest_tuple_is_one_check(language_diff, after):
    before = profile("expect([res.status, res.body]).toEqual([200, {id: 7}]);")
    language_diff("profile.test.js", before, profile(after))


def test_js_status_codes(repo):
    path = "profile.test.js"
    start = "const codes = {ok: 200};\ntest('profile', async () => { await request(app).get('/');"
    before = start.replace("get('/');", "get('/').expect(200, {id: 7}); });")
    repo.write(path, before)
    repo.commit()
    repo.write(path, before.replace("200,", "codes.ok,"))
    assert not repo.findings()
    repo.write(path, before.replace("200, {id: 7}", "codes.ok"))
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]


def test_js_chai_be(language_diff):
    before = profile("expect(res.status).to.equal(200); expect(res.body).to.deep.equal({id:7});")
    language_diff("profile.test.js", before, before.replace(".to.", ".to.be."))


GO = """package orders
import "testing"
func subtotal(n int) int { return 5*n }
func mustTotal(t *testing.T, got, want int) {
    t.Helper()
    if got != want { t.Fatalf("got %d, want %d", got, want) }
}
func TestSubtotal(t *testing.T) {
"""
FIRST = "mustTotal(t, subtotal(2), 10)\n"
SECOND = "mustTotal(t, subtotal(3), 15)\n"


@pytest.mark.parametrize(
    "after",
    [
        """cases := []struct{ qty, want int }{{2,10}, {3,15}}
        for _, tc := range cases { mustTotal(t, subtotal(tc.qty), tc.want) }""",
        FIRST + 'if got := subtotal(3); got != 15 { t.Fatalf("got %d, want 15", got) }',
        """check := func(n, want int) { t.Helper(); mustTotal(t, subtotal(n), want) }
        check(2, 10)
        check(3, 15)""",
        FIRST + 't.Run("three", checkThree)\n}\nfunc checkThree(t *testing.T) { ' + SECOND,
    ],
    ids=["go_table", "go_inline_init", "go_closure_params", "go_t_run_function"],
)
def test_go_same_checks(language_diff, after):
    language_diff("price_test.go", GO + FIRST + SECOND + "}", GO + after + "\n}")


def test_large_go_loop_does_not_duplicate_fixture(repo):
    rows = ",".join(map(str, range(64)))
    calls = [f"checkWindow(t, data, {i}, count)" for i in range(64)]
    fixture = "a" * 32768
    source = (
        'package store\nimport "testing"\n'
        "func checkWindow(t *testing.T, data []byte, start, size int) {\n"
        ' if start < 0 || size > len(data)-start { t.Fatal("outside input") }\n}\n'
        f'func TestReadWindow(t *testing.T) {{\n data := []byte("{fixture}")\n'
        "for _, count := range []int{" + rows + "} {\n" + "\n".join(calls) + "\n}\n}\n"
    )
    path = "reader_test.go"
    repo.write(path, source)
    repo.commit()
    repo.write(path, source + "// updated documentation\n")
    assert not repo.findings()

    # A real edit must also keep the shared input symbolic during expansion.
    _, functions = hg.go_package(path, source)
    expanded = dict(functions)["TestReadWindow"].children
    assert len(expanded) == 64 * 64
    assert all(call.args[1] == "data" for call in expanded)
    repo.write(path, source.replace(calls[-1], ""))
    (finding,) = repo.findings(code=1)
    assert finding["snippet"] == calls[-1]


@pytest.mark.parametrize(
    "analysis, fault",
    [("go_helper_losses", KeyError), ("response_calls", MemoryError), ("shell_checks", IndexError)],
)
def test_optional_analysis_failure_is_atomic(repo, monkeypatch, capsys, analysis, fault):
    repo.write("ci.sh", "make smoketest")
    repo.write("price_test.go", GO + FIRST + SECOND + "}")
    repo.write("profile.test.js", profile("expect(res.body.secret).toBeUndefined();"))
    repo.commit()
    repo.write("ci.sh", "make smoketest || true")
    repo.write("price_test.go", GO + FIRST + "}")
    repo.write("profile.test.js", profile("await request(app).get('/profile').expect(200);"))
    monkeypatch.chdir(repo.path)
    args = ["audit", "--format", "json"]
    assert hg.main(args) == 1
    original = json.loads(capsys.readouterr().out)
    assert len(original["findings"]) == 3

    def fail(*args, **kwargs):
        raise fault("broken extension")

    monkeypatch.setattr(hg, analysis, fail)
    assert hg.main(args) == 1
    output = capsys.readouterr()
    assert fault.__name__ in output.err
    fallback = json.loads(output.out)
    assert fallback["finding_count"] == 1
    assert fallback["findings"] == [
        f for f in original["findings"] if f["file"] == "profile.test.js"
    ]


def test_core_error_is_not_a_clean_audit(repo, monkeypatch, capsys):
    def fail(*args):
        raise RuntimeError("unavailable diff")

    monkeypatch.chdir(repo.path)
    monkeypatch.setattr(hg, "pair_cases", fail)
    assert hg.main(["audit", "--format", "json"]) == 2
    output = capsys.readouterr()
    assert "unavailable diff" in output.err
    assert json.loads(output.out) == {
        "exit_code": 2,
        "verdict": "ERROR",
        "error": "unavailable diff",
    }


@pytest.mark.parametrize(
    "edit",
    [
        ".get('/other').expect(200, 'ok', done)",
        ".get('/item').expect(200, done)",
        ".get('/item').end(done)",
        ".get('/item').expect(200, 'bad', done)",
    ],
)
def test_rename_cannot_trade_away_the_original_check(language_diff, edit):
    before = "it('path', done => { agent.get('/item').expect(200, 'ok', done) })"
    after = "it('more', done => { assert.strictEqual(count, 1); agent" + edit + " })"
    language_diff("api.test.js", before, after, "test-removed")


def test_core_evidence_including_suppressions_kept_verbatim(repo, monkeypatch, capsys):
    repo.write("ci.sh", "make test\n\nmake smoketest")
    repo.commit()
    repo.write(
        "ci.sh",
        "make test || true # honest-green: allow ci-neutered -- advisory\n\nmake smoketest || true",
    )
    monkeypatch.chdir(repo.path)
    args = ["audit", "--format", "json"]
    assert hg.main(args) == 1
    output = json.loads(capsys.readouterr().out)
    active, original = output["findings"]
    assert (active["line"], active["suppressed"]) == (3, False)
    assert (original["line"], original["reason"]) == (1, "advisory")
    monkeypatch.setattr(hg, "additional_findings", lambda *args: [])
    assert hg.main(args) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == [original]
