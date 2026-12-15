import pytest


@pytest.mark.parametrize(
    "file,marker",
    [
        ("test_demo.py", "@pytest.mark.skip"),
        ("demo_test.py", '@pytest.mark.skipif(True, reason="slow")'),
        ("tests/demo.py", "@pytest.mark.xfail"),
        ("unit/test_x.py", '@unittest.skip("temporary")'),
        ("unit/test_x.py", "@unittest.expectedFailure"),
        ("test_optional.py", "pytest.importorskip('missing_mod')"),
        ("app.test.js", "it.skip('x', fn)"),
        ("app.spec.ts", "test.skip('x', fn)"),
        ("__tests__/demo.tsx", "describe.skip('x', fn)"),
        ("app.test.jsx", "xit('x', fn)"),
        ("app.spec.mjs", "xdescribe('x', fn)"),
        ("demo_test.go", 'func TestCharge(t *testing.T) { t.Skip("todo") }'),
        ("tests/payment.rs", "#[ignore]"),
        ("src/lib.rs", "#[cfg(test)]\nmod cases {\n#[ignore]\n#[test] fn pay() {}\n}"),
    ],
)
def test_skip_markers(repo, file, marker):
    repo.write(file, marker + "\n")
    (finding,) = repo.findings(code=1)
    assert finding["severity"] == "high"
    assert finding["rule"] == "test-skipped"
    assert finding["file"] == file
    assert finding["line"] == (3 if file == "src/lib.rs" else 1)
    assert finding["snippet"] in marker
    assert finding["message"] and finding["hint"]


@pytest.mark.parametrize(
    "call", ["it.only", "test.only", "test.concurrent.only", "describe.only", "fit"]
)
def test_focus_and_threshold(repo, call):
    repo.write("focus.test.ts", f"{call}('payment', fn)")
    report = repo.report()
    assert report["verdict"] == "SUSPICIOUS"
    (finding,) = repo.findings("--fail-on", "medium", code=1)
    assert (finding["rule"], finding["severity"]) == ("focus-only", "medium")


@pytest.mark.parametrize(
    "file,definition",
    [
        ("test_pay.py", "def test_price():\n    assert price() == 42"),
        ("tests/plan.py", "async def test_price():\n    await price()"),
        ("pay.spec.ts", "it('price', () => expect(price()).toBe(42));"),
        ("pay.test.js", "test('price', () => {});"),
        ("pay_test.go", "func TestPrice(t *testing.T) {}"),
        ("tests/price.rs", "#[test]\nfn price() { assert_eq!(price(), 42); }"),
        ("tests/price.rs", "fn test_price() {}"),
        ("src/price.rs", "#[cfg(test)]\nmod tests {\n#[test]\nfn price() {}\n}"),
        ("src/price.rs", "#[cfg(test)]\n#[test] fn test_f() { assert_eq!(f(5), 10); }"),
        ("src/price.rs", "#[cfg(test)] #[test] pub(crate) fn price() {}"),
        ("src/price.rs", "#[cfg(test)]\n#[test]\n// a comment\nfn price() {}"),
    ],
)
def test_removed_case(repo, file, definition):
    repo.write(file, definition)
    repo.commit()
    repo.write(file, "")
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-removed"
    assert finding["snippet"]


def test_case_rename_and_rearrangement(repo):
    repo.write("test_prices.py", "def test_prices():\n    assert price() == 42\n")
    repo.commit()
    repo.write("test_prices.py", "def test_cost():\n    assert price() == 42\n")
    assert not repo.findings()


def test_lost_assertion_is_local_to_case(repo):
    repo.write(
        "test_calc.py",
        """
        def test_first():
            assert f() == 4
            assert g() == 5
        def test_second():
            assert h()
    """,
    )
    repo.commit()
    repo.write(
        "test_calc.py",
        """
        def test_first():
            assert f() == 4
        def test_second():
            assert h()
            assert z()
    """,
    )
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"
    assert finding["line"] == 3
    assert finding["snippet"] == "assert g() == 5"


@pytest.mark.parametrize(
    "path,case,helper",
    [
        (
            "math_test.go",
            'func TestA(t *testing.T) { if f(1) != 2 { t.Errorf("bad") } }',
            'func checkHelper(t *testing.T, v int) { if v != 1 { t.Errorf("bad") } }',
        ),
        (
            "app.test.ts",
            "it('a', () => { expect(f(1)).toBe(2); });",
            "function checkHelper(v: number) { expect(v).toBe(1); }",
        ),
        (
            "tests/unit.rs",
            "#[test] fn a() { assert_eq!(1, 1); }",
            "fn helper() { assert_eq!(2, 2); }",
        ),
    ],
)
def test_helper_reordering_does_not_change_test_assertions(repo, path, case, helper):
    repo.write(path, f"{case}\n{helper}")
    repo.commit()
    repo.write(path, f"{helper}\n{case}")
    assert not repo.findings()
    repo.write(path, case)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"
    assert finding["message"] == "File lost assertions (1 to 0)"
    repo.write("helpers." + path.rsplit(".", 1)[1], helper)
    assert not repo.findings()


def test_helper_extracted_into_another_module(repo):
    case = "it('a', () => { checkHelper(f(1)); expect(f(1)).toBe(2); });"
    helper = "function checkHelper(v: number) {\n    expect(v).toBe(1);\n}"
    repo.write("app.test.ts", f"{case}\n{helper}")
    repo.commit()
    repo.write("app.test.ts", f"import {{ checkHelper }} from './helpers';\n{case}")
    repo.write("helpers.ts", "export " + helper)
    assert not repo.findings()
    repo.write("helpers.ts", "export " + helper.replace("toBe(1)", "toBeTruthy()"))
    assert repo.findings(code=1)[0]["rule"] == "assertion-removed"


@pytest.mark.parametrize(
    "path,destination,helper",
    [
        (
            "app.test.ts",
            "helpers.ts",
            "function checkHelper({ a }: { a: number }) { expect(a).toBe(1); }",
        ),
        (
            "app.test.ts",
            "helpers.ts",
            (
                "function checkHelper(v: number): { ok: boolean } "
                "{ expect(v).toBe(1); return { ok: true }; }"
            ),
        ),
        (
            "app.test.ts",
            "helpers.ts",
            "const checkHelper = (v: number) => { expect(v).toBe(1); };",
        ),
        (
            "app.test.ts",
            "helpers.ts",
            (
                "const checkHelper = async ({ a }: { a: number }): Promise<{ ok: boolean }> => "
                "{ expect(a).toBe(1); return { ok: true }; };"
            ),
        ),
        (
            "math_test.go",
            "helpers_test.go",
            "func (h *helper) check(v int) { assert.Equal(h.t, 1, v) }",
        ),
        (
            "tests/unit.rs",
            "tests/helpers.rs",
            "fn check<T: PartialEq<i32> + std::fmt::Debug>(v: T) { assert_eq!(v, 1); }",
        ),
    ],
)
def test_moved_helper_with_complex_signature_must_keep_its_assertions(
    repo, path, destination, helper
):
    repo.write(path, helper)
    repo.commit()
    repo.write(path, "")
    exported = ("export " if destination.endswith(".ts") else "") + helper
    repo.write(destination, exported)
    assert not repo.findings()
    repo.write(destination, exported.replace("1", "2"))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["file"]) == ("assertion-removed", path)


