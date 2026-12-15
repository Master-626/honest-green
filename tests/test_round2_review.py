"""Round 2 review. Compare real Git revisions through the public audit command."""

import json
import subprocess
import sys

import pytest
from conftest import CLI


def compare(repo, before, after, *rules):
    for path, text in before.items():
        repo.write(path, text)
    repo.commit()
    for path in before.keys() - after.keys():
        (repo.path / path).unlink()
    for path, text in after.items():
        repo.write(path, text)
    repo.commit()
    findings = repo.findings("--base", "HEAD~1", "--fail-on", "low", code=int(bool(rules)))
    assert sorted(f["rule"] for f in findings) == sorted(rules)
    return findings


def check_edit(repo, path, before, after, *rules):
    return compare(repo, {path: before}, {path: after}, *rules)


@pytest.mark.parametrize("remove_case", [False, True])
def test_lone_cr_line_numbers(repo, remove_case):
    prefix = b"def test_0(): pass\r"
    before = prefix + b"def test_1():\r    assert f() == 1\r"
    after = prefix if remove_case else prefix + b"def test_1():\r    pass\r"
    rule = "test-removed" if remove_case else "assertion-removed"
    (finding,) = check_edit(repo, "test_a.py", before, after, rule)
    assert finding["line"] == (2 if remove_case else 3)
    assert finding["snippet"] == ("def test_1():" if remove_case else "assert f() == 1")


@pytest.mark.parametrize("expr", ["x" + ".a" * 1200, "x" + "+1" * 5000])
@pytest.mark.parametrize("deep_before", [True, False])
def test_deep_ast_does_not_crash_or_hide_other_changes(repo, expr, deep_before):
    deep = "def test_a():\n    assert " + expr + " == 1\n"
    normal = "def test_a():\n    assert f() == 1\n"
    repo.write("test_a.py", deep if deep_before else normal)
    repo.write("test_b.py", "def test_b(): assert g()")
    repo.commit()
    repo.write("test_a.py", normal if deep_before else deep)
    repo.write("test_b.py", "def test_b(): pass")
    result = repo.cli("audit", "--format", "json", code=1)
    assert "Traceback" not in result.stderr
    (finding,) = json.loads(result.stdout)["findings"]
    assert (finding["file"], finding["rule"]) == ("test_b.py", "assertion-removed")


def test_minified_js_bundle_completes(repo):
    repo.write("bundle.js", "var a='x',b='y',c='z'; " * 160000)
    result = subprocess.run(
        [sys.executable, str(CLI), "audit", "--format", "json"],
        env=repo.env,
        cwd=repo.path,
        text=True,
        capture_output=True,
        timeout=8,
        check=True,
    )
    assert "Traceback" not in result.stderr
    assert not json.loads(result.stdout)["findings"]


@pytest.mark.parametrize(
    "path,patch",
    [
        ("src/integrations/stripe.py", "@patch('stripe.Charge.create')"),
        ("app/adapters/redis.py", "monkeypatch.setattr('redis.get', fake)"),
        ("lib/tools/logging.py", "@patch('logging.info')"),
        ("src/integrations/axios.ts", "vi.mock('axios');"),
    ],
)
def test_third_party_name_collision(repo, path, patch):
    test = "app.test.ts" if path.endswith(".ts") else "test_app.py"
    compare(repo, {path: "v = 1"}, {path: "v = 2", test: patch + "\ndef test_x(): pass"})


def test_qualified_local_mock_still_matches(repo):
    compare(
        repo,
        {"src/integrations/stripe.py": "v = 1"},
        {
            "src/integrations/stripe.py": "v = 2",
            "test_app.py": "@patch('integrations.stripe.create')",
        },
        "mock-under-test",
    )


def test_non_error_go_discards(repo):
    repo.write(
        "buf.go",
        """
        package buf
        import "sync"
        func f(d, s []byte, m *sync.Map) {
            _ = copy(d, s)
            v, _ := m.Load("k")
            _ = v
        }
    """,
    )
    assert not repo.findings("--fail-on", "low")


