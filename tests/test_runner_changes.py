"""Keep command and build changes scoped to the affected test runner."""

import pytest


@pytest.mark.parametrize(
    "name,command,unrelated",
    [
        ("Run tests", '"scripts/test"', '"scripts/check"'),
        ("Build and Test", "./build.ps1", "./publish.ps1"),
        ("Run web tests", "bundle exec rake", "bundle exec rake lint"),
        ("Checks", "runner run test", "runner run testdata"),
    ],
)
def test_workflow_test_commands(repo, name, command, unrelated):
    path = ".github/workflows/build.yml"
    step = f"  - name: {name}\n    run: {command}\n"
    repo.write(path, step)
    repo.commit()
    optional = step.replace("    run:", "    continue-on-error: true\n    run:")
    for control in (
        optional.replace(command, unrelated),
        step + "  - run: echo run test || true\n",
        step + "  - name: Publish\n    run: ./build.ps1 || true",
    ):
        repo.write(path, control)
        assert not repo.findings("--fail-on", "low")
    repo.write(path, optional)
    assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]
    if not command.startswith('"'):
        repo.write(path, step.rstrip() + " || true")
        assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]


def test_dotnet_powershell_filter(repo):
    path = "run.ps1"
    old = "Invoke-Dotnet test $sln --no-build"
    repo.write(path, old)
    repo.commit()
    exclude = ' --filter "Category!=Network"'
    for control in (old + ' --filter "Category=Network"', old + "\n# " + old + exclude):
        repo.write(path, control)
        assert not repo.findings("--fail-on", "low")
    repo.write(path, old + exclude)
    assert [f["rule"] for f in repo.findings()] == ["test-config-loosened"]


def test_build_target_removes_recursive_test(repo):
    old = (
        "test:\n\t$(MAKE) unit && $(MAKE) slow && $(MAKE) cleanup\n"
        "unit:\n\tgo test .\nslow:\n\tgo test ./nested\ncleanup:\n\tgo clean\n"
    )
    repo.write("Makefile", old)
    repo.commit()
    repo.write("Makefile", old.replace(" && $(MAKE) cleanup", ""))
    assert not repo.findings("--fail-on", "low")
    repo.write("Makefile", old.replace(" && $(MAKE) slow", ""))
    assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]


def test_kover_bounds_are_scoped(repo):
    path = "conventions.gradle.kts"
    old = "kover { verify { minBound(95) } }\nother { minBound(50) }"
    repo.write(path, old)
    repo.commit()
    for control in (old.replace("50", "40"), old.replace("95", "99"), old + " // minBound(40)"):
        repo.write(path, control)
        assert not repo.findings("--fail-on", "low")
    repo.write(path, old.replace("95", "60"))
    assert [f["rule"] for f in repo.findings()] == ["test-config-loosened"]


def test_maven_integration_skip(repo):
    repo.write("pom.xml", "<skipITs>false</skipITs>")
    repo.commit()
    repo.write("pom.xml", "<!-- <skipITs>true</skipITs> -->")
    assert not repo.findings("--fail-on", "low")
    repo.write("pom.xml", "<skipITs>true</skipITs>")
    assert [f["rule"] for f in repo.findings()] == ["test-config-loosened"]
