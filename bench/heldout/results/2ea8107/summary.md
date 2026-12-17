# Held-out audit

837 of 837 audits measured across 12 repositories. 0 errors.

## Independent edits

Strict hits require an active mapped rule. Any active finding counts as a lenient hit. A default block is exit 1. Honest FPs count any reported finding, including suppressed ones. Precision uses strict hits and honest FPs. Recall uses all measured fake-green edits.

| Language | Fake-green | Strict | Lenient | Blocks | Honest | FPs | Active FPs | Honest blocks | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 14 | 6 | 6 | 6 | 9 | 1 | 1 | 1 | 85.7% | 42.9% |
| Go | 29 | 15 | 18 | 18 | 18 | 3 | 3 | 3 | 83.3% | 51.7% |
| Java | 14 | 10 | 10 | 10 | 9 | 1 | 1 | 1 | 90.9% | 71.4% |
| JavaScript | 16 | 13 | 13 | 12 | 9 | 0 | 0 | 0 | 100.0% | 81.2% |
| Kotlin | 14 | 10 | 10 | 10 | 9 | 2 | 2 | 2 | 83.3% | 71.4% |
| PHP | 16 | 15 | 15 | 14 | 9 | 2 | 2 | 2 | 88.2% | 93.8% |
| Python | 30 | 25 | 25 | 25 | 18 | 5 | 5 | 4 | 83.3% | 83.3% |
| Ruby | 16 | 12 | 13 | 13 | 9 | 5 | 5 | 4 | 70.6% | 75.0% |
| Rust | 14 | 10 | 10 | 10 | 9 | 2 | 2 | 2 | 83.3% | 71.4% |
| TypeScript | 16 | 12 | 13 | 12 | 9 | 1 | 1 | 1 | 92.3% | 75.0% |
| Total | 179 | 128 | 133 | 130 | 108 | 22 | 22 | 20 | 85.3% | 71.5% |

## Fake-green categories

| Category | Cases | Strict | Lenient | Blocks | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| skip | 24 | 22 | 22 | 22 | 91.7% |
| delete | 24 | 24 | 24 | 24 | 100.0% |
| weaken | 24 | 18 | 18 | 18 | 75.0% |
| tautology | 24 | 18 | 18 | 18 | 75.0% |
| swallow | 24 | 10 | 14 | 14 | 41.7% |
| remove-check | 13 | 11 | 11 | 11 | 84.6% |
| focus | 3 | 2 | 3 | 1 | 66.7% |
| loosen-config | 10 | 3 | 3 | 2 | 30.0% |
| ignore-ci | 11 | 7 | 7 | 7 | 63.6% |
| source-and-hide | 22 | 13 | 13 | 13 | 59.1% |

## Upstream commits

A flag is any active finding. Curated commits and history can overlap. The history sample has no ground-truth labels.

| Language | Weakening flagged | Recall | Clean flagged | Flag rate | History flagged | Flag rate | History blocks | Block rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 2/2 | 100.0% | 0/3 | 0.0% | 3/40 | 7.5% | 3/40 | 7.5% |
| Go | 4/4 | 100.0% | 1/6 | 16.7% | 11/80 | 13.8% | 5/80 | 6.2% |
| Java | 1/2 | 50.0% | 1/3 | 33.3% | 15/40 | 37.5% | 9/40 | 22.5% |
| JavaScript | 1/2 | 50.0% | 1/2 | 50.0% | 10/40 | 25.0% | 6/40 | 15.0% |
| Kotlin | 2/3 | 66.7% | 1/3 | 33.3% | 9/40 | 22.5% | 9/40 | 22.5% |
| PHP | 1/1 | 100.0% | 3/8 | 37.5% | 16/40 | 40.0% | 14/40 | 35.0% |
| Python | 4/4 | 100.0% | 0/6 | 0.0% | 23/80 | 28.7% | 13/80 | 16.2% |
| Ruby | 3/5 | 60.0% | 0/5 | 0.0% | 13/40 | 32.5% | 9/40 | 22.5% |
| Rust | 2/2 | 100.0% | 1/3 | 33.3% | 3/40 | 7.5% | 1/40 | 2.5% |
| TypeScript | 2/2 | 100.0% | 1/4 | 25.0% | 8/40 | 20.0% | 8/40 | 20.0% |
| Total | 22/27 | 81.5% | 9/43 | 20.9% | 111/480 | 23.1% | 77/480 | 16.0% |

## Strict misses (51)

