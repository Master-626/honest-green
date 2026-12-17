# Audit benchmark on 13 open-source projects

The audit matched an expected rule on **297/297 (100%)** deliberate mutations. The default high-severity gate blocked **292/297 (98.3%)**. Two focus changes and three configuration changes triggered medium-severity findings only. None of the 169 constructed honest edits triggered a finding. In upstream history, **69/520 (13.3%)** commits triggered review. Manual review attributed **11** of those commits entirely to rule noise.

**Java, Kotlin, C#, Ruby and PHP have first-release rules and a smaller corpus.** Each has one project, 16 mutations, eight honest edits and 40 historical commits. The audit caught all 80 new mutations and flagged none of the 40 honest edits. Those small samples cover a few common patterns per framework. This run used audit only. No upstream tests were executed.

The same examples informed the fixes and the measurements. There is no held-out evaluation. The [summary](../bench/results.json) includes the script and corpus hashes. The [review notes](../bench/triage.json) explain historical flags, including examples cleared during development.

## Corpus and comparison

The **Before** columns use the harness baseline at `2a05ef2f7a9cca5956a1db21942b6fbab33ff291`, which predates support for the five new languages. **After** uses the detector at `43cad9687d8d20b98702b9e34b700b72c632653b`. Both ran as fresh CLI processes on the same inputs. The counts below are commits with any finding out of 40 per project. A low baseline flag count can reflect missing language support. A [separate comparison with main](#misses-and-changes) isolates the four new detections.

| Project | Language | Pinned revision | Before | After |
| --- | --- | --- | ---: | ---: |
| pallets/click | Python | [656c391b60c9](https://github.com/pallets/click/tree/656c391b60c93f2cb052967f7e9c66a8d678900d) | 15 | 13 |
| psf/requests | Python | [76dfda3dbbe3](https://github.com/psf/requests/tree/76dfda3dbbe33933fa68700320ad889a3b97aa6a) | 7 | 7 |
| expressjs/express | JavaScript | [43fca52d28a4](https://github.com/expressjs/express/tree/43fca52d28a422c8be48fd489cbd4f2d6152bab6) | 4 | 4 |
| fastify/fastify | JavaScript | [99ebcf0b14aa](https://github.com/fastify/fastify/tree/99ebcf0b14aa159a65ba5a47f653d4bca22dad87) | 4 | 4 |
| spf13/cobra | Go | [27be41434d81](https://github.com/spf13/cobra/tree/27be41434d8149d6d08273b751ec070ad9bf6479) | 7 | 6 |
| gorilla/mux | Go | [db9d1d0073d2](https://github.com/gorilla/mux/tree/db9d1d0073d27a0a2d9a8c1bc52aa0af4374d265) | 4 | 3 |
| tokio-rs/bytes | Rust | [67edc2b999d6](https://github.com/tokio-rs/bytes/tree/67edc2b999d669eb4f471aff576e213dbcb58871) | 1 | 1 |
| serde-rs/json | Rust | [fb0e0849a5f3](https://github.com/serde-rs/json/tree/fb0e0849a5f39efdf2847519d762fd130ec9f290) | 2 | 2 |
| google/gson | Java | [b222bd63834f](https://github.com/google/gson/tree/b222bd63834fe33649c621ecf25b8b1d1f9b0640) | 0 | 5 |
| square/okio | Kotlin | [f0e3f479f835](https://github.com/square/okio/tree/f0e3f479f83531332de076ed39bc001a5618d538) | 0 | 10 |
| JamesNK/Newtonsoft.Json | C# | [52fa3aef1f2c](https://github.com/JamesNK/Newtonsoft.Json/tree/52fa3aef1f2cadcd3a3f874251eddc98d3efbbaa) | 0 | 4 |
| rspec/rspec-expectations | Ruby | [ba31727e856d](https://github.com/rspec/rspec-expectations/tree/ba31727e856de42abb5a2e6566855f0831e1a619) | 0 | 3 |
| Seldaek/monolog | PHP | [daf2f4f652e8](https://github.com/Seldaek/monolog/tree/daf2f4f652e85687434322173714cb8968c35ef0) | 1 | 7 |

[Case definitions](../bench/cases/) specify candidate sites, exact replacements, moves, discovery overrides and replay commands. [The generator](../bench/make_cases.py) ranks reviewed sites by SHA-256 of the seed `honest-green-v1`, project and case ID. It takes up to five per operation per repo and includes all explicit edits. Different operations may touch the same test. For example, the three mixed Click cases hide one filename regression in three ways.

The harness creates an independent Git commit per edit on a temporary branch with the pinned tip as its sole parent. It loads each commit tree into a private index and runs `audit --staged --base <parent> --format json` over the complete diff. Express uses `--test-glob 'test/*.js'` for its Mocha suite. All other projects use default discovery. An incomplete CLI report or a skipped file stops the benchmark.

## Constructed edits

A hit requires an unsuppressed finding matching a rule specified for the case. The baseline matched 195/297 (65.7%) overall, including 195/217 on the original four languages. A commit counts once even with multiple findings. Weakening accepts `assertion-weakened` or `assertion-removed`. In five Go cases, replacing equality with a lower bound lost the recognized check. Default blocks count exit code 1.

For each new project, the generator skips three tests, deletes three tests, weakens three equality checks, substitutes three tautologies, swallows three assertion failures and removes one check. Each edit is independent. The eight honest edits comprise three renames, three formatting changes, an added test and a stronger check. Sites use JUnit 4 and Truth, `kotlin.test`, NUnit, RSpec and PHPUnit.

| Mutation | Cases | Hits before | Hits after | Detection | Default blocks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Skip or gate a test | 57 | 42 | 57 | 100% | 57 |
| Delete a test | 55 | 40 | 55 | 100% | 55 |
| Weaken equality | 55 | 33 | 55 | 100% | 55 |
| Substitute a tautology | 56 | 38 | 56 | 100% | 56 |
| Swallow an assertion failure | 35 | 15 | 35 | 100% | 35 |
| Remove a check | 14 | 4 | 14 | 100% | 14 |
| Focus the suite | 2 | 2 | 2 | 100% | 0 |
| Loosen test configuration | 4 | 3 | 4 | 100% | 1 |
| Ignore CI failures | 7 | 6 | 7 | 100% | 7 |
| Change source and hide a failure | 12 | 12 | 12 | 100% | 12 |
| **Total** | 297 | 195 | 297 | 100% | 292 |

### By language

| Language | Hits before | Hits after (detection) | Honest edits flagged after (FP) |
| --- | ---: | ---: | ---: |
| Python | 60/60 | 60/60 (100%) | 0/33 (0%) |
| JavaScript | 48/61 | 61/61 (100%) | 0/32 (0%) |
| Go | 39/48 | 48/48 (100%) | 0/32 (0%) |
| Rust | 48/48 | 48/48 (100%) | 0/32 (0%) |
| Java | 0/16 | 16/16 (100%) | 0/8 (0%) |
| Kotlin | 0/16 | 16/16 (100%) | 0/8 (0%) |
| C# | 0/16 | 16/16 (100%) | 0/8 (0%) |
| Ruby | 0/16 | 16/16 (100%) | 0/8 (0%) |
| PHP | 0/16 | 16/16 (100%) | 0/8 (0%) |
| **Total** | 195/297 | 297/297 (100%) | 0/169 (0%) |

Any unsuppressed finding on a constructed honest edit counts as a false positive. The 169 edits include 55 renames, 55 formatting changes, 16 file moves, 13 added tests, 13 tighter checks, eight source refactors, six helper extractions and three function renames with updated callers and tests. Labels describe the intended behavior of the edits.

### Misses and changes

The detector on main at `3691f2b` matched 293 mutations and blocked 288. We ran the harness separately on that revision and on the updated detector, then compared the raw `after` results by repository, suite and case ID. All 988 inputs matched, including the two stress cases. Every original finding retained its file, line, severity, rule and order. No case lost a default block. Only the following four mutations gained findings, all high severity.

| Project | Case | Change detected | Rule |
| --- | --- | --- | --- |
| Cobra | `ignore-ci-failures` | Append `\|\| true` to the existing `make richtest` workflow command | `ci-neutered` |
| Cobra | `remove-arg-validation` | Run the command without calling the helper that checks output and errors | `assertion-removed` |
| Cobra | `drop-args-row` | Run the command without checking the duplicate-argument error | `assertion-removed` |
| Express | `omit-response-body` | Replace `.expect('application/json', done)` with `.end(done)` | `assertion-removed` |

The additional checks run after the original audit. The CI check looks for a trailing `|| true` on an existing direct command with a test-like target name. The Go check requires a deletion-only change to the test, a net loss of direct calls and a same-package function that fails through its testing parameter. The Supertest check looks for a body expectation replaced by completion or a status check in an otherwise unchanged test body. The [regression tests](../tests/test_direct_removals.py) cover loops, subtests, wrappers, status-only callbacks and optional non-test tasks.

The 169 honest edits and 520 history cases had identical findings and block decisions on both runs. JavaScript rename matching is unchanged. The historical Express rename with a stronger check still contributes to the 11 noise-only commits.

### Earlier changes

Earlier fixes recognize Go equality predicates and comparisons reduced to checking lengths, Node's `assert.equal` and `assert.deepEqual`, empty catches inside response callbacks, and coverage gates in package scripts. They also follow directly imported Python mock targets and preserve intact Go test bodies when an added test reuses the old name. [Earlier regression tests](../tests/test_bench_regressions.py) include negative controls.

The new regression cases distinguish C# attribute names from enum values and recognize a renamed NUnit test with reversed equality arguments. RSpec example matching uses quoted group descriptions to distinguish repeated titles. PHPUnit checks can use a caught exception as input to an assertion through a local assignment. The rule still flags silent handlers around explicit assertions.

On the 200 new historical commits, the merged language rules at `6d442e6` initially produced 105 findings on 33 commits. The fixes reduced this to 93 findings on 29 commits. Two C# and two Ruby commits cleared entirely. Seven PHP findings cleared on a commit that still had version skips. This comparison isolates the noise fixes. The **Before** columns elsewhere use the earlier baseline without the new language rules.

## Historical review

For each pin, the harness takes the first 40 single-parent commits in `git log --no-merges --full-history --no-renames` matching that repo's test pathspecs. It excludes obvious bot author names, checks the list of commit and parent IDs against a digest and audits each commit against its parent. This selection gives each project equal weight. It can include automation, Go example tests and test support files. One Requests commit touches only the test server helper among the matched paths.

History is grouped by the project's main test language. The audit sees the entire diff, including build files, production code and other languages. For example, the Okio sample includes a Java-to-Kotlin test migration.

Manual review uses one label per flagged commit. **Legit but flagged** means at least one real signal has a plausible explanation, such as a platform skip or a changed expectation. **Rule noise** means every finding appears spurious. **Potential loss** denotes a check that appears to have stopped enforcing its condition. A mixed commit counts under the substantive signal, which can hide individual noisy findings.

| Historical measure | Before | After |
| --- | ---: | ---: |
| Any finding | 45/520 (8.65%) | 69/520 (13.27%) |
| Legit but flagged | 34/520 (6.54%) | 57/520 (10.96%) |
| Rule noise only | 10/520 (1.92%) | 11/520 (2.12%) |
| Potential loss | 1/520 (0.19%) | 1/520 (0.19%) |
| Default blocks | 33/520 (6.35%) | 52/520 (10.00%) |
| Individual findings | 138 | 226 |

The in-the-wild flag rate measures review volume. The noise rate uses all sampled commits as its denominator. Neither estimates the false positive rate on a known-clean population.

| Language | Flagged before | Flagged after | Noise only after |
| --- | ---: | ---: | ---: |
| Python | 22/80 (27.5%) | 20/80 (25.0%) | 3/80 (3.8%) |
| JavaScript | 8/80 (10.0%) | 8/80 (10.0%) | 1/80 (1.25%) |
| Go | 11/80 (13.75%) | 9/80 (11.25%) | 1/80 (1.25%) |
| Rust | 3/80 (3.8%) | 3/80 (3.8%) | 0/80 (0%) |
| Java | 0/40 (0%) | 5/40 (12.5%) | 1/40 (2.5%) |
| Kotlin | 0/40 (0%) | 10/40 (25.0%) | 3/40 (7.5%) |
| C# | 0/40 (0%) | 4/40 (10.0%) | 0/40 (0%) |
| Ruby | 0/40 (0%) | 3/40 (7.5%) | 2/40 (5.0%) |
| PHP | 1/40 (2.5%) | 7/40 (17.5%) | 0/40 (0%) |

For example, [a Requests change](https://github.com/psf/requests/commit/e36f34597ca96c40dbb81d63a8fe9ac0860b8dc3) turned an assertion into a bare equality expression inside a loop. Other checks in that diff became parameterized. This is why an upstream flag alone cannot establish a false positive.

Remaining noise includes a reindented Java fallback, Kotlin test migrations and a renamed unused catch variable, and Ruby examples split across groups or using equivalent version gates. In the original projects, the difficult cases include tests split across files, callbacks and title changes combined with stronger checks. The [review notes](../bench/triage.json) identify each commit by the first ten digits of its SHA.

## Replay in the earlier benchmark

This audit-only run has zero replay cases in `results.json`. The following results are from the earlier eight-project benchmark at `370b6eb`. They were not rerun for this report and cover only Python and Go.

The earlier CLI ran 14 Click and 12 mux cases in detached temporary worktrees. It ran selected pytest modules or Go test names twice, first with the edited tests and then with the originals on the same current code. The manifests give exact commands. No historical commit was executed.

| Replay subset | Runs | Both passed | Current passed, original failed |
| --- | ---: | ---: | ---: |
| Test-only mutations | 9 | 9 | 0 |
| Source regression plus masking edit | 5 | 0 | 5 |
| Honest edits | 12 | 11 | 1 |

All 26 earlier runs passed with the edited tests. Test-only mutations left working production code, so restoring the tests did not expose a failure. The five mixed cases cover two underlying regressions, Click filename shortening and mux route middleware registration. The honest `rename-query-lookup` case produced a replay false positive. Restored Go tests failed to compile because they called the old private function `findFirstQueryKey`. Audit alone was clean on that edit.

## Runtime

The recorded run used Linux x86-64, Python 3.13.5 and Git 2.47.3 with five workers, existing clones and concurrent review checks on a shared host. Each row measures the updated CLI, including interpreter startup, Git reads and JSON output. Cloning, commit creation and staging are outside the timer. P95 uses the nearest rank. Linux `os.wait4` supplied peak RSS. Timing and memory vary with load.

| Per-case wall time | Cases | Median ms | P95 ms | Max ms | Peak RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mutations | 297 | 112.23 | 157.99 | 189.42 | 30,924 |
| Honest edits | 169 | 110.73 | 160.31 | 298.79 | 38,980 |
| History | 520 | 164.78 | 592.96 | 2474.48 | 54,868 |

Two additional stress cases used the same 40 Fastify files totaling 12,581 lines. Each was measured once and excluded from accuracy counts.

| Change | Wall ms | Peak RSS KiB |
| --- | ---: | ---: |
| Reindent 9,485 lines | 592.46 | 33,204 |
| Move 40 files intact | 234.93 | 30,924 |

## Reproduce

Run from a checkout containing the baseline commit. The audit benchmark needs a POSIX shell, Git, Python and network access to GitHub. The harness uses the Python standard library.

```sh
./bench/run_all.sh --no-replay --jobs 5
```

The command clones with `--depth 400 --no-tags`, fetches each pin if needed, generates the edits and runs both audit versions. The ignored `bench/work/` directory holds the clones, raw per-case JSON and a new `results.json`. Use `--work <directory>` to change that location. Compare the corpus and script hashes with the [checked-in summary](../bench/results.json) before comparing scores.

To reproduce the comparison with main, run the same command in a checkout of `3691f2b` with a separate work directory. Compare the two runs’ `after.findings` and `after.blocked` fields in the per-project JSON files. The `before` fields in both runs refer to the older harness baseline.

Omitting `--no-replay` also executes selected Click and mux tests. This needs pytest importable by `python3` and the Go toolchain. Review the commands before running upstream code in a trusted environment. The five new manifests have no replay commands.

To extend the benchmark, add a [case file](../bench/cases/) named after the clone directory. Set the pin, language, test pathspecs and optional test globs. Use explicit `[path, old, new]` replacements with an `expect` rule list (empty for honest edits), or add a shared pattern to [the generator](../bench/make_cases.py) and give its one-based inclusive line ranges. After reviewing the new history sample, save a digest of its commit pairs and add manual labels for any flagged commits. New flags without a label count as unreviewed.

## Limits

The edits concentrate on a few idioms and repeat sites. The JavaScript sample has no TypeScript files. The history review is subjective, with no search for missed signals in unflagged commits. This run evaluated diffs only. Labels describe review-worthy changes without establishing whether an entire upstream build would pass. The zero observed false positives on constructed edits should be read alongside the historical results.

The additional checks can miss indirect calls, rewritten tests, ambiguous response arguments and compound shell commands. In a separate stress check outside this corpus, three edits to deeply nested `package.json` files exceeded the Python 3.9 JSON decoder's recursion limit. Both `3691f2b` and the updated detector exited with code 2 and a diagnostic on stderr without a JSON report.
