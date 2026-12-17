# Changelog

## Unreleased

- Published [held-out v2](docs/BENCHMARK.md#held-out-v2) on 11 new projects in ten languages. Both `0d909df` and `d17730e` completed 895/895 audits with zero errors and byte-identical results. Strict recall was 85/194 (43.8%), lenient recall was 90/194 (46.4%) and the default gate blocked 81/194 (41.8%) fake-green edits. It flagged and blocked 41/152 (27.0%) honest edits, mostly test refactors. Precision was 85/126 (67.5%).
- On v2 upstream commits, the audit flagged 28/58 (48.3%) labeled weakening and 8/51 (15.7%) labeled clean. It flagged 56/440 (12.7%) and blocked 37/440 (8.4%) in unlabeled history.
- Audit adds high-severity findings when a Python test catches a failure from an existing `assert` and immediately returns, or a JavaScript, TypeScript, C#, Java or Kotlin test wraps an unchanged assertion in a catch that only logs the error.
- A named GitHub Actions step that adds `continue-on-error: true` or `|| true` to an unchanged test command can now trigger a high-severity finding. The new check covers `scripts/test` and `bin/test` (including plural forms and an optional `run` argument) and local PowerShell scripts invoked with `-Target Test`.
- Audit reports high severity when a simple Make `test` or `tests` recipe drops a literal `$(MAKE)` call to a target that starts with `go test`, `cargo test`, `pytest`, `npm test` or `dotnet test`.
- A lower or removed literal Kover `minBound` and a newly enabled standalone Maven `skipITs` outside profiles receive medium-severity findings. All these new checks append to the existing audit and cover isolated edits at an unchanged path, up to 128 KiB across both file versions.
- Added high-severity findings for three direct changes. A workflow or shell script appends `|| true` to a test-like target, a Go test loses a call to a same-package assertion helper, or a Supertest request loses its response body check. These checks run after the existing audit. JavaScript rename matching is unchanged.
- The [development benchmark](docs/BENCHMARK.md#development-benchmark) gained four expected hits and four default blocks over `3691f2b`, reaching 297/297 hits and 292/297 blocks. Honest edits stayed at 0/169 flagged. Historical flags stayed at 69/520, including 11 noise-only commits. The corpus informed the fixes and was not held out. Round 2 left these scores unchanged.
- Published [held-out v1, now used for tuning](docs/BENCHMARK.md#held-out-v1-now-used-for-tuning), on 12 other projects in ten languages. The corpus was held out for `0d909df`. Round 2 used it to tune the rules, raising strict hits from 128/179 (71.5%) to 136/179 (76.0%) at `d17730e`. Honest false positives stayed at 22/108 (20.4%).

## 0.3.0 - 2026-12-15

- Added test discovery and per-case comparisons for Java (JUnit 4/5), Kotlin (JUnit, `kotlin.test` and Kotest), C# (xUnit, NUnit and MSTest), Ruby (RSpec and basic Minitest) and PHP (PHPUnit). Checks cover skips, lost cases and exception expectations, weaker or constant assertions and swallowed failures.
- Added checks for Maven and Gradle skips, .NET project settings and exclusion filters, RSpec tags, Rake exclusions, PHPUnit XML settings and CI failure handling.
- Added opt-in `--test-cmd auto` for root projects using these runners. Replay reports the selected command and extracts common test summaries. The new runner paths were tested with stand-ins in temporary Git repositories. Native toolchains were unavailable.

- Added a `.pre-commit-hooks.yaml` with a staged-audit hook and an opt-in `honest-green-replay` pre-push hook, with a setup guide that also covers Lefthook and Husky.
- Added a reproducible real-world benchmark (`bench/`, `docs/BENCHMARK.md`) over open-source projects in nine languages: seeded fake-green mutations, honest edits and upstream commits. The noisy rules it exposed are fixed with regression tests.

### Other fixes

- Project installs no longer report the untracked honest-green script as swallowing exceptions. Tracked changes and nearby tests remain in scope.
- Rust replay follows unambiguous module renames, removes outer documentation with new inline tests and restores tests behind newly added parent feature gates. Audit flags those gates. Both READMEs clarify which new tests survive replay.
- Deep Python syntax no longer hides a deleted test file. JSON reports skipped analysis in `skipped_files`. Deleting an anonymous Node test under a test directory also triggers a finding.
- Audit reserves exact assertion matches before comparing changed checks, avoiding quadratic scans on comment-only edits to large generated suites.
- Python helper matching checks each removed call, receivers, awaits and expression grouping. It recognizes reused helpers and simultaneous test renames. Iterator reads and unused pytest markers produce fewer false alarms.
- Audit detects unconditional truthy fallbacks, early returns with values, removed keyword pytest rows, keyed Go rows and relative Jest and Vitest mocks. Equivalent named pytest cases and optional parentheses in `test.each` callbacks retain credit.
- Pytest discovery checks account for deleted overrides, known tests outside new roots and whitespace-separated TOML strings.
- CI checks handle replacement `exit 0` steps, quoted shell programs, folded YAML, commented coverage limits and package installation commands. A real run after collection or an unchanged package test script can validate a preflight.

## 0.2.0 - 2026-12-15

- Fixed Rust replay of standalone and module tests, preserving enclosing modules, private access and duplicate names. Replay also restores root-level `conftest.py` and omits newly added collection hooks from the original run.
- Improved case moves, renames and helper matching across Python, JS/TS, Go and Rust. The audit follows direct helper extraction and inlining, recognizes typed and destructured signatures, and distinguishes fixtures, supporting files and literal `.each` rows from deleted tests.
- Added a 68-case red-team corpus and addressed its 32 missed changes and five false alarms. Checks now cover dropped parameter and table rows, unused helpers, pytest aliases, assertion guards, tautologies, broadened exceptions, imported mocks, discarded errors and fixture-specific Rust match arms.
- Extended assertion checks to Python disjunctions and type checks, JS/TS partial matchers and `toBeTypeOf`, Node assertions, Testify and Rust test attributes. The second review added checks for conditional returns, guarded assertions in JS/TS, Go and Rust, Node skip reasons and Rust feature gates. Empty handlers hiding test assertions now block by default. Defensive failure branches, constrained exceptions and mixed checks extracted into locals get fewer false alarms.
- Improved workflow and test configuration checks for shell continuations, collection-only commands, separate build jobs, pytest filters and discovery, Vitest settings in Vite, and moved, lowered or removed coverage thresholds.
- Normalized CR, CRLF and LF input, bounded Python tree traversal and removed repeated prefix scans when masking strings in minified bundles. Added `--version`. The CLI still runs on Python 3.9+ with the standard library.

### Known limitations

Audit reports skipped deep Python files on stderr. Helper aliases, dynamic tables, complex branches, custom runners and differences between CI jobs still need manual review. Both replay runs use current runner configuration. New tests can depend on a fixture missing from the original snapshot.

## 0.1.0

- Added a portable Agent Skill and a Python 3.9+ CLI with no runtime packages.
- Added twelve rules for weakened tests, fixture-specific code, ignored errors, CI and test configuration changes.
- Added working-tree and staged audits, original-test replay and a combined check with severity thresholds and visible suppressions.
- Added text, JSON and Markdown reports, a GitHub Action, a pre-commit hook and a Claude Code hook example.
- Included a reproducible demo and guides in English and Simplified Chinese.