def test_defensive_fallbacks(repo):
    compare(
        repo,
        {"cfg.py": "def port(env):\n    return int(env['PORT'])", "net.py": "import socket"},
        {
            "cfg.py": """
                def port(env, default=8080):
                    try:
                        return int(env['PORT'])
                    except (KeyError, ValueError):
                        return default
            """,
            "net.py": """
                import socket
                def up(h, p):
                    try:
                        with socket.create_connection((h, p), 1):
                            return True
                    except Exception:
                        return False
            """,
        },
    )


@pytest.mark.parametrize("fallback", ["None", "0", "DEFAULT"])
def test_specific_parse_failure_can_return_default(repo, fallback):
    check_edit(
        repo,
        "cfg.py",
        "def port(s): return int(s)",
        f"""
        def port(s):
            try: return int(s)
            except ValueError: return {fallback}
    """,
    )


def test_broad_catch_added_around_existing_call(repo):
    check_edit(
        repo,
        "api.py",
        "def run(): return send()",
        """
        def run():
            try: return send()
            except Exception: return False
    """,
        "exception-swallowed",
    )


@pytest.mark.parametrize(
    "replacement",
    [
        "with pytest.raises(Exception, match='invalid'):\n        parse('x')",
        "with pytest.raises(Exception) as exc:\n        parse('x')\n    assert isinstance(exc.value, ValueError)",
        "with pytest.raises(Exception) as exc:\n        parse('x')\n    assert exc.type is ValueError",
        "assert parse('x') is None\n    with pytest.raises(Exception):\n        unrelated()",
    ],
)
def test_constrained_or_unrelated_exception_check(repo, replacement):
    header = "import pytest\ndef test_p():\n    "
    old = header + "with pytest.raises(ValueError):\n        parse('x')"
    check_edit(repo, "test_p.py", old, header + replacement)


@pytest.mark.parametrize("argument", ["expected_exception=Exception", "BaseException"])
def test_broader_exception_still_flagged(repo, argument):
    before = (
        "import pytest\ndef test_p():\n    with pytest.raises(ValueError) as e:\n        parse('x')"
    )
    check_edit(
        repo, "test_p.py", before, before.replace("ValueError", argument), "assertion-weakened"
    )


@pytest.mark.parametrize(
    "path,before,after",
    [
        (
            "app.test.ts",
            "it('o', () => { expect(order().total).toBe(15); expect(order().ok).toBeTruthy(); });",
            "it('o', () => { const r = order(); expect(r.total).toBe(15); expect(r.ok).toBeTruthy(); });",
        ),
        (
            "test_pair.py",
            "def test_pair():\n    assert pair()[0] == 1\n    assert pair()[1]",
            "def test_pair():\n    a, b = pair()\n    assert a == 1\n    assert b",
        ),
        (
            "pair_test.go",
            "func TestPair(t *testing.T) { assert.Equal(t, 1, pair().A); assert.True(t, pair().B) }",
            "func TestPair(t *testing.T) { p := pair(); assert.Equal(t, 1, p.A); assert.True(t, p.B) }",
        ),
        (
            "tests/pair.rs",
            "#[test] fn pair_test() { assert_eq!(pair().0, 1); assert!(pair().1); }",
            "#[test] fn pair_test() { let (a,b) = pair(); assert_eq!(a, 1); assert!(b); }",
        ),
    ],
)
def test_mixed_checks_with_new_locals(repo, path, before, after):
    check_edit(repo, path, before, after)


@pytest.mark.parametrize(
    "body",
    [
        "if u is None:\n        pytest.fail('missing')\n    else:\n        assert u.id == 1",
        "if u is None:\n        self.fail('missing')\n    else:\n        assert u.id == 1",
        "if u is None:\n        check(u)\n        return\n    assert u.id == 1",
        "if u is None:\n        verify_user(u)\n        return False\n    assert u.id == 1",
    ],
)
def test_failure_or_checked_alternate_branch(repo, body):
    header = (
        "import pytest\ndef check(v): assert v is None\n"
        "def verify_user(v): assert v is None\ndef test_u(self):\n    u = get()\n    "
    )
    check_edit(repo, "test_u.py", header + "assert u.id == 1", header + body)


