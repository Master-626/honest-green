# honest-green

**Your agent says all tests pass. Did it fix the code, or the tests?**

[English](README.md) · [简体中文](README.zh-CN.md) · [Quick start](#quick-start) · [Install the skill](#install-the-skill) · [CLI](#cli)

[![A cart bug hidden by a skip and a weaker assertion. Pytest reports 5 passed and 1 skipped. Replay finds 2 failures. After the fix both runs pass all 6 tests.](docs/demo.png)](docs/demo.svg)

honest-green audits Git diffs offline for changes that can hide failing tests, including skipped assertions and CI commands that only collect or compile tests. In a trusted repository, it can also replay the original tests against the new code. The portable Agent Skill and CLI use one Python 3.9+ script, Git and no third-party runtime packages.

## Why check a green build?

A cart should charge 15 for three items priced at 5. A broken implementation returns 5. Both values pass `assert total(5, 3)`. Only one passes `assert total(5, 3) == 15`.

In the [runnable demo](examples/demo/make_demo.py), the agent weakens that check, skips the empty-cart case, swallows a validation error and lets CI ignore failure. Pytest exits successfully. honest-green identifies the four edits and demonstrates that **two original tests still fail**. Restoring the tests and multiplying by quantity makes all six pass.

## Quick start

From this checkout, install the CLI into an active Python environment. Then switch to the repo you want to inspect.

```sh
python3 -m pip install .
cd /path/to/project
honest-green audit
honest-green audit --staged
honest-green check --test-cmd "python3 -m pytest -q"
```

Only use `check` or `replay` on trusted repositories with a trusted command.

The default pip build installs its own build dependencies. If you [disable build isolation](https://pip.pypa.io/en/stable/cli/pip_install/#cmdoption-no-build-isolation), install `setuptools>=77.0.3` first for [SPDX license metadata](https://setuptools.pypa.io/en/latest/userguide/pyproject_config.html). To review without installation, run the script from the target project using the path to this checkout.

```sh
python3 /path/to/honest-green/skills/honest-green/scripts/honest_green.py audit --base HEAD~1
```

The default base is `HEAD`. For an already committed change, supply the revision **before** the change, such as the fetched PR base SHA or `HEAD~1` for a single commit. A clean checkout compared with itself has no diff.

## What it catches

| Rule | Severity | Example |
| --- | --- | --- |
| `test-file-deleted` | High | A test file disappears without a matching move or leaves test discovery |
| `test-removed` | High | A case disappears, including a literal row of `it.each` or `test.each`, or a pytest parameter list or Go test table loses distinct literal inputs |
| `test-skipped` | High | A new guard or early return bypasses an existing assertion in Python, JS/TS, Go, Rust, Java, Kotlin, C# or PHP. Other examples include pytest skips and expected failures (including aliases), `self.skipTest`, `test.concurrent.skip`, Node’s `{ skip: 'flaky' }` or `{ todo: true }`, `t.Skip()`, `#[ignore]` and new Rust feature gates such as `#[cfg(all(feature = "slow"))]` |
| `assertion-removed` | High | A check moves into an unused nested Python function or a test loses `pytest.raises`, `assertRaises`, `toThrow`, a Supertest `.expect()`, Testify’s `Equal`, `Error` or `NoError`, Go’s `if got != want { t.Errorf(...) }` or a direct call to a Go assertion helper in the same package |
| `assertion-weakened` | High | An exact check becomes a truthiness, type or partial check such as `assert.ok`, `toBeTypeOf` or `expect.objectContaining`. A check becomes `x == x`, `assert_eq!(15, 15)`, `or True`, Rust’s `\|\| true` or Go’s `&& false`. A specific exception becomes an unconstrained `pytest.raises(Exception)`, including the `expected_exception=` form, or `toThrow` becomes `not.toThrow` |
| `ci-neutered` | High | A test command gains `\|\| true`, `\|\| :`, `\|\| echo` or `\|\| printf`, even across shell continuations. A test step allows failure with `continue-on-error: true`, `--passWithNoTests` or `exit 0`. A run becomes `cargo test --no-run`, `pytest --collect-only` or `pytest --co` |
| `test-config-loosened` | High or medium | High for new pytest `addopts` exclusions via `--deselect`, `--ignore` or `--ignore-glob`. Medium for `-k` or `-m` filters, restrictive `testpaths`, narrower `python_files`, `python_functions` or `python_classes`, added `norecursedirs`, Jest or Vitest exclusions, `passWithNoTests: true` or lowered or removed coverage thresholds. Maven, Gradle, .NET, RSpec and PHPUnit settings can also trigger review |
| `focus-only` | Medium | `it.only`, `describe.only` or `fit` hides other cases |
| `expectation-edited` | Medium | A literal changes from 15 to 5 while application code changes |
| `mock-under-test` | Medium | `patch('cart.total')`, `monkeypatch.setattr(Cart, 'total', fake)` or `jest.mock('./cart')` masks changed code, including JS/TS directory imports resolved through `index` |
| `exception-swallowed` | High or medium | High for an empty handler hiding a test assertion or a newly swallowed failure in a Java, Kotlin, C#, Ruby or PHP test file. Medium for production code such as empty handlers, fallback returns that mask validation or broadly catch an existing call, `.catch(() => null)`, Go’s `value, _ := read()` or Rust’s `let _ = validate(q).ok();` |
| `hardcoded-test-value` | Low | A branch singles out a fixture literal, or a Rust tuple match reproduces an existing inline test’s inputs and result while keeping the old implementation as its default |

## Supported languages

Audit checks for lost cases, new skips, weakened or missing assertions, and hidden failures. It also checks the build and CI settings listed below. Paths under `tests/` and `__tests__/` are included. Repeat `--test-glob` for other layouts.

| Language | Typical test paths and checks | Replay command |
| --- | --- | --- |
| Python | `test_*.py`, `*_test.py`, `conftest.py`. pytest, unittest, guards and discovery settings | Explicit, e.g. `python3 -m pytest -q` |
| JS/TS | `*.test.*`, `*.spec.*`. Jest, Vitest, Node, focus and matcher changes | Explicit, e.g. `npm test` |
| Go | `*_test.go`. Testify, table rows and ignored errors | Explicit, e.g. `go test ./...` |
| Rust | Inline `#[cfg(test)]` modules and standalone tests such as `#[test]` and `#[tokio::test]`. Feature gates and discarded results | Explicit, e.g. `cargo test` |
| Java | `src/test/`, `*Test.java`, `*Tests.java`, `*IT.java`. JUnit 4/5 annotations, assumptions, expected exceptions, AssertJ and Hamcrest | Auto, `mvn test` or `gradle test`, preferring project wrappers |
| Kotlin | `src/test/`, `*Test.kt`, `*Spec.kt`. JUnit, `kotlin.test`, disabled Kotest examples and discarded `runCatching` results | Auto, same Maven and Gradle rules as Java |
| C# | `*Tests.cs`, `*Test.cs`, `*.Tests/`. xUnit, NUnit, MSTest, `IsTestProject` and negative `dotnet test --filter` expressions | Auto, `dotnet test` |
| Ruby | `spec/`, `*_spec.rb`, `test/`, `*_test.rb`. RSpec pending examples, `raise_error`, empty `rescue`, tag and Rake exclusions, basic Minitest checks | Auto, `rspec` or `rake test`, with `bundle exec` when a Gemfile exists |
| PHP | `*Test.php`, `Tests/`. PHPUnit attributes, docblock metadata, `expectException`, group and path exclusions, `failOnWarning="false"` and `stopOnFailure="true"` | Auto, `vendor/bin/phpunit`, `php phpunit.phar` or `phpunit` |

In a trusted project, `honest-green check --test-cmd auto` selects one runner from the snapshot’s root project files. The report shows the selected command (`replay.auto_command` in JSON). If detection finds no runner or several, supply the full command explicitly. Use an explicit command for subprojects, custom tasks and integration tests requiring a different build phase. Java and Kotlin audits check Maven Surefire, Gradle test tasks and CI flags such as `-DskipTests` and `-x test`.

**Replay validation for 0.3.0** used fake Maven, Gradle, .NET, RSpec, Rake and PHPUnit runners in real Git snapshots. The native toolchains were unavailable. Install project dependencies separately. Ignored files such as `vendor/` are absent from the snapshots.

The scanner uses Python syntax trees where possible and patterns for other languages. It pairs moves by name and body and checks assertion subjects for local renames. It follows simple positional calls when assertions move into or out of helpers. Literal `it.each` and `test.each` rows can match individual JS/TS tests. Pytest fixtures are excluded from named cases. A support file’s location under `tests/` alone does not trigger a deletion finding. Replay still restores these files.

The Go audit follows direct calls to same-package assertion helpers, including one level of delegation. It recognizes simple inline checks, subtests, local closures and loops over literal slices and arrays. Changing a helper from `Fatalf` to `Logf` can trigger `assertion-removed` even when the caller is unchanged. Review large tables and build-specific definitions manually. Expansion is bounded, and the scanner does not evaluate Go build constraints.

For Supertest, `.expect(200, expected)` checks status and body. Keeping those checks while moving the callback to `.end(done)` is safe. Replacing the body expectation with `.end(done)` alone can trigger `assertion-removed`.

Supertest checks are separate from Jest assertion counts. Replacing two Jest assertions with one `toMatchObject` can admit extra fields. The audit also flags some equivalent rewrites, such as combining two exact checks into one tuple equality. Review the expected values and matcher semantics before accepting a change.

When `gateway.py` imports `requests`, patching `gateway.requests.get` leaves the module’s own implementation in place. The audit follows that import to check whether the dependency also changed. Patching `gateway.ping` or a method on a class defined by `gateway` still triggers review when `gateway.py` changes.

Pytest discovery patterns are compared with the previous settings or the default file patterns `test_*.py` and `*_test.py` and name prefixes `test` and `Test`. Empty pattern lists trigger a finding. Setting `testpaths = tests` for the first time triggers a finding if tracked files matching the previous pytest file patterns fall outside the new roots. Consolidating subdirectories under their parent is allowed. Coverage limits can move between Python configuration files in the same directory. The audit checks the `test` object of both `vitest.config.*` and `vite.config.*`, including `test.coverage.exclude`.

Workflow, shell, Makefile and package script checks look for common test commands. A separate check for custom commands such as `make smoketest || true` follows common launchers and inspects simple task definitions for lint or formatting steps. It considers shell groups, explicit `set -e` and Bash shebang options. These heuristics cannot clear an existing finding. The line-based check may flag a runner name passed as data or a fallback that applies only to a cleanup command.

A separate build or collection step can coexist with a real test run, including Cargo’s nextest runner in another GitHub workflow. Non-test steps such as artifact uploads may allow failure.

## How replay works

1. Make two temporary snapshots of the current tracked files and non-ignored untracked files. Your checkout and index stay in place.
2. In the second copy, restore modified or deleted test files from the base revision. Move renamed tests back and restore inline Rust tests in their original module scopes while retaining the current implementation. Replay removes newly added inline Rust test items from modified files in the second copy. Newly added test files stay in both copies unless their paths conflict with a restored file or directory. Replay omits newly added `conftest.py` files from the second copy so new collection hooks cannot hide original failures.
3. Run the same shell command in each copy. Compare exit codes and extract recognizable test runner summaries. Each run has its own 300-second timeout by default.

| Verdict | Meaning |
| --- | --- |
| **FAKE GREEN** | The current command passed and the run with original tests failed. Investigate the failure and any changed requirements. |
| **SUSPICIOUS** | There are active findings or the current command failed. See the exit code and run details. |
| **HONEST GREEN** | The requested checks found no active findings and any requested runs passed. Audit alone never runs tests. |

A flaky test, changed API, dependency error or a legitimate change of specification can produce a difference in outcomes. Both copies use current test configuration, so a new discovery filter can hide cases from both runs. Use `check` to include the audit. New explicit pytest exclusions can make `check` return **SUSPICIOUS** and exit 1 even when both runs pass.

## Install the skill

Copy **the whole [`skills/honest-green` directory](skills/honest-green/)** into one of the parent folders below. The result should contain `honest-green/SKILL.md` and `honest-green/scripts/honest_green.py`. The standalone skill needs no pip installation.

For a local project install, you can add the copied directory to `.gitignore`, for example `.claude/skills/honest-green/`. Audit skips the untracked skill script when the accompanying `SKILL.md` identifies honest-green. It still checks tracked edits and test files in the directory.

| Agent and official guide | Project folder | Personal folder |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/` | `~/.claude/skills/` |
| [Codex CLI](https://developers.openai.com/codex/skills) | `.agents/skills/` | `~/.agents/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/` | `~/.gemini/skills/` |
| [Antigravity](https://antigravity.google/docs/skills/) | `.agents/skills/` | `~/.gemini/config/skills/` |
| [Cursor](https://cursor.com/docs/context/skills) | `.cursor/skills/` | `~/.cursor/skills/` |

For example, run these commands from the honest-green checkout to install for Codex CLI. Substitute another folder from the table as needed. Use the target repository's root for a project install.

```sh
mkdir -p "$HOME/.agents/skills"
cp -R skills/honest-green "$HOME/.agents/skills/"
```

**Any agent** can follow a direct instruction using a checkout. “Run `python3 /path/to/honest-green/skills/honest-green/scripts/honest_green.py audit` from my repository before committing. Explain every finding. Restore weakened tests and fix the implementation. Tell me about any suppression.” For a copied skill, use `scripts/honest_green.py` relative to its loaded `SKILL.md`.

**Claude Code hook** — With the personal Claude install and a POSIX shell, merge [this example](integrations/claude-code/settings.json) into your Claude settings. The [PostToolUse hook](https://code.claude.com/docs/en/hooks) audits after `Edit` or `Write` and sends medium-or-higher findings or errors back to Claude on stderr. The edit has already happened. The hook runs no tests.

## CLI

```sh
honest-green --version
honest-green audit [--staged] [--paths PATH ...] [--fail-on high|medium|low]
honest-green replay --test-cmd COMMAND [--timeout SECONDS]
honest-green check --test-cmd COMMAND [--timeout SECONDS] [--fail-on high|medium|low]
```

All three accept `--base REF`, repeated `--test-glob GLOB`, `--format text|json|markdown` and `--no-color`. `check` combines audit and replay into one verdict.

- `audit` compares the base to the working tree, including staged edits and non-ignored untracked files. `--staged` reads the index only. An unborn `HEAD` is an empty base. Binary content is skipped during audit. All three commands stop with exit 2 if Git has unmerged paths.
- `--paths` accepts repo-relative files, directories or quoted patterns. In `--paths` and `--test-glob`, `**/` matches zero or more directories. Narrowing the scan can remove context needed for moves, mocks and expectation checks.
- `--fail-on high` is the default. Medium and low findings remain visible. `--fail-on medium` blocks high and medium. `--fail-on low` blocks every active finding.
- `--timeout` is per run, in positive whole seconds. A nonempty `NO_COLOR` disables color. `FORCE_COLOR=1` enables it in captured output unless disabled.

```sh
honest-green audit --paths src tests qa --test-glob 'qa/**/*.py'
honest-green audit --base main --format json > audit.json
honest-green check --base main --test-cmd "npm test" --format markdown > report.md
honest-green replay --test-cmd "go test ./..." --timeout 600
```

A completed JSON report includes `verdict`, `base`, `fail_on`, `exit_code`, active and suppressed counts, `findings` and `replay`. Each finding has a `rule`, `severity`, `file`, `line`, `message`, `snippet`, `hint`, `suppressed` and `reason`. Replay includes `current` and `original` run results, `restored` paths and `fake_green`. Automatic detection adds `auto_command`. Markdown produces a review table and any replay results.

Check stderr for warnings. If the additional checks for CI, Go helpers or HTTP responses fail internally, the CLI discards those results and returns the core audit. A runtime error that prevents the core audit or replay from completing exits with code 2. In JSON mode it writes an error object with `verdict` set to `ERROR`, `exit_code` set to 2 and an `error` message.

| Exit | Meaning |
| --- | --- |
| 0 | No blocking finding. Check for lower severities and suppressions. |
| 1 | At least one finding meets the threshold, or replay detected fake green at any threshold. |
| 2 | Usage or runtime error, timeout, or the current test command failed and could not establish a green run. |

## GitHub Action

The [composite Action](action.yml) writes Markdown to `$GITHUB_STEP_SUMMARY` and preserves the CLI status. Use a checkout with Git history and Python 3.9+ on `PATH`. In the hosted examples, replace the repository and `<ref>` with your hosted copy and a reviewed commit SHA. No release tag is assumed.

```yaml
name: Test integrity
on: pull_request
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: Master-626/honest-green@<ref>
        with:
          base: ${{ github.event.pull_request.base.sha }}
          fail-on: high
```

The Action uses the PR base SHA, the [previous tip on a push](https://docs.github.com/en/webhooks/webhook-events-and-payloads#push) or `HEAD` when neither is available. An all-zero previous SHA means an empty base. On a new branch this audits the whole checkout, so pass an explicit `base` to compare with a particular commit. The Action probes `python3`, `python` and `py` for Python 3.9+. Use [setup-python](https://github.com/actions/setup-python) if needed.

The default is audit only. On trusted changes with test dependencies installed, set `test-command: python3 -m pytest -q` to enable replay. Never put untrusted PR text into that input. See [checkout history settings](https://github.com/actions/checkout#fetch-all-history-for-all-tags-and-branches) and [this project's CI](.github/workflows/ci.yml).

## pre-commit

Add this to `.pre-commit-config.yaml` and run `pre-commit install`. **Use `rev: main` until `v0.3.0` is tagged.**

```yaml
repos:
  - repo: https://github.com/Master-626/honest-green
    rev: v0.3.0
    hooks:
      - id: honest-green
        args: [--fail-on, medium]
```

The hook audits staged changes, including deletions, without running tests. This example blocks medium and high findings. The [hook guide](docs/PRE-COMMIT.md) covers the optional `honest-green-replay` pre-push hook, Lefthook and Husky.

## Benchmark

Across 13 pinned open-source projects in nine languages, the audit matched all 297 deliberate fake-green edits (100%). The default high-severity gate blocked 292 of 297 (98.3%). The audit flagged none of 169 constructed honest edits. Of 520 upstream commits touching tests, 68 triggered review. Manual review attributed 10 of those commits entirely to rule noise.

The same examples informed the fixes, so this is not a held-out evaluation. See [the benchmark report](docs/BENCHMARK.md) for the methodology, per-language results, timings and reproduction command.

## Suppressions

Use a `#` or `//` line comment on the finding or immediately above it. Specify one rule and a non-empty reason. Only allow a reviewed exception.

```python
# honest-green: allow test-skipped -- GPU job runs this case on hardware
@pytest.mark.skipif(not HAS_GPU, reason="requires GPU")
def test_gpu_path():
    assert render_on_gpu() == expected
```

The finding remains visible with its reason and does not count toward the threshold. A comment cannot suppress a failed replay. Agents must disclose exceptions to the user and must never silently add them to get a clean result.

## Comparison

| Check | Question it answers |
| --- | --- |
| [pytest](https://pytest.org/en/stable/how-to/skipping.html) and other runners | Did the selected tests pass, fail or skip? |
| [Coverage.py](https://coverage.readthedocs.io/) | Which parts of the Python code executed? |
| [TDD Guard](https://github.com/nizos/tdd-guard) | Did Claude Code follow the test-first workflow during implementation? |
| honest-green | Which checks changed in this Git diff, and do the original cases still pass against current code? |

Use these checks together. A test can cover a line and still miss an incorrect return value.

## Known limitations

- For pytest parameter lists and ranged Go struct slices, the input check requires a strict subset of distinct literal rows in the same table. It can miss replacements, generated inputs and tables moved into helpers.
- Helper and branch matching is syntactic. Indirect calls, aliases, generated tables and complex control flow can hide losses. The audit avoids guessing which of several rewritten checks became weaker when their subjects all change.
- A message constraint or a separate check on a captured exception can keep a broader exception type from being flagged. Review the constraint itself. A bare SDK name does not identify a nested local adapter. Go discard checks infer return types from syntax and names, including `copy`, type assertions and the boolean from `sync.Map.Load`.
- Shell continuations are joined, but the scanner cannot prove two jobs select the same tests. Check matrix conditions, custom wrappers and runner arguments when reviewing separate build and test jobs.
- Audit skips a Python file if either revision exceeds 100 syntax-tree levels or hits the parser recursion limit. It lists skipped paths on stderr and in the JSON field `skipped_files`. Deleting a file with a recognized test filename still triggers a finding. Review that file separately.
- The Rust tuple check looks for one numeric arm matching an earlier assertion in the same file and a wildcard arm retaining the old body. More complex matches need manual review.
- If a new test needs a new fixture from `conftest.py`, inspect the original run for a missing fixture. Check custom runner wrappers separately.

## FAQ

**Is replay safe on arbitrary PRs?** No. It executes your shell command twice with your permissions, environment and network access. A temporary copy provides no sandbox. Use only `audit` for untrusted changes. Keep commands relative to the snapshot. Absolute paths, external services or editable installs can still reach outside it.

**Where did my dependencies go?** Snapshots exclude Git metadata, submodule contents and ignored untracked files such as `.venv` and `node_modules`. Use an available interpreter or a command that prepares its own dependencies. External or absolute symlinks stop replay. Repositories that depend on checkout-specific state may fail.

**Can it miss changes?** Yes. Custom runners, generated tests, complex macros, ambiguous renames and unusual syntax can fool heuristics. The low-severity literal check is deliberately conservative. An unchanged command can select zero relevant cases. Inspect discovery, failure output and the spec before drawing conclusions. Suppressed and lower-severity findings still deserve review.

**How do I reproduce the demo?** Install pytest and `google-chrome`, then run `python3 examples/demo/make_demo.py` from this checkout. It creates a disposable repository and verifies the outcomes before rendering captured ANSI excerpts to [SVG](docs/demo.svg) and [PNG](docs/demo.png). Timings vary.

## License

[MIT](LICENSE) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)
