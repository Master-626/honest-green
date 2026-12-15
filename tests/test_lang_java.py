"""JUnit 4/5, AssertJ, Hamcrest and Maven/Gradle diffs."""

import pytest

PATH = "src/test/java/shop/CartTest.java"
CHECK = "assertEquals(15, cart.total(3));"
TEST = "@Test public void threeItems() { " + CHECK + " }"
OTHER = "@Test void emptyCart() { assertEquals(0, cart.total(0)); }"


@pytest.mark.parametrize(
    "edit",
    [
        '@Disabled("unreliable")\n' + TEST,
        "@org.junit.Ignore\n" + TEST,
        "@org.junit.jupiter.api.Disabled class CartTest { " + TEST + " }",
        TEST.replace(CHECK, "assumeTrue(server.ready()); " + CHECK),
        TEST.replace(CHECK, "Assume.assumeFalse(true); " + CHECK),
        TEST.replace(CHECK, "Assumptions.assumeTrue(false); " + CHECK),
    ],
)
def test_junit_skips(language_diff, edit):
    language_diff(PATH, TEST, edit, "test-skipped")


@pytest.mark.parametrize(
    "check",
    [
        "assertNotNull(cart.total(3));",
        "assertTrue(true);",
        "assertEquals(cart.total(3), cart.total(3));",
        "assertThat(cart.total(3), anything());",
        "assertThat(cart.total(3)).isNotNull();",
    ],
)
def test_junit_weaker_check(language_diff, check):
    language_diff(PATH, TEST, TEST.replace(CHECK, check), "assertion-weakened")


@pytest.mark.parametrize(
    "before,after",
    [
        ("assertThat(total).isEqualTo(15);", "assertThat(total).isPositive();"),
        ("assertThat(total, is(equalTo(15)));", "assertThat(total, notNullValue());"),
        ('assertEquals("price", 15, total);', 'assertNotNull("price", total);'),
    ],
)
def test_matcher_weakening(language_diff, before, after):
    language_diff(
        PATH, TEST.replace(CHECK, before), TEST.replace(CHECK, after), "assertion-weakened"
    )


@pytest.mark.parametrize(
    "old,new,rule",
    [
        (TEST, None, "test-file-deleted"),
        (TEST + OTHER, OTHER, "test-removed"),
        (TEST, TEST.replace("@Test", ""), "test-removed"),
        (
            TEST + OTHER,
            TEST.replace(CHECK, "") + OTHER.replace("}", CHECK + "}"),
            "assertion-removed",
        ),
        (
            "@Test(expected = IllegalStateException.class) public void empty() { cart.pay(); }",
            "@Test public void empty() { cart.pay(); }",
            "assertion-removed",
        ),
        (
            TEST.replace(CHECK, "assertThrows(BadPrice.class, () -> cart.pay());"),
            TEST.replace(CHECK, "cart.pay();"),
            "assertion-removed",
        ),
        (
            TEST,
            TEST.replace(CHECK, "try { " + CHECK + " } catch (Exception ignored) { /* TODO */ }"),
            "exception-swallowed",
        ),
    ],
)
def test_junit_lost_coverage(language_diff, old, new, rule):
    language_diff(PATH, old, new, rule)


@pytest.mark.parametrize(
    "option",
    [
        "<skipTests>true</skipTests>",
        "<testFailureIgnore>\n true\n</testFailureIgnore>",
        "<excludes><exclude>**/CartTest.java</exclude></excludes>",
    ],
)
def test_surefire(language_diff, option):
    pom = "<plugin><artifactId>maven-surefire-plugin</artifactId><configuration>{}</configuration></plugin>"
    language_diff("pom.xml", pom.format(""), pom.format(option), "test-config-loosened")


@pytest.mark.parametrize("flag", ["-DskipTests", "-Dmaven.test.skip=true"])
def test_maven_ci(language_diff, flag):
    language_diff(
        ".github/workflows/java.yml", "run: mvn verify", "run: ./mvnw verify " + flag, "ci-neutered"
    )


@pytest.mark.parametrize(
    "setting",
    ["exclude '**/CartTest*'", "ignoreFailures = true", "enabled = false", "onlyIf { false }"],
)
def test_gradle(language_diff, setting):
    language_diff("build.gradle", "test { }", "test { " + setting + " }", "test-config-loosened")


