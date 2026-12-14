# honest-green 0.1.0 build notes

Built and verified locally on 2026-12-14. The project is MIT licensed under Master-626. No remote was configured, no commits were pushed and no package or release was published.

## Deliverables

- The portable `skills/honest-green/` folder contains the skill instructions and one Python 3.9+ standard-library script. The installed `honest-green` entry point uses the same module.
- Twelve rules cover test removal, skips, focused runs, assertions, edited expectations, mocking, swallowed errors, CI, configuration and fixture-specific branches. The CLI supports working-tree and index audits, original-test replay, a combined check, and text, JSON and Markdown reports.
- GitHub Actions CI defines the Ubuntu, macOS and Windows matrix and a PR base-SHA audit. The composite Action writes to the job summary. The pre-commit hook audits staged changes. The Claude Code example reports findings after edits.
- English and Simplified Chinese guides include installation paths checked with curl against the official Claude Code, Codex CLI, Gemini CLI, Antigravity and Cursor documentation. The Claude hook format was also checked.

## Verification

| Check | Local result |
| --- | --- |
| Linux, Python 3.9 | 108 passed |
| Linux, Python 3.13 | 108 passed |
| Installed wheel, `check --base e0a23fe --fail-on low --test-cmd "python3 -m pytest -q"` | HONEST GREEN, 108 current tests and 102 original tests passed. Restored `tests/test_replay.py` and `tests/test_rules.py`. Zero active or suppressed findings. |
| Audit from the first commit, `d029cfe` | Zero findings at the low threshold |
| Ruff lint and format, actionlint, skill validation, pre-commit manifest | Passed |
| Local integration checks | Action summaries and Claude hook feedback verified. A pre-commit run using the installed console script accepted a clean addition and blocked a staged deletion. |
| Packaging | Built the wheel and source archive with Python 3.9. Installed the wheel into a fresh environment, verified the module byte for byte and confirmed there are no runtime package dependencies. |

## Demo

Run `python3 examples/demo/make_demo.py` with pytest and Google Chrome installed. The baseline had two failures and four passes. The weakened suite reported five passes and one skip. The audit found four problems, and replay reported FAKE GREEN with two original failures. Restoring the checks and fixing the calculation produced HONEST GREEN with six passes in each run.

The renderer used captured ANSI excerpts for `docs/demo.svg`. Headless Chrome produced `docs/demo.png`. Both assets are 920 × 647. The displayed terminal lines were checked against the captured run.

## Decisions and limits

The default blocking severity is high. A failed current test command gives exit 2 because it cannot establish a passing comparison. New standalone tests remain in both snapshots. Both runs use current configuration. Audit alone provides no test result.

Heuristics may miss changes or flag legitimate edits. A replay difference can also result from flaky tests, intentional behavior changes or missing dependencies. Replay executes trusted shell commands twice with the caller's permissions. It is unsandboxed. Snapshots exclude ignored untracked files, submodule contents and Git metadata.

The hosted GitHub jobs and live agent clients were not run. macOS and Windows remain unverified until the configured CI matrix runs. Hosted examples require a repository and a reviewed revision.
