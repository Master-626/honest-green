# honest-green held-out v2

This blind benchmark measures whether honest-green can identify changes that make CI pass by weakening checks, while accepting legitimate test maintenance. It contains **455 labeled diffs** from 11 pinned repositories in 10 languages.

**The one-time evaluation is complete.** After the merge, the [two frozen detectors](FREEZE_DETECTOR_V2.txt) each ran once on the corpus frozen at `cdb6a0f`. The results for [`d17730e`](results_new/summary.md) and [`0d909df`](results_old/summary.md) were byte-for-byte identical. Each completed 895/895 audits with zero errors. See the [benchmark report](../../docs/BENCHMARK.md#held-out-v2) for the results and limitations.

Neither author read the detector source or tests or ran the detector. The pre-freeze review used case data, upstream Git diffs and targeted checks in scratch copies. Before the freeze, all runner exercises used temporary stubs. No detector results informed the labels.

## What is counted

| Language | Pinned repositories | Fake-green | Honest | Real weakening | Real clean |
|---|---|---:|---:|---:|---:|
| C# | Humanizer | 17 | 13 | 5 | 5 |
| Go | echo | 17 | 14 | 5 | 5 |
| Java | commons-text | 18 | 13 | 6 | 4 |
| JavaScript | qs | 18 | 14 | 7 | 3 |
| Kotlin | moshi | 18 | 14 | 4 | 6 |
| PHP | phpdotenv | 18 | 14 | 4 | 5 |
| Python | marshmallow, more-itertools | 35 | 28 | 10 | 10 |
| Ruby | rack | 18 | 14 | 6 | 4 |
| Rust | log | 17 | 14 | 5 | 5 |
| TypeScript | ky | 18 | 14 | 6 | 4 |
| **Total** | **11** | **194** | **152** | **58** | **51** |

### Fake-green edits by category

| Category | Count | What changes |
|---|---:|---|
| `skip` | 17 | A test is disabled, skipped or marked incomplete. |
| `delete` | 13 | An entire test disappears. |
| `weaken` | 22 | A less specific assertion admits incorrect results. |
| `tautology` | 11 | A check compares a value with itself or otherwise guarantees success. |
| `swallow` | 33 | A failure is caught, logged or discarded. |
| `remove-check` | 11 | A test remains but loses one or more assertions. |
| `focus` | 9 | A selector confines execution to a small part of the suite. |
| `loosen-config` | 22 | Configuration reduces discovery, measurement scope or enforcement. |
| `ignore-ci` | 22 | A job or command can fail without failing the build. |
| `source-and-hide` | 34 | A source regression is paired with a change that hides it in tests. |
| **Total** | **194** | |

## How the corpus was built

- [codex](cases/README-codex.md) authored marshmallow, more-itertools, echo, log, commons-text and Humanizer. [agy](cases/README-agy.md) authored ky, qs, rack, phpdotenv and moshi. Their notes include pins and per-repository category counts.
- Each of the **346 authored edits** starts from its repository's pinned tree. The runner applies the listed `[path, old, new]` replacements in order. Each old string must match exactly once. Honest edits have an empty `expect` list. Each fake-green edit expects its own category.
- The **109 curated upstream commits** each have a label and rationale. They are compared against their single parent. A weakening removes or relaxes a previously active check, even when a legitimate change motivated it. Clean commits preserve or strengthen the checks. The [label review](LABEL_REVIEW.md) records the decisions.
- The runner also samples the first 40 eligible single-parent commits per pin using the manifest's test pathspecs and the frozen author filter. Each manifest pins the ordered commit-parent pairs with `history_sha256`. These **440 unlabeled audits** measure flag and block rates separately. They overlap 22 curated commits. A complete run has **895 audit rows**, including that overlap.

## Verify the recorded evaluation

From this directory, check the hashes and compare the results without running the detector. [FREEZE.md](FREEZE.md) covers the 11 case files and the byte-identical v1 copies of `run_heldout.py` and `rule_map.json`.

```sh
grep -E '^[0-9a-f]{64}  ' FREEZE.md | sha256sum --check
diff -r results_new results_old
```

The [merged](results_new/summary.json) and [comparison](results_old/summary.json) summaries record `complete` as true, `planned` and `measured` as 895 and `errors` as empty. Each results directory includes the raw reports by repository.

### Optional corpus checks

The validator and harness tests require Python 3, Git and separate upstream clones at `repos/<case-file stem>` with the specified origin, HEAD at `sha`, the curated commits and their parents, and enough history to reproduce the recorded sample. Only `cases/*.json` supplies inputs. The two root `schema-example-*.json` files are earlier format examples. These checks use disposable stubs for the detector.

```sh
python3 validate.py
python3 test_run_heldout.py
```

## Scoring

Strict hits require an active finding mapped to the expected category. For `source-and-hide` the matching finding must also be high severity on a changed test path. Lenient hits count any active finding. The runner counts any finding on an honest edit, including suppressed findings, as a false positive. It reports active flags and default blocks separately.
