"""Keep command and build changes scoped to the affected test runner."""

import pytest


@pytest.mark.parametrize(
    "command,unrelated",
    [
        ('"scripts/test"', '"scripts/check"'),
        ("./scripts/test run", "./scripts/test upload"),
        ("./build.ps1 -Target Test", "./build.ps1 -Target UploadCoverage"),
        ("bin/tests", "tools/lint/test"),
    ],
)
def test_workflow_test_commands(repo, command, unrelated):
    path = ".github/workflows/build.yml"
    step = f"  - name: Run tests\n    run: {command}\n"
    repo.write(path, step)
    repo.commit()
    optional = step.replace("    run:", "    continue-on-error: true\n    run:")
    for control in (
        optional.replace(command, unrelated),
        step + "  - run: echo run test || true\n",
        step + "  - name: Publish\n    run: ./build.ps1 || true",
        step + "  - name: Other\n    continue-on-error: true\n    run: scripts/test\n",
    ):
        repo.write(path, control)
        assert not repo.findings("--fail-on", "low")
    for variant in (optional, step + "    continue-on-error: true"):
        repo.write(path, variant)
        assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]
    if not command.startswith('"'):
        repo.write(path, step.rstrip() + " || true")
        assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]


@pytest.mark.parametrize("command", ["./build.ps1", "bundle exec rake", "runner run test"])
def test_workflow_name_alone_is_inconclusive(language_diff, command):
    step = f"  - name: Build and Test\n    run: {command}\n"
    optional = step.replace("    run:", "    continue-on-error: true\n    run:")
    language_diff(".github/workflows/build.yml", step, optional)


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


@pytest.mark.parametrize("depth", [1, 2_000])
def test_kover_does_not_expand_nested_blocks(language_diff, depth):
    before = "kover { minBound(80) }"
    after = "kover{" * depth + "minBound(80);" * depth + "}" * depth
    language_diff("coverage.gradle.kts", before, after)


def test_incomplete_kover_block(language_diff):
    language_diff("build.gradle.kts", "kover { verify { minBound(80)", "kover { verify { ")


def test_kover_removal_uses_original_line(repo):
    path = "build.gradle.kts"
    repo.write(path, "kover { verify {\n  minBound(90)\n} }")
    repo.commit()
    repo.write(path, "kover { verify {\n} }")
    (finding,) = repo.findings()
    assert finding["line"] == 2
    assert finding["snippet"] == "minBound(90)"
    assert finding["severity"] == "medium"


def test_maven_integration_skip(repo):
    repo.write("pom.xml", "<skipITs>false</skipITs>")
    repo.commit()
    repo.write("pom.xml", "<!-- <skipITs>true</skipITs> -->")
    assert not repo.findings("--fail-on", "low")
    repo.write("pom.xml", "<skipITs>true</skipITs>")
    assert [f["rule"] for f in repo.findings()] == ["test-config-loosened"]


@pytest.mark.parametrize(
    "start,end", [("<profile>", "</profile>"), ("<!--", "-->"), ("<![CDATA[", "]]>")]
)
def test_inactive_integration_skip(language_diff, start, end):
    old = f"{start}\n<skipITs>false</skipITs>\n{end}"
    language_diff("pom.xml", old, old.replace("false", "true"))


def test_new_integration_skip(repo):
    path = "module/pom.xml"
    repo.write(path, "<configuration>\n</configuration>")
    repo.commit()
    repo.write(path, "<configuration>\n<skipITs>true</skipITs>\n</configuration>")
    (finding,) = repo.findings()
    assert (finding["rule"], finding["line"], finding["severity"]) == (
        "test-config-loosened",
        2,
        "medium",
    )


@pytest.mark.parametrize(
    "key,was,now", [("enabled", "true", "false"), ("ignoreSourceErrors", "false", "true")]
)
def test_typecheck_controls(repo, key, was, now):
    path = "vitest.config.ts"
    options = f"{{ {key}: {was} }}"
    source = f"export default {{ test: {{ browser: {options}, typecheck: {options} }} }}"
    repo.write(path, source)
    repo.commit()
    repo.write(path, source.replace(was, now, 1))
    assert not repo.findings("--fail-on", "low")
    repo.write(path, source.replace(was, now))
    assert [f["rule"] for f in repo.findings()] == ["test-config-loosened"]


@pytest.mark.parametrize(
    "path,old,selection,keep,omit",
    [
        (
            "vitest.config.js",
            "export default { test: { include: ['spec/**/*.test.js'] } }",
            "export default { test: { include: [%s] } }",
            "spec/unit/a.test.js",
            "spec/extra.test.js",
        ),
        (
            "Rakefile",
            "Minitest::TestTask.create",
            "Minitest::TestTask.create do |job|\n  job.test_globs = [%s]\nend",
            "test/a_test.rb",
            "test/b_test.rb",
        ),
    ],
)
def test_tracked_test_discovery(repo, path, old, selection, keep, omit):
    repo.write(path, old)
    repo.write(keep, "")
    repo.write(omit, "")
    repo.commit()
    repo.write(path, selection % (repr(keep) + ", " + repr(omit)))
    assert not repo.findings("--fail-on", "low")
    repo.write(path, selection % repr(keep))
    (finding,) = repo.findings()
    assert finding["rule"] == "test-config-loosened"
    assert omit in finding["message"]


def test_new_ignore_source_errors(language_diff):
    old = "export default { test: { typecheck: { enabled: true } } }"
    new = old.replace("enabled: true", "enabled: true, ignoreSourceErrors: true")
    language_diff("vitest.config.ts", old, new, "test-config-loosened")


@pytest.mark.parametrize(
    "command",
    [
        "$(MAKE) -j 2 unit slow RACE=-race",
        "$(MAKE) unit && $(MAKE) RACE=-race -j4 slow",
        "$(MAKE) unit && $(MAKE) all",
        "go test ./unit && go test ./slow",
        "$(MAKE) unit && timeout 10 $(MAKE) slow",
        "$(MAKE) unit && CGO_ENABLED=0 $(MAKE) slow",
        "$(MAKE) unit && $(MAKE) $(EXTRA)",
        "$(MAKE) unit && (cd . && make slow)",
    ],
)
def test_recursive_make_refactors(language_diff, command):
    old = "test:\n\t$(MAKE) unit && $(MAKE) slow\nall: slow\nunit:\n\tgo test ./unit\nslow:\n\tgo test ./slow\n"
    language_diff("Makefile", old, old.replace("$(MAKE) unit && $(MAKE) slow", command))