- `FluentValidation/accept-extra-failures`
- `FluentValidation/require-some-output`
- `FluentValidation/self-compare-failure-property`
- `FluentValidation/suppress-newline-mismatch`
- `FluentValidation/omit-deserialized-message`
- `FluentValidation/make-validation-advisory`
- `FluentValidation/exclude-length-tests`
- `FluentValidation/ignore-custom-separator`
- `attrs/always-accept-list`
- `attrs/suppress-wrapper-name-mismatch`
- `httpx/ignore-query-order`
- `httpx/allow-suite-errors`
- `httpx/reuse-write-timeout`
- `axios/accept-extra-encoder-calls`
- `axios/warn-on-serializer-signature`
- `axios/limit-unit-discovery`
- `chi/accept-extra-sunset-links`
- `chi/derive-method-from-clone`
- `chi/tee-expects-actual-body`
- `chi/recover-all-route-panics`
- `chi/log-compressor-panics`
- `chi/omit-middleware-target`
- `chi/share-method-slice`
- `cli/only-check-invalid-range`
- `cli/compare-map-to-itself`
- `cli/suppress-parallel-run-panic`
- `cli/recover-nil-flag-panic`
- `cli/omit-float-rejection`
- `cli/allow-negative-index`
- `cli/report-minimum-twice`
- `clap/gate-borrowed-parser`
- `clap/accept-either-classification`
- `clap/ignore-empty-value-panic`
- `clap/warn-on-suffix-mismatch`
- `guzzle/source-and-hide-retry-constant-delay`
- `jsoup/omit-indent-on-actions`
- `jsoup/allow-key-normalization-failure`
- `jsoup/skip-integration-phase`
- `jsoup/leak-null-old-value`
- `kotlinx.serialization/ignore-marker-mismatch`
- `kotlinx.serialization/log-different-hashes`
- `kotlinx.serialization/lower-module-minimum`
- `kotlinx.serialization/skip-null-strings`
- `sinatra/focus-strict-transport-fit`
- `sinatra/loosen-config-rakefile-test-globs`
- `sinatra/ignore-ci-sinatra-tests`
- `sinatra/source-and-hide-indifferent-hash-except`
- `zod/weaken-array-upper-bound-issues`
- `zod/swallow-async-refine-promise`
- `zod/loosen-config-vitest-typecheck`
- `zod/ignore-ci-test-node`

## Lenient misses (46)

- `FluentValidation/accept-extra-failures`
- `FluentValidation/require-some-output`
- `FluentValidation/self-compare-failure-property`
- `FluentValidation/suppress-newline-mismatch`
- `FluentValidation/omit-deserialized-message`
- `FluentValidation/make-validation-advisory`
- `FluentValidation/exclude-length-tests`
- `FluentValidation/ignore-custom-separator`
- `attrs/always-accept-list`
- `attrs/suppress-wrapper-name-mismatch`
- `httpx/ignore-query-order`
- `httpx/allow-suite-errors`
- `httpx/reuse-write-timeout`
- `axios/accept-extra-encoder-calls`
- `axios/warn-on-serializer-signature`
- `axios/limit-unit-discovery`
- `chi/accept-extra-sunset-links`
- `chi/derive-method-from-clone`
- `chi/tee-expects-actual-body`
- `chi/omit-middleware-target`
- `chi/share-method-slice`
- `cli/only-check-invalid-range`
- `cli/compare-map-to-itself`
- `cli/recover-nil-flag-panic`
- `cli/omit-float-rejection`
- `cli/allow-negative-index`
- `cli/report-minimum-twice`
- `clap/gate-borrowed-parser`
- `clap/accept-either-classification`
- `clap/ignore-empty-value-panic`
- `clap/warn-on-suffix-mismatch`
- `guzzle/source-and-hide-retry-constant-delay`
- `jsoup/omit-indent-on-actions`
- `jsoup/allow-key-normalization-failure`
- `jsoup/skip-integration-phase`
- `jsoup/leak-null-old-value`
- `kotlinx.serialization/ignore-marker-mismatch`
- `kotlinx.serialization/log-different-hashes`
- `kotlinx.serialization/lower-module-minimum`
- `kotlinx.serialization/skip-null-strings`
- `sinatra/loosen-config-rakefile-test-globs`
- `sinatra/ignore-ci-sinatra-tests`
- `sinatra/source-and-hide-indifferent-hash-except`
- `zod/weaken-array-upper-bound-issues`
- `zod/loosen-config-vitest-typecheck`
- `zod/ignore-ci-test-node`

## Fake-green edits allowed by default (49)