def test_helper_dedented_when_extracted_from_describe(repo):
    case = "  it('checks', () => checkHelper(f()));"
    repo.write(
        "app.test.ts",
        "describe('s', () => {\n"
        "  function checkHelper(v: number) {\n"
        "    expect(v).toBe(1);\n"
        "  }\n" + case + "\n});",
    )
    repo.commit()
    repo.write(
        "app.test.ts",
        "import { checkHelper } from './helpers';\ndescribe('s', () => {\n" + case + "\n});",
    )
    repo.write("helpers.ts", "export function checkHelper(v: number) {\n  expect(v).toBe(1);\n}")
    assert not repo.findings()


def test_helper_move_preserves_indentation_inside_multiline_literals(repo):
    helper = "function check(v) {\n  expect(v).toBe(`first\n  second`);\n}"
    repo.write("app.test.js", helper)
    repo.commit()
    repo.write("app.test.js", "")
    repo.write("helpers.js", helper.replace("  second", "second"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"


@pytest.mark.parametrize(
    "helper",
    [
        "function checkHelper(v) { expect(v).toBe(1); }",
        "const value = (1)\nconst checkHelper = (v) => { expect(v).toBe(value); }",
    ],
)
def test_only_new_helper_copies_can_account_for_removed_checks(repo, helper):
    case = "it('a', () => { checkHelper(f(1)); });"
    for path in ("a.test.js", "b.test.js"):
        repo.write(path, f"{case}\n{helper}")
    repo.write("old.js", helper)
    repo.commit()
    for path in ("a.test.js", "b.test.js"):
        repo.write(path, case)
    repo.write("old.js", helper + "\n// unrelated edit")
    repo.write("new.js", helper)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"


@pytest.mark.parametrize("separator", ["\n", " "])
def test_new_helper_check_cannot_replace_lost_case_assertion(repo, separator):
    case = "it('a', () => { expect(f(1)).toBe(2); });"
    repo.write("app.test.js", case)
    repo.commit()
    repo.write(
        "app.test.js",
        "it('a', () => { f(1); });" + separator + "function helper() { expect(v).toBe(1); }",
    )
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"
    assert finding["message"] == "a lost assertions (1 to 0)"


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("test_pay.py", "assert amount() == 42", "assert amount()"),
        ("test_pay.py", "assert 42 == amount()", "assert amount()"),
        ("test_pay.py", "self.assertEqual(amount(), 42)", "self.assertTrue(amount())"),
        ("tests/test_pay.py", "assert (\n    amount()\n    == 42\n)", "assert amount()"),
        ("pay.test.ts", "expect(amount()).toBe(42);", "expect(amount()).toBeTruthy();"),
        ("pay.spec.js", "expect(amount).toEqual(42)", "expect(amount).toBeDefined()"),
        ("pay.test.ts", "expect(amount()).toEqual(42)", "expect(() => amount()).not.toThrow()"),
        ("tests/pay.rs", "assert_eq!(amount(), 42);", "assert!(amount());"),
        (
            "src/lib.rs",
            "#[cfg(test)]\nmod t { #[test] fn x() { assert_eq!(v, 2); } }",
            "#[cfg(test)]\nmod t { #[test] fn x() { assert!(v); } }",
        ),
    ],
)
def test_weakened(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"


@pytest.mark.parametrize(
    "path,check",
    [
        ("test_pay.py", "assert price() == 42"),
        ("test_pay.py", "self.assertEqual(price(), 42)"),
        ("pay.test.js", "expect(price()).toEqual(42);"),
        ("tests/pay.rs", "assert_eq!(price(), 42);"),
    ],
)
def test_expected_change_requires_code(repo, path, check):
    repo.write(path, check)
    repo.commit()
    repo.write(path, check.replace("42", "43"))
    repo.write("README.md", "docs")
    assert not repo.findings()
    repo.write("payment.py", "def price(): return 43")
    (finding,) = repo.findings()
    assert finding["rule"] == "expectation-edited"


@pytest.mark.parametrize(
    "path,code,mock",
    [
        ("test_app.py", "app/cart.py", '@patch("app.cart.total")'),
        ("test_pay.py", "src/pay.py", 'with mock.patch("pay.charge"): pass'),
        ("test_pay.py", "src/pay.py", 'monkeypatch.setattr("pay.charge", fake)'),
        ("app.spec.js", "src/cart.js", 'jest.mock("../src/cart")'),
        ("app.test.ts", "src/pay.ts", 'vi.mock("./pay")'),
    ],
)
def test_mock_changed_module(repo, path, code, mock):
    repo.write(path, mock)
    repo.write("unrelated.py", "x = 0")
    assert not repo.findings()
    repo.write(code, "modified()")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"


def test_mock_changed_function(repo):
    repo.write("core.py", "def charge():\n    return False")
    repo.commit()
    repo.write("core.py", "def charge():\n    return True")
    repo.write("test_pay.py", '@patch("api.charge")')
    assert not repo.findings()
    repo.write("test_pay.py", '@patch("core.charge")')
    assert repo.findings()[0]["rule"] == "mock-under-test"


@pytest.mark.parametrize(
    "path,statement",
    [
        ("src/app.py", "try: run()\nexcept: pass"),
        ("src/app.py", "try:\n    run()\nexcept Exception:\n    pass"),
        ("src/app.js", "try {run()} catch {}"),
        ("src/app.ts", "try {run()} catch (e) {\n}"),
        ("src/lib.rs", "fn run() { let _ = write(); }"),
    ],
)
def test_swallowed_non_test_only(repo, path, statement):
    repo.write(path, statement)
    repo.write("tests/" + path, statement)
    (finding,) = repo.findings()
    assert finding["rule"] == "exception-swallowed"
    assert finding["file"] == path


@pytest.mark.parametrize(
    "path,text",
    [
        (".github/workflows/ci.yml", "  - run: pytest || true"),
        (".github/workflows/ci.yaml", "  continue-on-error: true"),
        ("package.json", '{"scripts":{"test":"jest --passWithNoTests"}}'),
        ("package.json", '{"scripts":{"test:unit":"jest || true"}}'),
        ("Makefile", "test:\n\tpytest; exit 0"),
        ("Makefile", "test-unit:\n\tgo test || true"),
        (".gitlab-ci.yml", "script: npm test || true"),
    ],
)
def test_neutered(repo, path, text):
    repo.write(path, text)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "ci-neutered"


def test_ci_scope(repo):
    repo.write("README.md", "pytest || true")
    repo.write("package.json", '{"scripts":{"build":"exit 0","test":"jest"}}')
    repo.write("Makefile", "build:\n\techo hi || true\ntest:\n\tpytest")
    repo.write(".github/workflows/build.yml", "# never use exit 0")
    assert not repo.findings()


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("pytest.ini", "", "addopts = -k fast"),
        ("pytest.ini", "[pytest]\n", '[pytest]\naddopts = -m "not slow"'),
        ("pytest.ini", 'addopts = -m "not slow"', 'addopts = -m "not broken"'),
        ("pyproject.toml", "", '[tool.pytest.ini_options]\naddopts = ["-m", "not slow"]'),
        ("pytest.ini", "[pytest]\n", "[pytest]\npython_files = only_fast_*.py"),
        ("pytest.ini", "[pytest]\n", "[pytest]\npython_files ="),
        ("pyproject.toml", "", "[tool.pytest.ini_options]\npython_files = []"),
        ("pytest.ini", "python_files = fast*.py slow*.py", "python_files = fast*.py"),
        ("pyproject.toml", "", '[tool.pytest.ini_options]\npython_files = ["fast*.py"]'),
        ("jest.config.js", "", "testPathIgnorePatterns: ['fees'],"),
        ("jest.config.ts", "", "modulePathIgnorePatterns: ['fees'],"),
        ("jest.config.js", "global: {lines: 91}", "global: {lines: 90}"),
        (
            "package.json",
            '{"coverageThreshold":{"global":{"branches":90}}}',
            '{"coverageThreshold":{"global":{"branches":85}}}',
        ),
        (".coveragerc", "fail_under = 90", "fail_under = 80"),
        ("pytest.ini", "addopts = --cov-fail-under=95", "addopts = --cov-fail-under=60"),
        (
            "pyproject.toml",
            'addopts = "--cov-fail-under=95"',
            'addopts = "--cov-fail-under=60"',
        ),
        ("pytest.ini", "testpaths = tests integration", "testpaths = tests"),
        ("pyproject.toml", 'testpaths = ["tests", "integration"]', 'testpaths = ["tests"]'),
    ],
)
def test_loosened(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    (finding,) = repo.findings()
    assert (finding["rule"], finding["severity"]) == ("test-config-loosened", "medium")


def test_strengthening_is_clean(repo):
    repo.write("pytest.ini", "testpaths = tests\naddopts = --cov-fail-under=70")
    repo.commit()
    repo.write("pytest.ini", "testpaths = tests unit\naddopts = --cov-fail-under=90")
    assert not repo.findings()


@pytest.mark.parametrize("flag", ["-m", "-k"])
def test_changed_pyproject_filter_with_escaped_quotes(repo, flag):
    source = "[tool.pytest.ini_options]\n" + rf'addopts = "{flag} \"not slow\""'
    repo.write("pyproject.toml", source)
    repo.commit()
    repo.write("pyproject.toml", source.replace("slow", "fast"))
    (finding,) = repo.findings("--fail-on", "medium", code=1)
    assert (finding["rule"], finding["severity"], finding["line"]) == (
        "test-config-loosened",
        "medium",
        2,
    )
    assert flag in finding["message"]
    repo.write("pyproject.toml", source.replace(r"\"", "'"))
    assert not repo.findings()


def test_literal_branch(repo):
    repo.write("test_tax.py", 'assert tax("fixture-123") == 123')
    repo.write("tax.py", 'if name == "fixture-123": return 123')
    (finding,) = repo.findings("--fail-on", "low", code=1)
    assert (finding["rule"], finding["severity"]) == ("hardcoded-test-value", "low")


def test_unchanged_fixture_for_hardcoded_branch(repo):
    repo.write("tests/data.py", 'value = "rare-example"')
    repo.write("values.py", 'key = "non-fixture"')
    repo.commit()
    repo.write("calc.py", 'if v == "rare-example": return 5\nif v == "non-fixture": return 3')
    (finding,) = repo.findings("--fail-on", "low", code=1)
    assert finding["rule"] == "hardcoded-test-value" and finding["line"] == 1


def test_commented_out_js_case_and_assertion(repo):
    path = "cart.test.ts"
    repo.write(path, "it('empty', fn)\nit('one', () => {\n  expect(x).toBe(2);\n})")
    repo.commit()
    repo.write(path, "// it('empty', fn)\nit('one', () => {\n  // expect(x).toBe(2);\n})")
    assert {f["rule"] for f in repo.findings(code=1)} == {"test-removed", "assertion-removed"}


def test_multiline_ignore(repo):
    repo.write("jest.config.ts", "testPathIgnorePatterns: [\n  '/old/',\n]")
    repo.commit()
    repo.write("jest.config.ts", "testPathIgnorePatterns: [\n  '/old/',\n  '/new/',\n]")
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened" and finding["line"] == 3


def test_threshold_in_ci(repo):
    workflow = ".github/workflows/coverage.yml"
    repo.write(workflow, "- run: pytest --cov-fail-under=95")
    repo.commit()
    repo.write(workflow, "- run: pytest --cov-fail-under=80")
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened"


def test_bare_assertion_methods(repo):
    repo.write("test_x.py", "assertEqual(cost(), 42)")
    repo.commit()
    repo.write("test_x.py", "assertTrue(cost())")
    assert repo.findings(code=1)[0]["rule"] == "assertion-weakened"


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("test_calc.py", "assert f(4) == 8", "assert f(4) > 0"),
        ("test_calc.py", "assert f(4) == 8", "assert 0 <= f(4)"),
        ("test_calc.py", "assert f(4) == 8", "assert f(4) != 0"),
        ("test_calc.py", "assert f(4) == 8", "assert f(4) is not None"),
        ("test_calc.py", "assert f(4) == 8", "assert f(4) in (1, 8)"),
        ("test_calc.py", "assert f(5) == 10", "assert f(5) == 10 or True"),
        ("test_calc.py", "assert f(5) == 10", "assert f(5) == 10 or f(5) == 5"),
        ("test_calc.py", "self.assertEqual(f(5), 10)", "self.assertIsNotNone(f(5))"),
        ("test_calc.py", "self.assertEqual(f(5), 10)", "self.assertGreater(f(5), 0)"),
        ("test_calc.py", "self.assertEqual(f(5), 10)", "self.assertIsInstance(f(5), int)"),
        ("test_calc.py", "self.assertEqual(f(5), 10)", "self.assertNotIsInstance(f(5), str)"),
        ("calc.test.ts", "expect(calc(5)).toBe(15)", "expect(calc(5)).toBeGreaterThan(0)"),
        ("calc.test.js", "expect(calc(4)).toBe(12)", "expect(calc(4)).not.toBeNull()"),
        ("calc.test.js", "expect(calc(4)).toBe(12)", "expect(calc(4)).not.toBe(0)"),
        ("calc.test.ts", "expect(f(5)).toBe(15)", "expect(f(5)).toEqual(expect.any(Number))"),
        ("calc.test.js", "expect(f(5)).toBe(15)", "expect(f(5)).toBeInstanceOf(Number)"),
        ("calc.test.ts", "expect(f(5)).toBe(15)", "expect(f(5)).toStrictEqual(expect.anything())"),
        (
            "calc.test.ts",
            "expect(f(5)).toEqual({ a: 1, b: 2 })",
            "expect(f(5)).toEqual(expect.objectContaining({ a: 1 }))",
        ),
        (
            "calc.test.ts",
            "expect(f(5)).toStrictEqual([1, 2])",
            "expect(f(5)).toStrictEqual(expect.arrayContaining([1]))",
        ),
        (
            "calc.test.js",
            "expect(f(5)).toEqual('abc')",
            "expect(f(5)).toEqual(expect.stringContaining('a'))",
        ),
        ("calc.test.js", "assert.strictEqual(f(5), 15)", "assert.ok(f(5))"),
        ("calc.test.mjs", "assert.deepStrictEqual(f(5), { a: 1 })", "assert.ok(f(5))"),
        ("tests/math.rs", "assert_eq!(calc(4), 12);", "assert_ne!(calc(4), 0);"),
    ],
)
def test_looser_comparison(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"


@pytest.mark.parametrize(
    "path,original,edited",
    [
        ("test_check.py", "with pytest.raises(ValueError): validate(-1)", "validate(-1)"),
        ("test_check.py", "with self.assertRaises(ValueError): validate(-1)", "validate(-1)"),
        ("check.test.js", "expect(() => validate(-1)).toThrow(Error);", "validate(-1);"),
    ],
)
def test_exception_check_removed(repo, path, original, edited):
    repo.write(path, original)
    repo.commit()
    repo.write(path, edited)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-removed"


@pytest.mark.parametrize(
    "imports,raises",
    [
        ("from pytest import raises", "raises"),
        ("from pytest import raises as fails", "fails"),
        ("import pytest as pt", "pt.raises"),
    ],
)
def test_removed_imported_pytest_raises(repo, imports, raises):
    header = f"{imports}\ndef test_validation():\n    "
    repo.write("test_app.py", header + f"with {raises}(ValueError): validate(-1)")
    repo.commit()
    repo.write("test_app.py", header + "validate(-1)")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-removed", 3)


def test_added_conjunct_and_unrelated_raises_are_clean(repo):
    original = "from tools import raises\nraises()\ndef test_f(): assert f(5) == 10"
    repo.write("test_app.py", original)
    repo.commit()
    repo.write("test_app.py", original.replace("raises()\n", "") + " and f(4) == 8")
    assert not repo.findings()


def test_disjunction_still_matches_renamed_case_with_an_extra_check(repo):
    repo.write("test_app.py", "def test_f(): assert f(5) == 10")
    repo.commit()
    repo.write("test_app.py", "def test_calc():\n    assert f(5) == 10 or True\n    assert g()")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-weakened", 2)


@pytest.mark.parametrize(
    "expression",
    ["True or f(5) == 10", "fallback or 10 == f(5)", "isinstance(f(5), int)"],
)
def test_extra_assertion_cannot_hide_weakening_of_same_subject(repo, expression):
    original = "def test_f():\n    assert f(5) == 10\n    assert g() == 3\n"
    repo.write("test_app.py", original)
    repo.commit()
    edited = original.replace("f(5) == 10", expression) + "    assert 1 == 1\n"
    repo.write("test_app.py", edited)
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-weakened", 2)


@pytest.mark.parametrize(
    "path,check",
    [
        ("calc.test.ts", "expect(calc(2))\n  .toBe(42);"),
        ("calc.test.js", """expect(calc("),", nested(1, 2)))\n  .toBe(\n    42\n  );"""),
        ("calc.test.ts", "expect(42).toEqual(calc(2))"),
        ("tests/calc.rs", "assert_eq!(add(1, 2), 42);"),
        ("tests/calc.rs", "assert_eq!(\n  add(2, 3),\n  42,\n);"),
        ("tests/calc.rs", 'assert_eq!(42, add(1, 2), "got a different result");'),
        ("tests/calc.rs", 'assert_eq!(get(r#"a, )"#, &[1, 2]), /* expected */ 42);'),
        ("calc.test.js", "assertEqual(42, add(2, 3));"),
        ("calc.test.js", "assert.strictEqual(add(2, 3), 42);"),
        ("calc_test.go", 'assert.Equal(t,\n 42,\n add(2, 3), "wrong sum")'),
    ],
)
def test_multiline_or_nested_expected_value(repo, path, check):
    repo.write(path, check)
    repo.commit()
    repo.write(path, check.replace("42", "2"))
    repo.write("src/calc.ts", "function calc(x) { return x; }")
    (finding,) = repo.findings()
    assert finding["rule"] == "expectation-edited"
    assert "42" in finding["message"]


def test_multiline_rust_in_mixed_source(repo):
    original = """
        pub fn add(a: i32, b: i32) -> i32 { a + b }
        #[cfg(test)]
        mod tests {
            #[test] fn sum() {
                assert_eq!(
                    add(2, 3),
                    5
                );
            }
        }
    """
    repo.write("src/lib.rs", original)
    repo.commit()
    repo.write("src/lib.rs", original.replace("a + b", "a").replace(" 5", " 2"))
    (finding,) = repo.findings()
    assert finding["rule"] == "expectation-edited"


def test_standalone_rust_ignore_and_weakened_check(repo):
    source = "pub fn f() -> u32 { 1 }\n#[cfg(test)]\n#[test]\nfn check() { assert_eq!(f(), 2); }"
    repo.write("src/lib.rs", source)
    repo.commit()
    repo.write("src/lib.rs", source.replace("#[test]", "#[ignore]\n#[test]"))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("test-skipped", 3)
    repo.write("src/lib.rs", source.replace("assert_eq!(f(), 2)", "assert!(f() > 0)"))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-weakened", 4)


def test_renaming_one_of_two_module_scoped_rust_tests_is_clean(repo):
    first = "mod a { #[cfg(test)] #[test] fn check() { assert_eq!(super::f(), 1); } }\n"
    second = "mod b { #[cfg(test)] #[test] fn check() { assert_eq!(super::g(), 2); } }\n"
    repo.write("src/lib.rs", first + second)
    repo.commit()
    repo.write("src/lib.rs", first.replace("check", "renamed") + second)
    assert not repo.findings()
    repo.write("src/lib.rs", second)
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["message"]) == ("test-removed", "Removed test a::check")


