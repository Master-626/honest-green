"""Exercise the distributed skill and composite Action in disposable repositories."""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

from conftest import CLI

ROOT = CLI.parents[3]
PYTHON = Path(sys.executable).as_posix()


def bash():
    if os.name == "nt":
        git_bash = Path(shutil.which("git")).parents[1] / "bin/bash.exe"
        if git_bash.exists():
            return str(git_bash)
    return "bash"


def test_skill_commands_resolve_from_loaded_file(repo, tmp_path):
    folder = tmp_path / "alternate install/.claude/skills/honest-green"
    shutil.copytree(CLI.parents[1], folder)
    skill = folder / "SKILL.md"
    commands = skill.read_text(encoding="utf8").split("```sh\n", 1)[1].split("```", 1)[0]
    # The Windows Python installation may only expose python.exe.
    script = 'python3() { "$TEST_PYTHON" "$@"; }\n' + commands
    result = subprocess.run(
        [bash(), "-ec", script],
        cwd=repo.path,
        env={**repo.env, "SKILL_FILE": skill.as_posix(), "TEST_PYTHON": PYTHON},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.count("HONEST GREEN") == 2


def run_action(repo, base, stubs):
    action = (ROOT / "action.yml").read_text(encoding="utf8")
    command = textwrap.dedent(action.split("      run: |\n", 1)[1])
    summary = repo.path.parent / "summary.md"
    result = subprocess.run(
        [bash(), "-eo", "pipefail", "-c", stubs + "\n" + command],
        cwd=repo.path,
        env={
            **repo.env,
            "HG_BASE": base,
            "HG_CMD": "",
            "HG_LEVEL": "high",
            "TEST_PYTHON": PYTHON,
            "GITHUB_STEP_SUMMARY": summary.as_posix(),
            "GITHUB_ACTION_PATH": ROOT.as_posix(),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    return result, summary.read_text(encoding="utf8")


def test_action_checks_push_diff_with_working_interpreter(repo):
    repo.write("test_calc.py", "def test_calc(): assert calc(3) == 6")
    repo.commit()
    before = repo.git("rev-parse", "HEAD").decode().strip()
    repo.write("test_calc.py", "def test_calc(): assert calc(3)")
    repo.commit()
    result, summary = run_action(
        repo,
        before,
        """
        python() { return 9009; }
        python3() { echo 0; }
        py() { "$TEST_PYTHON" "$@"; }
        """,
    )
    assert result.returncode == 1, result.stderr
    assert "assertion-weakened" in summary
    action = (ROOT / "action.yml").read_text(encoding="utf8")
    assert "github.event.pull_request.base.sha" in action and "github.event.before" in action


def test_action_first_push_uses_empty_base(repo):
    repo.write("test_calc.py", "@pytest.mark.skip\ndef test_calc(): pass")
    repo.commit()
    result, summary = run_action(repo, "0" * 40, 'python3() { "$TEST_PYTHON" "$@"; }')
    assert result.returncode == 1, result.stderr
    assert "test-skipped" in summary


def test_action_missing_interpreter_fails_clearly(repo):
    result, summary = run_action(
        repo,
        "HEAD",
        "python3() { return 1; }; python() { return 1; }; py() { return 1; }",
    )
    assert result.returncode == 2
    assert "Python 3.9" in summary
