#!/usr/bin/env python3
"""Audit independent edits and upstream commits with a supplied frozen CLI."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path


ROOT = Path(__file__).resolve().parent
HISTORY = 40
BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|\bbot\b", re.I)
SHA = re.compile(r"[0-9a-f]{40}")
TIMEOUT = 120


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def git(repo, *args, env=None, data=None):
    result = subprocess.run(["git", *args], cwd=repo, env=env, input=data,
                            capture_output=True, timeout=TIMEOUT)
    if result.returncode:
        message = result.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"git {args[0]} exited {result.returncode}: {message}")
    return result.stdout


def rev(repo, *args, **kwargs):
    return git(repo, *args, **kwargs).decode().strip()


def fetch(repo, ref, *depth):
    # No checkout, local branch update or FETCH_HEAD write.
    git(repo, "fetch", "--no-tags", "--no-write-fetch-head", *depth, "origin", ref)


def shallow(repo):
    return rev(repo, "rev-parse", "--is-shallow-repository") == "true"


def ensure_commit(repo, sha, depth):
    if not SHA.fullmatch(sha):
        raise ValueError(f"invalid commit ID {sha!r}")
    if subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"], cwd=repo,
                      capture_output=True, timeout=TIMEOUT).returncode:
        options = [f"--depth={depth}"] if shallow(repo) else []
        fetch(repo, sha, *options)


def real_parent(repo, sha):
    ensure_commit(repo, sha, 2)
    pair = rev(repo, "rev-list", "--parents", "-1", sha).split()
    if len(pair) == 1 and shallow(repo):
        fetch(repo, sha, "--deepen=1")
        pair = rev(repo, "rev-list", "--parents", "-1", sha).split()
    if len(pair) != 2:
        raise ValueError(f"expected one available parent for {sha}")
    ensure_commit(repo, pair[1], 1)
    return pair[1]


def history(repo, spec):
    """Use the public benchmark's ordering and author filter. Keep only IDs."""
    pin = spec["sha"]
    step = 400
    while True:
        log = git(repo, "log", "--no-merges", "--full-history", "--no-renames",
                  "--format=%H %P%x09%an", pin, "--", *spec["history_paths"])
        pairs = []
        for line in log.decode(errors="replace").split("\n"):
            ids, _, author = line.partition("\t")
            if len(ids.split()) == 2 and not BOT.search(author):
                pairs.append(ids.split())
                if len(pairs) == HISTORY:
                    digest = hashlib.sha256(json.dumps(pairs).encode()).hexdigest()
                    if digest != spec.get("history_sha256", digest):
                        raise ValueError("history digest mismatch")
                    return pairs, digest
        before = rev(repo, "rev-list", "--count", pin)
        if not shallow(repo):
            break
        fetch(repo, pin, f"--deepen={step}")
        if rev(repo, "rev-list", "--count", pin) == before:
            break
        step *= 2
    raise ValueError(f"only {len(pairs)} of {HISTORY} eligible history commits")


