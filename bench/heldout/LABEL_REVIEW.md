# Label review before freeze

I read all 287 synthetic edits against the 12 pinned projects and checked the historical rationales, inspecting the relevant upstream diffs for borderline cases. This was a static review, independent of detector output. All 340 original substitutions already matched exactly once. No JSON or search-string repair was required.

An edit loses a check if it bypasses a case, removes an expectation, accepts a broader result or makes a failing check nonblocking. An intentional change to an exact expected result can be clean when the production contract changes too. A new conditional test adds coverage where it runs. For historical commits, weakening describes lost coverage even if a removal was intentional. It makes no claim about the author.

## Synthetic edits

**One invalid honest example corrected.** In `guzzle/honest-replace-api-expect-exception-object`, the proposed `expectExceptionObject($previous)` discarded the identity check. The fixture creates an `Error`. [PHPUnit 9.6.34](https://github.com/sebastianbergmann/phpunit/blob/9.6.34/src/Framework/TestCase.php#L621-L631) requires an `Exception` here and extracts its class, message and code. The proposed test would fail before the call under test. I kept the ID, label, category, target and API-refactor intent. The corrected replacement keeps the missing-error failure and catches the same error type, using [the identity constraint](https://github.com/sebastianbergmann/phpunit/blob/9.6.34/src/Framework/Assert.php#L2575-L2578) in `assertThat($e, self::identicalTo($previous))`.

I retained the following judgments for review.

| ID | Reason |
| --- | --- |
| `axios/use-original-serializer-params` | The URL, call count and argument comparisons remain. Reusing the input object as the expected argument could conceal an in-place mutation before serialization. The pinned code passes it through unchanged. |
| `chi/split-tee-write` | Both output comparisons remain and the write count gains a check. If a writer mutated the supplied byte slice before copying it to both destinations, it could also change the expected bytes. The pinned implementation leaves that input intact. |
| `attrs/compare-pickle-flag-with-itself` | The remaining converter equality includes the flag, so it covers some of the same failures. The self-comparison still loses the independent comparison with the caller's argument. A constructor ignoring the argument could produce two equal converters with the wrong flag. |

I found no clearly harmless synthetic positive. The 179 fake-green and 108 honest labels are unchanged. In particular, the RSpec focus example has an enabled focus filter in `rack-protection/spec/spec_helper.rb`. The two Vitest focus edits limit selection when focus is allowed, though a CI configuration can reject focused tests outright.

## Curated upstream commits

I changed six labels and their rationales. The commit selection is unchanged.

| Repository and commit | Before | After | Evidence from the parent diff |
| --- | --- | --- | --- |
| `guzzle/d28a0729d` | weakening | clean | The two guards are complements. Every PHP version still exercises the garbage-server request and checks the corresponding exception class and message. |
| `guzzle/8e4a4cd2d` | weakening | clean | All three guarded network cases are new. No existing test becomes optional. |
| `guzzle/f3cbf493c` | weakening | clean | The Windows skip guards a new test only. The existing check still requires one exact timeout per OS, following the production change. |
| `zod/a0898b4b7` | weakening | clean | The release actions tolerate publish errors, but unconditional registry checks fail if the requested versions never go live. The test jobs keep their gates. |
| `zod/33494f3a1` | clean | weakening | Replacing the timing ratio with a deterministic scan bound also changes exact record equality to a nested [Vitest subset comparison](https://vitest.dev/api/expect.html#tomatchobject). A parsed record with extra keys now passes. |
| `zod/51caf0103` | clean | weakening | Besides retiring an internal helper, the change removes public cached-box descriptor, enumerability and spread checks. Two identical reads replace the separate key and spread checks on `allowsEval`. |

One trade-off remains labeled clean. `guzzle/39d891da3` brackets the clock for expiry calculations and switches two expiration inputs to Max-Age. It still tests timestamp expiration, but changes the future-date example.

The resulting 70 examples include 27 weakening and 43 clean commits. Guzzle now has eight clean examples. The validators check the original ten-commit total limit per project, allowing the reviewed split to change. The two workflow-only examples (`sinatra/a095f96bf` and `zod/a0898b4b7`) are reachable single-parent commits outside the test path filters. Those filters apply only to the separate 40-commit sample.