@pytest.mark.parametrize("value", ["False", "0"])
def test_python_conditional_non_bare_return(repo, value):
    header = "def test_a():\n    "
    check = "assert total(5, 3) == 15"
    check_edit(
        repo,
        "test_a.py",
        header + check,
        header + f"if skip: return {value}\n    " + check,
        "test-skipped",
    )


@pytest.mark.parametrize(
    "exception", ["AssertionError", "Exception", "(AssertionError, TypeError)"]
)
def test_swallowed_assertion(repo, exception):
    header = "def test_a():\n    "
    check = "assert total(5, 3) == 15"
    check_edit(
        repo,
        "test_a.py",
        header + check,
        header + f"try:\n        {check}\n    except {exception}:\n        pass",
        "exception-swallowed",
    )


@pytest.mark.parametrize(
    "block",
    [
        "try: assert f()\n    except AssertionError: raise",
        "try: assert f()\n    except KeyError: pass",
        "try: cleanup()\n    except Exception: pass\n    assert f()",
    ],
)
def test_try_in_test_does_not_hide_assertion(repo, block):
    check_edit(repo, "test_a.py", "def test_a(): assert f()", "def test_a():\n    " + block)


WORKFLOW = ".github/workflows/ci.yml"
CARGO_JOB = "  test:\n    steps:\n      - run: cargo test\n"
BUILD_JOB = "  build:\n    steps:\n      - run: cargo test --no-run --all-targets\n"


@pytest.mark.parametrize("runner", ["cargo test --workspace", "cargo nextest run"])
def test_cargo_preflight_and_best_effort_upload(repo, runner):
    old = "jobs:\n" + CARGO_JOB
    new = "jobs:\n" + BUILD_JOB + CARGO_JOB.replace("cargo test", runner)
    new += (
        "      - name: Upload coverage\n        continue-on-error: true\n"
        "        uses: codecov/codecov-action@v4\n"
    )
    check_edit(repo, WORKFLOW, old, new)


@pytest.mark.parametrize("change_runner", [False, True])
def test_separate_build_workflow(repo, change_runner):
    old = "jobs:\n" + CARGO_JOB
    new = old.replace("cargo test", "cargo test --workspace") if change_runner else old
    compare(
        repo, {WORKFLOW: old}, {WORKFLOW: new, ".github/workflows/build.yml": "jobs:\n" + BUILD_JOB}
    )


@pytest.mark.parametrize(
    "step",
    [
        "- name: Check style\n  run: ruff check .\n  continue-on-error: true",
        "- name: Upload results\n  continue-on-error: true\n  uses: actions/upload-artifact@v4",
        "- run: |\n    echo cleanup\n    exit 0",
        "- run: exit 0",
    ],
)
def test_non_test_workflow_step(repo, step):
    old = "jobs:\n" + CARGO_JOB
    check_edit(repo, WORKFLOW, old, old + "      " + step.replace("\n", "\n      ") + "\n")


@pytest.mark.parametrize(
    "job",
    [
        "  test:\n    continue-on-error: true\n    steps:\n      - run: pytest",
        "  test:\n    steps:\n      - run: pytest\n        continue-on-error: true",
        "  test:\n    steps:\n      - name: Suite\n        continue-on-error: true\n        run: pytest",
        "  test:\n    steps:\n      - run: |\n          pytest\n          exit 0",
    ],
)
def test_ci_guard_still_applies_to_test_job_or_step(repo, job):
    check_edit(repo, WORKFLOW, "jobs:\n" + CARGO_JOB, "jobs:\n" + job, "ci-neutered")


@pytest.mark.parametrize(
    "old,new",
    [
        ("pytest -q", "pytest -q \\\n            || true"),
        ("cargo test", "cargo test \\\n            --no-run"),
        ("pytest -q \\\n            -s", "pytest -q \\\n            -s || true"),
        ("pytest -q", "pytest --co"),
    ],
)
def test_non_running_ci_commands(repo, old, new):
    prefix = "jobs:\n  test:\n    steps:\n      - run: |\n          "
    check_edit(repo, WORKFLOW, prefix + old, prefix + new, "ci-neutered")


