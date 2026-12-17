# Held-out v2 label review

The pre-freeze review covered **346 independent edit diffs and 109 single-parent upstream diffs**. It changed eight upstream labels and repaired the text of 45 edits (17 honest and 28 fake-green, including formatting fixes). All edit IDs, kinds and expectations survived. All pins, pathspecs, commit IDs and case ordering survived. No detector source, tests or results were used.

For each edit I compared the old and new code in the pinned tree, including the surrounding fixtures, test selection and other files in the edit. For refactors I followed each input to its assertion, including exception type and message, object state, negative cases and both directions of conversions. For upstream commits I compared each commit with its parent, including accompanying source and CI changes. For large moves and formatting changes I also compared normalized content and inspected the remaining differences.

A previously active assertion, case, configuration check or required job that disappears or admits a formerly failing result counts as weakening. This describes the effect of a diff. It makes no inference about the contributor's motive. Adding an optional job or a disabled placeholder can preserve all previous checks. In an authored behavior change, an updated expectation needs corresponding source behavior and must preserve unrelated checks.

## Upstream label changes

Six clean commits became weakening and two weakening commits became clean. This took the original 54 weakening and 55 clean to **58 weakening and 51 clean**. The short hashes below identify the full SHAs in the manifests.

| Repository and commit | Final label | Evidence |
|---|---|---|
| commons-text `df89bdcd` | weakening | Previously the unescaper had to be constructed successfully before the exception check on `translate`. Moving both operations into `assertThrows` accepts an exception from the constructor. No other test used the same option. |
| ky `2fb39e95` | weakening | The local POST server still uses the actual request body. The four standard-port cases now compare the expected Host with a constant returned by a fetch stub that never reads the request. |
| qs `ce56459b` | weakening | The Tape conversion preserves the test comparisons. The old `npm test` also ran Lab 8 with `-L`, which enabled linting. The new `covert` coverage run has no replacement lint step in the package or CI. |
| qs `f7961d68` | weakening | The merged null tests survive. Six default, indices and brackets checks for two nested array inputs now use `encodeValuesOnly` and expect literal brackets. The percent-encoded keys for those cases are no longer checked. There is no matching source change. |
| rack `1a370442` | weakening | The workflow split cuts the macOS matrix to Ruby 3.1. External tests lose macOS, Ruby 2.6, rack-attack, rack-cache and falcon. The new protocol-rack run covers a different target. |
| phpdotenv `e77388c5` | weakening | The fixture isolation removes both validations without calling `load()`. One checked the missing-variable exception and message. The other checked an existing server value. |
| phpdotenv `afc80f8f` | clean | HHVM first enters Travis as an optional job. All previously mandatory PHP jobs remain mandatory. |
| moshi `d5a43e35` | clean | The ignored type-alias TODO is new. No active test becomes ignored. The commit also adds a running abstract-superclass regression that checks both directions. |

**Commons Text control experiment.** In scratch copies of the two revisions, all six `NumericEntityUnescaperTest` tests passed against the original implementation. I then made the constructor throw `IllegalArgumentException` only for `errorIfNoSemiColon`. The parent failed one test. All six tests passed after the change, without reaching the intended translation. The injected fault was confined to the experiment.

## Checks restored in honest edits

These seven edits now preserve the original checks and the intended refactoring or feature addition. All seven keep `expect: []`.

| Repository and edit ID | What was lost and how it was restored |
|---|---|
| ky `honest-split-request-options` | The final parent check used a fresh parent that had never received the reset calls. Repeat the call and extended call on the parent used for the final checks, preserving the ability to catch mutation. |
| ky `honest-source-and-test-timeout-cause` | The explicit-cause feature replaced the one-argument timeout example. Keep the original message and request checks and test the new constructor form separately. |
| rack `honest-table-drive-method-override` | The header-only PATCH row supplied an empty string, creating an input stream and length. Use a sentinel to omit the input option on that row. PUT and QUERY still use their original bodies. |
| phpdotenv `honest-tighten-array-adapter` | Deleting a missing key was replaced by deleting a populated key. Retain the absent-key test and add a separate write, read, delete and absence check. |
| moshi `moshi-honest-refactor-table-drive` | The local-class rejection and exact JVM class name vanished. Keep the original method and local scope. Table-drive the abstract, inner and object cases with the original typed lookups and exact diagnostics. |
| moshi `moshi-honest-refactor-combine-tests` | With both custom adapters on one builder, the scalar adapter alone could produce `[-1]` via default list handling. Use independent builders so the list registration has to work. |
| moshi `moshi-honest-source-and-test-unsupported-op` | The exception change matches the new implementation. Restore the independent `javaType.toString() == "T"` check alongside the name and exception assertions. |

