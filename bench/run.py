"""Measure the real audit CLI on independent Git commits. Use run_all.sh."""

import argparse
import concurrent.futures
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from make_cases import generate, stress
from summary import summarize

HERE = Path(__file__).resolve().parent
SCRIPT = "skills/honest-green/scripts/honest_green.py"
BASE = "2a05ef2f7a9cca5956a1db21942b6fbab33ff291"
HISTORY = 40


def git(repo, *args, data=None, env=None):
    return subprocess.run(
        ["git", *args], input=data, stdout=subprocess.PIPE, cwd=repo, env=env, check=True
    ).stdout


def clone(work, spec):
    repo = work / "repos" / spec["repo"].split("/")[1]
    if not repo.exists():
        git(
            work,
            "clone",
            "--depth",
            "400",
            "--no-tags",
            f"https://github.com/{spec['repo']}.git",
            str(repo),
        )
    root = git(repo, "rev-parse", "--show-toplevel").decode().strip()
    if Path(root).resolve() != repo:
        raise ValueError(f"Expected a separate clone in {repo}")
    if git(repo, "rev-parse", "HEAD").decode().strip() != spec["sha"]:
        git(repo, "fetch", "--no-tags", "--depth", "400", "origin", spec["sha"])
    return repo


def history(repo, spec):
    # Never save contributor metadata. Filter obvious bots, keep only commit IDs.
    log = git(
        repo,
        "log",
        "--no-merges",
        "--full-history",
        "--no-renames",
        "--format=%H %P%x09%an",
        spec["sha"],
        "--",
        *spec["history_paths"],
    )
    pairs = []
    for row in log.decode(errors="replace").split("\n"):
        ids, _, author = row.partition("\t")
        if len(ids.split()) != 2 or re.search(
            r"\[bot\]|dependabot|renovate|github-actions|\bbot\b", author, re.IGNORECASE
        ):
            continue
        pairs.append(ids.split())
        if len(pairs) == HISTORY:
            digest = hashlib.sha256(json.dumps(pairs).encode()).hexdigest()
            if digest != spec.get("history_sha256", digest):
                raise ValueError(f"Unexpected history sample for {repo.name}")
            return pairs
    raise ValueError(f"Too few test commits in {repo.name}")


def measure(script, repo, spec, env, base, replay=None):
    command = [
        sys.executable,
        str(script),
        "replay" if replay else "audit",
        "--format",
        "json",
        "--base",
        base,
    ]
    for pattern in spec.get("test_globs", []):
        command.extend(["--test-glob", pattern])
    if replay:
        command.extend(["--test-cmd", replay, "--timeout", "90"])
    else:
        command.append("--staged")
    with tempfile.TemporaryFile() as output:
        start = time.perf_counter()
        with subprocess.Popen(command, cwd=repo, env=env, stdout=output) as proc:
            # Per-process peak RSS in KiB on Linux, without an external time binary.
            if sys.platform.startswith("linux"):
                _, status, usage = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(status)
                rss = usage.ru_maxrss
            else:
                proc.wait()
                rss = None
        elapsed = time.perf_counter() - start
        output.seek(0)
        report = json.load(output)
    if report["exit_code"] != proc.returncode or report.get("skipped_files"):
        raise RuntimeError(f"Incomplete measurement in {repo.name} at {base}")
    result = {"ms": round(elapsed * 1000, 2), "rss_kib": rss}
    if replay:
        runs = report["replay"]
        for run in ("current", "original"):
            result[run] = runs[run]["exit_code"]
            result[run + "_summary"] = runs[run]["summary"]
        result["fake_green"] = runs["fake_green"]
    else:
        result["findings"] = [
            {k: f[k] for k in ("file", "line", "severity", "rule")}
            for f in report["findings"]
            if not f["suppressed"]
        ]
        result["blocked"] = bool(report["exit_code"])
    return result


def commit(repo, base, case, env, modes):
    """Create a single-parent commit without touching the clone's checkout or index."""
    git(repo, "read-tree", base, env=env)
    for path, text in case.edits.items():
        if text is None:
            git(repo, "update-index", "--force-remove", "--", path, env=env)
            continue
        blob = git(repo, "hash-object", "-w", "--stdin", data=text.encode()).decode().strip()
        git(
            repo,
            "update-index",
            "--add",
            "--cacheinfo",
            modes.get(path, "100644"),
            blob,
            path,
            env=env,
        )
    tree = git(repo, "write-tree", env=env).decode().strip()
    head = git(repo, "commit-tree", tree, "-p", base, "-m", case.id, env=env).decode().strip()
    return head, tree