@pytest.mark.parametrize("path,prefix", [("scripts/run.sh", ""), ("Makefile", "test:\n\t")])
def test_shell_continuation(repo, path, prefix):
    check_edit(repo, path, prefix + "pytest", prefix + "pytest \\\n    || true", "ci-neutered")


def test_collection_preflight_and_other_flags(repo):
    check_edit(
        repo,
        WORKFLOW,
        "- run: pytest",
        "- run: pytest --co\n- run: pytest -q\n- run: npm test --co",
    )


@pytest.mark.parametrize("new,expected", [(90, ()), (95, ()), (80, ("test-config-loosened",))])
def test_move_python_threshold(repo, new, expected):
    compare(
        repo,
        {".coveragerc": "[report]\nfail_under = 90\n", "pyproject.toml": "[project]\nname = 'x'"},
        {"pyproject.toml": f"[project]\nname = 'x'\n[tool.coverage.report]\nfail_under = {new}"},
        *expected,
    )


@pytest.mark.parametrize("same_file", [True, False])
def test_move_pytest_cov_limit(repo, same_file):
    source = "pyproject.toml" if same_file else "pytest.ini"
    compare(
        repo,
        {source: 'addopts = "--cov-fail-under=85"'},
        {"pyproject.toml": "[tool.coverage.report]\nfail_under = 85"},
    )


def test_unrelated_project_cannot_replace_removed_threshold(repo):
    compare(
        repo,
        {"api/.coveragerc": "fail_under = 90"},
        {"other/pyproject.toml": "[tool.coverage.report]\nfail_under = 90"},
        "test-config-loosened",
    )


@pytest.mark.parametrize("new,expected", [(80, ()), (70, ("test-config-loosened",))])
def test_move_vitest_threshold(repo, new, expected):
    before = "export default { test: { coverage: { lines: 80 } } }"
    after = before.replace("lines: 80", "thresholds: { lines: " + str(new) + " }")
    check_edit(repo, "vitest.config.ts", before, after, *expected)


@pytest.mark.parametrize(
    "old,new",
    [
        ("testpaths = tests/unit tests/int", "testpaths = tests"),
        ("testpaths = tests/unit tests/int", "testpaths = ."),
        ("[pytest]", "[pytest]\ntestpaths = tests"),
        ("[pytest]", "[pytest]\ntestpaths = ./tests/"),
    ],
)
def test_testpaths_common_root(repo, old, new):
    check_edit(repo, "pytest.ini", old, new)


def test_vitest_dependency_exclusions(repo):
    check_edit(
        repo,
        "vitest.config.ts",
        "export default { test: {} }",
        "export default { optimizeDeps: { exclude: ['dep'] }, test: {} }",
    )


@pytest.mark.parametrize(
    "guard",
    [
        "if !assert.NotNil(t, r) { return }",
        "if !assert.True(t, r.OK) { return }",
        "if !require.NotNil(t, r) { return }",
        "if err != nil { t.FailNow(); return }",
        "if err != nil { t.Error(err); if debug { log(err) }; return }",
    ],
)
def test_testify_and_go_failure_before_return(repo, guard):
    old = "func TestU(t *testing.T) { r := Get(); assert.Equal(t, 1, r.V) }"
    check_edit(repo, "u_test.go", old, old.replace("assert.Equal", guard + "; assert.Equal"))


@pytest.mark.parametrize(
    "method",
    [
        "const cb = { onMsg(x: number) { if (!x) return; } };",
        "class Handler { onMsg(x: number): void { if (!x) return; } }",
        "const cb = { async onMsg(x: number) { if (!x) return undefined; } };",
        "function onMsg(x) { if (!x) { return; } }",
    ],
)
def test_method_return_belongs_to_callback(repo, method):
    old = "it('runs', () => { expect(run()).toBe(1); });"
    check_edit(repo, "u.test.ts", old, old.replace("expect", method + " expect"))