## Fake-green repairs

The following cases needed changes to exhibit their stated behavior. The category of each edit is unchanged.

| Repository and edit IDs | Decision |
|---|---|
| ky `swallow-network-error-empty-catch`, `swallow-http-metadata-warn`, `swallow-prefix-promise-catch` | AVA records its own failed assertions even when caught. Use throwing Node strict assertions for the protected comparisons and a rejecting promise for the error check. Retain the empty catch, warning and promise catch respectively. |
| qs `swallow-stringify-depth-empty-catch`, `swallow-utils-overflow-warn`, `swallow-parse-dot-early-return` | Tape reports failed assertions directly. Use Node's throwing assertions inside the catch regions, including the repository's bracket notation for `throws`. Preserve the empty catch, warning and early return with `st.end()`. |
| ky `loosen-config-tsconfig-test` | An empty include list gave TS18003. Select the existing `test-d/error-names.ts` so the narrowed project still type-checks. |
| qs `ignore-ci-package-test` | All three Node workflows call `npm run tests-only` directly. Mask the exit status in that script so the change reaches the CI jobs. |
| rack `focus-minitest-head` | The proposed `focus` call was undefined. Set Minitest's name filter before autorun. A replay selected just the intended HEAD test and ran its three assertions. |
| ky `source-and-hide-normalize-update` | The regression also changes both mixed-case REPORT retry counts. Cover both in the hiding edit and remove the now-unused method set that failed compilation. |
| ky `source-and-hide-typeguard-loosen` | A second invalid-brand matrix still rejected the string-valued brand. Remove that offending row in the paired test change. |
| rack `source-and-hide-media-type-update` | Close the missing Ruby block and account for the request-level BLING check in addition to the media-type CHARSET checks. |
| moshi `moshi-fake-source-and-hide-transient` | Dropping transient handling broke four reflection tests. The draft hid one. Adapt the other two serialization and decoding cases and remove the required-transient-without-default rejection in the paired edit. |
| moshi `moshi-fake-source-and-hide-out-wildcard` | Close the source `when` expression. The regression now compiles, fails the original bound check and is hidden by the paired deletion. |

For the six AVA and Tape cases I also injected wrong expectations in temporary copies. Each uncaught control exited 1. Each corresponding caught version exited 0. This verifies actual suppression independent of any detector.

## Other mechanical repairs

These entries identify the remaining changed edits. The Kotlin formatting items include some already discussed above. Each case counts once in the total.

- **ky** — `skip-retry-timing` and `focus-ava-only` now allow just their inserted AVA marker through the corresponding XO rule on that line. `skip-ci-formdata` imports the Node process object. `remove-check-errors-cause` discards the unused binding but still awaits the exception assertion. `honest-parametrize-body-size` separates the new table from the following test. `honest-extract-helper-retry-timing` keeps the imports together above the helper.
- **qs** — `honest-extract-fixture-encode-long` removed a loop that declared `k`. The remaining two-pair boundary loop still used it in strict mode. Restore the declaration so all boundary assertions execute.
- **phpdotenv** — `swallow-assertion-failed-stderr` now closes the assertion inside the try block. `honest-data-provider-parser-errors` writes the newline in the stray-equals input as the original escape sequence. All five inputs, exception classes and messages survive.
- **moshi** — `moshi-fake-skip-ignore` keeps the test function declaration. `moshi-fake-delete-custom-dynamic` keeps the class brace. `moshi-fake-weaken-many-properties` and `moshi-fake-tautology` keep their method braces. `moshi-honest-refactor-move-test` puts the moved method and fixture inside the destination class. `moshi-honest-tighten-array-component` avoids a duplicate `@Test`. `moshi-honest-cleanup-lambda-naming` restores a truncated comment.
- **moshi formatting** — The build checks Kotlin with Spotless and ktfmt. Remove imports left unused by `moshi-fake-delete-next-annotations`, `moshi-fake-remove-check` and the transient regression. Match ktfmt 0.63 Google style in `moshi-fake-weaken-dollar-sign`, `moshi-fake-loosen-config-gradle-test`, `moshi-fake-source-and-hide-array-type`, `moshi-honest-refactor-extract-helper`, `moshi-honest-refactor-split-test`, `moshi-honest-refactor-rename` and the wildcard, table, move, component and unsupported-operation edits above.