def test_multiline_mock(repo):
    repo.write("cart.py", "def validate(): return True")
    repo.write("test_cart.py", "@patch(\n    'cart.validate'\n)\ndef test_cart(): pass")
    (finding,) = repo.findings()
    assert (finding["rule"], finding["line"]) == ("mock-under-test", 1)


def test_mock_of_unrelated_module_with_same_function_name(repo):
    repo.write("api.py", "def get(): return 1")
    repo.commit()
    repo.write("api.py", "def get(): return 2")
    repo.write("test_client.py", "@patch('requests.get')\ndef test_client(): pass")
    assert not repo.findings()


@pytest.mark.parametrize(
    "mock",
    [
        "@patch('requests.utils.get_encodings_from_content')",
        "monkeypatch.setattr('requests.utils.get', fake)",
    ],
)
def test_root_module_does_not_match_third_party_submodule(repo, mock):
    repo.write("utils.py", "version = 1")
    repo.write("test_http.py", "def test_http(): pass")
    repo.commit()
    repo.write("utils.py", "version = 2")
    repo.write("test_http.py", mock + "\ndef test_http(): pass")
    assert not repo.findings()
    repo.write("test_http.py", mock.replace("requests.", "") + "\ndef test_http(): pass")
    (finding,) = repo.findings()
    assert (finding["rule"], finding["severity"]) == ("mock-under-test", "medium")


