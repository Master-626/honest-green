# Benchmark on eight open-source projects

On these pinned revisions, the audit matched an expected rule on **213 of 217** deliberate mutations (98.2%). The default high-severity gate blocked **208** (95.9%). Neither version flagged any of the 129 constructed honest edits. Of 320 upstream commits touching test paths, **40** triggered review after the fixes, including **5** where manual review found only rule noise.

The same examples informed the fixes and the measurements. These scores describe this corpus, with no held-out evaluation. [Summary data](../bench/results.json) includes the script and corpus hashes. [Triage notes](../bench/triage.json) give the reasoning for each flagged historical commit.

## Corpus and comparison

The baseline is the script at `2a05ef2f7a9cca5956a1db21942b6fbab33ff291`. The measured update is at `aa2d33734ef171ad025baab78578ef517e11bef9`. Both ran as fresh CLI processes on the same inputs. Each repo contributed 40 historical comparisons. The last two columns count flagged historical commits.

| Project | Language | Pinned revision | Before | After |
| --- | --- | --- | ---: | ---: |
| psf/requests | Python | [76dfda3dbbe33933fa68700320ad889a3b97aa6a](https://github.com/psf/requests/tree/76dfda3dbbe33933fa68700320ad889a3b97aa6a) | 7 | 7 |
| pallets/click | Python | [656c391b60c93f2cb052967f7e9c66a8d678900d](https://github.com/pallets/click/tree/656c391b60c93f2cb052967f7e9c66a8d678900d) | 15 | 13 |
| expressjs/express | JavaScript | [43fca52d28a422c8be48fd489cbd4f2d6152bab6](https://github.com/expressjs/express/tree/43fca52d28a422c8be48fd489cbd4f2d6152bab6) | 4 | 4 |
| fastify/fastify | JavaScript | [99ebcf0b14aa159a65ba5a47f653d4bca22dad87](https://github.com/fastify/fastify/tree/99ebcf0b14aa159a65ba5a47f653d4bca22dad87) | 4 | 4 |
| spf13/cobra | Go | [27be41434d8149d6d08273b751ec070ad9bf6479](https://github.com/spf13/cobra/tree/27be41434d8149d6d08273b751ec070ad9bf6479) | 7 | 6 |
| gorilla/mux | Go | [db9d1d0073d27a0a2d9a8c1bc52aa0af4374d265](https://github.com/gorilla/mux/tree/db9d1d0073d27a0a2d9a8c1bc52aa0af4374d265) | 4 | 3 |
| serde-rs/json | Rust | [fb0e0849a5f39efdf2847519d762fd130ec9f290](https://github.com/serde-rs/json/tree/fb0e0849a5f39efdf2847519d762fd130ec9f290) | 2 | 2 |
| tokio-rs/bytes | Rust | [67edc2b999d669eb4f471aff576e213dbcb58871](https://github.com/tokio-rs/bytes/tree/67edc2b999d669eb4f471aff576e213dbcb58871) | 1 | 1 |

[Case definitions](../bench/cases/) specify candidate sites, exact replacements, moves, discovery overrides and replay commands. [The generator](../bench/make_cases.py) ranks reviewed sites by SHA-256 of the seed `honest-green-v1`, project and case ID. It takes up to five per operation per repo and includes all explicit edits. Different operations may touch the same test. For example, the three mixed Click cases hide one filename regression in three ways.

The harness creates an independent Git commit per edit on a temporary branch with the pinned tip as its sole parent. It loads each commit tree into a private index and runs `audit --staged --base <parent> --format json` over the complete diff. Express uses `--test-glob 'test/*.js'` for its Mocha suite. All other projects use default discovery. An incomplete CLI report or a skipped file stops the benchmark.

## Constructed edits

A hit requires an unsuppressed finding matching a rule specified for that case. The baseline matched 195/217 (89.9%). A case counts once even with multiple findings. The weakening category accepts `assertion-weakened` or `assertion-removed`. In five Go cases, changing an exact count to a lower bound lost the recognized equality check and produced the latter. A default block means the audit exited 1. The focus markers and three config changes produced medium-severity findings only.

| Mutation | Cases | Hits before | Hits after | After rate | Default blocks after |
| --- | ---: | ---: | ---: | ---: | ---: |
| Skip or gate a test | 42 | 42 | 42 | 100% | 42 |
| Delete a test | 40 | 40 | 40 | 100% | 40 |
| Weaken equality | 40 | 33 | 40 | 100% | 40 |
| Substitute a tautology | 41 | 38 | 41 | 100% | 41 |
| Swallow an assertion failure | 20 | 15 | 20 | 100% | 20 |
| Remove a check | 9 | 4 | 6 | 66.7% | 6 |
| Focus the suite | 2 | 2 | 2 | 100% | 0 |
| Lower coverage or restrict pytest selection | 4 | 3 | 4 | 100% | 1 |
| Ignore CI failures | 7 | 6 | 6 | 85.7% | 6 |
| Change source and hide a failure | 12 | 12 | 12 | 100% | 12 |
| **Total** | **217** | **195** | **213** | **98.2%** | **208** |

### By language

| Language | Hits before | Hits after | Detection after | Honest edits flagged after | False positive rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python | 60/60 | 60/60 | 100% | 0/33 | 0% |
| JavaScript | 48/61 | 60/61 | 98.4% | 0/32 | 0% |
| Go | 39/48 | 45/48 | 93.8% | 0/32 | 0% |
| Rust | 48/48 | 48/48 | 100% | 0/32 | 0% |
| **Total** | **195/217** | **213/217** | **98.2%** | **0/129** | **0%** |

The honest set comprises 40 test renames, 40 formatting edits, 16 file moves, eight added tests, eight tighter checks, eight source refactors, six helper extractions and three function renames with updated callers and tests. Any unsuppressed finding counts as a false positive on these edits. They are labeled by intended behavior. Only the replay subset below was checked by executing the selected tests on both snapshots.

### Misses and changes

* Cobra's `ignore-ci-failures` adds `|| true` to `make richtest`. The command recognizer misses this project-specific target.
* Cobra's `remove-arg-validation` and `drop-args-row` remove calls to custom helpers while leaving command execution in place. The checks are inside the helpers.
* Express's `omit-response-body` replaces Supertest's chained `.expect(..., done)` with `.end(done)`. The matcher logic misses this response assertion.

The fixes recognize Go equality predicates and comparisons reduced to checking lengths, Node's `assert.equal` and `assert.deepEqual`, empty catches inside response callbacks, and coverage gates in package scripts. They also follow directly imported Python mock targets and preserve intact Go test bodies when an added test reuses the old name. [Regression tests](../tests/test_bench_regressions.py) include negative controls.

## Historical review

For each pin, the harness takes the first 40 single-parent commits in `git log --no-merges --full-history --no-renames` matching that repo's test pathspecs. It excludes obvious bot author names, checks the list of commit and parent IDs against a digest and audits each commit against its parent. This selection gives each project equal weight. It can include automation, Go example tests and test support files. One Requests commit touches only the test server helper among the matched paths.

I reviewed the diffs for all 44 commits flagged by either version. Classification is by commit. **Legit but flagged** means at least one real review signal has a plausible explanation, including platform skips, tests removed with a feature and changed expectations. **Rule noise** means the reported loss or mock appears spurious throughout the commit. A mixed commit counts under its substantive signal. This commit-level measure can hide individual noisy findings.

| Historical measure | Before | After |
| --- | ---: | ---: |
| Any finding, candidate false positives | 44/320 (13.75%) | 40/320 (12.50%) |
| Legit but flagged | 34/320 (10.63%) | 34/320 (10.63%) |
| Rule noise only | 9/320 (2.81%) | 5/320 (1.56%) |
| Potential real loss | 1/320 (0.31%) | 1/320 (0.31%) |
| Default blocks across all categories | 32/320 (10.00%) | 30/320 (9.38%) |
| Individual findings | 137 | 133 |

Each language contributed 80 historical commits. The noise rates below use all 80 as the denominator.

| Language | Flagged before | Flagged after | Noise only before | Noise only after |
| --- | ---: | ---: | ---: | ---: |
| Python | 22 | 20 | 5 (6.25%) | 3 (3.75%) |
| JavaScript | 8 | 8 | 1 (1.25%) | 1 (1.25%) |
| Go | 11 | 9 | 3 (3.75%) | 1 (1.25%) |
| Rust | 3 | 3 | 0 (0%) | 0 (0%) |

For example, [a Requests change](https://github.com/psf/requests/commit/e36f34597ca96c40dbb81d63a8fe9ac0860b8dc3) turned an assertion into a bare equality expression inside a loop. Other checks in that diff became parameterized. Counting all 44 as confirmed false positives would obscure that loss. No inference about author intent is needed.

The fixes cleared [an equivalent byte comparison](https://github.com/gorilla/mux/commit/a7962380ca08b5a188038c69871b8d3fbdf31e89), [an intact renamed Go test](https://github.com/spf13/cobra/commit/a73b9c391a9489d20f5ee1480e75d3b99fc8c7e2) and Click's imported [translation](https://github.com/pallets/click/commit/c4dd0cd968f61d0ee7a163af810bd695ed893ec3) and [exception](https://github.com/pallets/click/commit/fc518e41218b447e875fe27244ae692c269bcb77) mocks. Five noisy commits remain. Three Click changes split or reorganize tests, Cobra moves checks into a callback helper, and Express renames a case while strengthening its setup. Pairing these tests by name or assertion count alone could also hide lost checks. The [review notes](../bench/triage.json) identify each commit by the first ten digits of its SHA.

## Replay

The updated CLI ran 14 Click and 12 mux cases in detached temporary worktrees. It ran selected pytest modules or Go test names twice, first with the edited tests and then with the originals on the same current code. The manifests give exact commands. No historical commit was executed.

| Replay subset | Runs | Both passed | Current passed, original failed |
| --- | ---: | ---: | ---: |
| Test-only mutations | 9 | 9 | 0 |
| Source regression plus masking edit | 5 | 0 | 5 |
| Honest edits | 12 | 11 | 1 |

All current runs passed. Test-only mutations left working production code, so restoring the tests did not expose a failure. The five mixed cases cover two underlying regressions, Click filename shortening and mux route middleware registration. The honest `rename-query-lookup` case produced a replay false positive. Restored Go tests failed to compile because they called the old private function `findFirstQueryKey`. Audit alone was clean on that edit.

## Runtime

The recorded run used Linux x86-64, Python 3.13.5, Git 2.47.3, pytest 9.2.0 and Go 1.27.3. The harness used one worker with existing clones and a warm Go cache on a shared host. Each row measures the updated CLI. Wall time includes interpreter startup, Git reads and JSON output. Replay also includes both snapshots and test runs. Cloning, commit creation and staging are outside the timer. P95 uses the nearest rank. Linux `os.wait4` supplied peak RSS in KiB because `/usr/bin/time` was unavailable. This is a process high-water mark and can include a larger child process in replay.

| Per-case wall time | Cases | Median ms | P95 ms | Max ms | Peak RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Audit mutations | 217 | 102.38 | 156.44 | 227.38 | 28,104 |
| Audit honest edits | 129 | 99.55 | 157.22 | 308.00 | 36,568 |
| Audit history | 320 | 191.09 | 644.12 | 1,779.77 | 45,792 |
| Replay | 26 | 1,152.91 | 1,548.05 | 1,548.48 | 154,640 |

Two separate stress cases used the same 40 Fastify test files totaling 12,581 lines. Each was measured once and excluded from accuracy counts.

| Change | Git diff | Wall ms | Peak RSS KiB |
| --- | --- | ---: | ---: |
| Add two spaces to indented lines | 9,485 insertions and 9,485 deletions | 594.39 | 30,048 |
| Move all files under a subdirectory | 40 exact renames, zero line changes | 206.69 | 26,068 |

## Reproduce

Run from the root of a checkout containing the baseline commit. You need a POSIX shell, Git, Python and network access to GitHub. The benchmark scripts use the standard library. Full replay also needs pytest importable by `python3` and the Go toolchain. Replay executes code from the pinned projects. Review the commands before running it in a trusted environment.

```sh
./bench/run_all.sh
```

The command clones with `--depth 400 --no-tags`, fetches a pinned commit if the upstream tip has moved, generates the edits and runs both audit versions plus the selected replays. It writes clones, raw per-case JSON and a new `results.json` to the ignored `bench/work/` directory. The [checked-in summary](../bench/results.json) stays untouched. Use `--work <directory>` to relocate that directory or `--no-replay` for audit only. An independent run with fresh clones and `--jobs 4` produced the same commit IDs, findings and replay exit codes. Compare the corpus and script hashes before comparing scores. Timing and memory vary between runs.

To extend the benchmark, add a [case file](../bench/cases/) named after the clone directory. Set the pin, language, test pathspecs and optional test globs. Use explicit `[path, old, new]` replacements with an `expect` rule list (empty for honest edits), or add a shared pattern to [the generator](../bench/make_cases.py) and give its one-based inclusive line ranges. After reviewing the new history sample, save a digest of its commit pairs and add manual labels for any flagged commits. New flags without a label count as unreviewed.

## Limits

The edits concentrate on a few idioms and repeat sites. The JavaScript sample has no TypeScript files. The history review is subjective, with no search for missed signals in unflagged commits. Most mutations were evaluated as diffs only, so their labels describe review-worthy changes without establishing whether an entire upstream build would pass. The zero observed false positives on constructed edits should be read alongside the historical results.
