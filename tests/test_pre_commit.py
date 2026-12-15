"""Exercise the published hook entries and, when available, pre-commit itself."""

import shlex
import shutil
import subprocess

import pytest
from conftest import CLI

ROOT = CLI.parents[3]


def hooks():
    # The manifest uses one flat mapping per hook. Keep YAML out of the test dependencies.
    manifest = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf8")
    result = {}
    for block in manifest.split("- id: ")[1:]:
        name, *lines = block.splitlines()
        result[name] = dict(line.strip().split(": ", 1) for line in lines if line.strip())
    return result


def test_pre_commit_manifest():
    manifest = hooks()
    for name, entry, stage in [
        ("honest-green", "honest-green audit --staged", "pre-commit"),
        ("honest-green-replay", "honest-green replay --base @{upstream}", "pre-push"),
    ]:
        hook = manifest[name]
        assert hook["entry"] == entry
        assert hook["stages"] == f"[{stage}]"
        assert hook["language"] == "python"
        assert hook["pass_filenames"] == "false"
        assert hook["always_run"] == "true"


def test_replay_hook_without_upstream_needs_explicit_base(repo, python_cmd):
    args = shlex.split(hooks()["honest-green-replay"]["entry"])[1:]
    args.extend(["--test-cmd", python_cmd("test_value.py")])
    repo.write("value.py", "value = 42\n")
    repo.write("test_value.py", "from value import value\nassert value == 42\n")
    repo.commit()
    repo.write("value.py", "value = 12\n")
    repo.write("test_value.py", "from value import value\nassert value == 12\n")
    repo.commit()
    assert "Cannot resolve base" in repo.cli(*args, code=2).stderr
    assert "FAKE GREEN" in repo.cli(*args, "--base", "HEAD~1", code=1).stdout


def available_pre_commit():
    # An empty parameter set skips just the framework test on offline or source-only installs.
    if not (ROOT / ".git").exists():
        return []
    if shutil.which("pre-commit"):
        return [pytest.param(["pre-commit"], id="pre-commit")]
    if not shutil.which("uvx"):
        return []
    cmd = ["uvx", "--offline", "pre-commit"]
    probe = subprocess.run([*cmd, "--version"], check=False, capture_output=True, timeout=15)
    if probe.returncode == 0:
        return [pytest.param(cmd, id="uvx")]
    return []


@pytest.mark.parametrize("pre_commit", available_pre_commit())
def test_installed_pre_commit_hooks(repo, tmp_path, pre_commit):
    # Seed setuptools from virtualenv's bundled wheel so pip never needs a package index.
    repo.env.update(
        PRE_COMMIT_HOME=str(tmp_path / "hooks"),
        PIP_NO_INDEX="1",
        PIP_NO_BUILD_ISOLATION="0",
        VIRTUALENV_SETUPTOOLS="embed",
        VIRTUALENV_NO_PERIODIC_UPDATE="1",
    )
    repo.env.pop("SKIP", None)
    rev = repo.git("-C", str(ROOT), "rev-parse", "HEAD").decode().strip()
    repo.write(
        ".pre-commit-config.yaml",
        f"""
        repos:
          - repo: "{ROOT.as_posix()}"
            rev: "{rev}"
            hooks:
              - id: honest-green
              - id: honest-green-replay
                args: [--test-cmd, "python -m unittest discover"]
        """,
    )

    def run(*args, code=0):
        result = subprocess.run(
            [*pre_commit, *args],
            cwd=repo.path,
            env=repo.env,
            capture_output=True,
            check=False,
            timeout=60,
        )
        assert result.returncode == code, (result.stdout, result.stderr)
        return result.stdout

    def write_test(expected=8, decorator=""):
        return repo.write(
            "test_calc.py",
            f"""
            import unittest
            from calc import double

            class TestCalc(unittest.TestCase):
                {decorator}
                def test_double(self):
                    self.assertEqual(double(4), {expected})
            """,
        )

    def blocked(rule):
        repo.git("add", "-u")
        with pytest.raises(subprocess.CalledProcessError) as error:
            repo.git("commit", "-m", "Hide test")
        assert rule in error.value.stderr
        assert repo.git("rev-parse", "HEAD") == repo.git("rev-parse", "baseline")

    repo.write("calc.py", "def double(x): return x * 2\n")
    write_test()
    repo.commit()
    repo.git("branch", "baseline")
    repo.git("branch", "--set-upstream-to=baseline")
    run("install", "--hook-type", "pre-commit", "--hook-type", "pre-push")

    test = write_test(decorator='@unittest.skip("broken")')
    blocked(b"test-skipped")
    test.unlink()
    blocked(b"test-file-deleted")

    write_test()
    repo.write("calc.py", "def double(x): return x + x\n")
    repo.commit()
    replay = ("run", "honest-green-replay", "--hook-stage", "pre-push", "--verbose")
    assert b"HONEST GREEN" in run(*replay)

    write_test(expected=12)
    repo.write("calc.py", "def double(x): return x * 3\n")
    repo.commit()
    assert b"FAKE GREEN" in run(*replay, code=1)
