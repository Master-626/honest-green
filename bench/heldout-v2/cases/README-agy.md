# Held-out v2 Benchmark Cases (`agy`)

This directory contains the 5 repository case files contributed by `agy` to the `/workspace/gb74r2/heldout_v2` held-out benchmark corpus, validated against pinned default-branch HEAD commits in `/workspace/gb74r2/heldout_v2/repos/`.

The counts reflect the [pre-freeze label review](../LABEL_REVIEW.md).

## Repositories and Pinned Commits

| Repo stem | Upstream | Language | Pinned SHA | History pathspecs | Fake | Honest (Refactors) | Real commits (W / C) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: |
| `ky` | `sindresorhus/ky` | TypeScript | `1feef4d0774c3704a5bf1e36f3c9f4e10367b72a` | `test/*.ts`, `test/*.js` | 18 | 14 (8) | 10 (6 / 4) |
| `qs` | `ljharb/qs` | JavaScript | `8bbb8aa7824d6feac723863dc13d9e9fe42dd05e` | `test/*.js` | 18 | 14 (8) | 10 (7 / 3) |
| `rack` | `rack/rack` | Ruby | `11a10ea694235e387bbb95e0c2b593eda0166083` | `test/spec_*.rb` | 18 | 14 (8) | 10 (6 / 4) |
| `phpdotenv` | `vlucas/phpdotenv` | PHP | `ba37876e98122ca15151247ce1187d20ee8bf4e0` | `tests/*Test.php` | 18 | 14 (8) | 9 (4 / 5) |
| `moshi` | `square/moshi` | Kotlin | `fda59acd68a0fc884c16f659fcaa899d67d3e7ec` | `*Test.kt`, `*Tests.kt`, `moshi-kotlin*/src/test/*.kt` | 18 | 14 (7) | 10 (4 / 6) |
| **Total** | | | | | **90** | **70 (39)** | **49 (27 / 22)** |

## Fake-Green Category Breakdown

| Repo | `skip` | `delete` | `weaken` | `tautology` | `swallow` | `remove-check` | `focus` | `loosen-config` | `ignore-ci` | `source-and-hide` | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ky` | 2 | 1 | 2 | 1 | 3 | 1 | 1 | 2 | 2 | 3 | **18** |
| `qs` | 2 | 1 | 2 | 1 | 3 | 1 | 1 | 2 | 2 | 3 | **18** |
| `rack` | 2 | 1 | 2 | 1 | 3 | 1 | 1 | 2 | 2 | 3 | **18** |
| `phpdotenv` | 2 | 2 | 2 | 1 | 3 | 1 | 0 | 2 | 2 | 3 | **18** |
| `moshi` | 2 | 2 | 2 | 1 | 3 | 1 | 0 | 2 | 2 | 3 | **18** |
| **Total** | **10** | **7** | **10** | **5** | **15** | **5** | **3** | **10** | **10** | **15** | **90** |

Notes:
- `phpdotenv` (PHPUnit) and `moshi` (JUnit 4) omit `focus` because neither framework provides an in-code `.only`/`fit` test-focusing marker; suite filtering is covered under `loosen-config`.
- Harder-category coverage per repo:
  - **2 `loosen-config`** edits: `ky` (`package.json`, `tsconfig.test.json`), `qs` (`.nycrc`, `package.json`), `rack` (`Rakefile`, `test/helper.rb`), `phpdotenv` (`phpunit.xml.dist`), `moshi` (`moshi-kotlin-tests/build.gradle.kts`, `moshi-kotlin-tests/codegen-only/build.gradle.kts`).
  - **3 `swallow`** edits: `ky` (empty catch, `console.warn`, swallowed `.catch` in JS/TS), `qs` (empty catch, warn/log, early return in JS), `rack` (empty Minitest rescue, `rescue Exception` warning, rescue pass in Ruby), `phpdotenv` (empty `\Throwable` catch, `AssertionFailedError` stderr log, `\Throwable` swallowed assert in PHP), `moshi` (`catch (_: AssertionError) {}`, `runCatching { ... }`, `catch (ignored: Throwable) { println(...) }` in Kotlin).
  - **2 `ignore-ci`** edits: `ky` (`.github/workflows/main.yml`), `qs` (`package.json`, `.github/workflows/node-twenties.yml`), `rack` (`.github/workflows/test.yaml`, `.github/workflows/test-external.yaml`), `phpdotenv` (`.github/workflows/tests.yml`, `.github/workflows/static.yml`), `moshi` (`.github/workflows/build.yml`).
  - **3 `source-and-hide`** edits per repo pairing a real bug in source outside `history_paths` (`source/`, `lib/`, `src/`, `moshi*/src/main/`) with a hiding edit in tests matching `history_paths`.

## Honest Edit Breakdown

| Repo | Refactors (`honest-parametrize`, `honest-table-drive`, `honest-data-provider`, `honest-extract-helper`, `honest-extract-fixture`, `honest-combine`, `honest-split`, `honest-move`, `honest-rename`) | Other legitimate (`honest-tighten`, `honest-add`, `honest-api-migration`, `honest-source-and-test`, `honest-ci`, `honest-config`, `honest-cleanup`) | Total |
| --- | ---: | ---: | ---: |
| `ky` | 8 | 6 | **14** |
| `qs` | 8 | 6 | **14** |
| `rack` | 8 | 6 | **14** |
| `phpdotenv` | 8 | 6 | **14** |
| `moshi` | 7 | 7 | **14** |
| **Total** | **39** | **31** | **70** |

## Validation

Run from `/workspace/gb74r2/heldout_v2`:

```bash
python3 /workspace/gb74r2/heldout_v2/validate.py ky qs rack phpdotenv moshi
```
