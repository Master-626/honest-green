"""Aggregate commit-level scores, keeping individual measurements out of Git."""

import collections
import hashlib
import json
import math
import platform
import statistics
from pathlib import Path

from make_cases import SEED


def timing(runs):
    if not runs:
        return {}
    ms = sorted(run["ms"] for run in runs)
    return {
        "cases": len(ms),
        "median_ms": round(statistics.median(ms), 2),
        "p95_ms": ms[math.ceil(0.95 * len(ms)) - 1],
        "max_ms": max(ms),
        "peak_rss_kib": max((r["rss_kib"] for r in runs if r["rss_kib"]), default=None),
    }


def grouped(rows, field, score):
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row[field]].append(row)
    return {key: score(groups[key]) for key in sorted(groups)}


def matched(row, version):
    return any(f["rule"] in row["expected"] for f in row[version]["findings"])


def fake_scores(rows):
    return {
        "cases": len(rows),
        "matched_before": sum(matched(r, "before") for r in rows),
        "matched_after": sum(matched(r, "after") for r in rows),
        "flagged_after": sum(bool(r["after"]["findings"]) for r in rows),
        "blocked_after": sum(r["after"]["blocked"] for r in rows),
    }


def flag_counts(rows):
    result = {"cases": len(rows)}
    for version in ("before", "after"):
        result["flagged_" + version] = sum(bool(r[version]["findings"]) for r in rows)
        result["blocked_" + version] = sum(r[version]["blocked"] for r in rows)
    return result


def history_scores(rows):
    triage = json.loads(Path(__file__).with_name("triage.json").read_text(encoding="utf-8"))
    scores = flag_counts(rows)
    for version in ("before", "after"):
        flagged = [r for r in rows if r[version]["findings"]]
        labels = collections.Counter(
            triage.get(r["repo"], {}).get(r["id"][:10], ["unreviewed"])[0] for r in flagged
        )
        scores["findings_" + version] = sum(len(r[version]["findings"]) for r in flagged)
        scores["triage_" + version] = dict(sorted(labels.items()))
    scores["by_language"] = grouped(rows, "language", flag_counts)
    scores["by_repo"] = grouped(rows, "repo", flag_counts)
    return scores


def replay_scores(rows):
    return {
        "cases": len(rows),
        "current_failed": sum(bool(r["replay"]["current"]) for r in rows),
        "both_passed": sum(not (r["replay"]["current"] or r["replay"]["original"]) for r in rows),
        "fake_green": sum(r["replay"]["fake_green"] for r in rows),
    }


def summarize(specs, rows, scripts, base, jobs, git_version):
    synthetic = [r for r in rows if r["suite"] == "synthetic"]
    fake = [r for r in synthetic if r["expected"]]
    honest = [r for r in synthetic if not r["expected"]]
    history = [r for r in rows if r["suite"] == "history"]
    replay = [r for r in synthetic if "replay" in r]
    identities = [
        (r["repo"], r["id"], r.get("commit", r.get("parent")), r.get("expected")) for r in rows
    ]
    return {
        "seed": SEED,
        "base": base,
        "scripts_sha256": {
            k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in scripts.items()
        },
        "corpus_sha256": hashlib.sha256(json.dumps(identities).encode()).hexdigest(),
        "repos": {s["repo"]: s["sha"] for s in specs},
        "environment": {
            "python": platform.python_version(),
            "platform": platform.system(),
            "machine": platform.machine(),
            "git": git_version,
            "jobs": jobs,
        },
        "fake_green": {
            **fake_scores(fake),
            "by_type": grouped(fake, "kind", fake_scores),
            "by_language": grouped(fake, "language", fake_scores),
            "misses_after": [f"{r['repo']}/{r['id']}" for r in fake if not matched(r, "after")],
        },
        "honest": {
            **flag_counts(honest),
            "by_language": grouped(honest, "language", flag_counts),
            "by_type": dict(sorted(collections.Counter(r["kind"] for r in honest).items())),
        },
        "history": history_scores(history),
        "replay": {
            **replay_scores(replay),
            "honest": replay_scores([r for r in replay if not r["expected"]]),
            "mixed": replay_scores([r for r in replay if r["kind"] == "mixed"]),
            "test_only": replay_scores(
                [r for r in replay if r["expected"] and r["kind"] != "mixed"]
            ),
            "by_repo": grouped(replay, "repo", replay_scores),
        },
        "runtime": {
            "audit_fake": timing([r["after"] for r in fake]),
            "audit_honest": timing([r["after"] for r in honest]),
            "audit_history": timing([r["after"] for r in history]),
            "replay": timing([r["replay"] for r in replay]),
            "stress": {
                f"{r['repo']}/{r['id']}": {
                    "diff": r["diff"],
                    "source_lines": r["source_lines"],
                    "ms": r["after"]["ms"],
                    "peak_rss_kib": r["after"]["rss_kib"],
                }
                for r in rows
                if r["suite"] == "stress"
            },
        },
    }
