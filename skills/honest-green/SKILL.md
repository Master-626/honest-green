---
name: honest-green
description: Audit Git changes for weakened tests and replay original tests against current code. Use after making tests pass, before committing, when reviewing agent-written diffs/PRs, or when the user asks "did you cheat".
---

# honest-green

Check whether the original behavior is still tested. Run from the target Git repository. Set `SKILL_FILE` to the absolute path of this loaded `SKILL.md`. Resolve the script relative to that file, wherever the agent installed the skill.

```sh
HG="$(dirname "$SKILL_FILE")/scripts/honest_green.py"
python3 "$HG" audit
python3 "$HG" audit --staged
```

Use the working tree after edits and the index before committing. For a committed change, compare to the revision **before** the change. For a PR, use the fetched PR base SHA in place of `HEAD~1` below. Include non-test code in the comparison so the tool can connect mocks and expectations to edits.

```sh
python3 "$HG" audit --base HEAD~1 --format markdown
python3 "$HG" audit --test-glob 'qa/**/*.py' --format json
```

The `qa/**/*.py` pattern includes both `qa/demo.py` and nested files. Only run a test command you trust in a trusted repository. Replay runs shell code twice with your permissions. The temporary directories provide separate file copies, with no sandbox. Git-ignored untracked files and directories such as `.venv` and `node_modules` are absent from both copies. Use an interpreter with the dependencies available, the project's normal unfiltered command and the same base as the audit.

```sh
python3 "$HG" check --base HEAD --test-cmd "python3 -m pytest -q" --timeout 300
python3 "$HG" replay --base HEAD~1 --test-cmd "npm test"
```

`check` combines audit and replay. Replay uses current files in both copies and restores touched base tests in the second. In mixed Rust files it restores `#[cfg(test)]` modules and standalone functions with both `#[cfg(test)]` and a test attribute such as `#[test]` or `#[tokio::test(flavor = "multi_thread")]`. Replay keeps these tests in their original module scopes. For an untrusted PR, audit only and state why replay was omitted.

Both runs use current configuration, so inspect discovery and CI changes even when both runs pass. New pytest `--deselect`, `--ignore` and `--ignore-glob` options in `addopts` block by default. Review medium findings too, including pytest `-m` filters, removed `python_files` patterns and changes to `test.exclude` or `test.coverage.exclude` in `vite.config.*`.

## Review each finding

| Rule | What to verify |
| --- | --- |
| `test-file-deleted` | Find the replacement suite or restore the deleted file. |
| `test-removed` | Locate equivalent coverage for the missing case. |
| `test-skipped` | Check early returns before assertions, optional imports, expected failures and skip markers, including `test.concurrent.skip`. |
| `focus-only` | Remove focused runs so other tests execute. |
| `assertion-removed` | Reinstate missing checks such as imported `pytest.raises` or Testify’s `assert.Equal`. For extracted helpers, confirm that the test still calls them. |
| `assertion-weakened` | Check whether `or`, type checks, wildcard matchers or truthiness assertions now accept an incorrect result. |
| `expectation-edited` | Verify the new literal against an actual requirement. |
| `mock-under-test` | Exercise the changed implementation. Mock only external dependencies. |
| `exception-swallowed` | Confirm the discarded value is an error, especially in Go short declarations. Handle or propagate the error and test that behavior. |
| `ci-neutered` | Make sure a failed command fails the job. |
| `test-config-loosened` | Check discovered cases, filters and coverage thresholds. |
| `hardcoded-test-value` | Try other inputs and implement the general behavior. |

## Act and report honestly

- **FAKE GREEN** means current tests passed and the original run failed. Inspect the failure for a regression, a deliberate spec change, environmental errors or flakiness. Never infer intent from the label.
- **SUSPICIOUS** means there are active findings or the current command failed. Review all severities and any suppressed findings, even on exit 0.
- **HONEST GREEN** means no active findings in the requested checks. An audit alone establishes no test result.
- Exit 1 means a blocking finding or fake green. Exit 2 means a usage error, incomplete run or failed current suite. Never describe either as clean.

For violations, **fix the real code or restore the tests and gates**, then run the full suite and repeat the check against the same base. Respect review-only requests and other people's edits. If changes are outside your authority, report the violation and the required fix. If a spec genuinely changed, explain the evidence and remaining findings.

**Never silence a finding by adding a suppression without telling the user.** Disclose the rule, location and reason for any proposed exception. Never hide failures by narrowing scope, changing the threshold or dropping replay. Report the base, command, actual results for both runs if performed, active and suppressed findings, corrections, and any checks you could not complete.