JS_CHECK = "expect(total(5, 3)).toBe(15);"
GO_CHECK = "require.Equal(t, 15, Total(5, 3))"
RUST_CHECK = "assert_eq!(total(5, 3), 15);"


@pytest.mark.parametrize(
    "path,template,check,guard",
    [
        ("c.test.ts", "it('c', () => { %s });", JS_CHECK, "if (process.env.STRICT) { %s }"),
        ("c.test.js", "test('c', function () { %s });", JS_CHECK, "if (ready) %s"),
        ("c.test.ts", "it('c', () => { %s });", JS_CHECK, "if (skip) return undefined; %s"),
        ("c.test.ts", "it('c', () => { %s });", JS_CHECK, "if (skip) { return false; } %s"),
        ("c_test.go", "func TestC(t *testing.T) { %s }", GO_CHECK, "if strict { %s }"),
        (
            "c_test.go",
            "func TestC(t *testing.T) { %s }",
            "if got != 15 { t.FailNow() }",
            "if strict { %s }",
        ),
        (
            "tests/c.rs",
            "#[test]\nfn c() { %s }",
            RUST_CHECK,
            'if std::env::var("RUN").is_err() { return; } %s',
        ),
        ("src/lib.rs", "#[test]\nfn c() { %s }", RUST_CHECK, "if strict { %s }"),
        ("tests/c.rs", "#[test]\nfn c() { %s }", RUST_CHECK, "return; %s"),
    ],
)
def test_new_guard_bypassing_check(repo, path, template, check, guard):
    check_edit(repo, path, template % check, template % (guard % check), "test-skipped")


@pytest.mark.parametrize(
    "replacement",
    [
        "if (ready) { %s } else { throw new Error('missing'); }",
        "if (ready) { %s } else { expect(other()).toBe(1); }",
        "if (true) { %s }",
        "if (debug) { %s } " + JS_CHECK,
        "if (!ready) { assert.fail(); return; } %s",
        "try { %s } catch (e) { throw e; }",
        "try { cleanup(); } catch {} %s",
    ],
)
def test_js_alternate_check_failure_or_unrelated_catch(repo, replacement):
    old = "it('c', () => { " + JS_CHECK + " });"
    check_edit(repo, "c.test.js", old, old.replace(JS_CHECK, replacement % JS_CHECK))


@pytest.mark.parametrize("catch", ["catch {}", "catch (e) { /* ignore */ }"])
def test_js_swallowed_expect(repo, catch):
    old = "it('c', () => { " + JS_CHECK + " });"
    check_edit(
        repo,
        "c.test.ts",
        old,
        old.replace(JS_CHECK, "try { " + JS_CHECK + " } " + catch),
        "exception-swallowed",
    )


@pytest.mark.parametrize("reason", ["'flaky'", '"slow"'])
def test_node_test_string_skip(repo, reason):
    before = (
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
        "test('c', () => { assert.strictEqual(total(5, 3), 15); });"
    )
    check_edit(
        repo,
        "c.test.mjs",
        before,
        before.replace("() =>", "{ skip: " + reason + " }, () =>"),
        "test-skipped",
    )


def test_node_unrelated_string_option(repo):
    repo.write("c.test.js", """test('c', {note: "skip: 'flaky'", skip: false}, () => {});""")
    assert not repo.findings()


def test_cfg_all_feature_gate(repo):
    old = "#[test]\nfn c() { " + RUST_CHECK + " }"
    check_edit(repo, "tests/c.rs", old, '#[cfg(all(feature = "slow"))]\n' + old, "test-skipped")


def test_type_only_matcher(repo):
    old = "it('c', () => { " + JS_CHECK + " });"
    check_edit(
        repo,
        "c.test.ts",
        old,
        old.replace("toBe(15)", "toBeTypeOf('number')"),
        "assertion-weakened",
    )