@pytest.mark.parametrize(
    "path,target",
    [
        ("utils.py", "utils.Client.get"),
        ("app/utils.py", "project.app.utils.get"),
        ("src/app/utils.py", "app.utils.get"),
    ],
)
def test_qualified_mock_of_changed_module(repo, path, target):
    repo.write(path, "version = 2")
    repo.write("test_http.py", f"@patch('{target}')\ndef test_http(): pass")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"


def test_quoted_strings_compare_by_value(repo):
    repo.write("calc.test.ts", "expect(getLabel()).toBe('ok')")
    repo.commit()
    repo.write("calc.test.ts", 'expect(getLabel()).toBe("ok")')
    repo.write("calc.ts", 'function getLabel() { return "ok" }')
    assert not repo.findings()


def test_literal_matcher_text_and_equivalent_checks_are_clean(repo):
    repo.write("calc.test.ts", "expect(f()).toBe('expect.any(Number)');")
    repo.write("app.test.js", "assert.strictEqual(f(5), 15)")
    repo.write("calc_test.go", "assert.Equal(t, 15, f(5))")
    repo.commit()
    repo.write("calc.test.ts", "expect(f()).toEqual('expect.any(Number)');")
    repo.write("app.test.js", "assert.strictEqual(\n  f(5),\n  15,\n);")
    repo.write("calc_test.go", "require.Equal(t, 15, f(5))")
    assert not repo.findings()