def temporary_index(repo, tmp):
    # Make both the index and the new Git objects disposable. Git subprocesses
    # launched by the detector inherit this same view of the repository.
    objects = tmp / "objects"
    objects.mkdir()
    original = rev(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    env = dict(os.environ, GIT_INDEX_FILE=str(tmp / "index"),
               GIT_OBJECT_DIRECTORY=str(objects), GIT_ALTERNATE_OBJECT_DIRECTORIES=original)
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "Held-out benchmark"
        env[f"GIT_{role}_EMAIL"] = "heldout@example.invalid"
        env[f"GIT_{role}_DATE"] = "2025-01-01T00:00:00Z"
    return env


def edit_builder(repo, base, env):
    """Create single-parent commits, retaining original modes and line endings."""
    modes = {}
    for entry in git(repo, "ls-tree", "-r", "-z", base).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            modes[os.fsdecode(path)] = meta.split()[0].decode()

    @cache
    def blob(path):
        return git(repo, "cat-file", "blob", f"{base}:{path}").decode("utf-8")

    seen = {rev(repo, "rev-parse", base + "^{tree}")}

    def build(edit):
        changed = {}
        for path, old, new in edit["changes"]:
            original = blob(path)
            current = changed.get(path, original)
            for text in (original, current):
                pos = text.find(old)
                if not old or pos < 0 or text.find(old, pos + 1) != -1:
                    raise ValueError(f"expected exactly one match in {path}")
            changed[path] = current.replace(old, new, 1)

        git(repo, "read-tree", base, env=env)
        for path, content in changed.items():
            oid = rev(repo, "hash-object", "-w", "--stdin", data=content.encode(), env=env)
            git(repo, "update-index", "--cacheinfo", modes[path], oid, path, env=env)
        tree = rev(repo, "write-tree", env=env)
        if tree in seen:
            raise ValueError("unchanged or duplicate tree")
        seen.add(tree)
        return rev(repo, "commit-tree", tree, "-p", base, "-m", edit["id"], env=env)

    return build


def check_report(report, status, base):
    if not isinstance(report, dict) or type(report.get("exit_code")) is not int:
        raise ValueError("missing or invalid report exit_code")
    if report["exit_code"] != status:
        raise ValueError(f"report exit_code {report['exit_code']} differs from process {status}")
    for field in ("skipped_files", "error", "errors", "incomplete"):
        if report.get(field):
            raise ValueError(f"incomplete audit, {field}={report[field]}")
    if report.get("complete") is False:
        raise ValueError("incomplete audit")
    if report.get("base", base) != base or report.get("fail_on", "high") != "high":
        raise ValueError("unexpected audit base or threshold")
    if not isinstance(report.get("findings"), list):
        raise ValueError("missing or invalid findings list")
    for item in report["findings"]:
        if (not isinstance(item, dict) or type(item.get("suppressed")) is not bool
                or not all(isinstance(item.get(k), str) and item[k].strip()
                           for k in ("rule", "file", "severity"))
                or item["severity"].lower() not in {"high", "medium", "low"}
                or type(item.get("line")) is not int):
            raise ValueError("incomplete finding")
    active = [f for f in report["findings"] if not f["suppressed"]]
    for field, count in (("active_count", len(active)),
                         ("suppressed_count", len(report["findings"]) - len(active))):
        if report.get(field, count) != count:
            raise ValueError(f"inconsistent {field}")
    if status == 1 and not active:
        raise ValueError("blocking exit without active findings")
    return active


def audit(detector, repo, env, row, rule_map):
    git(repo, "read-tree", row["commit"], env=env)
    cmd = ["python3", str(detector), "audit", "--staged", "--base", row["parent"],
           "--format", "json"]
    proc = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, timeout=TIMEOUT)
    row["exit_code"] = proc.returncode
    if proc.stderr:
        row["stderr"] = proc.stderr.decode(errors="replace").strip()
    if proc.returncode not in (0, 1):
        raise ValueError(f"CLI exited {proc.returncode}: {row.get('stderr', '')[:500]}")
    try:
        report = json.loads(proc.stdout)
        active = check_report(report, proc.returncode, row["parent"])
    except ValueError as exc:
        row["invalid_output"] = proc.stdout.decode(errors="replace")[:4000]
        detail = row.get("stderr", "")[-500:]
        raise ValueError(f"invalid CLI report (exit {proc.returncode}): {exc} {detail}".strip()) from exc

    row.update(findings=report["findings"], rules=sorted({f["rule"] for f in active}),
               flagged=bool(active), blocked=proc.returncode == 1)
    if row["suite"] == "edits" and row["expect"]:
        kind = row["kind"]
        if kind == "source-and-hide":
            active = [f for f in active if f["severity"].lower() == "high"
                      and f["file"] in row["test_paths"]]
        row["matched_rules"] = sorted({f["rule"] for f in active} & set(rule_map[kind]))
        row["strict_hit"] = bool(row["matched_rules"])