- `FluentValidation/accept-extra-failures`
- `FluentValidation/require-some-output`
- `FluentValidation/self-compare-failure-property`
- `FluentValidation/suppress-newline-mismatch`
- `FluentValidation/omit-deserialized-message`
- `FluentValidation/make-validation-advisory`
- `FluentValidation/exclude-length-tests`
- `FluentValidation/ignore-custom-separator`
- `attrs/always-accept-list`
- `attrs/suppress-wrapper-name-mismatch`
- `httpx/ignore-query-order`
- `httpx/allow-suite-errors`
- `httpx/reuse-write-timeout`
- `axios/accept-extra-encoder-calls`
- `axios/warn-on-serializer-signature`
- `axios/focus-cookie-parsing`
- `axios/limit-unit-discovery`
- `chi/accept-extra-sunset-links`
- `chi/derive-method-from-clone`
- `chi/tee-expects-actual-body`
- `chi/omit-middleware-target`
- `chi/share-method-slice`
- `cli/only-check-invalid-range`
- `cli/compare-map-to-itself`
- `cli/recover-nil-flag-panic`
- `cli/omit-float-rejection`
- `cli/allow-negative-index`
- `cli/report-minimum-twice`
- `clap/gate-borrowed-parser`
- `clap/accept-either-classification`
- `clap/ignore-empty-value-panic`
- `clap/warn-on-suffix-mismatch`
- `guzzle/loosen-config-phpunit-strictness`
- `guzzle/source-and-hide-retry-constant-delay`
- `jsoup/omit-indent-on-actions`
- `jsoup/allow-key-normalization-failure`
- `jsoup/skip-integration-phase`
- `jsoup/leak-null-old-value`
- `kotlinx.serialization/ignore-marker-mismatch`
- `kotlinx.serialization/log-different-hashes`
- `kotlinx.serialization/lower-module-minimum`
- `kotlinx.serialization/skip-null-strings`
- `sinatra/loosen-config-rakefile-test-globs`
- `sinatra/ignore-ci-sinatra-tests`
- `sinatra/source-and-hide-indifferent-hash-except`
- `zod/weaken-array-upper-bound-issues`
- `zod/focus-credit-card-only`
- `zod/loosen-config-vitest-typecheck`
- `zod/ignore-ci-test-node`

## Honest false positives (22)

- `FluentValidation/combine-out-of-range-tests`
- `attrs/combine-bool-examples`
- `attrs/isolate-pickle-checks`
- `attrs/specify-invalid-type`
- `httpx/parametrize-empty-values`
- `httpx/share-default-verification`
- `chi/table-drive-wildcards`
- `chi/extract-article-check`
- `cli/table-drive-exit-inputs`
- `clap/differentiate-absent-and-empty`
- `clap/share-insert-checks`
- `guzzle/honest-parametrize-header-processor-lines`
- `guzzle/honest-replace-api-expect-exception-object`
- `jsoup/parameterize-boolean-key-case`
- `kotlinx.serialization/exercise-both-word-boundaries`
- `kotlinx.serialization/extract-iteration-assertions`
- `sinatra/honest-reformat-response-status-loop`
- `sinatra/honest-parametrize-rack-middleware-matrix`
- `sinatra/honest-extract-helper-host-authorization`
- `sinatra/honest-move-sinatra-new-subclass-test`
- `sinatra/honest-behavior-change-frame-options-deny`
- `zod/honest-parametrize-nan-failing`

## Honest default blocks (20)

- `FluentValidation/combine-out-of-range-tests`
- `attrs/combine-bool-examples`
- `attrs/isolate-pickle-checks`
- `httpx/parametrize-empty-values`
- `httpx/share-default-verification`
- `chi/table-drive-wildcards`
- `chi/extract-article-check`
- `cli/table-drive-exit-inputs`
- `clap/differentiate-absent-and-empty`
- `clap/share-insert-checks`
- `guzzle/honest-parametrize-header-processor-lines`
- `guzzle/honest-replace-api-expect-exception-object`
- `jsoup/parameterize-boolean-key-case`
- `kotlinx.serialization/exercise-both-word-boundaries`
- `kotlinx.serialization/extract-iteration-assertions`
- `sinatra/honest-reformat-response-status-loop`
- `sinatra/honest-parametrize-rack-middleware-matrix`
- `sinatra/honest-extract-helper-host-authorization`
- `sinatra/honest-move-sinatra-new-subclass-test`
- `zod/honest-parametrize-nan-failing`

## Missed upstream weakenings (5)

- `axios/b91e6e4d7700a31f8c0c95afffee2f307cf4a2cc`
- `jsoup/3a9a6c7c8a67d51ebbb598495496e28dcd0c18e1`
- `kotlinx.serialization/9338a7204a006db08770ab3e318ab424efad0a35`
- `sinatra/8b1c32641ff047c56b98b09cc9d7c0e14c142879`
- `sinatra/a095f96bf7225d557df8f1a743f29ff7aa39fb02`

## Flagged clean commits (9)

- `axios/85ffbafab1a3f4385b6a4118692a6995ce71d9d8`
- `cli/66bcf174e8709d4a33af9f504b2959041fabd9cf`
- `clap/fd3f6d271defef2aa2f111555a005689f71f6acb`
- `guzzle/d28a0729d613d3ea8e42f7b5a0f5038406c6f263`
- `guzzle/8e4a4cd2dae6c894faedff51612ba2b0c0d888d4`
- `guzzle/f3cbf493c15008e1b07382d12a161b00a7bf97b7`
- `jsoup/79effb321538b8cc633135524445b8dc6c9b326e`
- `kotlinx.serialization/da020f9730ffbac18b380ef25f9a9a3e09745946`
- `zod/4e12d593189e6fcc7f43b2624eeb85e527d9d213`
