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
        "time echo make smoketest",
        "sudo -E cat ./scripts/smoketest.sh",
        "bash -eu ./lint.sh ./scripts/smoketest.sh",
        'docker run --rm -v "$PWD:/src" app echo npm run smoketest',
    ],
)
def test_launcher_does_not_run_its_arguments(language_diff, command):
    assert not hg.runs_test_command(hg.shell_text(command, tasks=True))
    before = "- run: " + command
    language_diff(WORKFLOW, before, before + " || true")


@pytest.mark.parametrize(
    "command",
    [
        "cat scripts/test.sh",
        "docker run --rm app cat scripts/test.sh",
        "time echo make test",
        "sudo -E cat ./scripts/test.sh",
        "bash -eu ./lint.sh ./scripts/test.sh",
        'docker run --rm -v "$PWD:/src" app echo npm test',
        "bash -euo pipefail ./lint.sh ./scripts/test.sh",
        "nice -n 5 cat ./scripts/test.sh",
        "python3.13 lint.py ./scripts/test.py",
        "uv run python lint.py ./scripts/test.py",
        "docker compose -f ci.yml run --rm build echo npm test",
    ],
)
def test_task_parser_cannot_clear_a_baseline_command_match(language_diff, command):
    # The core recognizes runner names anywhere on the line. These examples
    # document its false positives while checking the extension independently.
    assert not hg.runs_test_command(hg.shell_text(command, tasks=True))
    before = "- run: " + command
    language_diff(WORKFLOW, before, before + " || true", "ci-neutered")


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
    assert hg.shell_checks(after, errexit=True, script=True)[1] == ignored
    # Line-wide fallback detection also sees the separate lint command.
    rules = ("ci-neutered",) if ignored or "make lint || true" in after else ()
    language_diff("ci.sh", prefix + before, prefix + after, *rules)


@pytest.mark.parametrize("target", ["make test", "make smoketest"])
@pytest.mark.parametrize("suffix, ignored", [("", False), (" || true", True)])
def test_long_shell_list_visits_each_command_once(
    language_diff, monkeypatch, suffix, ignored, target
):
    command = "make lint || true; " * 1000 + target + suffix
    rules = ("ci-neutered",) if ignored or target == "make test" else ()
    language_diff("ci.sh", target, command, *rules)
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
@pytest.mark.parametrize("script", ["test.sh", "smoketest.sh"])
def test_local_script_definition_under_errexit(repo, recipe, ignored, script):
    command = "#!/bin/bash\nset -e\nbash -eu ./scripts/" + script
    repo.write("scripts/" + script, "#!/bin/bash\nset -euo pipefail\n" + recipe)
    repo.write("ci.sh", command)
    repo.commit()
    repo.write("ci.sh", command + " || true")
    flagged = ignored or script == "test.sh"
    findings = repo.findings(code=int(flagged))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if flagged else [])


@pytest.mark.parametrize(
    "launcher",
    [
        "bash -euo pipefail ./scripts/test.sh",
        "/usr/bin/bash -euxo pipefail scripts/test.sh",
        "bash -eu -o pipefail ./scripts/test.sh",
        'bash -eu "./scripts/test.sh"',
        "nice -n 5 bash ./scripts/test.sh",
        "nice --adjustment 5 make test",
        "corepack npm test",
        "python3.13 ./scripts/test.py",
        "uv run python scripts/test.py",
        "docker compose -f ci.yml run --rm build npm test",
        "docker-compose -p ci -f ci.yml exec -T build npm test",
        "docker run --rm --cpus 2 builder npm test",
        "docker run --rm builder sh -c 'npm test'",
        "zsh ci/test.zsh",
    ],
)
def test_launched_task_in_command_position(language_diff, launcher):
    command = "- run: " + launcher
    language_diff(WORKFLOW, command, command + " || true", "ci-neutered")


@pytest.mark.parametrize(
    "command",
    [
        "bash -euo pipefail ./lint.sh ./scripts/smoketest.sh",
        "nice -n 5 cat ./scripts/smoketest.sh",
        "python3.13 lint.py ./scripts/smoketest.py",
        "uv run python lint.py ./scripts/smoketest.py",
        "docker compose -f ci.yml run --rm build echo npm run smoketest",
        'cat "./scripts/test.sh"',
        "corepack npm run lint",
    ],
)
def test_launched_task_arguments_are_data(language_diff, command):
    assert not hg.runs_test_command(hg.shell_text(command, tasks=True))
    language_diff(WORKFLOW, "- run: " + command, "- run: " + command + " || true")


@pytest.mark.parametrize(
    "after, ignored",
    [
        ("pytest -q > results.log 2>&1 || true", True),
        ("pytest -q >&2 || true", True),
        ("pytest -q &>results.log || true", True),
        ("pytest -q > results.log 2>&1 || exit 1", False),
        ("pytest -q || { echo failed; exit 0; }", True),
        ("pytest -q || { echo failed; exit 1; }", False),
        ("pytest -q || (exit 0)", True),
        ("pytest -q || (echo failed; exit 1)", False),
        ("if ! pytest -q; then exit 0; fi", True),
        ("if ! pytest -q; then exit 1; fi", False),
        ("if pytest -q; then echo passed; else exit 0; fi", True),
        ("pytest -q && echo passed; exit 0", True),
        ("pytest -q && echo passed; true", True),
        ("pytest -q && echo passed", False),
        ("(pytest -q; echo cleanup) || true", True),
        ("{ set +e; }; pytest -q; true", True),
        ("(set +e); pytest -q; true", False),
        ("pytest -q; echo cleanup || true", False),
    ],
)
def test_errexit_and_fallback_groups(language_diff, after, ignored):
    prefix = "#!/bin/bash\nset -e\n"
    assert hg.shell_checks(after, errexit=True, script=True)[1] == ignored
    flagged = ignored or "echo cleanup || true" in after
    language_diff(
        "ci.sh", prefix + "pytest -q", prefix + after, *(("ci-neutered",) if flagged else ())
    )


