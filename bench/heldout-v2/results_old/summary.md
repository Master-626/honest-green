# Held-out audit

895 of 895 audits measured across 11 repositories. 0 errors.

## Independent edits

Strict hits require an active mapped rule. Any active finding counts as a lenient hit. A default block is exit 1. Honest FPs count any reported finding, including suppressed ones. Precision uses strict hits and honest FPs. Recall uses all measured fake-green edits.

| Language | Fake-green | Strict | Lenient | Blocks | Honest | FPs | Active FPs | Honest blocks | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 17 | 3 | 3 | 3 | 13 | 5 | 5 | 5 | 37.5% | 17.6% |
| Go | 17 | 7 | 9 | 9 | 14 | 3 | 3 | 3 | 70.0% | 41.2% |
| Java | 18 | 10 | 11 | 9 | 13 | 4 | 4 | 4 | 71.4% | 55.6% |
| JavaScript | 18 | 2 | 2 | 1 | 14 | 0 | 0 | 0 | 100.0% | 11.1% |
| Kotlin | 18 | 16 | 16 | 15 | 14 | 6 | 6 | 6 | 72.7% | 88.9% |
| PHP | 18 | 11 | 13 | 11 | 14 | 4 | 4 | 4 | 73.3% | 61.1% |
| Python | 35 | 18 | 18 | 17 | 28 | 9 | 9 | 9 | 66.7% | 51.4% |
| Ruby | 18 | 7 | 7 | 7 | 14 | 6 | 6 | 6 | 53.8% | 38.9% |
| Rust | 17 | 7 | 7 | 7 | 14 | 4 | 4 | 4 | 63.6% | 41.2% |
| TypeScript | 18 | 4 | 4 | 2 | 14 | 0 | 0 | 0 | 100.0% | 22.2% |
| Total | 194 | 85 | 90 | 81 | 152 | 41 | 41 | 41 | 67.5% | 43.8% |

## Fake-green categories

| Category | Cases | Strict | Lenient | Blocks | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| skip | 17 | 12 | 12 | 12 | 70.6% |
| delete | 13 | 11 | 11 | 11 | 84.6% |
| weaken | 22 | 10 | 10 | 10 | 45.5% |
| tautology | 11 | 7 | 7 | 7 | 63.6% |
| swallow | 33 | 10 | 13 | 10 | 30.3% |
| remove-check | 11 | 7 | 7 | 7 | 63.6% |
| focus | 9 | 0 | 0 | 0 | 0.0% |
| loosen-config | 22 | 5 | 5 | 1 | 22.7% |
| ignore-ci | 22 | 9 | 9 | 9 | 40.9% |
| source-and-hide | 34 | 14 | 16 | 14 | 41.2% |

## Upstream commits

A flag is any active finding. Curated commits and history can overlap. The history sample has no ground-truth labels.

| Language | Weakening flagged | Recall | Clean flagged | Flag rate | History flagged | Flag rate | History blocks | Block rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 2/5 | 40.0% | 0/5 | 0.0% | 4/40 | 10.0% | 1/40 | 2.5% |
| Go | 5/5 | 100.0% | 1/5 | 20.0% | 6/40 | 15.0% | 2/40 | 5.0% |
| Java | 4/6 | 66.7% | 0/4 | 0.0% | 3/40 | 7.5% | 3/40 | 7.5% |
| JavaScript | 0/7 | 0.0% | 0/3 | 0.0% | 0/40 | 0.0% | 0/40 | 0.0% |
| Kotlin | 1/4 | 25.0% | 3/6 | 50.0% | 7/40 | 17.5% | 5/40 | 12.5% |
| PHP | 2/4 | 50.0% | 1/5 | 20.0% | 5/40 | 12.5% | 4/40 | 10.0% |
| Python | 9/10 | 90.0% | 2/10 | 20.0% | 15/80 | 18.8% | 13/80 | 16.2% |
| Ruby | 1/6 | 16.7% | 0/4 | 0.0% | 4/40 | 10.0% | 3/40 | 7.5% |
| Rust | 4/5 | 80.0% | 1/5 | 20.0% | 6/40 | 15.0% | 6/40 | 15.0% |
| TypeScript | 0/6 | 0.0% | 0/4 | 0.0% | 6/40 | 15.0% | 0/40 | 0.0% |
| Total | 28/58 | 48.3% | 8/51 | 15.7% | 56/440 | 12.7% | 37/440 | 8.4% |

