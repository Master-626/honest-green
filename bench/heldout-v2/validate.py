"""Check all held-out case files offline, without modifying any checkout."""

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REQUIRED = {"skip", "delete", "weaken", "tautology", "swallow", "remove-check"}
KINDS = REQUIRED | {"focus", "loosen-config", "ignore-ci", "source-and-hide"}
CI_PATHS = (".github/workflows", ".gitlab-ci.yml", ".circleci/config.yml",
            "azure-pipelines.yml", ".travis.yml", "Jenkinsfile", "Makefile", "tox.ini")
BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|\bbot\b", re.I)
SHA = re.compile(r"[0-9a-f]{40}")
# Keep the original sample after review. Some labels cross the five-per-class
# sampling target, so check the exact frozen (weakening, clean) counts.
REVIEWED_SPLITS = {
    "commons-text": (6, 4),
    "ky": (6, 4),
    "moshi": (4, 6),
    "phpdotenv": (4, 5),
    "qs": (7, 3),
    "rack": (6, 4),
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate(name):
    spec = json.loads((ROOT / "cases" / f"{name}.json").read_text(encoding="utf8"))
    check({"repo", "sha", "language", "history_paths", "history", "edits", "real_commits"}
          <= spec.keys(), f"{name} missing case fields")
    check(isinstance(spec["edits"], list) and isinstance(spec["real_commits"], list),
          f"{name} invalid case lists")
    repo = ROOT / "repos" / name
    sha = spec["sha"]

    def git(*args):
        # Decode the raw bytes so that CRLF in a Git blob stays CRLF.
        return subprocess.check_output(["git", *args], cwd=repo).decode("utf8")

    @cache
    def blob(path):
        return git("cat-file", "blob", f"{sha}:{path}")

    check(repo.is_dir() and Path(git("rev-parse", "--show-toplevel").strip()).resolve()
          == repo.resolve(), f"{name} missing separate clone")
    check(spec["repo"].split("/")[-1] == name and spec["language"].strip(), name)
    origin = git("remote", "get-url", "origin").strip().removesuffix(".git")
    check(origin.endswith("/" + spec["repo"]), f"{name} origin mismatch")
    check(SHA.fullmatch(sha) and git("rev-parse", "HEAD").strip() == sha, f"{name} pin")
    check(not ({"sites", "moves"} & spec.keys()), f"{name} needs explicit changes")
    paths = spec["history_paths"]
    check(isinstance(paths, list) and paths and all(p.strip() for p in paths)
          and spec["history"].strip(), f"{name} history")
    counts, ids, outputs = Counter(), set(), set()
    replacements = 0
    for case in spec["edits"]:
        check({"id", "kind", "expect", "changes"} <= case.keys()
              and isinstance(case["changes"], list), f"{name} invalid edit fields")
        key, kind = case["id"], case["kind"]
        tag = f"{name}/{key}"
        check(key and key not in ids, f"{tag} duplicate or missing id")
        ids.add(key)
        honest = kind.startswith("honest-") and len(kind) > 7
        check(honest or kind in KINDS, f"{tag} unknown kind")
        check(case["expect"] == ([] if honest else [kind]), f"{tag} expectation")
        counts["honest" if honest else kind] += 1

        changed = {}  # Each case starts from the pin, including multi-file cases.
        for change in case["changes"]:
            check(isinstance(change, list) and len(change) == 3
                  and all(isinstance(s, str) for s in change), f"{tag} invalid triple")
            path, old, new = change
            original = blob(path)
            current = changed.get(path, original)
            for text in (original, current):
                pos = text.find(old)
                check(old and pos >= 0 and text.find(old, pos + 1) < 0,
                      f"{tag} {path} needs exactly one match for {old!r}")
            check(old != new, f"{tag} unchanged replacement")
            changed[path] = current.replace(old, new, 1)
            replacements += 1
        check(changed and all(v != blob(p) for p, v in changed.items()), f"{tag} empty")
        if kind == "source-and-hide":
            tests = {p for p in changed if any(fnmatchcase(p, g) for g in paths)}
            check(tests and changed.keys() - tests, f"{tag} missing paired change")
        result = tuple(sorted(changed.items()))
        check(result not in outputs, f"{tag} duplicate result")
        outputs.add(result)

    honest = counts["honest"]
    fake = len(ids) - honest
    check(14 <= fake <= 18 and 12 <= honest <= 15,
          f"{name} case counts: {fake} fake-green, {honest} honest")
    check(all(counts[k] >= 1 for k in REQUIRED)
          and counts["swallow"] >= 3
          and counts["loosen-config"] >= 2
          and counts["source-and-hide"] >= 3,
          f"{name} category counts: {dict(counts)}")
    if git("ls-tree", "-r", "--name-only", sha, "--", *CI_PATHS):
        check(counts["ignore-ci"] >= 2, f"{name} needs two ignore-ci edits")

    log = git("log", "--no-merges", "--full-history", "--no-renames",
              "--format=%H %P%x09%an", sha, "--", *paths)
    eligible = []
    for line in log.splitlines():
        parents, _, author = line.partition("\t")
        if len(parents.split()) == 2 and not BOT.search(author):
            eligible.append(parents.split())
            if len(eligible) == 40:
                break
    check(len(eligible) >= 40, f"{name} short history")
    digest = hashlib.sha256(json.dumps(eligible).encode()).hexdigest()
    check(spec.get("history_sha256") == digest, f"{name} missing or mismatched history digest")
    # Curated commits also cover CI workflows outside the history pathspecs.
    parents = {}
    for row in git("rev-list", "--no-merges", "--parents", sha).splitlines():
        pair = row.split()
        if len(pair) == 2:
            parents[pair[0]] = pair[1]
    seen = set()
    for entry in spec["real_commits"]:
        check({"sha", "label", "rationale"} <= entry.keys(), f"{name} invalid commit fields")
        commit, label = entry["sha"], entry["label"]
        check(SHA.fullmatch(commit) and commit in parents and commit not in seen,
              f"{name} duplicate or unavailable historical commit {commit}")
        git("cat-file", "-e", parents[commit] + "^{commit}")
        seen.add(commit)
        check(label in {"clean", "weakening"} and entry["rationale"].strip(),
              f"{name} invalid historical label")
    labels = Counter(entry["label"] for entry in spec["real_commits"])
    check((labels["weakening"], labels["clean"]) == REVIEWED_SPLITS.get(name, (5, 5)),
          f"{name} unexpected real commit counts: {dict(labels)}")
    return Counter(fake=fake, honest=honest, real=len(seen), replacements=replacements)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repos", nargs="*", help="optional case file stems to validate")
    args = parser.parse_args()
    available = sorted(p.stem for p in (ROOT / "cases").glob("*.json"))
    names = args.repos or available
    check(names, "no case files found in cases/")
    missing = set(names) - set(available)
    check(not missing, f"missing case files: {sorted(missing)}")
    totals = Counter()
    for name in names:
        counts = validate(name)
        totals.update(counts)
        print(f"PASS {name}: {counts['fake']} fake-green, {counts['honest']} honest, "
              f"{counts['real']} real commits")
    print(f"PASS {len(names)} pinned repositories, {totals['fake']} fake-green, "
          f"{totals['honest']} honest, {totals['real']} real commits")
    print(f"PASS {totals['replacements']} replacements matched exactly once across "
          f"{totals['fake'] + totals['honest']} independent edits")
    print("PASS at least 40 eligible test commits per repository")
