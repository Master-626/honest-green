"""Small counterexamples from the historical and mutation benchmarks."""

import pytest


@pytest.mark.parametrize("predicate", ["bytes.Equal", "reflect.DeepEqual", "slices.Equal"])
def test_go_equality_predicate_keeps_failure_check(repo, predicate):
    start = "func TestData(t *testing.T) {\n"
    failure = ' { t.Fatal("wrong data") }\n'
    args = "buf.Bytes(), append(prefix, data...)"
    path = "buffer_test.go"
    repo.write(path, start + f"if bytes.Compare({args}) != 0" + failure + "}")
    repo.commit()
    check = f"if !{predicate}({args})"
    repo.write(path, start + check + failure + "}")
    assert not repo.findings()
    repo.commit()
    repo.write(path, start + check + ' { t.Log("different") }\n}')
    (finding,) = repo.findings(code=1)
    assert (finding["rule"], finding["line"]) == ("assertion-removed", 2)