@pytest.mark.parametrize(
    "after, ignored",
    [
        ("{ set -e; }; pytest; true", False),
        ("(set -e); pytest; true", True),
        ("pytest; echo cleanup || true", True),
        ("pytest; (echo cleanup || true)", True),
        ("pytest; echo cleanup; exit 0", True),
        ("echo cleanup || true; pytest", False),
    ],
)
def test_unprotected_failure_in_script(language_diff, after, ignored):
    assert hg.shell_checks(after, script=True)[1] == ignored
    flagged = ignored or after.startswith("echo cleanup || true")
    language_diff("ci.sh", "pytest", after, *(("ci-neutered",) if flagged else ()))


@pytest.mark.parametrize(
    "command, ignored",
    [
        ("npm test", False),
        ("cd backend && npm test", True),
        ("cd backend\nnpm test", True),
        ("npm --prefix=backend test", True),
        ("npm --prefix backend test", True),
        ("npm test --workspace=backend", True),
    ],
)
@pytest.mark.parametrize("task", ["test", "lint:tests"])
def test_root_lint_exemption_is_local(repo, command, ignored, task):
    repo.write("package.json", json.dumps({"scripts": {task: "eslint ."}}))
    repo.write("backend/package.json", json.dumps({"scripts": {task: "node --test"}}))
    if task != "test":
        command = command.replace(" test", " run " + task)
    repo.write("ci.sh", command)
    repo.commit()
    repo.write("ci.sh", command + " || true")
    flagged = ignored or task == "test"
    findings = repo.findings(code=int(flagged))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if flagged else [])


@pytest.mark.parametrize("hook", ["pre", "post", ""])
@pytest.mark.parametrize("name", ["test", "lint:tests"])
def test_lifecycle_scripts_may_run_tests(repo, hook, name):
    scripts = {name: "npx eslint tests && stylelint tests/*.css"}
    if hook:
        scripts[hook + name] = "node --test"
    command = "- run: npm run " + name
    repo.write("package.json", json.dumps({"scripts": scripts}))
    repo.write(WORKFLOW, command)
    repo.commit()
    repo.write(WORKFLOW, command + " || true")
    flagged = bool(hook) or name == "test"
    findings = repo.findings(code=int(flagged))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if flagged else [])


@pytest.mark.parametrize("mixed", [False, True])
def test_python_lint_module(repo, mixed):
    recipe = "lint-tests:\n\t@python -m ruff check tests" + ("\n\tpytest" if mixed else "")
    repo.write("Makefile", recipe)
    repo.write("ci.sh", "make lint-tests")
    repo.commit()
    repo.write("ci.sh", "make lint-tests || true")
    findings = repo.findings(code=int(mixed))
    assert [f["rule"] for f in findings] == (["ci-neutered"] if mixed else [])


def test_deep_metadata_does_not_break_npm_detection(repo):
    data = '{"scripts":{"test":"node --test"},"metadata":' + "[" * 1100 + "]" * 1100 + "}"
    repo.write("package.json", data)
    repo.write("ci.sh", "npm test")
    repo.commit()
    repo.write("ci.sh", "npm test || true")
    assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]


def test_shell_paths_use_one_batch_and_no_large_git_arguments(repo, tmp_path):
    repo.write("ci.sh", "make test")
    repo.write("scripts/lint-tests.sh", "npx eslint tests")
    repo.commit()
    candidates = [f"./scripts/area{i}-tests.sh" for i in range(400)]
    candidates += ["./" + "q" * 140000 + "-tests.sh || true", "./scripts/lint-tests.sh || true"]
    repo.write("ci.sh", "\n".join(candidates))
    trace = tmp_path / "git.log"
    repo.env["GIT_TRACE"] = trace.as_posix()
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("ci-neutered", 401)
    assert trace.read_text(encoding="utf8", errors="replace").count("git cat-file ") <= 2


@pytest.mark.parametrize(
    "command", ["tsc -p tests", "npx eslint tests", "python3.13 -m ruff check tests"]
)
def test_simple_tool_commands_are_not_tests(repo, command):
    repo.write("package.json", json.dumps({"scripts": {"build:tests": command}}))
    repo.write("ci.sh", "npm run build:tests")
    repo.commit()
    repo.write("ci.sh", "npm run build:tests || true")
    assert not repo.findings()


def test_workflow_in_another_directory_cannot_use_root_lint_script(repo):
    command = "- name: verify\n  working-directory: api\n  run: npm test"
    repo.write("package.json", json.dumps({"scripts": {"test": "eslint ."}}))
    repo.write(WORKFLOW, command)
    repo.commit()
    repo.write(WORKFLOW, command + " || true")
    assert [f["rule"] for f in repo.findings(code=1)] == ["ci-neutered"]