@pytest.mark.parametrize(
    "edit",
    [
        TEST.replace("threeItems", "chargesForEachItem"),
        TEST.replace(CHECK, "int actual = cart.total(3); assertEquals(15, actual);"),
        TEST + "\n" + OTHER,
        TEST.replace("@Test", '@Test\n@DisplayName("ignores @Disabled")\n'),
        TEST.replace(CHECK, "assertEquals(\n  15, /* quantity */ cart.total(3)\n);"),
        "/* @Ignore */\n// @Disabled\n" + TEST,
        TEST.replace(
            CHECK,
            'String doc = """\n "@Ignore" assumeTrue(false); catch(Exception e) {}\n""";\n' + CHECK,
        ),
        TEST.replace(CHECK, 'String doc = "@Disabled"; ' + CHECK),
        TEST.replace(CHECK, "try { " + CHECK + " } catch (Exception e) { throw e; }"),
    ],
)
def test_honest_java(language_diff, edit):
    language_diff(PATH, TEST, edit)


def test_tighten(language_diff):
    language_diff(PATH, TEST.replace(CHECK, "assertNotNull(cart.total(3));"), TEST)


def test_move_out_of_default_source_tree(language_diff):
    language_diff(PATH, TEST, TEST, move_to="module/CartTests.java")


def test_non_test_exclusions(language_diff):
    language_diff(
        "pom.xml",
        "<project/>",
        """<project>
        <!-- <skipTests>true</skipTests> -->
        <plugin><artifactId>maven-compiler-plugin</artifactId>
        <excludes><exclude>**/generated/*.java</exclude></excludes></plugin>
    </project>""",
    )


def test_swallowed_in_production(language_diff):
    language_diff(
        "src/main/java/Cart.java",
        "store.save();",
        "try { store.save(); } catch (Exception e) {}",
        "exception-swallowed",
    )


def test_existing_skip_formatting(language_diff):
    language_diff(PATH, '@Disabled("slow") ' + TEST, '@Disabled(\n  "slow"\n)\n' + TEST)


def test_convert_expected_exception_to_assert_throws(language_diff):
    language_diff(
        PATH,
        "@Test(expected=BadPrice.class) public void rejected() { cart.pay(); }",
        "@Test void rejected() { assertThrows(BadPrice.class, () -> cart.pay()); }",
    )


def test_add_assertj_description(language_diff):
    language_diff(
        PATH, TEST, TEST.replace(CHECK, 'assertThat(cart.total(3)).as("charge").isEqualTo(15);')
    )


def test_maven_project_options(language_diff):
    language_diff(".mvn/maven.config", "-B", "-B\n-DskipTests", "test-config-loosened")


def test_tests_explicitly_enabled(language_diff):
    language_diff("ci.sh", "mvn verify", "mvn -DskipTests=false verify")


def test_existing_exclusions_reordered(language_diff):
    items = ["<exclude>**/Slow.java</exclude>", "<exclude>**/Live.java</exclude>"]
    language_diff(
        "pom.xml",
        "<excludes>" + "".join(items) + "</excludes>",
        "<excludes>\n" + "\n".join(reversed(items)) + "\n</excludes>",
    )


def test_new_case_with_vacuous_check(language_diff):
    language_diff(
        PATH, TEST, TEST + "\n@Test void smoke() { assertTrue(true); }", "assertion-weakened"
    )


def test_equivalent_boolean_assertion(language_diff):
    language_diff(
        PATH,
        TEST.replace(CHECK, "assertEquals(true, paid);"),
        TEST.replace(CHECK, "assertTrue(paid);"),
    )


def test_dead_branch(language_diff):
    language_diff(PATH, TEST, TEST.replace(CHECK, "if (false) { " + CHECK + " }"), "test-skipped")


def test_return_inside_lambda_is_local(language_diff):
    edit = TEST.replace(
        CHECK,
        "Supplier<Integer> price = () -> { return cart.total(3); }; assertEquals(15, price.get());",
    )
    language_diff(PATH, TEST, edit)