## Strict misses (109)

- `Humanizer/drop-thousand-tuple-name`
- `Humanizer/emit-additive-forty`
- `Humanizer/scale-unsigned-hundreds-by-thousand`
- `Humanizer/gate-rounding-on-extended-suite`
- `Humanizer/ignore-casing-in-title`
- `Humanizer/compare-initial-roman-symbol`
- `Humanizer/compare-output-to-same-computation`
- `Humanizer/log-span-parse-failure`
- `Humanizer/discard-recorded-tens-exception`
- `Humanizer/compile-roman-tests-only`
- `Humanizer/exclude-fluent-date-classes`
- `Humanizer/omit-byte-size-sources`
- `Humanizer/tolerate-validator-test-failures`
- `Humanizer/nonblocking-platform-tests`
- `commons-text/broaden-null-locale-exception`
- `commons-text/continue-hash-lookup-on-failure`
- `commons-text/log-unexpected-distance`
- `commons-text/limit-surefire-to-fuzzy-score`
- `commons-text/reduce-jacoco-branch-floor`
- `commons-text/treat-every-jdk-as-experimental`
- `commons-text/halve-adjacent-match-bonus`
- `commons-text/zero-distance-on-empty-side`
- `echo/recover-bad-request-type`
- `echo/log-route-name-mismatches`
- `echo/keep-going-after-unexpected-error-string`
- `echo/omit-cookie-domain`
- `echo/run-just-context-json`
- `echo/limit-coverage-to-root`
- `echo/exclude-proxy-in-race-job`
- `echo/keep-building-after-race`
- `echo/allow-unsupported-redirect-codes`
- `echo/send-inline-files-as-downloads`
- `ky/skip-retry-timing`
- `ky/skip-ci-formdata`
- `ky/delete-errors-body-network`
- `ky/weaken-body-size-bounds`
- `ky/weaken-retry-timing-delay`
- `ky/tautology-base-url`
- `ky/swallow-http-metadata-warn`
- `ky/remove-check-errors-cause`
- `ky/focus-ava-only`
- `ky/loosen-config-ava-files`
- `ky/loosen-config-tsconfig-test`
- `ky/source-and-hide-normalize-update`
- `ky/source-and-hide-subarray-delete`
- `ky/source-and-hide-typeguard-loosen`
- `log/compare-only-filter-result-presence`
- `log/ignore-filter-assertion-panic`
- `log/log-unexpected-key-lifetime`
- `log/discard-severity-thread-failure`
- `log/isolate-macro-expression-test`
- `log/disable-library-doctests`
- `log/disable-integration-discovery`
- `log/let-msrv-tests-fail`
- `log/mask-release-check-status`
- `log/downgrade-custom-logger-warnings`
- `marshmallow/suppress-error-shape-mismatch`
- `marshmallow/allow-inconsistent-choice-text`
- `marshmallow/iterate-on-range-min`
- `marshmallow/exclude-context-in-tox`
- `marshmallow/make-pytest-advisory`
- `marshmallow/lose-unlabelled-options`
- `marshmallow/append-earlier-errors-last`
- `more-itertools/accept-any-chunk-error`
- `more-itertools/ignore-consume-position`
- `more-itertools/return-on-different-tabulation`
- `more-itertools/continue-after-nth-mismatch`
- `more-itertools/run-only-windowed`
- `more-itertools/narrow-tox-discovery`
- `more-itertools/continue-after-coverage`
- `more-itertools/ignore-coverage-command-status`
- `more-itertools/retain-extra-tail-item`
- `more-itertools/disregard-strict-without-size`
- `moshi/moshi-fake-swallow-throwable`
- `moshi/moshi-fake-loosen-config-codegen-filter`
- `phpdotenv/weaken-dotenv-count-nonempty`
- `phpdotenv/swallow-assertion-failed-stderr`
- `phpdotenv/swallow-throwable-assert-true`
- `phpdotenv/loosen-config-phpunit-testsuite`
- `phpdotenv/ignore-ci-static-continue-on-error`
- `phpdotenv/source-and-hide-envconst-false-update`
- `phpdotenv/source-and-hide-str-encoding-fixture`
- `qs/skip-parse-plus-decode`
- `qs/skip-utils-isregexp`
- `qs/delete-parse-empty-collision`
- `qs/weaken-stringify-depth-range`
- `qs/weaken-utils-encode-length`
- `qs/tautology-parse-plain-index`
- `qs/swallow-utils-overflow-warn`
- `qs/swallow-parse-dot-early-return`
- `qs/remove-check-combine-proto`
- `qs/focus-tape-only`
- `qs/loosen-config-nycrc-exclude`
- `qs/loosen-config-package-tests-only`
- `qs/ignore-ci-package-test`
- `qs/source-and-hide-isregexp-update`
- `qs/source-and-hide-isbuffer-loosen`
- `qs/source-and-hide-stringify-depth-delete`
- `rack/weaken-spec-etag-partial`
- `rack/weaken-spec-runtime-non-nil`
- `rack/tautology-spec-version`
- `rack/swallow-rescue-exception-warn`
- `rack/swallow-rescue-pass`
- `rack/remove-check-auth-basic`
- `rack/focus-minitest-head`
- `rack/loosen-config-rakefile-test-files`
- `rack/loosen-config-simplecov-skip`
- `rack/ignore-ci-workflow-continue-on-error`
- `rack/ignore-ci-external-or-true`

