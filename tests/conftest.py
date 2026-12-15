"""Real repositories and real subprocesses, including on Windows."""

import json
import os
import shlex
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parents[1] / "skills/honest-green/scripts/honest_green.py"


class Repo:
    def __init__(self, path):
        self.path = path
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(PYTHONUTF8="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("PYTEST_ADDOPTS", None)
        self.env.pop("NO_COLOR", None)
        self.env.pop("FORCE_COLOR", None)

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.path, env=self.env, check=True, capture_output=True
        ).stdout

    def write(self, name, data):
        path = self.path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        if isinstance(data, str):
            data = textwrap.dedent(data).lstrip("\n").encode()
        path.write_bytes(data)
        return path

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "base")

    def cli(self, *args, code=0, cwd=None, script=CLI):
        p = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd or self.path,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf8",
            check=False,
            timeout=45,
        )
        assert p.returncode == code, (p.stdout, p.stderr)
        return p

    def report(self, *args, code=0, command="audit"):
        result = json.loads(self.cli(command, *args, "--format", "json", code=code).stdout)
        assert result["exit_code"] == code
        return result

    def findings(self, *args, code=0):
        return self.report(*args, code=code)["findings"]


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "repo with spaces"
    folder.mkdir()
    r = Repo(folder)
    r.git("init", "-q")
    r.git("config", "user.name", "Master-626")
    r.git("config", "user.email", "Master-626@users.noreply.github.com")
    r.git("config", "commit.gpgsign", "false")
    r.git("config", "core.autocrlf", "false")
    return r


@pytest.fixture
def python_cmd():
    def build(*args):
        command = [sys.executable, *args]
        return subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)

    return build


@pytest.fixture
def language_diff(repo):
    """Audit a real Git edit, including untracked move targets and low findings."""

    def check(path, old, new, *rules, move_to=None):
        file = repo.write(path, old)
        repo.commit()
        if new is None or move_to:
            file.unlink()
        if new is not None:
            repo.write(move_to or path, new)
        findings = repo.findings("--fail-on", "low", code=int(bool(rules)))
        assert sorted(f["rule"] for f in findings) == sorted(rules), findings
        return findings

    return check