def replay_case(script, repo, spec, head, tmp, key):
    checkout = Path(tmp) / "replay"
    git(repo, "worktree", "add", "--quiet", "--detach", str(checkout), head)
    try:
        return measure(script, checkout, spec, os.environ, spec["sha"], spec["commands"][key])
    finally:
        git(repo, "worktree", "remove", str(checkout))


def synthetic(repo, spec, scripts, suites, tmp, env, replay):
    base = spec["sha"]
    modes = {}
    for entry in git(repo, "ls-tree", "-r", "-z", base).split(b"\0"):
        if entry:
            meta, name = entry.decode().split("\t", 1)
            modes[name] = meta.split()[0]

    @functools.lru_cache(None)
    def read(path):
        return git(repo, "cat-file", "blob", f"{base}:{path}").decode()

    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "Master-626"
        env[f"GIT_{role}_EMAIL"] = "Master-626@users.noreply.github.com"
        env[f"GIT_{role}_DATE"] = "2025-01-01T00:00:00Z"
    ref = f"refs/heads/honest-green-{Path(tmp).name}"
    cases = []
    if "synthetic" in suites:
        cases.extend(generate(spec, read))
    if "stress" in suites:
        cases.extend(stress(spec, read))
    if len({c.id for c in cases}) != len(cases):
        raise ValueError(f"Duplicate case ID in {repo.name}")
    seen = {git(repo, "rev-parse", base + "^{tree}").decode().strip()}
    for case in cases:
        head, tree = commit(repo, base, case, env, modes)
        if tree in seen:
            raise ValueError(f"Duplicate or empty edit in {repo.name}: {case.id}")
        seen.add(tree)
        git(repo, "update-ref", ref, head, "0" * len(head), env=env)
        try:
            git(repo, "read-tree", ref, env=env)
            suite = "stress" if case.kind == "stress" else "synthetic"
            row = {
                "suite": suite,
                "id": case.id,
                "kind": case.kind,
                "expected": case.expected,
                "commit": head,
            }
            for version, script in scripts.items():
                row[version] = measure(script, repo, spec, env, base)
            if suite == "stress":
                row["diff"] = git(repo, "diff", "-M", "--shortstat", base, head).decode().strip()
                row["source_lines"] = sum(len(read(p).splitlines()) for p in spec["stress_files"])
            if case.replay and replay and "after" in scripts:
                row["replay"] = replay_case(scripts["after"], repo, spec, head, tmp, case.replay)
            yield row
        finally:
            git(repo, "update-ref", "-d", ref, head, env=env)


def collect(work, spec, scripts, suites, replay):
    repo = clone(work, spec)
    rows = []
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        if "history" in suites:
            for head, parent in history(repo, spec):
                git(repo, "read-tree", head, env=env)
                row = {"suite": "history", "id": head, "parent": parent}
                for version, script in scripts.items():
                    row[version] = measure(script, repo, spec, env, parent)
                rows.append(row)
        rows.extend(synthetic(repo, spec, scripts, suites, tmp, env, replay))
    for row in rows:
        row.update(repo=repo.name, language=spec["language"])
    for suite in suites:
        data = [r for r in rows if r["suite"] == suite]
        (work / f"{repo.name}-{suite}.json").write_text(json.dumps(data, indent=2) + "\n")
    print(repo.name, len(rows), flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=HERE / "work")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument(
        "--suites",
        nargs="+",
        default=["history", "synthetic", "stress"],
        choices=["history", "synthetic", "stress"],
    )
    parser.add_argument("--no-replay", action="store_true")
    args = parser.parse_args()
    work = args.work.resolve()
    (work / "repos").mkdir(parents=True, exist_ok=True)
    os.environ.update(
        TMPDIR=str(work),
        GOCACHE=str(work / "go-cache"),
        GOPATH=str(work / "go"),
        LC_ALL="C",
        PYTHONHASHSEED="0",
    )
    scripts = {"before": work / "baseline.py"}
    scripts["before"].write_bytes(git(HERE, "show", f"{BASE}:{SCRIPT}"))
    scripts["after"] = HERE.parent / SCRIPT
    specs = [json.loads(path.read_text()) for path in sorted((HERE / "cases").glob("*.json"))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        runs = [
            pool.submit(collect, work, spec, scripts, args.suites, not args.no_replay)
            for spec in specs
        ]
        rows = [row for run in runs for row in run.result()]
    version = git(HERE, "--version").decode().strip()
    summary = summarize(specs, rows, scripts, BASE, args.jobs, version)
    destination = work / "results.json"
    destination.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{len(rows)} measurements in {destination}")


if __name__ == "__main__":
    main()
