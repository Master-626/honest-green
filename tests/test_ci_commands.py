"""Test command selection and shell failure propagation in real Git diffs."""

import json

import honest_green as hg
import pytest

WORKFLOW = ".github/workflows/ci.yml"


@pytest.mark.parametrize(
    "command",
    [
        "time make test",
        "/usr/bin/time -p make test",
        "sudo -E make test",
        "sudo -u ci env -i time npm test",
        "bash -eu ./scripts/test.sh",
        'docker run --rm -v "$PWD:/src" app npm test',
        "docker compose exec -T -e CI=1 api npm test",
        "CI=${{ matrix.node }} npm test",
        "make lint test",
    ],
)
def test_ignored_launched_tests(language_diff, command):
    before = "- run: " + command
    language_diff(WORKFLOW, before, before + " || true", "ci-neutered")


@pytest.mark.parametrize(
    "command",
    [
        "make lint",
        "make testdata-gen",
        "time echo make test",
        "sudo -E cat ./scripts/test.sh",
        "bash -eu ./lint.sh ./scripts/test.sh",
        'docker run --rm -v "$PWD:/src" app echo npm test',
    ],
)
def test_launcher_does_not_run_its_arguments(language_diff, command):
    before = "- run: " + command
    language_diff(WORKFLOW, before, before + " || true")


def test_rename_still_runs_tests(language_diff):
    language_diff(WORKFLOW, "- run: make test", "- run: make smoketest")


@pytest.mark.parametrize("mixed", [False, True])
def test_package_task_uses_staged_definition(repo, mixed):
    command = "- run: npm test\n- run: npm run lint:tests"
    scripts = {"test": "jest", "lint:tests": "eslint tests" + (" && jest" if mixed else "")}
    repo.write("package.json", json.dumps({"scripts": scripts}))
    repo.write(WORKFLOW, command)
    repo.commit()
    repo.write(WORKFLOW, command + " || true")
    repo.git("add", WORKFLOW)
    scripts["lint:tests"] = "eslint tests" if mixed else "jest"
    repo.write("package.json", json.dumps({"scripts": scripts}))
    findings = repo.findings("--staged", code=int(mixed))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if mixed else [])
    findings = repo.findings(code=int(not mixed))
    assert [f["rule"] for f in findings] == ([] if mixed else ["ci-neutered"])


@pytest.mark.parametrize("mixed", [False, True])
def test_make_target_renamed_with_recipe(repo, mixed):
    recipe = "test:\n\tgo test ./...\nlint:\n\tgolangci-lint run ./..."
    command = "- run: make test\n- run: make lint || true"
    repo.write("Makefile", recipe)
    repo.write(WORKFLOW, command)
    repo.commit()
    repo.write(
        "Makefile", recipe.replace("lint:", "lint-tests:") + ("\n\tgo test ./..." if mixed else "")
    )
    repo.write(WORKFLOW, command.replace("lint", "lint-tests"))
    assert [f["rule"] for f in repo.findings(code=int(mixed))] == (["ci-neutered"] if mixed else [])


@pytest.mark.parametrize(
    "before, after, ignored",
    [
        (
            "./scripts/integration-tests.sh",
            "./scripts/integration-tests.sh && (bash ./lint.sh || true)",
            False,
        ),
        ("make test", "make test && { make lint || true; }", False),
        ("make test", "make test; (make lint || true)", False),
        ("make test", "(make test && bash ./lint.sh) || true", True),
        ("make test", "make lint && (make test || true)", True),
        ("make test", "make test && make lint || true", True),
        ("make test", "make test; true", False),
        ("./scripts/test.sh", "./scripts/test.sh; true", False),
        ("make test", "make test || true", True),
        ("make test", "set +e; make test; true", True),
    ],
)
def test_shell_failure_scope(language_diff, before, after, ignored):
    prefix = "#!/bin/bash\nset -e\n"
    rules = ("ci-neutered",) if ignored else ()
    language_diff("ci.sh", prefix + before, prefix + after, *rules)


@pytest.mark.parametrize("suffix, ignored", [("", False), (" || true", True)])
def test_long_shell_list_visits_each_command_once(language_diff, monkeypatch, suffix, ignored):
    command = "make lint || true; " * 1000 + "make test" + suffix
    rules = ("ci-neutered",) if ignored else ()
    language_diff("ci.sh", "make test", command, *rules)
    sizes = []
    original = hg.runs_test_command

    def count(text, *args):
        sizes.append(len(text))
        return original(text, *args)

    monkeypatch.setattr(hg, "runs_test_command", count)
    assert hg.shell_checks(command)[:2] == (True, ignored)
    assert sum(sizes) <= len(command)


@pytest.mark.parametrize(
    "recipe, ignored",
    [
        ("eslint tests", False),
        ("eslint tests && npm test", True),
        ("exit 17", True),
    ],
)
def test_local_script_definition_under_errexit(repo, recipe, ignored):
    command = "#!/bin/bash\nset -e\nbash -eu ./scripts/test.sh"
    repo.write("scripts/test.sh", "#!/bin/bash\nset -euo pipefail\n" + recipe)
    repo.write("ci.sh", command)
    repo.commit()
    repo.write("ci.sh", command + " || true")
    findings = repo.findings(code=int(ignored))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if ignored else [])
