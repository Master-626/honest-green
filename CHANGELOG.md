# Changelog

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