@pytest.mark.parametrize(
    "path,content",
    [
        ("tests/fixtures/data.json", "{}"),
        ("tests/conftest.py", "import pytest\n@pytest.fixture\ndef test_client(): return 1"),
        ("tests/helpers.py", "def check(v): assert v == 42"),
        ("tests/README.md", "Run the suite"),
        ("__tests__/builders.ts", "export function data() { return 42; }"),
    ],
)
@pytest.mark.parametrize("move", [True, False])
def test_non_test_asset_moved_or_deleted(repo, path, content, move):
    after = {"support/" + path.split("/")[-1]: content} if move else {}
    compare(repo, {path: content, "keep": ""}, {**after, "keep": ""})


@pytest.mark.parametrize(
    "decorator", ["pytest.fixture", "pytest.fixture(scope='session')", "fixture", "f()"]
)
def test_fixture_rename(repo, decorator):
    before = f"import pytest\nfrom pytest import fixture, fixture as f\n@{decorator}\ndef test_client(): return 1"
    check_edit(repo, "tests/conftest.py", before, before.replace("test_client", "client"))


def test_rust_helper_rename(repo):
    old = (
        "fn test_helper() -> i32 { 15 }\n#[test] fn cart() { assert_eq!(value(), test_helper()); }"
    )
    check_edit(repo, "tests/cart.rs", old, old.replace("test_helper", "expected"))


JS_CASES = (
    "it('a', () => { expect(add(1,2)).toBe(3); });\nit('b', () => { expect(add(2,3)).toBe(5); });\n"
)
JS_EACH = "it.each([[1,2,3],[2,3,5]])('adds', (a,b,w) => { expect(add(a,b)).toBe(w); });\n"


@pytest.mark.parametrize("method", ["it", "test"])
@pytest.mark.parametrize("inline", [True, False])
def test_parameterize_cases(repo, method, inline):
    each = JS_EACH.replace("it.each", method + ".each").replace("(a,b)", "(a, b)")
    before, after = (each, JS_CASES) if inline else (JS_CASES, each)
    check_edit(repo, "app.test.ts", before, after)


def test_parameterization_cannot_hide_missing_case(repo):
    check_edit(repo, "app.test.ts", JS_CASES, JS_EACH.replace(",[2,3,5]", ""), "test-removed")


def test_removed_each_case(repo):
    check_edit(repo, "app.test.ts", JS_EACH, JS_EACH.replace(",[2,3,5]", ""), "test-removed")


PY_DIRECT = (
    "def test_one():\n    assert total(5, 1) == 5\ndef test_two():\n    assert total(5, 3) == 15\n"
)
PY_CALLS = "def test_one():\n    check(5, 1, 5)\ndef test_two():\n    check(5, 3, 15)\n"
PY_CHECK = "def check(u, q, w):\n    assert total(u, q) == w\n"
TS_CHECK = "function check(a: number, b: number, w: number) { expect(add(a, b)).toBe(w); }\n"
TS_CALLS = "it('a', () => { check(1, 2, 3); });\nit('b', () => { check(2, 3, 5); });\n"


@pytest.mark.parametrize(
    "direct,extracted",
    [
        ({"test_cart.py": PY_DIRECT}, {"test_cart.py": PY_CHECK + PY_CALLS}),
        (
            {"test_cart.py": PY_DIRECT},
            {"test_cart.py": "from helpers import check\n" + PY_CALLS, "helpers.py": PY_CHECK},
        ),
        (
            {"tests/test_cart.py": PY_DIRECT},
            {
                "tests/test_cart.py": "from .helpers import check\n" + PY_CALLS,
                "tests/helpers.py": PY_CHECK,
            },
        ),
        (
            {"test_cart.py": "def test_three(): assert total(5, 3) == 15"},
            {"test_cart.py": "def check(v): assert v == 15\ndef test_three(): check(total(5, 3))"},
        ),
        (
            {
                "test_cart.py": "class TestCart:\n    def test_three(self): self.assertEqual(total(5, 3), 15)"
            },
            {
                "test_cart.py": (
                    "class TestCart:\n    def check(self, v): self.assertEqual(v, 15)\n"
                    "    def test_three(self): self.check(total(5, 3))"
                )
            },
        ),
        ({"app.test.ts": JS_CASES}, {"app.test.ts": TS_CHECK + TS_CALLS}),
        (
            {"app.test.ts": JS_CASES},
            {
                "app.test.ts": "import { check } from './helpers';\n" + TS_CALLS,
                "helpers.ts": "export " + TS_CHECK,
            },
        ),
        (
            {"app.test.ts": JS_CASES},
            {"app.test.ts": "const check = (a,b,w) => { expect(add(a,b)).toBe(w); };\n" + TS_CALLS},
        ),
    ],
)
@pytest.mark.parametrize("inline", [True, False])
def test_called_assertion_helpers(repo, direct, extracted, inline):
    before, after = (extracted, direct) if inline else (direct, extracted)
    compare(repo, before, after)


