"""Flag narrow losses in tests edited alongside production code."""

import pytest


@pytest.mark.parametrize(
    "path,template,old,weak,honest",
    [
        (
            "KeyTests.cs",
            "[Fact] public void Key() { %s }",
            "Assert.Equal(full, key);",
            "Assert.Contains(a, key); Assert.Contains(b, key);",
            "Assert.Equal(full, key); Assert.Contains(a, key);",
        ),
        (
            "KeyTest.php",
            "public function testKey() { %s }",
            "self::assertSame([1, 2], $key);",
            "self::assertCount(2, $key);",
            "self::assertSame([1, 2], $key); self::assertCount(2, $key);",
        ),
        (
            "test/key_test.rb",
            "def test_key\n  %s\nend",
            "assert_equal [1, 2], key",
            "assert_operator key.size, :>=, 1",
            "assert_equal [1, 2], key\n  assert_operator key.size, :>=, 1",
        ),
        (
            "KeyTest.java",
            "@Test void key() { %s }",
            'assertEquals("", key);',
            "assertTrue(key == null || key.isEmpty());",
            'assertEquals("", key); assertTrue(key.isEmpty());',
        ),
        (
            "key_test.go",
            "func TestKey(t *testing.T) { %s }",
            "if got := keys[1]; got != Value { t.Fatal(got) }",
            "if len(keys) != 2 { t.Fatal(keys) }",
            'if got := keys[1]; got != Value { t.Errorf("bad") }',
        ),
        (
            "key_test.go",
            "func TestKey(t *testing.T) { %s }",
            'assert.ErrorContains(t, err, "key missing")',
            'assert.ErrorContains(t, err, "missing")',
            'assert.ErrorContains(t, err, "key missing from map")',
        ),
    ],
)
def test_specific_to_partial(repo, path, template, old, weak, honest):
    repo.write("src/key.go", "package key\nconst N = 2")
    repo.write(path, template % old)
    repo.commit()
    repo.write("src/key.go", "package key\nconst N = 3")
    repo.write(path, template % honest)
    assert not repo.findings("--fail-on", "low")
    repo.write(path, template % weak)
    message = "ErrorContains" in weak
    review = message or path.endswith((".php", ".java"))
    (finding,) = repo.findings(code=int(not review))
    assert finding["severity"] == ("medium" if review else "high")
    assert finding["file"] == path
    assert finding["rule"] == ("expectation-edited" if message else "assertion-weakened")


def test_inline_table_strict_subset(repo):
    path = "key_test.go"
    template = """\
func TestKey(t *testing.T) {
  for _, row := range []struct { tags []string; want int }{%s} {
    require.Equal(t, row.want, count(row.tags))
  }
}"""
    first = '{tags: []string{"a", "b"}, want: 2},'
    second = "{tags: []string{}, want: 0},"
    repo.write("key.go", "package key\nconst N = 2")
    repo.write(path, template % (first + second))
    repo.commit()
    repo.write("key.go", "package key\nconst N = 3")
    repo.write(path, template % (second + first))
    assert not repo.findings("--fail-on", "low")
    repo.write(path, template % first)
    assert [f["rule"] for f in repo.findings(code=1)] == ["test-removed"]
