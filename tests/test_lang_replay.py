"""Run fake build tools in real snapshots. No language runtimes are required."""

import os
import shlex
import sys

import honest_green as hg
import pytest


@pytest.mark.parametrize(
    "path,code,source,manifest,command,summary",
    [
        (
            "src/test/java/CartTest.java",
            "src/main/java/Cart.java",
            "@Test void amount() { assertEquals(15, total()); }",
            "pom.xml",
            "mvn test",
            "[INFO] Tests run: 1, Failures: 0, Errors: 0, Skipped: 0",
        ),
        (
            "CartTest.kt",
            "Cart.kt",
            "@Test fun amount() = assertEquals(15, total())",
            "build.gradle.kts",
            "gradle test",
            "1 test completed",
        ),
        (
            "Cart.Tests/Price.cs",
            "Cart/Cart.cs",
            "[Fact] public void Amount() => Assert.Equal(15, Total());",
            "Cart.sln",
            "dotnet test",
            "Passed!  - Failed: 0, Passed: 1, Skipped: 0, Total: 1",
        ),
        (
            "spec/cart_spec.rb",
            "lib/cart.rb",
            "it('charges') { expect(total).to eq(15) }",
            "Gemfile",
            "bundle exec rspec",
            "1 example, 0 failures",
        ),
        (
            "test/cart_test.rb",
            "lib/cart.rb",
            "def test_amount\n assert_equal 15, total\nend",
            "Rakefile",
            "rake test",
            "1 runs, 1 assertions, 0 failures, 0 errors, 0 skips",
        ),
        (
            "CartTest.php",
            "src/Cart.php",
            "public function testPrice() { self::assertSame(15, total()); }",
            "phpunit.xml",
            "phpunit",
            "OK (1 test, 1 assertion)",
        ),
    ],
)
def test_detect_and_replay(repo, tmp_path, path, code, source, manifest, command, summary):
    repo.write(manifest, "Rake::TestTask.new" if manifest == "Rakefile" else "")
    repo.write(path, source)
    repo.write(code, "old implementation")
    repo.commit()
    repo.write(path, source.replace("15", "5"))
    repo.write(code, "new implementation")
    repo.write(
        "probe.py",
        f"""
        from pathlib import Path
        import sys
        assert sys.argv[1:] == {command.split()[1:]!r}
        assert Path({code!r}).read_text() == "new implementation"
        assert not Path("generated").exists()
        Path("generated").touch()
        if Path({path!r}).read_text() == {source!r}:
            raise SystemExit(4)
        print({summary!r})
        """,
    )
    tools = tmp_path / "tools"
    tools.mkdir()
    runner = command.split()[0]
    if os.name == "nt":
        (tools / (runner + ".cmd")).write_text(f'@"{sys.executable}" probe.py %*\n')
    else:
        program = tools / runner
        program.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} probe.py "$@"\n')
        program.chmod(0o755)
    repo.env["PATH"] = str(tools) + os.pathsep + repo.env["PATH"]
    report = repo.report("--test-cmd", "auto", command="check", code=1)
    runs = report["replay"]
    assert report["verdict"] == "FAKE GREEN"
    assert [f["rule"] for f in report["findings"]] == ["expectation-edited"]
    assert runs["current"]["summary"] == summary
    assert runs["auto_command"] == command
    assert runs["original"]["exit_code"] == 4
    assert runs["restored"] == [path]
    assert not (repo.path / "generated").exists()


@pytest.mark.parametrize(
    "files,command",
    [
        (["pom.xml", "mvnw", "mvnw.cmd"], ".\\mvnw.cmd test" if os.name == "nt" else "./mvnw test"),
        (
            ["build.gradle", "gradlew", "gradlew.bat"],
            ".\\gradlew.bat test" if os.name == "nt" else "./gradlew test",
        ),
        (["App.csproj"], "dotnet test"),
        ([".rspec"], "rspec"),
        (["phpunit.xml.dist", "vendor/bin/phpunit"], "vendor/bin/phpunit"),
        (["phpunit.phar"], "php phpunit.phar"),
    ],
)
def test_project_markers(repo, files, command):
    for file in files:
        repo.write(file, "")
    assert hg.detect_test_command(repo.path) == command


def test_deleted_last_spec_still_selects_rspec(repo):
    repo.write("Gemfile", "")
    repo.write("Rakefile", "# Rake::TestTask.new")
    assert hg.detect_test_command(repo.path, ["spec/cart_spec.rb"]) == "bundle exec rspec"


@pytest.mark.parametrize("files", [[], ["Cart.sln", "pom.xml"]])
def test_detection_requires_one_runner(repo, files, python_cmd):
    for file in files:
        repo.write(file, "")
    assert "Specify --test-cmd" in repo.cli("replay", "--test-cmd", "auto", code=2).stderr
    repo.cli("replay", "--test-cmd", python_cmd("-c", "pass"))


@pytest.mark.parametrize(
    "summary",
    [
        "Tests run: 10, Failures: 1, Errors: 0, Skipped: 2",
        "12 tests completed, 3 failed",
        "Failed!  - Failed: 1, Passed: 3, Skipped: 0, Total: 4",
        "5 examples, 1 failure, 1 pending",
        "Tests: 2, Assertions: 2, Failures: 1.",
    ],
)
def test_failure_summary(summary):
    assert hg.test_summary("output\n\x1b[31m" + summary + "\x1b[0m\nmore output") == summary