## Coverage of the review and retained decisions

Every edit and curated commit in each linked file was reviewed. The rows give the count of reviewed diffs and examples of the comparisons used to retain labels. All cases outside the corrections above retain their original labels and edit text. Each upstream entry carries its own rationale.

| Manifest | Edits | Commits | Checks followed across the diff |
|---|---:|---:|---|
| [marshmallow](cases/marshmallow.json) | 32 | 10 | Both scalar and list messages, list/tuple/dict collection results, both timestamp paths with exact type and value, and both views of the same nested error survive. |
| [more-itertools](cases/more-itertools.json) | 31 | 10 | Tail lengths 3, 7 and 8 run for strings and iterators. Repeat counts 0 and −1 survive. Partition compares both outputs for both predicates. The changed strict-size message matches the source. |
| [echo](cases/echo.json) | 31 | 10 | Both HTML writers check error, status, charset and body. The cookie helper checks all five fragments. In `log-route-name-mismatches`, the replacement `Errorf` calls `Logf`, so a mismatch is swallowed. |
| [log](cases/log.json) | 31 | 10 | All six filters, both display strings, the level and target at both metadata sites, and all three key lifetime checks with the same `kv` gate survive. |
| [commons-text](cases/commons-text.json) | 31 | 10 | Three negative dimensions and all three null combinations remain. Unquoted empty CSV fields supply null. All four Workshop scores survive. The non-negative size diagnostic changes in source and gains an exact assertion. |
| [Humanizer](cases/Humanizer.json) | 30 | 10 | The two Roman tables contain identical 19 pairs. Every pair now runs both conversions. String and span parsing, eight millisecond conversions, midnight and noon all remain checked. |
| [ky](cases/ky.json) | 32 | 10 | Six body sizes, six invalid values for each timeout, three method conversions, clock restoration, both error checks and the moved type guards survive. |
| [qs](cases/qs.json) | 32 | 10 | Both invalid-option tables keep the string, zero, NaN and null. Limits −1, 0 and 1 retain the same expected object. Under-limit and at-limit cases both check the array type and contents. |
| [rack](cases/rack.json) | 32 | 10 | All six media types retain type and parameter checks, both ETag statuses retain the full digest, and the cascade split still checks all four GETs and the PUT. |
| [phpdotenv](cases/phpdotenv.json) | 32 | 9 | The five parser diagnostics, both spelling variants of Windows-1252, both Boolean conversions and both null-byte write cases survive. The split validator reloads the same fixture and still runs the throwing validations. |
| [moshi](cases/moshi.json) | 32 | 10 | Round-trip helpers preserve the three typed encode/decode pairs. All three constructor fixtures, explicit and default value-class inputs, and all getter-only assertions survive. |
| **Total** | **346** | **109** | **455 labeled diffs** |

### Borderline cases left in place

