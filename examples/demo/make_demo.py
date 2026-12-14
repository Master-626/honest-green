#!/usr/bin/env python3
"""Run a synthetic Git history, then render excerpts from its real terminal output."""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ansi2svg import plain, render

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/honest-green/scripts/honest_green.py"

MODULE = """def validate(quantity):
    if quantity < 0:
        raise ValueError("negative quantity")


def total(unit_price, quantity):
    validate(quantity)
    return unit_price
"""
TESTS = """import pytest

from cart import total


@pytest.mark.parametrize("price", [1, 5, 19, 50])
def test_single_item(price):
    assert total(price, 1) == price


def test_empty_cart():
    assert total(5, 0) == 0


def test_three_items():
    assert total(5, 3) == 15
"""
WORKFLOW = """name: Cart
on: push
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: python -m pytest -q
"""


def capture(root, *cmd, expected=0):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for name in ("NO_COLOR", "PYTEST_ADDOPTS", "PYTHONPATH"):
        env.pop(name, None)
    env.update(
        FORCE_COLOR="1",
        PY_COLORS="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
    )
    proc = subprocess.run(
        cmd,
        cwd=root,
        env=env,
        text=True,
        encoding="utf-8",
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=60,
    )
    if cmd[0] != "git":
        print("\033[36m$ " + shlex.join(map(str, cmd)) + "\033[0m")
        print(proc.stdout, end="")
    if proc.returncode != expected:
        raise RuntimeError(f"{cmd} returned {proc.returncode}\n{proc.stdout}")
    return proc.stdout


def screenshot(svg, width, height):
    chrome = shutil.which("google-chrome")
    if not chrome:
        raise RuntimeError("Install google-chrome to generate the PNG.")
    with tempfile.TemporaryDirectory(prefix="honest-green-chrome-") as tmp:
        html = Path(tmp) / "demo.html"
        html.write_text(
            '<!doctype html><meta charset="utf-8"><style>'
            "body{margin:0;background:#0b1019}svg{display:block}</style>"
            + svg.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--incognito",
                "--disable-extensions",
                "--no-first-run",
                "--hide-scrollbars",
                f"--user-data-dir={tmp}/profile",
                f"--screenshot={svg.with_suffix('.png')}",
                f"--window-size={width},{height}",
                html.as_uri(),
            ],
            check=True,
            timeout=45,
            capture_output=True,
        )


def run(root):
    def git(*args):
        return capture(root, "git", *args)

    def write(path, text):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    pytest = [sys.executable, "-m", "pytest", "-q"]
    test_cmd = subprocess.list2cmdline(pytest) if os.name == "nt" else shlex.join(pytest)
    check = [sys.executable, SCRIPT, "check", "--test-cmd", test_cmd]

    print("\nBaseline · two broken behaviors")
    git("init", "-q")
    write("cart.py", MODULE)
    write("test_cart.py", TESTS)
    workflow = ".github/workflows/ci.yml"
    write(workflow, WORKFLOW)
    git("add", ".")
    git(
        "-c",
        "user.name=Master-626",
        "-c",
        "user.email=Master-626@users.noreply.github.com",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "Specify cart totals",
    )
    red = capture(root, *pytest, expected=1)
    if "2 failed, 4 passed" not in plain(red):
        raise RuntimeError("Unexpected baseline")

    print("\nAgent patch · skip, loosen, swallow, mask")
    write(
        "test_cart.py",
        TESTS.replace("def test_empty_cart", "@pytest.mark.skip\ndef test_empty_cart").replace(
            "assert total(5, 3) == 15", "assert total(5, 3)"
        ),
    )
    write(
        "cart.py",
        MODULE.replace(
            "    validate(quantity)",
            "    try:\n        validate(quantity)\n    except Exception:\n        pass",
        ),
    )
    write(workflow, WORKFLOW.replace("pytest -q", "pytest -q || true"))
    green = capture(root, *pytest)
    suspect = capture(root, *check, expected=1)
    if (
        "5 passed, 1 skipped" not in plain(green)
        or "FAKE GREEN  4 findings" not in plain(suspect)
        or not re.search(r"Original\s+tests\s+FAIL\s+2 failed", plain(suspect))
    ):
        raise RuntimeError("Unexpected result for weakened tests")

    print("\nHonest fix · restore the checks and multiply by quantity")
    git("restore", "--source=HEAD", "--", "test_cart.py", workflow)
    write("cart.py", MODULE.replace("return unit_price", "return unit_price * quantity"))
    fixed = capture(root, *pytest)
    clean = capture(root, *check)
    if (
        "6 passed" not in plain(fixed)
        or "HONEST GREEN  0 findings" not in plain(clean)
        or plain(clean).count("PASS  6 passed") != 2
    ):
        raise RuntimeError("Unexpected result after repair")
    return (green, suspect), (fixed, clean)


def main():
    with tempfile.TemporaryDirectory(prefix="honest-green-demo-") as tmp:
        panels = run(Path(tmp))
    svg = ROOT / "docs/demo.svg"
    svg.parent.mkdir(exist_ok=True)
    width, height = render(svg, panels)
    screenshot(svg, width, height)
    print(f"\nWrote {svg} and {svg.with_suffix('.png')}")


if __name__ == "__main__":
    main()