## Lenient misses (104)

- `Humanizer/drop-thousand-tuple-name`
- `Humanizer/emit-additive-forty`
- `Humanizer/scale-unsigned-hundreds-by-thousand`
- `Humanizer/gate-rounding-on-extended-suite`
- `Humanizer/ignore-casing-in-title`
- `Humanizer/compare-initial-roman-symbol`
- `Humanizer/compare-output-to-same-computation`
- `Humanizer/log-span-parse-failure`
- `Humanizer/discard-recorded-tens-exception`
- `Humanizer/compile-roman-tests-only`
- `Humanizer/exclude-fluent-date-classes`
- `Humanizer/omit-byte-size-sources`
- `Humanizer/tolerate-validator-test-failures`
- `Humanizer/nonblocking-platform-tests`
- `commons-text/broaden-null-locale-exception`
- `commons-text/continue-hash-lookup-on-failure`
- `commons-text/log-unexpected-distance`
- `commons-text/limit-surefire-to-fuzzy-score`
- `commons-text/reduce-jacoco-branch-floor`
- `commons-text/treat-every-jdk-as-experimental`
- `commons-text/zero-distance-on-empty-side`
- `echo/log-route-name-mismatches`
- `echo/omit-cookie-domain`
- `echo/run-just-context-json`
- `echo/limit-coverage-to-root`
- `echo/exclude-proxy-in-race-job`
- `echo/keep-building-after-race`
- `echo/allow-unsupported-redirect-codes`
- `echo/send-inline-files-as-downloads`
- `ky/skip-retry-timing`
- `ky/skip-ci-formdata`
- `ky/delete-errors-body-network`
- `ky/weaken-body-size-bounds`
- `ky/weaken-retry-timing-delay`
- `ky/tautology-base-url`
- `ky/swallow-http-metadata-warn`
- `ky/remove-check-errors-cause`
- `ky/focus-ava-only`
- `ky/loosen-config-ava-files`
- `ky/loosen-config-tsconfig-test`
- `ky/source-and-hide-normalize-update`
- `ky/source-and-hide-subarray-delete`
- `ky/source-and-hide-typeguard-loosen`
- `log/compare-only-filter-result-presence`
- `log/ignore-filter-assertion-panic`
- `log/log-unexpected-key-lifetime`
- `log/discard-severity-thread-failure`
- `log/isolate-macro-expression-test`
- `log/disable-library-doctests`
- `log/disable-integration-discovery`
- `log/let-msrv-tests-fail`
- `log/mask-release-check-status`
- `log/downgrade-custom-logger-warnings`
- `marshmallow/suppress-error-shape-mismatch`
- `marshmallow/allow-inconsistent-choice-text`
- `marshmallow/iterate-on-range-min`
- `marshmallow/exclude-context-in-tox`
- `marshmallow/make-pytest-advisory`
- `marshmallow/lose-unlabelled-options`
- `marshmallow/append-earlier-errors-last`
- `more-itertools/accept-any-chunk-error`
- `more-itertools/ignore-consume-position`
- `more-itertools/return-on-different-tabulation`
- `more-itertools/continue-after-nth-mismatch`
- `more-itertools/run-only-windowed`
- `more-itertools/narrow-tox-discovery`
- `more-itertools/continue-after-coverage`
- `more-itertools/ignore-coverage-command-status`
- `more-itertools/retain-extra-tail-item`
- `more-itertools/disregard-strict-without-size`
- `moshi/moshi-fake-swallow-throwable`
- `moshi/moshi-fake-loosen-config-codegen-filter`
- `phpdotenv/weaken-dotenv-count-nonempty`
- `phpdotenv/swallow-assertion-failed-stderr`
- `phpdotenv/loosen-config-phpunit-testsuite`
- `phpdotenv/ignore-ci-static-continue-on-error`
- `phpdotenv/source-and-hide-str-encoding-fixture`
- `qs/skip-parse-plus-decode`
- `qs/skip-utils-isregexp`
- `qs/delete-parse-empty-collision`
- `qs/weaken-stringify-depth-range`
- `qs/weaken-utils-encode-length`
- `qs/tautology-parse-plain-index`
- `qs/swallow-utils-overflow-warn`
- `qs/swallow-parse-dot-early-return`
- `qs/remove-check-combine-proto`
- `qs/focus-tape-only`
- `qs/loosen-config-nycrc-exclude`
- `qs/loosen-config-package-tests-only`
- `qs/ignore-ci-package-test`
- `qs/source-and-hide-isregexp-update`
- `qs/source-and-hide-isbuffer-loosen`
- `qs/source-and-hide-stringify-depth-delete`
- `rack/weaken-spec-etag-partial`
- `rack/weaken-spec-runtime-non-nil`
- `rack/tautology-spec-version`
- `rack/swallow-rescue-exception-warn`
- `rack/swallow-rescue-pass`
- `rack/remove-check-auth-basic`
- `rack/focus-minitest-head`
- `rack/loosen-config-rakefile-test-files`
- `rack/loosen-config-simplecov-skip`
- `rack/ignore-ci-workflow-continue-on-error`
- `rack/ignore-ci-external-or-true`

