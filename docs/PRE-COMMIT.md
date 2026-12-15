# Git hooks for honest-green

## Audit staged changes

Install [pre-commit](https://pre-commit.com/#install) 3.2 or newer and make Python 3.9+ available. The framework installs the honest-green CLI in its own [Python environment](https://pre-commit.com/#python).

Add this to `.pre-commit-config.yaml`. **Use `rev: main` until `v0.3.0` is tagged.** For a reproducible install before release, pin a reviewed commit SHA containing the [hooks](../.pre-commit-hooks.yaml).

```yaml
repos:
  - repo: https://github.com/Master-626/honest-green
    rev: v0.3.0
    hooks:
      - id: honest-green
        args: [--fail-on, medium]
```

To try a local checkout before release, replace the URL with its absolute path and `rev` with the commit SHA from `git rev-parse HEAD` in that checkout. Only committed changes are available to the hook installer.

Stage the configuration, install the hook and check the index from your project root.

```sh
git add .pre-commit-config.yaml
pre-commit install --install-hooks
pre-commit run honest-green --verbose
```

On each commit, `honest-green audit --staged` compares the Git index with `HEAD`, or an empty base for the first commit. It runs once even for a deletion-only commit and never executes tests. The hook reads the index directly, so `pre-commit run --all-files` still audits only staged changes.

The example blocks medium and high findings. Omit `args` for the default high threshold. To try it, stage a new `@pytest.mark.skip` on a test in `test_calc.py`. The hook should report `test-skipped`. Remove the skip and stage the fix before committing.

## Replay original tests before push

**Enable replay only for trusted code and commands.** Replay runs your shell command twice with your permissions. The [temporary copies](../README.md#how-replay-works) provide no sandbox.

Choose a revision that includes `honest-green-replay` and add this item under the same `hooks:` list. Replace the example with a command that runs your suite from the repository root. Keep the entire command in one argument.

```yaml
      - id: honest-green-replay
        args: [--test-cmd, "python -m unittest discover"]
```

The hook restores tests from the checked-out branch's [Git upstream](https://git-scm.com/docs/gitrevisions) (`@{upstream}`). Fetch updates first. The upstream can differ from the push destination. **If the branch has no upstream yet**, choose a locally available base such as `origin/main` by changing the arguments to `args: [--base, origin/main, --test-cmd, "python -m unittest discover"]`. An unresolved base blocks the push.

The hook's `python` belongs to pre-commit. Ignored directories such as `.venv` and `node_modules` are absent from snapshots. For pytest, add `additional_dependencies: [pytest]` to the replay hook, include any other required packages and use `"python -m pytest -q"`. Confirm the command discovers your tests.

Install [both hook types](https://pre-commit.com/#confining-hooks-to-run-at-certain-stages) and try replay without pushing.

```sh
git add .pre-commit-config.yaml
pre-commit install --hook-type pre-commit --hook-type pre-push
pre-commit run honest-green-replay --hook-stage pre-push --verbose
```

Use a clean checkout of the branch you're pushing. Replay snapshots the working tree visible to the hook, including staged changes and non-ignored untracked files. It checks that checkout once even if you push multiple refs.

The [CLI](../README.md#cli) exits 0 to allow the operation, 1 for a blocking finding or **FAKE GREEN** (current tests pass, original tests fail), and 2 for errors, timeouts or a failing current run. Either nonzero exit blocks the operation.

## Lefthook or Husky

If you already manage hooks with one of these tools, [install the CLI](../README.md#quick-start) on the hook's `PATH`. Run it once without a filename list.

For [Lefthook](https://lefthook.dev/configuration/run/), add this to `lefthook.yml` and run `lefthook install`.

```yaml
pre-commit:
  commands:
    honest-green:
      run: honest-green audit --staged --fail-on medium
```

For [Husky](https://typicode.github.io/husky/get-started.html), add this line to `.husky/pre-commit`.

```sh
honest-green audit --staged --fail-on medium
```
