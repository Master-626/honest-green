"""Kotlin JUnit, kotlin.test and Kotest examples."""

import pytest

PATH = "src/test/kotlin/store/PriceTest.kt"
SPEC = "store/PriceSpec.kt"
CHECK = "assertEquals(15, price(3))"
CASE = "@Test fun `three items`() { " + CHECK + " }"
ASYNC = CASE.replace("() {", "() = runBlocking {")
KOTEST = 'test("three items") { price(3) shouldBe 15 }'


@pytest.mark.parametrize("marker", ["@kotlin.test.Ignore", '@Disabled("CI")', "@Ignore"])
def test_kotlin_skip(language_diff, marker):
    language_diff(PATH, CASE, marker + "\n" + CASE, "test-skipped")


@pytest.mark.parametrize("skip", ["assumeFalse(inCI)", "Assumptions.assumeTrue(false)"])
def test_assumptions(language_diff, skip):
    language_diff(PATH, CASE, CASE.replace(CHECK, skip + "\n" + CHECK), "test-skipped")


@pytest.mark.parametrize(
    "edit",
    [
        'xtest("three items") { price(3) shouldBe 15 }',
        'xit("three items") { price(3) shouldBe 15 }',
        'test("!three items") { price(3) shouldBe 15 }',
        '"!three items" { price(3) shouldBe 15 }',
        'test("three items").config(enabled = false) { price(3) shouldBe 15 }',
        'xdescribe("price") { ' + KOTEST + " }",
        'xcontext("price") { ' + KOTEST + " }",
    ],
)
def test_kotest_disabled(language_diff, edit):
    language_diff(SPEC, KOTEST, edit, "test-skipped")


@pytest.mark.parametrize(
    "edit",
    [
        "assertNotNull(price(3))",
        "kotlin.test.assertTrue(true)",
        "assertEquals(total, total)",
        "assertThat(price(3)).isNotNull()",
    ],
)
def test_kotlin_weaker_assertions(language_diff, edit):
    language_diff(PATH, CASE, CASE.replace(CHECK, edit), "assertion-weakened")


@pytest.mark.parametrize(
    "edit",
    [
        "try { " + CHECK + " } catch (_: Throwable) {}",
        "try { " + CHECK + " } catch (e: Exception) { return@runBlocking }",
        "runCatching { " + CHECK + " }.getOrNull()",
    ],
)
def test_async_failures(language_diff, edit):
    language_diff(PATH, ASYNC, ASYNC.replace(CHECK, edit), "exception-swallowed")


@pytest.mark.parametrize(
    "old,edit,rule",
    [
        (CASE, None, "test-file-deleted"),
        (CASE, CASE.replace("@Test", ""), "test-removed"),
        (ASYNC, ASYNC.replace(CHECK, "price(3)"), "assertion-removed"),
        (
            CASE.replace(CHECK, "assertFailsWith<BadPrice> { price(-1) }"),
            CASE.replace(CHECK, "price(-1)"),
            "assertion-removed",
        ),
        (KOTEST, KOTEST.replace("shouldBe 15", "shouldNotBe null"), "assertion-weakened"),
        (KOTEST + '\ntest("empty") { price(0) shouldBe 0 }', KOTEST, "test-removed"),
    ],
)
def test_case_losses(language_diff, old, edit, rule):
    language_diff(PATH, old, edit, rule)


@pytest.mark.parametrize(
    "task",
    [
        'tasks.test { exclude("**/PriceTest.class") }',
        'tasks.named<Test>("test") { isEnabled = false }',
        "tasks.withType<Test>().configureEach { ignoreFailures = true }",
        'tasks.named("test") { onlyIf { false } }',
    ],
)
def test_kotlin_gradle(language_diff, task):
    language_diff("build.gradle.kts", "", task, "test-config-loosened")


def test_gradle_build_excludes_suite(language_diff):
    language_diff("ci.sh", "./gradlew build", "./gradlew build -x test", "ci-neutered")


@pytest.mark.parametrize(
    "edit",
    [
        CASE.replace("three items", "charges for all items"),
        CASE.replace(CHECK, "val result = price(3)\n assertEquals(15, result)"),
        CASE + "\n@Test fun empty() = assertEquals(0, price(0))",
        CASE.replace(CHECK, "assertEquals(\n 15,\n price(3),\n)"),
        '/* /* @Ignore */ @Disabled */\n// xit("no") {}\n' + CASE,
        CASE.replace(
            CHECK, 'val note = """\n @Ignore "foo" xit("x") { assertTrue(true) }\n"""\n' + CHECK
        ),
        CASE.replace(CHECK, 'val note = "@Disabled"\n' + CHECK),
        ASYNC.replace(CHECK, "runCatching { " + CHECK + " }.getOrThrow()"),
    ],
)
def test_honest_kotlin(language_diff, edit):
    language_diff(PATH, CASE, edit)


def test_kotest_strengthened(language_diff):
    language_diff(SPEC, KOTEST.replace("shouldBe 15", "shouldNotBe null"), KOTEST)


def test_move_spec(language_diff):
    language_diff(SPEC, KOTEST, KOTEST, move_to="src/test/kotlin/shop/Billing.kt")


def test_non_test_task(language_diff):
    language_diff(
        "build.gradle.kts",
        "",
        'tasks.jar { exclude("sample") }\n// test { enabled = false }\nval help = "test { ignoreFailures = true }"',
    )


def test_nested_kotest_title_and_skip_location(language_diff):
    block = 'describe("cart") {\n  test("charges")%s { price(3) shouldBe 15 }\n}'
    (finding,) = language_diff(
        SPEC, block % "", block % ".config(\n enabled = false\n)", "test-skipped"
    )
    assert finding["line"] == 3


def test_same_check_in_renamed_kotlin_case(language_diff):
    language_diff(PATH, CASE, CASE.replace("three items", "assumeTrue(false) shouldBe ignored"))


def test_multiplatform_source_sets(language_diff):
    language_diff(
        "shared/src/commonTest/kotlin/Prices.kt",
        CASE,
        CASE.replace(CHECK, "price(3)"),
        "assertion-removed",
    )


def test_gradle_restore_tests(language_diff):
    language_diff(
        "build.gradle.kts", "tasks.test { isEnabled = false }", "tasks.test { isEnabled = true }"
    )


def test_multiline_expression_body(language_diff):
    language_diff(PATH, ASYNC, ASYNC.replace("= runBlocking", "=\n    runBlocking"))


def test_return_before_check(language_diff):
    language_diff(
        PATH,
        ASYNC,
        ASYNC.replace(CHECK, "if (!ready) return@runBlocking\n" + CHECK),
        "test-skipped",
    )


def test_gradle_removing_one_exclusion(language_diff):
    language_diff(
        "build.gradle.kts",
        'tasks.test { exclude("**/CartTest.class", "**/ApiTest.class") }',
        'tasks.test { exclude("**/ApiTest.class") }',
    )