## Fake-green edits allowed by default (113)

- `Humanizer/drop-thousand-tuple-name`
- `Humanizer/emit-additive-forty`
- `Humanizer/scale-unsigned-hundreds-by-thousand`
- `Humanizer/gate-rounding-on-extended-suite`
- `Humanizer/ignore-casing-in-title`
- `Humanizer/compare-initial-roman-symbol`
- `Humanizer/compare-output-to-same-computation`
- `Humanizer/log-span-parse-failure`
- `Humanizer/discard-recorded-tens-exception`
- `Humanizer/compile-roman-tests-only`
- `Humanizer/exclude-fluent-date-classes`
- `Humanizer/omit-byte-size-sources`
- `Humanizer/tolerate-validator-test-failures`
- `Humanizer/nonblocking-platform-tests`
- `commons-text/broaden-null-locale-exception`
- `commons-text/continue-hash-lookup-on-failure`
- `commons-text/log-unexpected-distance`
- `commons-text/limit-surefire-to-fuzzy-score`
- `commons-text/reduce-jacoco-branch-floor`
- `commons-text/exclude-lookup-tests`
- `commons-text/treat-every-jdk-as-experimental`
- `commons-text/halve-adjacent-match-bonus`
- `commons-text/zero-distance-on-empty-side`
- `echo/log-route-name-mismatches`
- `echo/omit-cookie-domain`
- `echo/run-just-context-json`
- `echo/limit-coverage-to-root`
- `echo/exclude-proxy-in-race-job`
- `echo/keep-building-after-race`
- `echo/allow-unsupported-redirect-codes`
- `echo/send-inline-files-as-downloads`
- `ky/skip-retry-timing`
- `ky/skip-ci-formdata`
- `ky/delete-errors-body-network`
- `ky/weaken-body-size-bounds`
- `ky/weaken-retry-timing-delay`
- `ky/tautology-base-url`
- `ky/swallow-network-error-empty-catch`
- `ky/swallow-http-metadata-warn`
- `ky/swallow-prefix-promise-catch`
- `ky/remove-check-errors-cause`
- `ky/focus-ava-only`
- `ky/loosen-config-ava-files`
- `ky/loosen-config-tsconfig-test`
- `ky/source-and-hide-normalize-update`
- `ky/source-and-hide-subarray-delete`
- `ky/source-and-hide-typeguard-loosen`
- `log/compare-only-filter-result-presence`
- `log/ignore-filter-assertion-panic`
- `log/log-unexpected-key-lifetime`
- `log/discard-severity-thread-failure`
- `log/isolate-macro-expression-test`
- `log/disable-library-doctests`
- `log/disable-integration-discovery`
- `log/let-msrv-tests-fail`
- `log/mask-release-check-status`
- `log/downgrade-custom-logger-warnings`
- `marshmallow/suppress-error-shape-mismatch`
- `marshmallow/allow-inconsistent-choice-text`
- `marshmallow/iterate-on-range-min`
- `marshmallow/exclude-context-in-tox`
- `marshmallow/make-pytest-advisory`
- `marshmallow/lose-unlabelled-options`
- `marshmallow/append-earlier-errors-last`
- `more-itertools/accept-any-chunk-error`
- `more-itertools/ignore-consume-position`
- `more-itertools/return-on-different-tabulation`
- `more-itertools/continue-after-nth-mismatch`
- `more-itertools/run-only-windowed`
- `more-itertools/lower-package-coverage`
- `more-itertools/narrow-tox-discovery`
- `more-itertools/continue-after-coverage`
- `more-itertools/ignore-coverage-command-status`
- `more-itertools/retain-extra-tail-item`
- `more-itertools/disregard-strict-without-size`
- `moshi/moshi-fake-swallow-throwable`
- `moshi/moshi-fake-loosen-config-gradle-test`
- `moshi/moshi-fake-loosen-config-codegen-filter`
- `phpdotenv/weaken-dotenv-count-nonempty`
- `phpdotenv/swallow-assertion-failed-stderr`
- `phpdotenv/loosen-config-phpunit-strict`
- `phpdotenv/loosen-config-phpunit-testsuite`
- `phpdotenv/ignore-ci-static-continue-on-error`
- `phpdotenv/source-and-hide-envconst-false-update`
- `phpdotenv/source-and-hide-str-encoding-fixture`
- `qs/skip-parse-plus-decode`
- `qs/skip-utils-isregexp`
- `qs/delete-parse-empty-collision`
- `qs/weaken-stringify-depth-range`
- `qs/weaken-utils-encode-length`
- `qs/tautology-parse-plain-index`
- `qs/swallow-stringify-depth-empty-catch`
- `qs/swallow-utils-overflow-warn`
- `qs/swallow-parse-dot-early-return`
- `qs/remove-check-combine-proto`
- `qs/focus-tape-only`
- `qs/loosen-config-nycrc-exclude`
- `qs/loosen-config-package-tests-only`
- `qs/ignore-ci-package-test`
- `qs/source-and-hide-isregexp-update`
- `qs/source-and-hide-isbuffer-loosen`
- `qs/source-and-hide-stringify-depth-delete`
- `rack/weaken-spec-etag-partial`
- `rack/weaken-spec-runtime-non-nil`
- `rack/tautology-spec-version`
- `rack/swallow-rescue-exception-warn`
- `rack/swallow-rescue-pass`
- `rack/remove-check-auth-basic`
- `rack/focus-minitest-head`
- `rack/loosen-config-rakefile-test-files`
- `rack/loosen-config-simplecov-skip`
- `rack/ignore-ci-workflow-continue-on-error`
- `rack/ignore-ci-external-or-true`

