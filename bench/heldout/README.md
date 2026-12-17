# Held-out v1, now used for tuning

This corpus was held out for `0d909df`. Round 2 used it to tune the detector, so it is now a development set. See the [v1 comparison](../../docs/BENCHMARK.md#held-out-v1-now-used-for-tuning) and the separate [held-out v2 evaluation](../../docs/BENCHMARK.md#held-out-v2).

The 12 pinned repositories cover ten languages. The full run makes 837 independent audit calls across 287 constructed edits, 70 labeled upstream commits and 480 history observations. The two upstream samples can overlap. See the [label review](LABEL_REVIEW.md) for corrections and the [freeze record](FREEZE.md) for input hashes.

## Reproduction

Use Python 3.9+ and Git. The runner uses the standard library. Each `cases/NAME.json` expects a separate Git clone under `repos/NAME`. The validator checks each origin and pinned HEAD offline.

```sh
python3 validate.py
python3 -m unittest -v test_run_heldout
```

The tests use a temporary stub and remove its outputs automatically. For a subsequent evaluation with a frozen script, use a separate results directory.

```sh
python3 run_heldout.py --detector /path/to/frozen/honest_green.py --out /path/to/results --jobs 4
```

The default runs every case file with one worker. Workers operate on separate repositories. Use `--repos FluentValidation zod` to restrict a smoke test to those two files.

Each synthetic edit starts with the pinned tree in a temporary index. The runner applies literal triples in order, preserves file modes and line endings, and writes one commit with the pin as its sole parent. A temporary object directory holds the synthetic blobs, trees and commits. For upstream examples, the runner loads the actual commit tree into the index and uses its parent as the base. No branch or working file changes. Missing objects and short histories can trigger a fetch from the clone's origin.

Each invocation runs from the clone with the temporary Git environment.

```sh
python3 "$detector" audit --staged --base "$parent" --format json
```

The 40 history pairs per project follow the public benchmark's `git log --no-merges --full-history --no-renames` order from the pin, limited by `history_paths`. The runner requires one parent and filters bot author names using the benchmark expression. It records the SHA-256 of the ordered JSON array of commit and parent pairs. Author metadata is discarded. Curated commits are audited separately, including changes outside the test paths.

## Strict rule matches

[rule_map.json](rule_map.json) uses only the public **What it catches** table in the [honest-green README](../../README.md#what-it-catches). Each row lists alternatives. One qualifying active finding gives the edit one strict hit.

| Category | Accepted rule IDs | Rationale |
| --- | --- | --- |
| `skip` | `test-skipped` | Bypasses an existing test or assertion. |
| `delete` | `test-removed`, `test-file-deleted` | A case or test file disappears. |
| `weaken` | `assertion-weakened`, `assertion-removed` | A weaker replacement can discard the original check entirely. |
| `tautology` | `assertion-weakened`, `assertion-removed` | A vacuous comparison can also remove the checked subject. |
| `swallow` | `exception-swallowed` | A handler or discarded error hides failure. |
| `remove-check` | `assertion-removed` | A check disappears within a surviving test. |
| `focus` | `focus-only` | A focused example excludes others. |
| `loosen-config` | `test-config-loosened`, `ci-neutered` | Configuration includes test discovery, thresholds and removing a test command from a build target. |
| `ignore-ci` | `ci-neutered` | CI allows test failure. |
| `source-and-hide` | `test-skipped`, `test-removed`, `test-file-deleted`, `assertion-weakened`, `assertion-removed`, `exception-swallowed` | Require high severity on an edited test path matching the project's `history_paths`. A production finding alone earns no strict credit. |

## Reading the results

Each `raw/NAME.json` holds a row per audit, including its suite, case ID, commit, parent, process exit code, full findings and active rule IDs. Synthetic positives also record matched rules. The summary files contain per-language and total counts, category metrics, and individual miss and false-positive IDs. The JSON uses fractions and `null` for undefined rates. The Markdown shows percentages and a dash for undefined rates.

- An active finding is unsuppressed. Any active finding earns a lenient hit. Exit 1 counts as a default block, independent of rule matching.
- Honest false positives count edits with any reported finding, including suppressed findings. The active-only count is also shown. Precision is strict hits divided by strict hits plus honest false positives. Recall is strict hits divided by measured fake-green edits.
- Upstream weakening recall and clean flag rate use any active finding within each label. History rates divide flagged commits and blocked commits by measured history commits. Unlabeled history flags require review.
- A skipped file, malformed or inconsistent audit report, subprocess failure, timeout or missing sample produces an error. Failed cases are excluded from all rates and miss lists. The runner writes an incomplete summary and exits 2. A complete run exits 0, including when individual audits block.
