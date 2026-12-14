# Contributing

Use Python 3.9+ and Git. In a virtual environment, install the development tools and run the checks from the repository root.

```sh
python -m pip install pytest ruff
python -m pytest -q
ruff check .
ruff format --check .
python skills/honest-green/scripts/honest_green.py audit --staged
```

Keep the runtime in `skills/honest-green/scripts/honest_green.py` and use only the standard library. For each new rule, include a triggering diff and a legitimate edit in temporary Git repositories. Test status codes and structured output. Avoid real project data, secrets and network dependencies.

Update the skill and both READMEs when behavior changes. If the terminal output changes, run `python examples/demo/make_demo.py` with pytest and `google-chrome` available. Review and commit both generated images together. Keep terminal evidence from the actual run.

In a pull request, describe the change, tests run, potential false positives and any suppression with its reason.
