"""xUnit, NUnit and MSTest diffs."""

import pytest

PATH = "Shop.Tests/CartTests.cs"
CHECK = "Assert.Equal(15, cart.Total(3));"
CASE = "[Fact] public void ThreeItems() { " + CHECK + " }"
THEORY = "[Theory]\n[InlineData(3, 15)]\npublic void Total(int n, int cost) { Assert.Equal(cost, cart.Total(n)); }"
ASYNC = "[Fact] public async Task Saves() { Assert.Equal(1, await cart.Save()); }"


@pytest.mark.parametrize(
    "old,edit",
    [
        (CASE, CASE.replace("Fact", 'Fact(Skip = "flaky")')),
        (THEORY, THEORY.replace("Theory", 'Theory(\n Skip="CI")')),
        ("[Test]", '[Test, Ignore("slow")]'),
        ("[Test]", "[Explicit]\n[Test]"),
        ("[TestMethod]", "[TestMethod][Ignore]"),
        ("[TestMethod]", "[Microsoft.VisualStudio.TestTools.UnitTesting.Ignore]\n[TestMethod]"),
    ],
)
def test_skip_attributes(language_diff, old, edit):
    if old.endswith("]"):
        old, edit = (CASE.replace("[Fact]", header) for header in (old, edit))
    language_diff(PATH, old, edit, "test-skipped")


@pytest.mark.parametrize(
    "skip", ['Assert.Ignore("CI");', 'Assert.Inconclusive("later");', "Assume.That(hasDb);"]
)
def test_nunit_abort(language_diff, skip):
    language_diff(PATH, CASE, CASE.replace(CHECK, skip + CHECK), "test-skipped")


@pytest.mark.parametrize(
    "edit",
    [
        "Assert.NotNull(cart.Total(3));",
        "Assert.True(true);",
        "Assert.False(false);",
        "Assert.Equal(total, total);",
        "Assert.That(cart.Total(3), Is.Not.Null);",
    ],
)
def test_weaker_assertions(language_diff, edit):
    language_diff(PATH, CASE, CASE.replace(CHECK, edit), "assertion-weakened")


@pytest.mark.parametrize(
    "old,new,rule",
    [
        (CASE, None, "test-file-deleted"),
        (CASE, CASE.replace("[Fact]", ""), "test-removed"),
        (THEORY + "\n" + ASYNC, ASYNC, "test-removed"),
        (
            ASYNC + CASE,
            ASYNC.replace("Assert.Equal(1, await cart.Save());", "await cart.Save();")
            + CASE.replace(CHECK, CHECK * 2),
            "assertion-removed",
        ),
        (
            CASE.replace(CHECK, "Assert.Throws<InvalidOperationException>(() => cart.Pay());"),
            CASE.replace(CHECK, "cart.Pay();"),
            "assertion-removed",
        ),
        (
            CASE.replace(CHECK, "Assert.AreEqual(15, total);"),
            CASE.replace(CHECK, "Assert.IsNotNull(total);"),
            "assertion-weakened",
        ),
        (
            CASE,
            CASE.replace(CHECK, "try { " + CHECK + " } catch (Exception) { /* ignore */ }"),
            "exception-swallowed",
        ),
        (
            CASE,
            CASE.replace(CHECK, "try { " + CHECK + " } catch { return; }"),
            "exception-swallowed",
        ),
    ],
)
def test_lost_coverage(language_diff, old, new, rule):
    language_diff(PATH, old, new, rule)


@pytest.mark.parametrize(
    "flag",
    [
        '--filter "Category!=Slow"',
        "--filter=FullyQualifiedName!~Cart",
        "--filter 'TestCategory!=Expensive'",
    ],
)
def test_ci_filter(language_diff, flag):
    language_diff(
        ".github/workflows/test.yml",
        "- run: dotnet test",
        "- run: dotnet test " + flag,
        "test-config-loosened",
    )


def test_ci_allows_failing_step(language_diff):
    old = "- name: Run tests\n  run: dotnet test"
    language_diff(
        ".github/workflows/test.yml", old, old + "\n  continue-on-error: true", "ci-neutered"
    )


def test_disable_project(language_diff):
    project = (
        "<Project><PropertyGroup><IsTestProject>true</IsTestProject></PropertyGroup></Project>"
    )
    language_diff(
        "Shop.Tests/Shop.Tests.csproj",
        project,
        project.replace("true", "false"),
        "test-config-loosened",
    )


@pytest.mark.parametrize(
    "edit",
    [
        CASE.replace("ThreeItems", "ChargesForEveryItem"),
        CASE.replace(CHECK, "var charge = cart.Total(3); Assert.Equal(15, charge);"),
        CASE + "\n" + ASYNC,
        CASE.replace(CHECK, "Assert.Equal(\n  15, cart.Total(3)\n);"),
        CASE.replace("{ " + CHECK + " }", "=> " + CHECK),
        CASE.replace("[Fact]", '[Fact(DisplayName = "Skip = later")]'),
        CASE.replace(CHECK, 'var doc = @"[Ignore] ""quoted""\n Assert.True(true);"; ' + CHECK),
        CASE.replace(CHECK, 'var doc = "[Explicit]"; ' + CHECK),
        '// [Ignore]\n/* Assert.Ignore(); [Fact(Skip="bug")] */\n' + CASE,
        CASE.replace(CHECK, "try { " + CHECK + " } catch { throw; }"),
    ],
)
def test_honest_csharp(language_diff, edit):
    language_diff(PATH, CASE, edit)


def test_tighten(language_diff):
    language_diff(PATH, CASE.replace(CHECK, "Assert.NotNull(cart.Total(3));"), CASE)


def test_move_and_rename_file(language_diff):
    language_diff(PATH, CASE, CASE, move_to="Billing.Tests/Charges.cs")


def test_normal_build_flags(language_diff):
    language_diff("test.sh", "dotnet test", "dotnet test --no-build # --filter Category!=Slow")


def test_reenable_project(language_diff):
    language_diff(
        "App.csproj", "<IsTestProject>false</IsTestProject>", "<IsTestProject>true</IsTestProject>"
    )


def test_null_skip_reason(language_diff):
    language_diff(PATH, CASE, CASE.replace("Fact", "Fact(Skip = null)"))


def test_moved_skip_between_tests(language_diff):
    disabled = '[Fact(Skip="offline")]'
    language_diff(
        PATH,
        CASE.replace("[Fact]", disabled) + "\n" + ASYNC,
        CASE + "\n" + ASYNC.replace("[Fact]", disabled),
        "test-skipped",
    )


def test_mixed_case_and_helper_on_one_line(language_diff):
    helper = "private void Log() { Assert.NotNull(cart); }"
    language_diff(
        PATH, CASE + helper, CASE.replace(CHECK, "cart.Total(3);") + helper, "assertion-removed"
    )


def test_nunit_constraint_reduced(language_diff):
    exact = CASE.replace(CHECK, "Assert.That(total, Is.EqualTo(15));")
    language_diff(PATH, exact, exact.replace("Is.EqualTo(15)", "Is.Not.Null"), "assertion-weakened")


def test_verbatim_string_cannot_suppress_failure(language_diff):
    language_diff(
        PATH,
        CASE,
        CASE.replace(
            CHECK,
            'var text = @"// honest-green: allow assertion-weakened -- no"; Assert.True(true);',
        ),
        "assertion-weakened",
    )


def test_early_return(language_diff):
    language_diff(PATH, CASE, CASE.replace(CHECK, "if (Offline) return; " + CHECK), "test-skipped")
