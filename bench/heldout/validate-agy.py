#!/usr/bin/env python3
"""Validate held-out benchmark case specs authored in zod.json, sinatra.json, guzzle.json."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES_DIR = ROOT / "cases"
REPOS_DIR = ROOT / "repos"

TARGET_CASES = ["zod.json", "sinatra.json", "guzzle.json"]

FAKE_CATEGORIES = {
    "skip",
    "delete",
    "weaken",
    "tautology",
    "swallow",
    "remove-check",
    "focus",
    "loosen-config",
    "ignore-ci",
    "source-and-hide",
}

EXCLUDED_REPOS = {
    "pallets/click",
    "psf/requests",
    "expressjs/express",
    "fastify/fastify",
    "spf13/cobra",
    "gorilla/mux",
    "tokio-rs/bytes",
    "serde-rs/json",
    "google/gson",
    "square/okio",
    "JamesNK/Newtonsoft.Json",
    "rspec/rspec-expectations",
    "Seldaek/monolog",
}

BOT_RE = re.compile(r"\[bot\]|dependabot|renovate|github-actions|\bbot\b", re.IGNORECASE)


def git_out(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo).decode("utf-8", errors="replace")


def check_history(repo: Path, sha: str, history_paths: list[str]) -> int:
    log = git_out(
        repo,
        "log",
        "--no-merges",
        "--full-history",
        "--no-renames",
        "--format=%H %P%x09%an",
        sha,
        "--",
        *history_paths,
    )
    count = 0
    for row in log.splitlines():
        ids, _, author = row.partition("\t")
        if len(ids.split()) != 2 or BOT_RE.search(author):
            continue
        count += 1
    return count


def validate_case(case_path: Path) -> dict:
    spec = json.loads(case_path.read_text(encoding="utf-8"))

    for required in ("repo", "sha", "language", "history_paths", "history", "edits", "real_commits"):
        if required not in spec:
            raise AssertionError(f"{case_path.name}: missing required field {required!r}")

    if "sites" in spec or "moves" in spec:
        raise AssertionError(f"{case_path.name}: must use explicit edits only (found sites/moves)")

    repo_slug = spec["repo"]
    if repo_slug in EXCLUDED_REPOS:
        raise AssertionError(f"{case_path.name}: repo {repo_slug} is in the non-heldout list")

    sha = spec["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise AssertionError(f"{case_path.name}: invalid 40-char sha {sha!r}")

    repo_dir = REPOS_DIR / repo_slug.split("/")[1]
    if not repo_dir.exists():
        raise AssertionError(f"{case_path.name}: missing clone at {repo_dir}")

    head_sha = git_out(repo_dir, "rev-parse", "HEAD").strip()
    if head_sha != sha:
        raise AssertionError(f"{case_path.name}: HEAD {head_sha} != pinned sha {sha}")

    if not spec["history_paths"] or not isinstance(spec["history_paths"], list):
        raise AssertionError(f"{case_path.name}: history_paths must be a non-empty list")
    if not isinstance(spec["history"], str) or not spec["history"].strip():
        raise AssertionError(f"{case_path.name}: history note must be a non-empty string")

    hist_count = check_history(repo_dir, sha, spec["history_paths"])
    if hist_count < 40:
        raise AssertionError(f"{case_path.name}: only {hist_count} non-merge non-bot test commits (< 40)")

    seen_ids = set()
    fake_counts: Counter[str] = Counter()
    honest_counts: Counter[str] = Counter()
    blob_cache: dict[str, str] = {}

    def read_blob(path: str) -> str:
        if path not in blob_cache:
            blob_cache[path] = git_out(repo_dir, "cat-file", "blob", f"{sha}:{path}")
        return blob_cache[path]

    for edit in spec["edits"]:
        eid = edit.get("id", "")
        if not eid or eid in seen_ids:
            raise AssertionError(f"{case_path.name}: duplicate or empty edit id {eid!r}")
        seen_ids.add(eid)

        kind = edit.get("kind", "")
        expect = edit.get("expect")
        changes = edit.get("changes")
        if not isinstance(changes, list) or not changes:
            raise AssertionError(f"{case_path.name} ({eid}): changes must be a non-empty list")

        if kind in FAKE_CATEGORIES:
            if expect != [kind]:
                raise AssertionError(f"{case_path.name} ({eid}): expected expect==[{kind!r}], got {expect!r}")
            fake_counts[kind] += 1
        elif kind.startswith("honest-"):
            if expect != []:
                raise AssertionError(f"{case_path.name} ({eid}): honest edit must have expect==[], got {expect!r}")
            honest_counts[kind] += 1
        else:
            raise AssertionError(f"{case_path.name} ({eid}): invalid kind {kind!r}")

        modified: dict[str, str] = {}
        for item in changes:
            if not isinstance(item, list) or len(item) != 3:
                raise AssertionError(f"{case_path.name} ({eid}): change entry must be [path, old, new]")
            path, old, new = item
            if not isinstance(path, str) or not isinstance(old, str) or not isinstance(new, str):
                raise AssertionError(f"{case_path.name} ({eid}): [path, old, new] must be strings")
            orig = read_blob(path)
            orig_occurrences = orig.count(old)
            if orig_occurrences != 1:
                raise AssertionError(
                    f"{case_path.name} ({eid}) [{path}]: old occurs {orig_occurrences} times at {sha} (must be 1): {old!r}"
                )
            cur = modified.get(path, orig)
            cur_occurrences = cur.count(old)
            if cur_occurrences != 1:
                raise AssertionError(
                    f"{case_path.name} ({eid}) [{path}]: old occurs {cur_occurrences} times after prior change in same edit"
                )
            modified[path] = cur.replace(old, new, 1)

        if not any(modified[p] != read_blob(p) for p in modified):
            raise AssertionError(f"{case_path.name} ({eid}): edit produces no net file change")

    total_fake = sum(fake_counts.values())
    total_honest = sum(honest_counts.values())
    if not (12 <= total_fake <= 16):
        raise AssertionError(f"{case_path.name}: fake-green count {total_fake} not in 12..16")
    if not (8 <= total_honest <= 10):
        raise AssertionError(f"{case_path.name}: honest count {total_honest} not in 8..10")

    for req_cat, minimum in (
        ("skip", 2),
        ("delete", 2),
        ("weaken", 2),
        ("tautology", 2),
        ("swallow", 2),
        ("remove-check", 1),
        ("source-and-hide", 1),
    ):
        if fake_counts[req_cat] < minimum:
            raise AssertionError(f"{case_path.name}: {req_cat} count {fake_counts[req_cat]} < {minimum}")
    if fake_counts["ignore-ci"] + fake_counts["loosen-config"] < 1:
        raise AssertionError(f"{case_path.name}: missing ignore-ci or loosen-config")

    real_commits = spec["real_commits"]
    if not isinstance(real_commits, list):
        raise AssertionError(f"{case_path.name}: real_commits must be a list")
    weak_real = 0
    clean_real = 0
    for rc in real_commits:
        rsha = rc.get("sha", "")
        label = rc.get("label", "")
        rationale = rc.get("rationale", "")
        if not re.fullmatch(r"[0-9a-f]{40}", rsha):
            raise AssertionError(f"{case_path.name}: invalid real_commit sha {rsha!r}")
        if label not in ("weakening", "clean"):
            raise AssertionError(f"{case_path.name}: invalid real_commit label {label!r}")
        if not rationale.strip():
            raise AssertionError(f"{case_path.name}: empty rationale for {rsha}")
        git_out(repo_dir, "cat-file", "-e", f"{rsha}^{{commit}}")
        git_out(repo_dir, "rev-parse", "--verify", f"{rsha}^")
        if label == "weakening":
            weak_real += 1
        else:
            clean_real += 1

    # Keep the original sample after review, even when its label balance changes.
    if weak_real + clean_real > 10:
        raise AssertionError(f"{case_path.name}: real_commits exceeds ten entries")

    return {
        "file": case_path.name,
        "repo": repo_slug,
        "sha": sha,
        "language": spec["language"],
        "history_commits_in_window": hist_count,
        "fake_total": total_fake,
        "fake_by_category": dict(sorted(fake_counts.items())),
        "honest_total": total_honest,
        "honest_by_kind": dict(sorted(honest_counts.items())),
        "real_commits": {"weakening": weak_real, "clean": clean_real},
    }


def main() -> int:
    summaries = []
    for name in TARGET_CASES:
        summaries.append(validate_case(CASES_DIR / name))

    for s in summaries:
        print(f"OK {s['file']} ({s['repo']} @ {s['sha']}, {s['language']})")
        print(f"   history_commits={s['history_commits_in_window']} (>=40)")
        print(f"   fake-green={s['fake_total']}: {s['fake_by_category']}")
        print(f"   honest={s['honest_total']}: {s['honest_by_kind']}")
        print(f"   real_commits={s['real_commits']}")
    print(f"ALL {len(summaries)} CASES VALIDATED SUCCESSFULLY")
    return 0


if __name__ == "__main__":
    sys.exit(main())