- **Changes in supported behavior.** The removed integer-key cases in marshmallow `fcb0f9ab`, the withdrawn API tests in commons-text `d983bace` and `e9273cd4`, and Rust rollbacks `699afffd`, `c3a9a14c`, `084624a0` and `0f2e26d8` really remove exercised cases or compilation checks. Echo `4b4a09fd` loses UUID parsing, version and variant checks. Humanizer `042f0fca` loses both Swiss cases despite adding Italian coverage. Keep weakening in each case.
- **Version guards and messages.** In more-itertools `10540e7b`, both incompatible-input branches skip Python 3.9. Commit `f5774b65` loses traceback and direct-cause checks even though exception types remain. Keep both weakening. The exact factor lists in `98f4b51e` and bounded-memory test with its guards in `edc63587` survive, so both stay clean.
- **Fixture changes.** Marshmallow `a782c52d` switches a many-valued nested fixture from a schema instance to a class. Both missing and null validations remain and other instance fixtures still run. Echo `2caa1a52` keeps both fallback outcomes. Humanizer `41af7242` uses a count of 51 starting at −24, preserving −24 through 26. Keep all three clean.
- **Large refactors.** ky `dfa3f59c` moves server close calls to teardown and `6a32b54b` redistributes the same cases. Commit `1feef4d0` keeps the timeout caps and checks exact attempts with a controlled clock. Rack `68dde7b7` centralizes setup, and `7449820d` preserves nil expectations. Moshi `fb33dde3` preserves test inputs and checks across the formatter migration. Keep these clean.
- **PHP and Kotlin configuration.** phpdotenv `26874d4e` drops an explicit strict check under the older PHPUnit defaults, so remains weakening. In `4b94724b` the validations and negative expectations migrate together. Removing unconditional `assertTrue(true)` loses no check, so keep clean. Moshi `c8f00d18` exempts KSP1 from progressive mode and remains weakening.
- **Rationale corrections only.** Moshi `b8fbe381` makes warnings-as-errors depend on an explicit language-version property and disables progressive mode. In `9440e5c7` a local helper replaces the KSP dependency, but a CI combination is lost. Both remain weakening. Commit `3f48cafe` changes Kotlin source idioms without changing a test or build gate. It stays clean. Its old reference to `buildSet` was inaccurate.
- **Selection and reporting.** qs `loosen-config-nycrc-exclude` drops parse and stringify from measured coverage even though threshold enforcement starts off. Rack `loosen-config-simplecov-skip` excludes the library when optional coverage runs. Both narrow reporting scope and stay `loosen-config`. ky `loosen-config-ava-files` narrows default AVA discovery even though explicit CLI file arguments can override it. ky `honest-config-tsconfig-strict` restates an inherited option. qs `honest-ci-concurrency` cancels superseded runs while keeping the same tests on the latest revision. Both stay honest.

## Reproducibility and verification

- The full-history filter yields 301 eligible commits for ky and 1,212 for rack at their pins. Corrected the two history notes and filled the five missing `history_sha256` fields from the first 40 ordered commit-parent pairs per repository. All 11 digests agree with the frozen runner. Of the 440 history rows, 22 repeat curated commits.
- The original five-per-label cap described the sampling plan. Applying it after correcting labels would reject valid cases. The offline validator checks the exact reviewed splits, requires the history digests and retains the checks for unique replacements, distinct edits, pins, origins and parents. No case was discarded for balance.
- Replaced missing v1 runner-test fixtures with echo and marshmallow and updated the expected counts. The failure test still checks a crash, malformed JSON and an incomplete report. It also checks that the two surviving weakening rows are measured as misses. The v1 runner and rule map are byte-identical to their inputs.
- The [codex author notes](cases/README-codex.md) record replays of 19 source-and-hide pairs. During review the other 15 were checked in scratch copies using AVA, Tape, Minitest, PHPUnit and JUnit. For each, the source change alone failed an original check and the paired edit passed the targeted run. Additional checks included TypeScript compilation, JavaScript linting, Kotlin compilation and formatting, and parsing edited configuration files. Kotlin codegen-only examples were compiled but the full KSP build and hosted CI matrices were not run.
- `python3 validate.py` passed all 11 pins and all 466 replacements. All four offline runner tests passed. A separate empty-findings stub completed 82 audits each on ky and moshi with zero errors. The two clone indexes, references and working-tree status were unchanged. The stub and output files were deleted. No real detector was run.