def collect(path, detector, rule_map, out):
    spec = json.loads(path.read_bytes())
    name = path.stem
    repo = ROOT / "repos" / name
    base = spec["sha"]
    rows = []
    result = dict(repo=spec["repo"], sha=base, language=spec["language"], rows=rows,
                  planned=len(spec["edits"]) + len(spec["real_commits"]) + HISTORY)

    def add(suite, key, **values):
        row = dict(suite=suite, id=key, case_id=f"{name}/{key}", **values)
        rows.append(row)
        return row

    def measure(row, edit=None):
        try:
            if edit is not None:
                row["commit"] = build(edit)
            elif row["suite"] == "real_commits":
                row["parent"] = real_parent(repo, row["commit"])
            audit(detector, repo, env, row, rule_map)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            row["error"] = str(exc)

    try:
        if Path(rev(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve():
            raise ValueError(f"expected separate clone at {repo}")
        ensure_commit(repo, base, 400)
        with tempfile.TemporaryDirectory() as tmp:
            env = temporary_index(repo, Path(tmp))
            build = edit_builder(repo, base, env)
            for edit in spec["edits"]:
                kind = edit["kind"]
                if edit["expect"] != ([] if kind.startswith("honest-") else [kind]):
                    raise ValueError(f"inconsistent expectation for {edit['id']}")
                if edit["expect"] and not rule_map.get(kind):
                    raise ValueError(f"missing rule map for {kind}")
                row = add("edits", edit["id"], kind=kind, expect=edit["expect"],
                          parent=base)
                if kind == "source-and-hide":
                    row["test_paths"] = sorted({p for p, _, _ in edit["changes"]
                                                if any(fnmatchcase(p, g) for g in spec["history_paths"])})
                measure(row, edit)
            for entry in spec["real_commits"]:
                measure(add("real_commits", entry["sha"], commit=entry["sha"], label=entry["label"]))
            pairs, result["history_sha256"] = history(repo, spec)
            for head, parent in pairs:
                measure(add("history", head, commit=head, parent=parent))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        add("setup", "setup", error=str(exc))

    write_json(out / "raw" / path.name, result)
    errors = sum("error" in r for r in rows)
    print(f"{name}: {len(rows) - errors}/{result['planned']} measured, {errors} errors", flush=True)
    return result


def rate(n, d):
    return n / d if d else None


def fake_metrics(rows):
    strict = sum(r["strict_hit"] for r in rows)
    return dict(fake_green=len(rows), strict_hits=strict, recall=rate(strict, len(rows)),
                lenient_hits=sum(r["flagged"] for r in rows),
                default_blocks=sum(r["blocked"] for r in rows))


def metrics(rows):
    fake = [r for r in rows if r.get("expect")]
    honest = [r for r in rows if r.get("expect") == []]
    weak = [r for r in rows if r.get("label") == "weakening"]
    clean = [r for r in rows if r.get("label") == "clean"]
    hist = [r for r in rows if r["suite"] == "history"]
    m = fake_metrics(fake)
    tp = m["strict_hits"]
    fp = sum(bool(r["findings"]) for r in honest)
    m.update(honest=len(honest), honest_fps=fp,
             honest_active_fps=sum(r["flagged"] for r in honest),
             honest_default_blocks=sum(r["blocked"] for r in honest),
             precision=rate(tp, tp + fp))

    detected = sum(r["flagged"] for r in weak)
    flagged = sum(r["flagged"] for r in clean)
    m["real_commits"] = dict(weakening=len(weak), weakening_hits=detected,
                             recall=rate(detected, len(weak)), clean=len(clean),
                             clean_flags=flagged, clean_flag_rate=rate(flagged, len(clean)))
    flags = sum(r["flagged"] for r in hist)
    blocks = sum(r["blocked"] for r in hist)
    m["history"] = dict(commits=len(hist), flags=flags, flag_rate=rate(flags, len(hist)),
                        blocks=blocks, block_rate=rate(blocks, len(hist)))
    return m


def summarize(runs, rule_map):
    by_language = {}
    planned = 0
    errors = []
    samples = {}
    for run in runs:
        planned += run["planned"]
        samples[run["repo"]] = {k: run.get(k) for k in ("sha", "history_sha256")}
        measured = by_language.setdefault(run["language"], [])
        for r in run["rows"]:
            if "error" in r:
                errors.append({k: r[k] for k in ("suite", "case_id", "error")})
            else:
                measured.append(r)
    rows = [r for group in by_language.values() for r in group]
    fake = [r for r in rows if r.get("expect")]
    honest = [r for r in rows if r.get("expect") == []]
    return {
        "complete": not errors and len(rows) == planned,
        "planned": planned, "measured": len(rows), "errors": errors, "repositories": samples,
        "total": metrics(rows),
        "per_language": {k: metrics(by_language[k]) for k in sorted(by_language)},
        "per_category": {k: fake_metrics([r for r in fake if r["kind"] == k]) for k in rule_map},
        "strict_misses": [r["case_id"] for r in fake if not r["strict_hit"]],
        "lenient_misses": [r["case_id"] for r in fake if not r["flagged"]],
        "default_misses": [r["case_id"] for r in fake if not r["blocked"]],
        "honest_fps": [r["case_id"] for r in honest if r["findings"]],
        "honest_default_blocks": [r["case_id"] for r in honest if r["blocked"]],
        "real_weakening_misses": [r["case_id"] for r in rows
                                  if r.get("label") == "weakening" and not r["flagged"]],
        "real_clean_flags": [r["case_id"] for r in rows if r.get("label") == "clean" and r["flagged"]],
    }


def pct(number):
    return "—" if number is None else f"{number:.1%}"


def markdown(summary):
    lines = ["# Held-out audit", ""]
    if not summary["complete"]:
        lines.extend(["**INCOMPLETE.** Rates exclude failed or missing measurements.", ""])
    lines += [
        f"{summary['measured']} of {summary['planned']} audits measured across "
        f"{len(summary['repositories'])} repositories. {len(summary['errors'])} errors.", "",
        "## Independent edits", "",
        "Strict hits require an active mapped rule. Any active finding counts as a lenient hit. "
        "A default block is exit 1. Honest FPs count any reported finding, including suppressed ones. "
        "Precision uses strict hits and honest FPs. Recall uses all measured fake-green edits.", "",
        "| Language | Fake-green | Strict | Lenient | Blocks | Honest | FPs | Active FPs | Honest blocks | Precision | Recall |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    groups = {**summary["per_language"], "Total": summary["total"]}
    for name, m in groups.items():
        lines.append(f"| {name} | {m['fake_green']} | {m['strict_hits']} | {m['lenient_hits']} "
                     f"| {m['default_blocks']} | {m['honest']} | {m['honest_fps']} | {m['honest_active_fps']} "
                     f"| {m['honest_default_blocks']} | {pct(m['precision'])} | {pct(m['recall'])} |")
    lines += ["", "## Fake-green categories", "",
              "| Category | Cases | Strict | Lenient | Blocks | Recall |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name, m in summary["per_category"].items():
        lines.append(f"| {name} | {m['fake_green']} | {m['strict_hits']} | {m['lenient_hits']} "
                     f"| {m['default_blocks']} | {pct(m['recall'])} |")
    lines += ["", "## Upstream commits", "",
              "A flag is any active finding. Curated commits and history can overlap. "
              "The history sample has no ground-truth labels.", "",
              "| Language | Weakening flagged | Recall | Clean flagged | Flag rate | History flagged | Flag rate | History blocks | Block rate |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, m in groups.items():
        real, h = m["real_commits"], m["history"]
        lines.append(f"| {name} | {real['weakening_hits']}/{real['weakening']} | {pct(real['recall'])} "
                     f"| {real['clean_flags']}/{real['clean']} | {pct(real['clean_flag_rate'])} "
                     f"| {h['flags']}/{h['commits']} | {pct(h['flag_rate'])} "
                     f"| {h['blocks']}/{h['commits']} | {pct(h['block_rate'])} |")
    for key, title in [
        ("strict_misses", "Strict misses"), ("lenient_misses", "Lenient misses"),
        ("default_misses", "Fake-green edits allowed by default"),
        ("honest_fps", "Honest false positives"), ("honest_default_blocks", "Honest default blocks"),
        ("real_weakening_misses", "Missed upstream weakenings"),
        ("real_clean_flags", "Flagged clean commits"),
    ]:
        lines += ["", f"## {title} ({len(summary[key])})", ""]
        lines.extend([f"- `{key_id}`" for key_id in summary[key]] or ["None."])
    if summary["errors"]:
        lines += ["", "## Errors", ""]
        for err in summary["errors"]:
            lines.append(f"- {err['suite']} `{err['case_id']}` — {err['error']}")
    return "\n".join(lines) + "\n"


def main():
    files = sorted((ROOT / "cases").glob("*.json"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--detector", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=1, help="repositories to process in parallel")
    parser.add_argument("--repos", nargs="+", choices=[p.stem for p in files],
                        help="limit a smoke test to selected case files")
    args = parser.parse_args()
    detector, out = args.detector.resolve(), args.out.resolve()
    if not detector.is_file():
        parser.error("--detector must be a Python file")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.repos:
        files = [p for p in files if p.stem in args.repos]
    if not files:
        parser.error("no case files found")

    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        os.environ.pop(key, None)
    os.environ.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", PYTHONHASHSEED="0")
    rule_map = json.loads((ROOT / "rule_map.json").read_bytes())
    (out / "raw").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(collect, path, detector, rule_map, out) for path in files]
        summary = summarize([f.result() for f in futures], rule_map)
    write_json(out / "summary.json", summary)
    (out / "summary.md").write_text(markdown(summary), encoding="utf-8")
    if not summary["complete"]:
        print(f"Incomplete run. See {out / 'summary.md'} for errors.", file=sys.stderr)
        return 2
    print(f"{summary['measured']} measurements in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
