# Audit benchmark on 13 open-source projects

The audit matched an expected rule on **297/297 (100%)** deliberate mutations. The default high-severity gate blocked **292/297 (98.3%)**. Neither version flagged any of the 169 constructed honest edits. In upstream history, **68/520 (13.1%)** commits triggered review. Manual review attributed **10** of those commits entirely to rule noise.

**Java, Kotlin, C#, Ruby and PHP have first-release rules and a smaller corpus.** Each has one project, 16 mutations, eight honest edits and 40 historical commits. The audit caught all 80 new mutations and flagged none of the 40 honest edits. Those small samples cover a few common patterns per framework. This run used audit only. No upstream tests were executed.

The same examples informed the fixes and the measurements. There is no held-out evaluation. The [summary](../bench/results.json) includes the script and corpus hashes. The [review notes](../bench/triage.json) explain historical flags, including examples cleared during development.

## Corpus and comparison

The baseline script at `2a05ef2f7a9cca5956a1db21942b6fbab33ff291` predates support for the five new languages. The measured script is at `4dfe19ea5e5e6322d12a700116b37618fe8423bb`. Both ran as fresh CLI processes on the same inputs. The counts below are commits with any finding out of 40 per project. A low baseline flag count can reflect missing language support.

| Project | Language | Pinned revision | Before | After |
| --- | --- | --- | ---: | ---: |
| pallets/click | Python | [656c391b60c9](https://github.com/pallets/click/tree/656c391b60c93f2cb052967f7e9c66a8d678900d) | 15 | 13 |
| psf/requests | Python | [76dfda3dbbe3](https://github.com/psf/requests/tree/76dfda3dbbe33933fa68700320ad889a3b97aa6a) | 7 | 7 |
| expressjs/express | JavaScript | [43fca52d28a4](https://github.com/expressjs/express/tree/43fca52d28a422c8be48fd489cbd4f2d6152bab6) | 4 | 3 |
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

The five mutations that passed the default gate triggered only medium-severity findings. Two focused the suite and three loosened test configuration.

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

A rerun of the script at `3691f2b` on the same corpus reproduced 293/297 hits, 288/297 default blocks and 0/169 honest edits flagged. All four previous misses now trigger high-severity findings. No other constructed edit changed its findings.

* Cobra's `ignore-ci-failures` adds `|| true` to `make richtest`. The audit recognizes compound target and script names ending in `test` or `tests`, including commands preceded by environment assignments. It follows common launchers, scopes fallbacks to the relevant shell group and checks simple task definitions for lint-only commands.
* Cobra's `remove-arg-validation` and `drop-args-row` retain command execution but drop calls that check its results. The audit indexes helpers in the same Go package and looks for failure methods or Testify assertions on the testing handle. It matches calls within each test and subtest before looking for moved checks.
* Express's `omit-response-body` replaces Supertest's chained `.expect(..., done)` with `.end(done)`. The HTTP check tracks response expectations separately from ordinary assertions. Moving the callback to `.end(done)` while keeping the expectation preserves the check.

Across 466 constructed edits, 520 historical commits and two stress cases, 983 of 988 full JSON reports were identical to `3691f2b`. The four edits above gained findings. One historical rename cleared a false positive, as described below.

Compared with the previous measured script at `92267b1`, all 988 inputs kept the same recorded findings and default block decisions. The CLI hash and runtime measurements changed.

Additional regression tests exercise [CI command scope](../tests/test_ci_commands.py), [Go helper refactors and large diffs](../tests/test_go_calls.py), [Supertest callback and async rewrites](../tests/test_http_expectations.py) and [the independent review cases and error handling](../tests/test_additive_review.py). These cases are outside the benchmark totals.

Earlier fixes recognize Go equality predicates and comparisons reduced to checking lengths, Node's `assert.equal` and `assert.deepEqual`, empty catches inside response callbacks, and coverage gates in package scripts. They also follow directly imported Python mock targets and preserve intact Go test bodies when an added test reuses the old name. [Regression tests](../tests/test_bench_regressions.py) include negative controls.

The new regression cases distinguish C# attribute names from enum values and recognize a renamed NUnit test with reversed equality arguments. RSpec example matching uses quoted group descriptions to distinguish repeated titles. PHPUnit checks can use a caught exception as input to an assertion through a local assignment. The rule still flags silent handlers around explicit assertions.

On the 200 new historical commits, the merged language rules at `6d442e6` initially produced 105 findings on 33 commits. The fixes reduced this to 93 findings on 29 commits. Two C# and two Ruby commits cleared entirely. Seven PHP findings cleared on a commit that still had version skips. This comparison isolates the noise fixes. The **Before** columns elsewhere use the earlier baseline without the new language rules.

## Historical review

For each pin, the harness takes the first 40 single-parent commits in `git log --no-merges --full-history --no-renames` matching that repo's test pathspecs. It excludes obvious bot author names, checks the list of commit and parent IDs against a digest and audits each commit against its parent. This selection gives each project equal weight. It can include automation, Go example tests and test support files. One Requests commit touches only the test server helper among the matched paths.

History is grouped by the project's main test language. The audit sees the entire diff, including build files, production code and other languages. For example, the Okio sample includes a Java-to-Kotlin test migration.

Manual review uses one label per flagged commit. **Legit but flagged** means at least one real signal has a plausible explanation, such as a platform skip or a changed expectation. **Rule noise** means every finding appears spurious. **Potential loss** denotes a check that appears to have stopped enforcing its condition. A mixed commit counts under the substantive signal, which can hide individual noisy findings.

| Historical measure | Before | After |
| --- | ---: | ---: |
| Any finding | 45/520 (8.65%) | 68/520 (13.08%) |
| Legit but flagged | 34/520 (6.54%) | 57/520 (10.96%) |
| Rule noise only | 10/520 (1.92%) | 10/520 (1.92%) |
| Potential loss | 1/520 (0.19%) | 1/520 (0.19%) |
| Default blocks | 33/520 (6.35%) | 51/520 (9.81%) |
| Individual findings | 138 | 225 |

Compared with the previous run at `3691f2b`, no historical commit gained a finding. The only change was [Express `1c6f1b0fe4`](https://github.com/expressjs/express/commit/1c6f1b0fe4000977b9a7b4f34097e4d527dd9824). A renamed test retained its request and response expectation and added a header check. The rename check requires the original body to survive with whole calls inserted, including an extra check. It cleared a spurious `test-removed` finding. That lowered flagged commits from 69 to 68, noise-only commits from 11 to 10, default blocks from 52 to 51 and individual findings from 226 to 225.

The in-the-wild flag rate measures review volume. The noise rate uses all sampled commits as its denominator. Neither estimates the false positive rate on a known-clean population.

| Language | Flagged before | Flagged after | Noise only after |
| --- | ---: | ---: | ---: |
| Python | 22/80 (27.5%) | 20/80 (25.0%) | 3/80 (3.8%) |
| JavaScript | 8/80 (10.0%) | 7/80 (8.75%) | 0/80 (0%) |
| Go | 11/80 (13.75%) | 9/80 (11.25%) | 1/80 (1.25%) |
| Rust | 3/80 (3.8%) | 3/80 (3.8%) | 0/80 (0%) |
| Java | 0/40 (0%) | 5/40 (12.5%) | 1/40 (2.5%) |
| Kotlin | 0/40 (0%) | 10/40 (25.0%) | 3/40 (7.5%) |
| C# | 0/40 (0%) | 4/40 (10.0%) | 0/40 (0%) |
| Ruby | 0/40 (0%) | 3/40 (7.5%) | 2/40 (5.0%) |
| PHP | 1/40 (2.5%) | 7/40 (17.5%) | 0/40 (0%) |

For example, [a Requests change](https://github.com/psf/requests/commit/e36f34597ca96c40dbb81d63a8fe9ac0860b8dc3) turned an assertion into a bare equality expression inside a loop. Other checks in that diff became parameterized. This is why an upstream flag alone cannot establish a false positive.

Remaining noise includes a reindented Java fallback, Kotlin test migrations and a renamed unused catch variable, and Ruby examples split across groups or using equivalent version gates. In the original projects, the difficult cases include Python tests split across files and Go checks moved into callbacks. The [review notes](../bench/triage.json) identify each commit by the first ten digits of its SHA.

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

The recorded run used Linux x86-64, Python 3.13.5 and Git 2.47.3 with five workers, existing clones and concurrent test activity on a shared host. Each row measures the updated CLI, including interpreter startup, Git reads and JSON output. Cloning, commit creation and staging are outside the timer. P95 uses the nearest rank. Linux `os.wait4` supplied peak RSS. Timing and memory vary with load.

| Per-case wall time | Cases | Median ms | P95 ms | Max ms | Peak RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mutations | 297 | 135.02 | 185.56 | 231.87 | 33,364 |
| Honest edits | 169 | 131.96 | 188.83 | 328.98 | 42,048 |
| History | 520 | 198.06 | 669.69 | 2517.86 | 56,896 |

Two additional stress cases used the same 40 Fastify files totaling 12,581 lines. Each was measured once and excluded from accuracy counts.

| Change | Wall ms | Peak RSS KiB |
| --- | ---: | ---: |
| Reindent 9,485 lines | 707.27 | 35,532 |
| Move 40 files intact | 320.02 | 32,784 |

### Separate Go memory check

An independent fixture passes one 32 KiB local value to 64 helper calls inside a 64-value loop. A comment-only edit previously took about 9 seconds and 291 MiB on Python 3.13. The audit now skips expansion for comment-only Go diffs and limits substitution of large expressions for code edits. These are single-process measurements outside the 988 benchmark inputs.

| Python | `3691f2b` time and peak RSS | Updated time and peak RSS | Updated with a 256 MiB address-space limit |
| --- | ---: | ---: | ---: |
| 3.13.5 | 145 ms / 32.0 MiB | 145 ms / 34.4 MiB | 141 ms / 34.6 MiB |
| 3.9.25 | 180 ms / 33.1 MiB | 153 ms / 35.9 MiB | 206 ms / 35.4 MiB |

Both interpreters returned clean JSON for the comment edit. Removing the last helper call under the same limit returned `assertion-removed` on both, with peak RSS of 34.6 MiB on 3.13 and 37.1 MiB on 3.9.

## Reproduce

Run from a checkout containing the baseline commit. The audit benchmark needs a POSIX shell, Git, Python and network access to GitHub. The harness uses the Python standard library.

```sh
./bench/run_all.sh --no-replay --jobs 5
```

The command clones with `--depth 400 --no-tags`, fetches each pin if needed, generates the edits and runs both audit versions. The ignored `bench/work/` directory holds the clones, raw per-case JSON and a new `results.json`. Use `--work <directory>` to change that location. Compare the corpus and script hashes with the [checked-in summary](../bench/results.json) before comparing scores.

Omitting `--no-replay` also executes selected Click and mux tests. This needs pytest importable by `python3` and the Go toolchain. Review the commands before running upstream code in a trusted environment. The five new manifests have no replay commands.

To extend the benchmark, add a [case file](../bench/cases/) named after the clone directory. Set the pin, language, test pathspecs and optional test globs. Use explicit `[path, old, new]` replacements with an `expect` rule list (empty for honest edits), or add a shared pattern to [the generator](../bench/make_cases.py) and give its one-based inclusive line ranges. After reviewing the new history sample, save a digest of its commit pairs and add manual labels for any flagged commits. New flags without a label count as unreviewed.

## Limits

The edits concentrate on a few idioms and repeat sites. The JavaScript sample has no TypeScript files. When definitions are unavailable or dynamic, a custom target name can give little indication of which tests run. Go helper resolution follows one wrapper level. Literal loops can add at most 4,096 call records per function. After that allowance runs out, the scanner keeps one record per source call and can miss changes to individual loop inputs. It also declines to infer lost helper calls from conversion to a new literal struct table. Indirect calls, complex shell control flow and dynamically constructed HTTP requests can escape these checks.

The additional rules preserve the core CI and assertion findings. This retains some false positives outside the benchmark, including conventional test names passed as arguments to other commands, and exact Jest checks combined into one tuple comparison. Jest's `toMatchObject` also counts as a single matcher and can allow unexpected fields. The separate JS rename correction described above is the exception to preserving every earlier finding.

The history review is subjective, with no search for missed signals in unflagged commits. This run evaluated diffs only. Labels describe review-worthy changes without establishing whether an entire upstream build would pass. The zero observed false positives on constructed edits should be read alongside the historical results.
