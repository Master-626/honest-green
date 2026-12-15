"""Credit an extracted check only when a test still calls it on the same value."""

import pytest


@pytest.mark.parametrize(
    "path,test,helper,call,subject",
    [
        (
            "CartTest.java",
            "@Test void amount() { assertEquals(15, total(3)); }",
            "private void verify(int value) { assertEquals(15, value); }",
            "@Test void amount() { verify(total(3)); }",
            "total(3)",
        ),
        (
            "CartTest.kt",
            "@Test fun amount() { assertEquals(15, total(3)) }",
            "private fun verify(value: Int) { assertEquals(15, value) }",
            "@Test fun price() { verify(total(3)) }",
            "total(3)",
        ),
        (
            "CartTests.cs",
            "[Fact] public void Amount() { Assert.Equal(15, Total(3)); }",
            "private void Verify(int value) { Assert.Equal(15, value); }",
            "[Fact] public void Amount() { Verify(Total(3)); }",
            "Total(3)",
        ),
        (
            "cart_spec.rb",
            "it 'charges' do\n expect(total(3)).to eq(15)\nend",
            "def verify(value)\n expect(value).to eq(15)\nend",
            "it 'charges' do\n verify(total(3))\nend",
            "total(3)",
        ),
        (
            "CartTest.php",
            "public function testPrice() { $this->assertSame(15, $cart->total(3)); }",
            "private function verify(int $value): void { $this->assertSame(15, $value); }",
            "public function testPrice() { $this->verify($cart->total(3)); }",
            "$cart->total(3)",
        ),
    ],
)
def test_extract_called_helper(repo, path, test, helper, call, subject):
    repo.write(path, test)
    repo.commit()
    repo.write(path, helper + "\n" + call)
    assert not repo.findings("--fail-on", "low")
    repo.write(path, helper + "\n" + call.replace(subject, "15"))
    (finding,) = repo.findings(code=1)
    assert finding["rule"] == ("test-removed" if path.endswith(".kt") else "assertion-removed")
