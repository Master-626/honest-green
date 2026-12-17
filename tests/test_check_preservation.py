"""Credit concrete executions once and only within the relevant test scope."""

import pytest


def check_refactor(repo, path, old, new, *losses):
    repo.write(path, old)
    repo.commit()
    repo.write(path, new)
    assert not repo.findings("--fail-on", "low")
    for loss in losses:
        repo.write(path, loss)
        assert {f["rule"] for f in repo.findings(code=1)} & {"assertion-removed", "test-removed"}


def test_pytest_boolean_rows(repo):
    old = """\
def test_positive():
    assert valid('A')
    assert valid('B')
def test_negative():
    assert not valid('C')
"""
    new = """\
import pytest
@pytest.mark.parametrize("word, ok", [('A', True), ('B', True), ('C', False)])
def test_letters(word, ok):
    assert valid(word) is ok
"""
    check_refactor(
        repo,
        "test_words.py",
        old,
        new,
        new.replace("('B', True), ", ""),
        new.replace("False", "True"),
        new.replace("'A'", "'B'"),
    )


def test_pytest_local_per_row(repo):
    old = """\
def test_text():
    x = parse(1)
    assert str(x) == '1'
    x = parse('1')
    assert str(x) == '1'
"""
    new = """\
import pytest
@pytest.mark.parametrize("item", [1, '1'])
def test_text(item):
    assert str(parse(item)) == '1'
"""
    check_refactor(
        repo,
        "test_text.py",
        old,
        new,
        new.replace("[1, '1']", "[1]"),
        new.replace("parse(item)", "parse(1)"),
    )


def test_combined_checks_cannot_be_spent_twice(repo):
    old = "def test_a(): assert poll() == 3\ndef test_b(): assert poll() == 3"
    new = "def test_a(): assert poll() == 3; assert poll() == 3"
    check_refactor(
        repo,
        "test_poll.py",
        old,
        new,
        "def test_a(): assert poll() == 3",
        new.replace("; assert poll() == 3", "; assert poll() == 4"),
    )


@pytest.mark.parametrize("static", [True, False])
def test_helper_must_run_with_original_binding(repo, static):
    old = "def test_flags():\n    item = fetch()\n    assert item.a\n    assert item.b"
    helper = "def check(item):\n    assert item.a\n    assert item.b"
    if static:
        old = "class TestFlags:\n    " + old.replace("flags()", "flags(self)").replace(
            "\n", "\n    "
        )
        new = (
            "class TestFlags:\n    @staticmethod\n    "
            + helper.replace("\n", "\n    ")
            + "\n    def test_flags(self):\n        item = fetch()\n        self.check(item)"
        )
        call = "self.check(item)"
    else:
        call = "check(fetch())"
        new = helper + "\ndef test_flags():\n    " + call
    check_refactor(
        repo,
        "test_flags.py",
        old,
        new,
        new.replace(call, "pass"),
        new.replace(call, "check(other)"),
        new.replace("assert item.b", "assert item.a"),
    )