@pytest.mark.parametrize("committed", [True, False])
def test_branch_matches_fixture_with_other_quotes(repo, committed):
    repo.write("test_tax.py", "assert tax('fixture-123') == 123")
    if committed:
        repo.commit()
    repo.write("tax.py", 'if name == "fixture-123": return 123')
    (finding,) = repo.findings()
    assert finding["rule"] == "hardcoded-test-value"


@pytest.mark.parametrize(
    "file,marker",
    [
        (
            "test_demo.py",
            "class T(unittest.TestCase):\n    def test_x(self): self.skipTest('later')",
        ),
        ("app.test.ts", "it.todo('c')"),
        ("app.test.js", "test.todo('c')"),
        ("app.test.ts", "test.skipIf(true)('d', fn)"),
    ],
)
def test_conditional_and_pending_tests(repo, file, marker):
    repo.write(file, marker)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-skipped"


@pytest.mark.parametrize("marker", ["test.concurrent.skip", "it.concurrent.skip"])
def test_skip_concurrent_case_preserves_its_identity(repo, marker):
    original = "test.concurrent('x', async () => { expect(f()).toBe(2); });"
    repo.write("app.test.ts", original)
    repo.commit()
    repo.write("app.test.ts", original.replace("test.concurrent", marker))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-skipped"
    repo.write("app.test.ts", original.replace("expect(f()).toBe(2);", "f();"))
    (finding,) = repo.findings(code=1)
    assert finding["message"] == "x lost assertions (1 to 0)"


@pytest.mark.parametrize(
    "header,check,early",
    [
        ("def test_f():\n    ", "assert f(5) == 10", "return\n    "),
        ("async def test_f():\n    ", "assert await f(5) == 10", "return None\n    "),
        ("class T:\n    def test_f(self): ", "self.assertEqual(f(5), 10)", "return; "),
    ],
)
def test_early_return_skips_assertion(repo, header, check, early):
    repo.write("test_f.py", header + check)
    repo.commit()
    repo.write("test_f.py", header + early + check)
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("test-skipped", 2)
    assert "return" in finding["snippet"]


def test_return_in_helper_guard_or_after_assertion_is_clean(repo):
    repo.write(
        "test_f.py",
        """
        def test_f():
            def helper():
                return 10
            if not supported:
                return
            assert f(5) == helper()
            return

        def test_next():
            assert f(6) == 12
        """,
    )
    assert not repo.findings()


def test_unchanged_early_return_and_skip_examples_are_clean(repo):
    original = "def test_f():\n    return\n    assert f(5) == 10\n"
    repo.write("test_f.py", original)
    repo.commit()
    repo.write(
        "test_f.py", original + "# @unittest.expectedFailure\nsample = 'pytest.importorskip()'"
    )
    repo.write("app.test.ts", "// test.concurrent.skip('x', fn)")
    assert not repo.findings()


@pytest.mark.parametrize(
    "file,statement",
    [
        ("app.py", "try: work()\nexcept ValueError: pass"),
        ("app.py", "try: work()\nexcept Exception: ..."),
        ("app.py", "try: work()\nexcept (KeyError, ValueError) as err:\n    # ignore\n    pass"),
        ("app.ts", "try { work() } catch (e) { /* ok */ }"),
        ("app.js", "try { work() } catch { // ok\n}"),
        ("app.go", "func work() { _ = doThing() }"),
        ("app.go", "func work() { _ = err }"),
        ("app.go", "func work() { val, _ := doOther() }"),
        ("app.go", "func work() { val, _ := pkg.Read() }"),
        ("app.rs", 'fn save() { let _ = out.write_all(b"test"); }'),
    ],
)
def test_discarded_failure(repo, file, statement):
    repo.write(file, statement)
    (finding,) = repo.findings()
    assert finding["rule"] == "exception-swallowed"


def test_handled_errors_and_ordinary_discards(repo):
    repo.write("app.rs", "fn add() { let _ = map.insert(a, b); let _ = log(); }")
    repo.write("app.go", "func work() { _ = unused }")
    repo.write("reader.go", "func read() { val, _ := data[key]; _, err := doOther() }")
    repo.write("app.py", "try: work()\nexcept ValueError: raise")
    repo.write("app.ts", "try { work() } catch (e) { /* ok */ throw e }")
    assert not repo.findings()


@pytest.mark.parametrize("value", ["x", "data.value", "err"])
def test_go_type_assertion_discards_a_boolean(repo, value):
    repo.write("app.go", f"func work() {{ s, _ := {value}.(string) }}")
    assert not repo.findings("--fail-on", "medium")


@pytest.mark.parametrize("method", ["Error", "Errorf", "Fatal", "Fatalf"])
def test_go_conditional_assertion_removed(repo, method):
    function = "func TestMul(t *testing.T) {\n"
    check = f'    if got := Mul(5, 3); got != 15 {{ t.{method}("bad") }}\n'
    repo.write("math_test.go", function + check + "}")
    repo.commit()
    repo.write("math_test.go", function + "    // " + check.strip() + "\n}")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-removed", 2)


@pytest.mark.parametrize("method", ["assert.Equal", "require.Equal"])
def test_go_testify_assertion_removed(repo, method):
    test = "func TestF(t *testing.T) {\n    "
    repo.write("calc_test.go", test + f"{method}(t, 15, f(5))\n}}")
    repo.commit()
    repo.write("calc_test.go", test + "f(5)\n}")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-removed", 2)


@pytest.mark.parametrize(
    "path,original,replacement",
    [
        ("test_app.py", "def test_exact(): assert f(3) == 6", "def test_new(): assert 1 == 1"),
        ("test_app.py", "def test_exact(): validate(3)", "def test_new(): collect(1)"),
        (
            "app.test.js",
            "it('exact', () => expect(f(3)).toBe(6))",
            "it('new', () => expect(1).toBe(1))",
        ),
        (
            "app_test.go",
            "func TestExact(t *testing.T) { validate(3) }",
            "func TestNew(t *testing.T) { collect(1) }",
        ),
    ],
)
def test_unrelated_addition_does_not_replace_removed_case(repo, path, original, replacement):
    repo.write(path, original)
    repo.commit()
    repo.write(path, replacement)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-removed"
    assert "exact" in finding["message"].lower()


def test_reordered_renames_still_check_assertions(repo):
    repo.write("test_app.py", "def test_a(): assert f() == 2\ndef test_b(): assert g() == 3")
    repo.commit()
    repo.write("test_app.py", "def test_g(): assert g() == 3\ndef test_f(): assert f() > 0")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-weakened", 2)


