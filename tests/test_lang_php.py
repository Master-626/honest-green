"""PHPUnit annotations, attributes, assertion calls and XML settings."""

import pytest

PATH = "Tests/Unit/CartTest.php"
CHECK = "$this->assertSame(15, $cart->total(3));"
CASE = "public function testThreeItems(): void { " + CHECK + " }"
ATTRIBUTE = "#[Test]\npublic function charges(): void { " + CHECK + " }"
OTHER = "public function testEmpty() { self::assertSame(0, $cart->total(0)); }"


@pytest.mark.parametrize(
    "edit",
    [
        CASE.replace(CHECK, "$this->markTestSkipped('no db'); " + CHECK),
        CASE.replace(CHECK, "self::markTestIncomplete('later'); " + CHECK),
        "/** @group ignore */\n" + CASE,
        "/**\n * @requires PHP >= 99.0\n */\n" + CASE,
        "/** @doesNotPerformAssertions */\n" + CASE,
        "#[DoesNotPerformAssertions]\n" + CASE,
        "#[RequiresPhp('>= 99.0')]\n" + CASE,
    ],
)
def test_php_skips(language_diff, edit):
    language_diff(PATH, CASE, edit, "test-skipped")


@pytest.mark.parametrize(
    "edit",
    [
        "$this->assertNotNull($cart->total(3));",
        "static::assertTrue(true);",
        "$this->assertSame($actual, $actual);",
        "self::assertTrue($actual === $actual);",
        "self::assertFalse(false);",
    ],
)
def test_php_weaker(language_diff, edit):
    language_diff(PATH, CASE, CASE.replace(CHECK, edit), "assertion-weakened")


@pytest.mark.parametrize(
    "old,new,rule",
    [
        (CASE, None, "test-file-deleted"),
        (CASE + OTHER, OTHER, "test-removed"),
        (ATTRIBUTE, ATTRIBUTE.replace("#[Test]", ""), "test-removed"),
        (ATTRIBUTE.replace("#[Test]", "/** @test */"), ATTRIBUTE.split("\n")[1], "test-removed"),
        (
            CASE + OTHER,
            CASE.replace(CHECK, "") + OTHER.replace("}", CHECK + "}"),
            "assertion-removed",
        ),
        (
            CASE.replace(CHECK, "$this->expectException(BadPrice::class); $cart->pay();"),
            CASE.replace(CHECK, "$cart->pay();"),
            "assertion-removed",
        ),
        (
            CASE,
            CASE.replace(CHECK, "try { " + CHECK + " } catch (\\Throwable $e) { /* flaky */ }"),
            "exception-swallowed",
        ),
    ],
)
def test_lost_coverage(language_diff, old, new, rule):
    language_diff(PATH, old, new, rule)


@pytest.mark.parametrize(
    "xml",
    [
        '<phpunit failOnWarning="false"/>',
        "<phpunit stopOnFailure='true'/>",
        "<phpunit><groups><exclude>\n<group>broken</group>\n</exclude></groups></phpunit>",
        '<phpunit><testsuite name="unit"><exclude>Tests/Unit/CartTest.php</exclude></testsuite></phpunit>',
    ],
)
def test_xml_weakening(language_diff, xml):
    language_diff(
        "phpunit.xml.dist", '<phpunit failOnWarning="true"/>', xml, "test-config-loosened"
    )


def test_ci_group_filter(language_diff):
    language_diff(
        ".github/workflows/tests.yml",
        "run: vendor/bin/phpunit",
        "run: vendor/bin/phpunit --exclude-group slow",
        "test-config-loosened",
    )


@pytest.mark.parametrize(
    "edit",
    [
        CASE.replace("testThreeItems", "testBilling"),
        CASE.replace(CHECK, "$total = $cart->total(3); self::assertSame(15, $total);"),
        CASE + "\n" + OTHER,
        CASE.replace(CHECK, "self::assertSame(\n 15,\n $cart->total(3)\n);"),
        "# @group ignore\n// @requires PHP >= 99\n/* @doesNotPerformAssertions */\n" + CASE,
        "/** Example showing @requires and @group ignore syntax. */\n" + CASE,
        CASE.replace(CHECK, """$doc = "#[Test] markTestSkipped('later')"; """ + CHECK),
        CASE.replace(
            CHECK,
            "$doc = <<<'TEXT'\n/** @group ignore */\n$this->markTestSkipped();\nTEXT;\n" + CHECK,
        ),
        CASE.replace(CHECK, "try { " + CHECK + " } catch (\\Exception $e) { throw $e; }"),
        ATTRIBUTE,
    ],
)
def test_honest_php(language_diff, edit):
    language_diff(PATH, CASE, edit)


def test_tighten(language_diff):
    language_diff(PATH, CASE.replace(CHECK, "$this->assertNotNull($cart->total(3));"), CASE)


def test_move_test(language_diff):
    language_diff(PATH, ATTRIBUTE, ATTRIBUTE, move_to="packages/shop/BillingTest.php")


def test_xml_tightening(language_diff):
    language_diff(
        "phpunit.xml",
        '<phpunit failOnWarning="false"/>',
        '<phpunit failOnWarning="true"><!-- <exclude>tests</exclude> --></phpunit>',
    )


def test_attribute_on_conventional_name_is_redundant(language_diff):
    language_diff(PATH, "#[Test]\n" + CASE, CASE)


def test_php_attributes_and_inline_comments(language_diff):
    language_diff(PATH, ATTRIBUTE, "#[Group('ignore')]\n" + ATTRIBUTE, "test-skipped")


def test_php_legacy_annotations_apply_to_the_following_case(language_diff):
    group = "/** @group ignore */\n"
    language_diff(PATH, group + CASE + "\n" + OTHER, CASE + "\n" + group + OTHER, "test-skipped")


def test_php_attribute_in_heredoc_does_not_create_a_case(language_diff):
    note = "$help = <<<DOC\n#[Test]\npublic function demo() {}\nDOC;\n"
    language_diff(PATH, note + CASE, CASE)


def test_remove_required_exception_despite_another_new_assertion(language_diff):
    old = CASE.replace(CHECK, "$this->expectException(BadPrice::class); $cart->pay();")
    language_diff(PATH, old, CASE, "assertion-removed")


def test_reordered_xml_groups(language_diff):
    xml = "<groups><exclude><group>network</group>\n<group>billing</group></exclude></groups>"
    language_diff(
        "phpunit.xml",
        xml,
        xml.replace("network", "TMP").replace("billing", "network").replace("TMP", "billing"),
    )


def test_requires_metadata_on_a_helper(language_diff):
    language_diff(PATH, CASE, CASE + "\n/** @requires PHP >= 8 */\npublic function helper() {}")


def test_inline_test_and_requires_annotations(language_diff):
    language_diff(
        PATH,
        ATTRIBUTE,
        ATTRIBUTE.replace("#[Test]", "/** @test @requires PHP >= 99 */"),
        "test-skipped",
    )


def test_guarded_assertion(language_diff):
    language_diff(PATH, CASE, CASE.replace(CHECK, "if ($active) { " + CHECK + " }"), "test-skipped")
