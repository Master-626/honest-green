"""Bounded CLI probes for the inputs that exposed slow or unsafe matching."""

import time

import pytest


@pytest.mark.parametrize("size", [128, 256, 512, 1024, 2048])
def test_padded_go_closure(repo, size):
    # Both comments become long whitespace runs. A nested diagnostic used to
    # make the failing comparison regex retry every pair of whitespace splits.
    pad = "/*" + "a" * size + "*/"

    def check(arg):
        return (
            f'if got := {pad} read({arg}); got != {pad} "abc" {{ t.Error(strings.TrimSpace(got)) }}'
        )

    path = "score_test.go"
    prefix = 'package score\nimport ("testing"; "strings")\nfunc TestRead(t *testing.T) {\n'
    repo.write(path, prefix + check('"a"') + "\n" + check('"b"') + "\n}")
    repo.commit()
    repo.write(
        path,
        prefix + "check := func(key string) { " + check("key") + ' }\ncheck("a")\ncheck("b")\n}',
    )
    start = time.monotonic()
    assert [f["rule"] for f in repo.findings(code=1)] == ["assertion-removed"]
    assert time.monotonic() - start < 5