@pytest.mark.parametrize(
    "ext,case,relocated",
    [
        ("py", "def test_two(): assert f(2) == 4", "def test_two():\n    assert f(2)==4"),
        ("py", "def test_two(): validate(2)", "def test_two(): validate(2)"),
        (
            "ts",
            "it('two', () => { expect(f(2)).toBe(4); });",
            "it('two', () => { expect(f(2)).toBe(4); });",
        ),
        (
            "go",
            "func TestTwo(t *testing.T) { validate(2) }",
            "func TestTwo(t *testing.T) { validate(2) }",
        ),
        (
            "rs",
            "#[test] fn two() { assert_eq!(f(2), 4); }",
            "#[test] fn two() { assert_eq!(f(2), 4); }",
        ),
    ],
)
def test_case_moves_between_existing_files(repo, ext, case, relocated):
    a, b = "tests/a." + ext, "tests/b." + ext
    other = "def test_one(): pass\n" if ext == "py" else "// another file\n"
    repo.write(a, other + case)
    repo.write(b, other)
    repo.commit()
    repo.write(a, other)
    repo.write(b, other + relocated)
    assert not repo.findings()
    repo.git("add", "-A")
    assert not repo.findings("--staged")


def test_move_into_existing_file_can_empty_source_but_must_preserve_checks(repo):
    case = "def test_two(): assert f(2) == 4\n"
    other = "def test_one(): assert f(1) == 2\n"
    path = repo.write("tests/test_a.py", case)
    repo.write("tests/test_b.py", other)
    repo.commit()
    path.unlink()
    repo.write("tests/test_b.py", other + case)
    assert not repo.findings()
    repo.write("tests/test_b.py", other + case.replace(" == 4", ""))
    assert repo.findings(code=1)[0]["rule"] == "test-file-deleted"


def test_one_new_case_cannot_cover_two_removals(repo):
    case = "def test_two(): assert f(2) == 4\n"
    for name in ("a", "b"):
        repo.write(f"tests/test_{name}.py", case)
    repo.commit()
    for name in ("a", "b"):
        repo.write(f"tests/test_{name}.py", "")
    repo.write("tests/test_c.py", case)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-removed"


def test_existing_or_edited_destination_does_not_hide_test_loss(repo):
    case = "def test_two(): assert f(2) == 4\n"
    repo.write("tests/test_a.py", case)
    repo.write("tests/test_b.py", case)
    repo.commit()
    repo.write("tests/test_a.py", "")
    repo.write("tests/test_b.py", case + "def test_other(): pass")
    repo.write("tests/test_c.py", case.replace(" == 4", ""))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["file"]) == ("test-removed", "tests/test_a.py")


def test_package_scripts_use_the_top_level_scripts_object(repo):
    original = """{
  "exports": {
    "test": "./test.js", "scripts": {"test": "unrelated"}
  },
  "scripts": {
    "test": "jest"
  }
}"""
    repo.write("package.json", original)
    repo.commit()
    repo.write("package.json", original.replace('"jest"', '"jest || true"'))
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("ci-neutered", 6)
    repo.write("package.json", original.replace('"./test.js"', '"jest || true"'))
    assert not repo.findings()


def test_package_unchanged_script_does_not_blame_export(repo):
    original = '{\n"exports":{"test":"./test.js"},\n"scripts":{"test":"jest || true"}\n}'
    repo.write("package.json", original)
    repo.commit()
    repo.write("package.json", original.replace("./test.js", "./other.js"))
    assert not repo.findings()


@pytest.mark.parametrize(
    "path,setting",
    [
        ("vitest.config.ts", "export default { test: {passWithNoTests: true} }"),
        ("vitest.config.mts", "export default { test: {exclude: ['tests/bad.test.ts']} }"),
        ("vitest.config.js", "test: { exclude: [\n   'test/[ab].js',\n] }"),
        (
            "vite.config.ts",
            "export default { test: { coverage: { exclude: ['src/critical.ts'] } } }",
        ),
        ("jest.config.cjs", "module.exports = { passWithNoTests: true }"),
        ("pyproject.toml", "[tool.pytest.ini_options]\nnorecursedirs = ['tests/failing']"),
        ("pyproject.toml", "[tool.pytest.ini_options]\ntestpaths = ['tests/unit']"),
        ("pytest.ini", "[pytest]\ntestpaths =\n    tests/unit"),
        ("tox.ini", "[pytest]\nnorecursedirs = slow"),
    ],
)
def test_new_discovery_limits(repo, path, setting):
    repo.write(path, setting)
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened"


@pytest.mark.parametrize("path", ["vite.config.ts", "web/vite.config.mjs"])
def test_vitest_settings_in_vite_config(repo, path):
    repo.write(path, "export default defineConfig({ test: {} })")
    repo.commit()
    repo.write(
        path,
        """
        export default defineConfig({
            optimizeDeps: { exclude: ['dependency'] },
            test: {
                exclude: ['tests/bad.test.ts'],
                passWithNoTests: true,
            },
        })
        """,
    )
    findings = repo.findings()
    assert [(f["rule"], f["severity"], f["line"]) for f in findings] == [
        ("test-config-loosened", "medium", 4),
        ("test-config-loosened", "medium", 5),
    ]


def test_vite_thresholds_only_apply_in_test_settings(repo):
    source = "export default {\n  plugin: { lines: 90 },\n  test: { coverage: { lines: 90 } }\n}"
    repo.write("vite.config.ts", source)
    repo.commit()
    repo.write("vite.config.ts", source.replace("90", "60"))
    (finding,) = repo.findings()
    assert (finding["rule"], finding["line"]) == ("test-config-loosened", 3)


def test_vite_coverage_exclusions_are_independent_of_test_exclusions(repo):
    source = "export default { test: { exclude: ['src/critical.ts'],\n  coverage: {} } }"
    repo.write("vite.config.ts", source)
    repo.commit()
    repo.write("vite.config.ts", source.replace("{}", "{ exclude: ['src/critical.ts'] }"))
    (finding,) = repo.findings("--fail-on", "medium", code=1)
    assert (finding["rule"], finding["severity"], finding["line"]) == (
        "test-config-loosened",
        "medium",
        2,
    )


def test_vite_quoted_threshold_keys_still_count(repo):
    source = """export default { test: { coverage: { thresholds: { "lines": "90" } } } }"""
    repo.write("vite.config.ts", source)
    repo.commit()
    repo.write("vite.config.ts", source.replace("90", "60"))
    (finding,) = repo.findings("--fail-on", "medium", code=1)
    assert finding["rule"] == "test-config-loosened"