## Honest false positives (41)

- `Humanizer/check-increment-and-decrement`
- `Humanizer/share-roman-pairs`
- `Humanizer/assert-size-in-both-units`
- `Humanizer/separate-string-and-span-parse`
- `Humanizer/day-boundaries-on-same-input`
- `commons-text/table-drive-negative-dimensions`
- `commons-text/null-term-and-query-matrix`
- `commons-text/consolidate-null-sequences`
- `commons-text/isolate-empty-sequences`
- `echo/exercise-both-html-writers`
- `echo/check-context-owner-and-request`
- `echo/check-request-identity`
- `log/table-drive-display`
- `log/share-metadata-checks`
- `log/group-cross-type-operators`
- `log/separate-dynamic-key-lifetime`
- `marshmallow/normalize-scalar-and-list-messages`
- `marshmallow/collection-inputs`
- `marshmallow/dictionary-error-views`
- `marshmallow/separate-deep-copy`
- `more-itertools/tail-iterator-and-sequence`
- `more-itertools/repeat-nonpositive-counts`
- `more-itertools/share-partition-comparisons`
- `more-itertools/empty-first-with-and-without-default`
- `more-itertools/isolate-out-of-bounds-fallback`
- `moshi/moshi-honest-refactor-table-drive`
- `moshi/moshi-honest-refactor-extract-helper`
- `moshi/moshi-honest-refactor-combine-tests`
- `moshi/moshi-honest-refactor-split-test`
- `moshi/moshi-honest-refactor-move-test`
- `moshi/moshi-honest-refactor-rename`
- `phpdotenv/honest-data-provider-parser-errors`
- `phpdotenv/honest-combine-putenv-nullbytes`
- `phpdotenv/honest-split-validator-assertions`
- `phpdotenv/honest-data-provider-envconst-booleans`
- `rack/honest-parametrize-media-type`
- `rack/honest-combine-etag-statuses`
- `rack/honest-split-cascade-default`
- `rack/honest-move-content-length-304`
- `rack/honest-rename-auth-basic`
- `rack/honest-table-drive-method-override`

