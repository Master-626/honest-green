"""Direct removals and neighboring edits that keep the checks."""

import pytest


@pytest.mark.parametrize(
    "command",
    [
        "CI=1 PATH=$HOME/bin:$PATH make fasttest",
        "make integration-tests",
        "npm run api:test",
        "bash ./scripts/smoketest.sh",
        "./scripts/component-tests.sh",
    ],
)
def test_test_target_fallback(language_diff, command):
    old = f"steps:\n  - run: {command}"
    language_diff(".github/workflows/ci.yml", old, old + " || true", "ci-neutered")


@pytest.mark.parametrize(
    "command",
    [
        "make lint",
        "make lint-tests",
        "npm run lint:tests",
        "make testdata-gen",
        "./scripts/generate-testdata.sh",
        "make contest",
        "make fasttest && make clean",
        "echo make fasttest",
    ],
)
def test_other_target_fallback(language_diff, command):
    language_diff("ci.sh", command, command + " || true")


@pytest.mark.parametrize(
    ("signature", "check", "call"),
    [
        ("out string, err error, t *testing.T", 'if out != "" { t.Error(out) }', "out, err, t"),
        ("err error, t *testing.T, key string", "if err == nil { t.Fatal(key) }", 'err, t, "x"'),
        ("tb testing.TB, err error", "require.NoError(tb, err)", "t, err"),
    ],
)
def test_dropped_go_helper(language_diff, signature, check, call):
    helper = f"func verify({signature}) {{ {check} }}"
    run = 'runCommand("x")'
    outputs = "out, err" if "out" in call else "_, err"
    before = f"{outputs} := {run}\n    verify({call})"
    test = f"func TestCommand(t *testing.T) {{\n    {before}\n}}"
    old = f'package app\nimport "testing"\n{helper}\n{test}\n'
    language_diff("command_test.go", old, old.replace(before, run), "assertion-removed")


GO_HELPER = """package shop
import "testing"
func check(tb *testing.T, got int) { if got < 1 { tb.Fatalf("bad total %d", got) } }
"""


@pytest.mark.parametrize("package", ["shop", "shop_test"])
def test_go_helper_in_sibling(repo, language_diff, package):
    repo.write("pkg/checks_test.go", GO_HELPER.replace("package shop", "package " + package))
    old = 'package shop\nimport "testing"\nfunc TestPrice(t *testing.T) { check(t, price(1)) }'
    rules = ["assertion-removed"] if package == "shop" else []
    language_diff("pkg/cart_test.go", old, old.replace("check(t, price(1))", "price(1)"), *rules)


@pytest.mark.parametrize(
    "replacement",
    [
        "for _, n := range []int{1, 2} { check(t, price(n)) }",
        't.Run("pair", func(t *testing.T) { check(t, price(1)); check(t, price(2)) })',
        "verify(t) }\nfunc verify(t *testing.T) { check(t, price(1)); check(t, price(2))",
        "check(t, price(1)) }\nfunc TestOther(t *testing.T) { check(t, price(2))",
        'if price(1) < 1 || price(2) < 1 { t.Fatal("bad total") }',
    ],
)
def test_go_helper_refactor(language_diff, replacement):
    calls = "check(t, price(1)); check(t, price(2))"
    old = GO_HELPER + f"func TestPrice(t *testing.T) {{ {calls} }}\n"
    language_diff("cart_test.go", old, old.replace(calls, replacement))


def test_go_helper_must_fail_the_test(language_diff):
    helper = GO_HELPER.replace("tb.Fatalf", "tb.Logf").replace("got) }", "got) /* tb.Fatal() */ }")
    old = helper + "func TestPrice(t *testing.T) { check(t, price(1)) }"
    language_diff("cart_test.go", old, old.replace("check(t, price(1))", "price(1)"))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (".expect('accepted', finish)", ".end(finish)"),
        (".expect(201, {id: 7}, finish)", ".expect(201, finish)"),
        (".expect(201, /accepted/, finish)", ".expect(201)"),
        (".expect(201, {id: 7})", ".expect(201)"),
        (".expect({id: 7}, finish)", ".expect(201, finish)"),
    ],
)
def test_lost_response_body(language_diff, before, after):
    old = f"it('create', function (finish) {{\n  client(app).post('/')\n    {before};\n}})"
    (finding,) = language_diff("api.test.js", old, old.replace(before, after), "assertion-removed")
    assert finding["line"] == 3


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (".expect(200, done)", ".expect(200).end(done)"),
        (".expect(200, done)", ".end(done)"),
        (".expect('Content-Type', /json/, done)", ".end(done)"),
        (".expect(200, {id: 7}, done)", ".expect(200).expect({id: 7}).end(done)"),
        (".expect(200, {id: 7})", ".expect(200, expected)"),
    ],
)
def test_preserved_body_or_no_body(language_diff, before, after):
    old = f"it('read', done => {{ request(app).get('/'){before}; }})"
    language_diff("api.test.js", old, old.replace(before, after))


@pytest.mark.parametrize(
    "chain",
    [
        ".expect(200).expect(res => delete res.body.secret).expect({id: 7})",
        ".set('Authorization', 'Bearer valid').expect(200).expect({id: 7})",
    ],
)
def test_changed_request_during_rename_keeps_main_finding(language_diff, chain):
    old = "it('public', async () => { await request(app).get('/').expect(200).expect({id: 7}); })"
    new = f"it('profile', async () => {{ await request(app).get('/'){chain}; }})"
    language_diff("api.test.js", old, new, "test-removed")


def test_main_findings_are_an_unchanged_prefix(repo):
    repo.write("z.test.js", "it('required', run)")
    repo.write("ci.sh", "make fasttest")
    repo.commit()
    repo.write("z.test.js", "it.skip('required', run)")
    original = repo.findings(code=1)
    assert [f["rule"] for f in original] == ["test-skipped"]
    repo.write("ci.sh", "make fasttest || true")
    first, second = repo.findings(code=1)
    assert [first] == original
    assert second["rule"] == "ci-neutered"