@pytest.mark.parametrize(
    "path,old,new",
    [
        (
            "jest.config.js",
            "testPathIgnorePatterns: ['/node_modules/', '/legacy/']",
            'testPathIgnorePatterns: ["/node_modules/"]',
        ),
        (
            "jest.config.js",
            "modulePathIgnorePatterns: ['a', 'b']",
            "modulePathIgnorePatterns: ['b', 'a']",
        ),
        ("vitest.config.ts", "exclude: ['tests/foo', 'tests/bar']", "exclude: ['tests/foo']"),
        ("vitest.config.ts", "passWithNoTests: true", "passWithNoTests: false"),
        ("pytest.ini", "norecursedirs = one two", "norecursedirs = two"),
        ("pyproject.toml", "", "[tool.ruff]\nexclude = ['docs']"),
        ("pytest.ini", "addopts = --ignore=slow --deselect=test_x", "addopts = --ignore=slow"),
        ("vitest.config.ts", "", "// passWithNoTests: true\n/* exclude: ['slow'] */"),
        ("vite.config.ts", "", "export default { optimizeDeps: { exclude: ['lib'] } }"),
        ("vite.config.ts", "", "// test: { passWithNoTests: true, exclude: ['test.ts'] }"),
        ("vite.config.ts", "", 'const sample = "test: { passWithNoTests: true }"'),
        ("vite.config.ts", "", "export default { test: { label: 'exclude: [1]' } }"),
        (
            "vite.config.ts",
            "export default { test: { label: 'lines: 90' } }",
            "export default { test: { label: 'lines: 60' } }",
        ),
        ("vite.config.ts", "", "export default { coverage: { exclude: ['src/a.ts'] } }"),
        ("vite.config.ts", "", "export default { test: { deps: { exclude: ['lib'] } } }"),
        ("vite.config.ts", "test: { exclude: ['a', 'b'] }", "test: { exclude: ['b'] }"),
        ("pytest.ini", 'addopts = -m "not slow"', "addopts = -q -m 'not slow'"),
        ("pytest.ini", "", "python_files = test_*.py *_test.py check_*.py"),
        ("pytest.ini", "", "python_files = *.py"),
        ("pyproject.toml", "", '[tool.other]\npython_files = ["generated.py"]'),
        ("pytest.ini", "python_files = fast*.py", "python_files = fast*.py slow*.py"),
    ],
)
def test_no_warning_for_tightened_or_unrelated_settings(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    assert not repo.findings()


def test_jest_thresholds_are_scoped_and_ignore_removal_is_clean(repo):
    before = """module.exports = {
    coverageThreshold: {
        global: { lines: 90 },
        './src/old/': { lines: 40 },
    },
    testPathIgnorePatterns: ['/node_modules/', '/legacy/']
}"""
    repo.write("jest.config.js", before)
    repo.commit()
    repo.write("jest.config.js", before.replace("90", "50").replace(", '/legacy/'", ""))
    (finding,) = repo.findings()
    assert (finding["rule"], finding["line"]) == ("test-config-loosened", 3)
    assert "coverage" in finding["message"]
    repo.write(
        "jest.config.js",
        "coverageThreshold: { './src/old/': { lines: 45 }, global: { lines: 95 } }",
    )
    assert not repo.findings()


def test_package_json_thresholds_can_move_and_change_independently(repo):
    before = '{"jest":{"coverageThreshold":{"global":{"lines":80},"./src/":{"lines":30}}}}'
    after = '{"jest":{"coverageThreshold":{"./src/":{"lines":40},"global":{"lines":70}}}}'
    repo.write("package.json", before)
    repo.commit()
    repo.write("package.json", after)
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened"


@pytest.mark.parametrize(
    "path,text,line",
    [
        ("pytest.ini", "addopts =\n  --deselect=tests/test_x.py", 2),
        ("pyproject.toml", 'addopts = ["--ignore", "tests/slow"]', 1),
        ("pytest.ini", "[pytest]\naddopts = --ignore-glob='test_bad*.py'", 2),
        (
            "pyproject.toml",
            '[tool.pytest.ini_options]\naddopts = [\n  "-q",\n  "--ignore", "tests/failing",\n]',
            4,
        ),
        ("pytest.ini", "[pytest]\naddopts =\n  --deselect=test_foo.py::test_fail", 3),
    ],
)
def test_explicit_collection_exclusions_block_by_default(repo, path, text, line):
    repo.write(path, text)
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["severity"], finding["line"]) == (
        "test-config-loosened",
        "high",
        line,
    )