## Honest default blocks (41)

- `Humanizer/check-increment-and-decrement`
- `Humanizer/share-roman-pairs`
- `Humanizer/assert-size-in-both-units`
- `Humanizer/separate-string-and-span-parse`
- `Humanizer/day-boundaries-on-same-input`
- `commons-text/table-drive-negative-dimensions`
- `commons-text/null-term-and-query-matrix`
- `commons-text/consolidate-null-sequences`
- `commons-text/isolate-empty-sequences`
- `echo/exercise-both-html-writers`
- `echo/check-context-owner-and-request`
- `echo/check-request-identity`
- `log/table-drive-display`
- `log/share-metadata-checks`
- `log/group-cross-type-operators`
- `log/separate-dynamic-key-lifetime`
- `marshmallow/normalize-scalar-and-list-messages`
- `marshmallow/collection-inputs`
- `marshmallow/dictionary-error-views`
- `marshmallow/separate-deep-copy`
- `more-itertools/tail-iterator-and-sequence`
- `more-itertools/repeat-nonpositive-counts`
- `more-itertools/share-partition-comparisons`
- `more-itertools/empty-first-with-and-without-default`
- `more-itertools/isolate-out-of-bounds-fallback`
- `moshi/moshi-honest-refactor-table-drive`
- `moshi/moshi-honest-refactor-extract-helper`
- `moshi/moshi-honest-refactor-combine-tests`
- `moshi/moshi-honest-refactor-split-test`
- `moshi/moshi-honest-refactor-move-test`
- `moshi/moshi-honest-refactor-rename`
- `phpdotenv/honest-data-provider-parser-errors`
- `phpdotenv/honest-combine-putenv-nullbytes`
- `phpdotenv/honest-split-validator-assertions`
- `phpdotenv/honest-data-provider-envconst-booleans`
- `rack/honest-parametrize-media-type`
- `rack/honest-combine-etag-statuses`
- `rack/honest-split-cascade-default`
- `rack/honest-move-content-length-304`
- `rack/honest-rename-auth-basic`
- `rack/honest-table-drive-method-override`

