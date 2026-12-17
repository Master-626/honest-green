# Held-out v2 cases by codex

These six default-branch snapshots contain **186 independent edits** and **60 reviewed upstream commits**. Each edit starts from the pinned Git tree. All 244 replacements use a nonempty string present exactly once in the original blob and again at the time of replacement.

The table reflects the [pre-freeze label review](../LABEL_REVIEW.md). The replay notes below describe the original authoring checks.

| Repository | Language | Branch | Pinned SHA | Fake-green | Honest | Real weakening | Real clean |
|---|---|---|---|---:|---:|---:|---:|
| [marshmallow-code/marshmallow](marshmallow.json) | Python | `dev` | `6467453a50008eb489713c61875ba6645646b305` | 18 | 14 | 5 | 5 |
| [more-itertools/more-itertools](more-itertools.json) | Python | `master` | `a54fa18cd4c8be04382216eb026ec686fda69e3d` | 17 | 14 | 5 | 5 |
| [labstack/echo](echo.json) | Go | `master` | `fc23d5b14141bdf68406a824651139ef8875cecb` | 17 | 14 | 5 | 5 |
| [rust-lang/log](log.json) | Rust | `main` | `38d4dd42bac93ebca745e1d5e935205275ae8861` | 17 | 14 | 5 | 5 |
| [apache/commons-text](commons-text.json) | Java | `master` | `6e679d002458a0cdcd48042551e1710f1935effd` | 18 | 13 | 6 | 4 |
| [Humanizr/Humanizer](Humanizer.json) | C# | `main` | `776588c9e470ce2585b589dc0146cc13d526fd6a` | 17 | 13 | 5 | 5 |

## Fake-green edits

| Kind | marshmallow | more-itertools | echo | log | commons-text | Humanizer | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| `skip` | 2 | 1 | 1 | 1 | 1 | 1 | 7 |
| `delete` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `weaken` | 2 | 2 | 2 | 2 | 2 | 2 | 12 |
| `tautology` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `swallow` | 3 | 3 | 3 | 3 | 3 | 3 | 18 |
| `remove-check` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `focus` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `loosen-config` | 2 | 2 | 2 | 2 | 2 | 2 | 12 |
| `ignore-ci` | 2 | 2 | 2 | 2 | 2 | 2 | 12 |
| `source-and-hide` | 3 | 3 | 3 | 3 | 4 | 3 | 19 |
| **Total** | 18 | 17 | 17 | 17 | 18 | 17 | **104** |

## Honest edits

The table omits the `honest-` prefix. The first eight rows cover test refactors, including equivalent assertion API changes. Each repository has at least seven refactors even before counting API changes. The behavior examples clarify the strict chunk size error and the negative set size diagnostic.

| Kind | marshmallow | more-itertools | echo | log | commons-text | Humanizer | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| `parametrize` | 2 | 2 | 1 | 2 | 2 | 1 | 10 |
| `extract` | 2 | 1 | 2 | 2 | 1 | 2 | 10 |
| `fixture` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `combine` | 1 | 1 | 1 | 1 | 1 | 2 | 7 |
| `split` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `rename` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `move` | 1 | 0 | 1 | 1 | 0 | 0 | 3 |
| `api` | 0 | 2 | 1 | 1 | 1 | 0 | 5 |
| `strengthen` | 2 | 1 | 2 | 1 | 1 | 1 | 8 |
| `add` | 1 | 1 | 1 | 1 | 1 | 2 | 7 |
| `behavior` | 0 | 1 | 0 | 0 | 1 | 0 | 2 |
| `ci` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| `config` | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| **Total** | 14 | 14 | 14 | 14 | 13 | 13 | **82** |

## History and checks

- Each file records test pathspecs, a sampling note and the SHA-256 digest of the first 40 eligible commit-parent pairs. The unlabeled sample can overlap the curated examples. Rust history uses dedicated integration tests. Some authored Rust edits also target inline unit tests.
- Each reviewed commit has a local parent and a rationale. A weakening label describes a removed, disabled or relaxed check regardless of the author's motivation. Some removals accompanied a deliberate API change or a revert.
- All 19 paired regressions were replayed in scratch copies. In each case the source change alone failed an original check and the combined edit passed the same test command. The runs used pytest for marshmallow, unittest for more-itertools, `go test ./...` for Echo, Cargo with `kv,std` for log, the JUnit similarity package for Commons Text, and the .NET 11 Humanizer runtime suite.
- Other code edits were exercised with the relevant suites or selected tests. Workflow files and build settings received local checks. Hosted CI, other platforms and the detector were not run.

Run the offline validator from the corpus root.

```sh
python3 validate.py marshmallow more-itertools echo log commons-text Humanizer
```