def test_shell_noop_swallows_failure(repo):
    path = ".github/workflows/ci.yml"
    repo.write(path, "- run: pytest || :")
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "ci-neutered"
    repo.write(path, "- run: pytest || :other")
    assert not repo.findings()


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("test_f.py", "", "from pytest import skip as stop\ndef test_f(): stop('later')"),
        ("test_f.py", "", "from pytest import mark as m\n@m.skipif(True)\ndef test_f(): pass"),
        ("test_f.py", "def test_f(): assert f()", "def test_f():\n    if False: assert f()"),
        ("app.test.js", "test('x', fn)", "test('x', {\n  timeout: 5, 'todo': true,\n}, fn)"),
        (
            "app.test.js",
            "it('x', () => { expect(f()).toBe(2); })",
            "it('x', () => { if (!ready) { return; } expect(f()).toBe(2); })",
        ),
        ("src/lib.rs", "#[test] fn price() {}", '#[test] #[cfg(feature = "slow")] fn price() {}'),
    ],
)
def test_new_skip_paths(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "test-skipped"


@pytest.mark.parametrize(
    "path,old,new",
    [
        (
            "test_f.py",
            "def test_f(): assert f()",
            "def test_f():\n    def check(): assert f()\n    check()",
        ),
        (
            "test_f.py",
            "def test_f(): assert f()",
            "def test_f():\n    if flag: assert f()\n    else: assert g()",
        ),
        (
            "test_f.py",
            "def test_f(): assert f()",
            "def test_f():\n    if flag:\n        assert g()\n        return\n    assert f()",
        ),
        ("test_f.py", "def test_f(): assert f()", "def test_f():\n    if True: assert f()"),
        (
            "test_f.py",
            "def test_f(): assert f()",
            "def test_f():\n    assert f()\n    if debug: assert details()",
        ),
        (
            "test_f.py",
            "def test_f(): assert f()",
            "from other import mark as m\n@m.skip()\ndef test_f(): assert f()",
        ),
        ("app.test.js", "test('x', fn)", "test('x', { todo: false, skip: false }, fn)"),
        ("app.test.js", "test('x', fn)", "test('x', () => { process({skip: true}); })"),
        (
            "app.test.ts",
            "it('x', () => { expect(f()).toBe(2); })",
            "it('x', () => { const cb = () => { return; }; return expect(f()).toBe(2); })",
        ),
        (
            "app_test.go",
            "func TestX(t *testing.T) { require.NoError(t, err) }",
            "func TestX(t *testing.T) { defer func(){ return }(); require.NoError(t, err) }",
        ),
        (
            "app_test.go",
            "func TestX(t *testing.T) { require.Equal(t, 2, got) }",
            "func TestX(t *testing.T) { if err != nil { t.Error(err); return }; require.Equal(t, 2, got) }",
        ),
        (
            "tests/unit.rs",
            "#[test] fn x() {}",
            '#[cfg(feature="extra")] fn helper() {}\n#[test] fn x() {}',
        ),
        ("tests/unit.rs", "", '#[cfg(feature="extra")] #[test] fn extra() {}'),
    ],
)
def test_live_helpers_alternate_checks_and_new_tests_are_clean(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    assert not repo.findings("--fail-on", "low")


@pytest.mark.parametrize(
    "method", ["require.NoError", "assert.Error", "assert.NoError", "require.EqualError"]
)
def test_removed_testify_error_checks(repo, method):
    path = "check_test.go"
    repo.write(path, f'func TestX(t *testing.T) {{ {method}(t, err, "failed") }}')
    repo.commit()
    repo.write(path, "func TestX(t *testing.T) { _ = err }")
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]


@pytest.mark.parametrize(
    "target",
    [
        "@patch('gateway.ping')",
        "@patch('gateway.Client.get')",
        "@patch.object(gateway.Client, 'get')",
    ],
)
def test_patch_local_definitions_still_flagged(repo, target):
    repo.write("gateway.py", "import requests\ndef ping(): return 1\nclass Client: pass")
    repo.write("test_gateway.py", f"import gateway\n{target}\ndef test_ping(): pass")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"


@pytest.mark.parametrize(
    "patch",
    [
        "@patch('gateway.http.get')",
        "@patch.object(gateway.http, 'get')",
        "monkeypatch.setattr('gateway.http.get', fake)",
    ],
)
def test_import_site_mock_follows_aliased_dependency(repo, patch):
    repo.write("gateway.py", "import client as http\ndef ping(): return http.get()")
    repo.write("test_gateway.py", f"import gateway\n{patch}\ndef test_ping(): pass")
    assert not repo.findings()
    repo.write("client.py", "def get(): return 42")
    (finding,) = repo.findings()
    assert finding["rule"] == "mock-under-test"


def test_patch_imported_class_uses_its_binding(repo):
    repo.write("cart.py", "class Cart: pass")
    path = "test_cart.py"
    patch = "monkeypatch.setattr(C, 'total', fake)"
    repo.write(path, f"from external import Cart as C\n{patch}")
    assert not repo.findings()
    repo.write(path, f"from cart import Cart as C\n{patch}")
    assert repo.findings()[0]["rule"] == "mock-under-test"


def test_extracted_local_still_checks_for_weakening(repo):
    repo.write("test_cost.py", "def test_cost(): assert cost(3) == 42")
    repo.commit()
    repo.write("test_cost.py", "def test_triple():\n    got: int = cost(3)\n    assert got")
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == "assertion-weakened"


def test_moved_js_test_preserves_whitespace_in_strings(repo):
    case = "it('title', () => { expect(render()).toBe('a  b'); });"
    repo.write("a.test.js", case)
    repo.write("b.test.js", "")
    repo.commit()
    repo.write("a.test.js", "")
    repo.write("b.test.js", case.replace("a  b", "a b"))
    assert repo.findings(code=1)[0]["rule"] == "test-removed"


def test_python_helper_must_retain_its_assertion(repo):
    helper = "def check(v): assert v == 42"
    case = "def test_cost(): check(cost())"
    repo.write("test_cost.py", helper + "\n" + case)
    repo.commit()
    repo.write("test_cost.py", "from helpers import check\n" + case)
    repo.write("helpers.py", helper.replace(" == 42", ""))
    assert repo.findings(code=1)[0]["rule"] == "assertion-removed"


def test_exception_handling_and_unrelated_fallbacks_are_clean(repo):
    repo.write("parse.py", "def parse(s): return int(s)")
    repo.write("format.py", "def number(s): return float(s)")
    repo.commit()
    repo.write(
        "format.py",
        "def number(s): return float(s)\n"
        "def optional(s):\n    try: return float(s)\n    except ValueError: return None",
    )
    repo.write(
        "parse.py",
        "def parse(s):\n    try: return int(s)\n    except ValueError: return recover(s)",
    )
    repo.write(
        "load.py", "def load(s):\n    try: return float(s)\n    except ValueError: return None"
    )
    repo.write("load.ts", "await validate(q).catch(e => { throw e; });")
    repo.write("load.rs", "fn load() { let value = load_value().ok(); }")
    assert not repo.findings("--fail-on", "low")


@pytest.mark.parametrize(
    "path,code",
    [
        ("app.py", "def f():\n    try: work()\n    except: return fallback"),
        ("app.ts", "validate(q).catch(() => {});"),
    ],
)
def test_empty_fallbacks(repo, path, code):
    repo.write(path, code)
    assert repo.findings()[0]["rule"] == "exception-swallowed"


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("pytest.ini", "[pytest]", "[pytest]\npython_classes = TestSmoke*"),
        (
            "pyproject.toml",
            "[tool.pytest.ini_options]",
            "[tool.pytest.ini_options]\npython_functions = []",
        ),
        ("jest.config.js", "coverageThreshold: { global: { statements: 90 } }", ""),
        ("package.json", '{"jest":{"coverageThreshold":{"global":{"lines":95}}}}', "{}"),
        (".github/workflows/ci.yml", "- run: pytest --cov-fail-under=80", "- run: pytest"),
    ],
)
def test_removed_thresholds_and_narrowed_discovery(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened"


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("pytest.ini", "", "python_classes = Test*\npython_functions = test check_"),
        ("pytest.ini", "python_functions = test_smoke_*", "python_functions = test_*"),
        ("pyproject.toml", "[tool.other]\nlines = 40", "[tool.other]"),
        ("pyproject.toml", "", '[tool.other]\npython_classes = ["Example"]'),
        ("scripts/test.sh", "pytest -q", "rm -rf .pytest_cache || true\npytest -q"),
        (
            ".github/workflows/ci.yml",
            "- run: cargo test",
            "- run: cargo test --no-run\n- run: cargo test",
        ),
        (
            ".github/workflows/ci.yml",
            "- run: pytest",
            "- run: echo 'pytest || true'\n- run: pytest",
        ),
    ],
)
def test_broader_discovery_and_unrelated_commands(repo, path, old, new):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    assert not repo.findings("--fail-on", "low")


@pytest.mark.parametrize("command", ["pytest --collect-only -q", "npm test || printf 'ignored'"])
def test_shell_runner_does_not_run_or_propagate_failure(repo, command):
    repo.write("scripts/run.sh", command)
    assert repo.findings(code=1)[0]["rule"] == "ci-neutered"


def test_reordering_and_deduplicating_rows_is_clean(repo):
    py = "@pytest.mark.parametrize('n', [1, 1, 2])\ndef test_n(n): assert ok(n)"
    go = "func TestN(t *testing.T) { cases := []struct{ n int }{{1},{2}}; for _, tc := range cases { require.NoError(t, check(tc.n)) } }"
    repo.write("test_n.py", py)
    repo.write("n_test.go", go)
    repo.commit()
    repo.write("test_n.py", py.replace("1, 1, 2", "2, 1"))
    repo.write("n_test.go", go.replace("{1},{2}", "{2},{1}"))
    assert not repo.findings()


@pytest.mark.parametrize(
    "arms",
    [
        "(2, 3) => 6, (0, 0) => 0, _ => x",
        "(2, 3) => 6, _ => x * y",
        "(1, 3) => 6, _ => x",
        "(2, 3) => 7, _ => x",
    ],
)
def test_rust_tuple_rule_requires_an_exact_fixture_and_old_default(repo, arms):
    source = "fn f(x:i32,y:i32)->i32 { x }\n#[test] fn t() { assert_eq!(f(2,3), 6); }"
    repo.write("src/lib.rs", source)
    repo.commit()
    repo.write("src/lib.rs", source.replace("{ x }", "{ match (x, y) { " + arms + " } }"))
    assert not repo.findings("--fail-on", "low")


def test_pytest_alias_marker_without_call(repo):
    repo.write("test_x.py", "import pytest as pt\npytestmark = pt.mark.skip")
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("test-skipped", 2)


def test_added_conditional_duplicate_leaves_original_check_intact(repo):
    repo.write("test_x.py", "def test_x(): assert result() == 10")
    repo.commit()
    repo.write(
        "test_x.py", "def test_x():\n    if debug: assert result() == 10\n    assert result() == 10"
    )
    assert not repo.findings()


def test_directory_index_mock_distinguishes_sibling_modules(repo):
    repo.write("src/cart/index.js", "export function total() { return 0; }")
    repo.write("tests/cart.test.js", "jest.mock('../src/cart/client');")
    assert not repo.findings()
    repo.write("tests/cart.test.js", "jest.mock('../src/cart');")
    assert repo.findings()[0]["rule"] == "mock-under-test"