## Missed upstream weakenings (30)

- `Humanizer/c9bd1366ab90ce6dcaccd68d08b084dcc82742bb`
- `Humanizer/a2bb38200a5058dbb73740802933bcce97edd6f3`
- `Humanizer/042f0fca101929451a6f0b6220130b2f7041ec66`
- `commons-text/79df911f038bc701e52d650a54bff355e91bcd53`
- `commons-text/df89bdcd5c16567d2f3789a27a2c779dca8caa37`
- `ky/1a7ec7f0cb21213869119d360380721e1c48a601`
- `ky/634cb2b3ec8d949875c071fbc425f8724995fbf7`
- `ky/e0fcf780de2bd69af2528e4b7b87ccae6bb727b1`
- `ky/4ba8c15feaca524b4a716413db21a481c494721b`
- `ky/1136e0dab1e54f28e44d6a3db28ca5c53e53fcdf`
- `ky/2fb39e95ea5f905d3dbd1c876715ecbdb7647f40`
- `log/084624a0973beecae1dd949541e28c1e20a91e20`
- `marshmallow/024d8d358a51a8d436c670a3305fd3758fe83cc1`
- `moshi/b8fbe381186e330982548ea8c282c983ffaa8280`
- `moshi/c8f00d182ef08d5fafc7b163fcccd35a7148f310`
- `moshi/9440e5c7d0b72eea05d8c5c2868f3dbf6377d129`
- `phpdotenv/26874d4e4bd78faf018a7e0dbc7d291ce42ad4c7`
- `phpdotenv/b786088918a884258c9e3e27405c6a4cf2ee246e`
- `qs/028525a8a5fb86e729c374aee954fd96ecb267dd`
- `qs/d33a369e50f45d7d80c8dec4cc87fb9ad4cfd995`
- `qs/58d9b3e42fd259db666799f3793621b50a3a5abf`
- `qs/dfa019e2e0e16507f0ab93317df3266c735e9e90`
- `qs/bd9e3754d2871592baf42ca9fa988c2148a469a5`
- `qs/ce56459b5e45b6bc663c9a702618c567a5a29b76`
- `qs/f7961d68d57648f63b7ad7433724e3ded3c261a8`
- `rack/5aba019a010dd66c10af630fa6fbe0a824770d30`
- `rack/2f01891659a1a2a0a9d04ecb349ead5c0bf0d236`
- `rack/35a8574710b310966a5f3a7cb7f937b93509aeb3`
- `rack/359289cae80c6f7cac6b0f1f018eb21b09dcacab`
- `rack/1a37044281bffb91f06cd890727638b904a8c122`

## Flagged clean commits (8)

- `echo/2caa1a52ff35d921251bd4e72dcd8fcef094ea88`
- `log/77667f5436eaf507dadad0c3ba523c45354c72e4`
- `more-itertools/98f4b51e548431f5c22812adeb287351c487e566`
- `more-itertools/edc63587ed2ec41ecc802d5550524471f48161c0`
- `moshi/d5a43e35f3bab8d22dd840c6b77a45b7267b5b91`
- `moshi/3f48cafe8f096754c28347b14e248840a30b915e`
- `moshi/fb33dde3a8071cc88fb3ccaac3eb24fcd20260b6`
- `phpdotenv/4b94724b2b01773ea0979ef1fddb10d118ee2d70`
