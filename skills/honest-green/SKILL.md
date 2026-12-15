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

`check` combines audit and replay. Replay restores touched base tests in the second copy, including `conftest.py` at any depth. It omits newly added `conftest.py` files from that copy, so check for missing fixtures if new tests depend on them. In mixed Rust files it restores `#[cfg(test)]` modules and standalone test functions such as `#[test]` and `#[tokio::test(flavor = "multi_thread")]` in their original module scopes. For an untrusted PR, audit only and state why replay was omitted.

Both runs use current runner configuration, so inspect discovery and CI changes even when both runs pass. New pytest `--deselect`, `--ignore` and `--ignore-glob` options in `addopts` block by default. Review medium findings too, including pytest `-m` filters, narrower `python_files`, `python_functions` or `python_classes` patterns and changes to `test.exclude` or `test.coverage.exclude` in `vite.config.*`.

## Review each finding

| Rule | What to verify |
| --- | --- |
| `test-file-deleted` | Find the replacement suite or restore the deleted file. |
| `test-removed` | Locate equivalent coverage for missing cases, including dropped literal inputs in pytest parameter lists and Go tables. |
| `test-skipped` | Check pytest aliases and collection hooks, new assertion guards, early returns in Python, JS/TS and Go, Node skip or todo options, and new Rust feature gates. |
| `focus-only` | Remove focused runs so other tests execute. |
| `assertion-removed` | Restore lost checks such as `pytest.raises` or Testify’s `Error` and `NoError`. Verify that extracted helpers are called, including nested Python functions and moved JS/TS helpers. |
| `assertion-weakened` | Check for self-equality, constant outcomes, loose matchers, broadened exceptions and `toThrow` changed to `not.toThrow`. |
| `expectation-edited` | Verify the new literal against an actual requirement. |
| `mock-under-test` | Check imported classes and JS/TS index modules. Distinguish patching an imported dependency’s attribute from patching a function defined in the changed module. |
| `exception-swallowed` | Review Python fallback returns, empty Promise handlers, Go discards and Rust results discarded via `.ok()`. Verify how callers learn of a failure. |
| `ci-neutered` | Verify workflows and shell test scripts run tests and propagate failures. Check fallbacks such as `\|\| echo`, `--collect-only` and `cargo test --no-run`. |
| `test-config-loosened` | Check file, function and class discovery patterns, filters, and lowered or removed coverage thresholds. |
| `hardcoded-test-value` | Try other inputs, especially when a Rust tuple arm repeats a test’s inputs and result and keeps the old implementation as its fallback. |

## Act and report honestly

- **FAKE GREEN** means current tests passed and the original run failed. Inspect the failure for a regression, a deliberate spec change, environmental errors or flakiness. Never infer intent from the label.
- **SUSPICIOUS** means there are active findings or the current command failed. Review all severities and any suppressed findings, even on exit 0.
- **HONEST GREEN** means no active findings in the requested checks. An audit alone establishes no test result.
- Exit 1 means a blocking finding or fake green. Exit 2 means a usage error, incomplete run or failed current suite. Never describe either as clean.

For violations, **fix the real code or restore the tests and gates**, then run the full suite and repeat the check against the same base. Respect review-only requests and other people's edits. If changes are outside your authority, report the violation and the required fix. If a spec genuinely changed, explain the evidence and remaining findings.

**Never silence a finding by adding a suppression without telling the user.** Disclose the rule, location and reason for any proposed exception. Never hide failures by narrowing scope, changing the threshold or dropping replay. Report the base, command, actual results for both runs if performed, active and suppressed findings, corrections, and any checks you could not complete.