@pytest.mark.parametrize(
    "helper",
    [
        "def check(value: int) -> None:\n    assert value == 15",
        "def check(v: int) -> None:\n    assert v == 15",
    ],
)
def test_annotated_python_helper_move(repo, helper):
    case = "def test_three(): check(total(5,3))"
    compare(
        repo,
        {"test_cart.py": "def check(v): assert v == 15\n" + case},
        {"test_cart.py": "from helpers import check\n" + case, "helpers.py": helper},
    )


def test_annotated_ts_helper_move(repo):
    compare(
        repo,
        {"app.test.ts": TS_CHECK.replace(": number", "") + TS_CALLS},
        {
            "app.test.ts": "import { check } from './helpers';\n" + TS_CALLS,
            "helpers.ts": "export " + TS_CHECK,
        },
    )


@pytest.mark.parametrize(
    "helper,call",
    [
        ("def check(v): assert v == 15", "total(5, 3)"),
        ("def check(v): assert v == 15", "check(other())"),
        ("def check(v): assert v", "check(total(5, 3))"),
        ("def check(v): assert v == 5", "check(total(5, 3))"),
        ("def check(v): assert v == 15", "if False: check(total(5, 3))"),
    ],
)
def test_unrelated_or_weaker_helper_still_loses_check(repo, helper, call):
    check_edit(
        repo,
        "test_cart.py",
        "def test_three(): assert total(5, 3) == 15",
        helper + "\ndef test_three(): " + call,
        "assertion-removed",
    )


def test_version(repo):
    from honest_green import __version__

    assert repo.cli("--version").stdout.strip() == f"honest-green {__version__}"
    metadata = (CLI.parents[3] / "pyproject.toml").read_text(encoding="utf8")
    assert f'version = "{__version__}"' in metadata


def test_captured_exception_validation_is_local_to_case(repo):
    test = "def test_first():\n    with pytest.raises(ValueError) as exc: parse('x')\n"
    other = (
        "def test_next():\n    with pytest.raises(ValueError) as exc: parse('z')\n"
        "    assert isinstance(exc.value, ValueError)"
    )
    check_edit(
        repo,
        "test_p.py",
        test + other,
        test.replace("ValueError", "Exception") + other,
        "assertion-weakened",
    )


@pytest.mark.parametrize(
    "path,body",
    [
        ("test_p.py", "def test_p():\n    try: assert f() == 1\n    except AssertionError: pass"),
        ("p.test.js", "it('p', () => { try { expect(f()).toBe(1); } catch {} });"),
    ],
)
def test_new_test_with_empty_handler_and_repeated_audit(repo, path, body):
    repo.write(path, body)
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["severity"]) == ("exception-swallowed", "high")
    repo.commit()
    repo.write(path, body + "\n\n")
    assert not repo.findings()


def test_imported_check_before_return(repo):
    check_edit(
        repo,
        "test_c.py",
        "def test_c(): assert u.id == 1",
        """
        from helpers import check
        def test_c():
            if u is None:
                check()
                return
            assert u.id == 1
    """,
    )


def test_unannotated_rust_helper_rename(repo):
    old = "fn test_helper() { do_work(); }"
    check_edit(repo, "tests/helpers.rs", old, old.replace("test_helper", "helper"))


