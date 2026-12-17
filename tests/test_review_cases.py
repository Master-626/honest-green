"""Independent reviews, including complete staged and unstaged file trees.

Expected findings are multisets. Keep every original removal on ambiguous
refactors, even where one remaining high would already block the change.
"""

import json
from pathlib import Path

import pytest


def review_edits():
    for file in sorted(Path(__file__).with_name("review").glob("*.json")):
        for name, edit in json.loads(file.read_text(encoding="utf-8")).items():
            yield pytest.param(edit, id=name)


@pytest.mark.parametrize("edit", list(review_edits()))
def test_review_edit(repo, edit):
    for name, content in edit["before"].items():
        repo.write(name, content.encode())
    repo.commit()
    for name in edit["before"].keys() - edit["after"].keys():
        (repo.path / name).unlink()
    for name, content in edit["after"].items():
        repo.write(name, content.encode())
    args = []
    if edit["staged"]:
        repo.git("add", "-A")
        args = ["--staged", "--base", "HEAD"]
    expected = sorted(edit["expected"])
    blocked = any(item.startswith("high:") for item in expected)
    findings = repo.findings(*args, code=int(blocked))
    assert not any(f["suppressed"] for f in findings)
    assert sorted(f"{f['severity']}:{f['rule']}" for f in findings) == expected
    if "locations" in edit:
        assert [[f["file"], f["line"], f["message"]] for f in findings] == edit["locations"]