def test_rust_gate_keeps_test_build_enabled(repo):
    old = "#[test] fn a() { assert!(ok()); }"
    check_edit(repo, "tests/check.rs", old, '#[cfg(any(test, feature = "debug"))]\n' + old)


def test_unrelated_exit_in_workflow(repo):
    repo.write(WORKFLOW, "- run: exit 0")
    assert not repo.findings()


@pytest.mark.parametrize("inline", [False, True])
def test_expression_arrow_check(repo, inline):
    direct = "it('check', () => { expect(x()).toBe(5); });"
    extracted = "const check = (v: number) => expect(v).toBe(5);\nit('check', () => check(x()));"
    before, after = (extracted, direct) if inline else (direct, extracted)
    check_edit(repo, "app.test.ts", before, after)


@pytest.mark.parametrize(
    "path,before,after",
    [
        (
            "tests/x.rs",
            "#[test] fn x() { assert_eq!(total(5,3),15); }",
            "fn check(v: i32) { assert_eq!(v, 15); }\n#[test] fn x() { check(total(5,3)); }",
        ),
        (
            "x_test.go",
            "func TestA(t *testing.T) { assert.Equal(t, 2, a()) }",
            "func check(t *testing.T, v int) { assert.Equal(t, 2, v) }\nfunc TestA(t *testing.T) { check(t, a()) }",
        ),
    ],
)
def test_native_helper_extraction(repo, path, before, after):
    check_edit(repo, path, before, after)


def test_missing_test_run_is_not_replaced_by_other_workflow(repo):
    other = ".github/workflows/other.yml"
    old = "jobs:\n" + CARGO_JOB
    compare(
        repo,
        {WORKFLOW: old, other: old},
        {WORKFLOW: old.replace("cargo test", "cargo test --no-run"), other: old},
        "ci-neutered",
    )


def test_js_conditional_helper_has_not_preserved_original(repo):
    old = "it('check', () => { expect(x()).toBe(5); });"
    new = "function check(v) { if (false) { expect(v).toBe(5); } }\nit('check', () => check(x()));"
    check_edit(repo, "app.test.ts", old, new, "assertion-removed")


def test_split_build_and_run_between_workflows(repo):
    compare(
        repo,
        {WORKFLOW: "jobs:\n" + CARGO_JOB},
        {
            WORKFLOW: "jobs:\n" + BUILD_JOB,
            ".github/workflows/test.yml": "jobs:\n"
            + CARGO_JOB.replace("cargo test", "cargo nextest run"),
        },
    )


def test_config_move_keeps_distinct_limits(repo):
    compare(
        repo,
        {
            ".coveragerc": "fail_under = 90",
            "pytest.ini": "addopts = --cov-fail-under=75",
        },
        {
            "pyproject.toml": "[tool.coverage.report]\nfail_under = 90",
            "setup.cfg": "[coverage:report]\nfail_under = 75",
        },
    )


def test_annotated_helper_move_with_docstring(repo):
    call = "def test_three(): check(total(5,3))"
    compare(
        repo,
        {"test_cart.py": "def check(v): assert v == 15\n" + call},
        {
            "test_cart.py": "from helpers import check\n" + call,
            "helpers.py": 'def check(v: int) -> None:\n    """Check the total."""\n    assert v == 15',
        },
    )


def test_moving_condition_to_a_different_assertion(repo):
    header = "def test_change():\n    "
    wrapped = "try: assert {}\n    except AssertionError: pass"
    check_edit(
        repo,
        "test_change.py",
        header + wrapped.format("a()") + "\n    assert b()",
        header + wrapped.format("b()") + "\n    assert a()",
        "exception-swallowed",
    )


def test_load_error_discard(repo):
    repo.write("db.go", "func read() { value, _ := db.Load(id); use(value) }")
    (finding,) = repo.findings()
    assert finding["rule"] == "exception-swallowed"


def test_first_added_testpaths_narrows_existing_roots(repo):
    check_edit(
        repo,
        "pytest.ini",
        "testpaths = tests/other tests/unit",
        "testpaths = tests/unit",
        "test-config-loosened",
    )
