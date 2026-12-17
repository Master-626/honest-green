"""Offline harness tests. All CLI invocations use a temporary stub."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run_heldout as runner


STUB = """\
import json, subprocess, sys

base = sys.argv[4]
assert sys.argv[1:] == ["audit", "--staged", "--base", base, "--format", "json"]
assert subprocess.check_output(["git", "diff", "--cached", "--name-only", base])
report = dict(base=base, verdict="HONEST GREEN", exit_code=0, fail_on="high",
              findings=[], active_count=0, suppressed_count=0, skipped_files=[], replay=None)
print(json.dumps(report))
"""


class HeldoutTest(unittest.TestCase):
    def test_empty_audits(self):
        names = ["echo", "marshmallow"]

        def snapshot():
            result = []
            for name in names:
                path = runner.ROOT / "repos" / name
                result.append(((path / ".git/index").read_bytes(), runner.git(path, "show-ref"),
                               runner.git(path, "status", "--porcelain", env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))))
            return result

        before = snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "stub_detector.py"
            stub.write_text(STUB)
            out = Path(tmp) / "out"
            cmd = ["python3", str(runner.ROOT / "run_heldout.py"), "--detector", str(stub),
                   "--out", str(out), "--jobs", "2", "--repos", *names]
            subprocess.run(cmd, check=True)
            summary = json.loads((out / "summary.json").read_bytes())
            self.assertTrue(summary["complete"])
            self.assertEqual(summary["measured"], 163)
            self.assertEqual(len(summary["strict_misses"]), 35)
            self.assertEqual(summary["strict_misses"], summary["lenient_misses"])
            self.assertEqual(summary["honest_fps"], [])
            self.assertEqual(summary["total"]["honest"], 28)
            self.assertEqual(summary["total"]["real_commits"]["clean"], 10)
            self.assertEqual(summary["total"]["real_commits"]["weakening"], 10)
            self.assertEqual(summary["total"]["history"]["commits"], 80)
            md = (out / "summary.md").read_text()
            for key in summary["strict_misses"] + summary["real_weakening_misses"]:
                self.assertIn(key, md)
            for name in names:
                data = json.loads((out / "raw" / f"{name}.json").read_bytes())
                repo = runner.ROOT / "repos" / name
                spec = json.loads((runner.ROOT / "cases" / f"{name}.json").read_bytes())
                edits = [r for r in data["rows"] if r["suite"] == "edits"]
                self.assertEqual(len({r["commit"] for r in edits}), len(spec["edits"]))
                self.assertEqual({r["parent"] for r in edits}, {spec["sha"]})
                for row in data["rows"]:
                    if row["suite"] != "edits":
                        self.assertEqual(row["parent"], runner.rev(repo, "rev-parse", row["commit"] + "^"))
                    self.assertEqual(row["exit_code"], 0)
                    self.assertEqual(row["findings"], [])
        self.assertEqual(snapshot(), before)

    def test_incomplete_reports(self):
        for report in (None, {}, {"exit_code": 0}, {"exit_code": 0, "findings": [None]},
                       {"exit_code": 1, "findings": []},
                       {"exit_code": 0, "findings": [], "skipped_files": ["x"]}):
            with self.subTest(report=report), self.assertRaises(ValueError):
                runner.check_report(report, 0, "base")

    def test_failure_accounting(self):
        name = "marshmallow"
        repo = runner.ROOT / "repos" / name
        spec = json.loads((runner.ROOT / "cases" / f"{name}.json").read_bytes())
        commits = [entry["sha"] for entry in spec["real_commits"][:3]]
        parents = [runner.rev(repo, "rev-parse", sha + "^") for sha in commits]
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "stub_detector.py"
            errors = f"""
if base == "{parents[0]}":
    raise RuntimeError("simulated crash")
if base == "{parents[1]}":
    print("truncated")
    sys.exit(0)
if base == "{parents[2]}":
    report["skipped_files"] = ["unread.py"]
"""
            stub.write_text(STUB.replace("print(json.dumps(report))", errors + "print(json.dumps(report))"))
            cmd = ["python3", str(runner.ROOT / "run_heldout.py"), "--detector", str(stub),
                   "--out", tmp, "--repos", name]
            proc = subprocess.run(cmd, capture_output=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            summary = json.loads((Path(tmp) / "summary.json").read_bytes())
            self.assertFalse(summary["complete"])
            failed = [r["case_id"] for r in summary["errors"] if r["suite"] == "real_commits"]
            self.assertEqual(failed, [f"{name}/{sha}" for sha in commits])
            self.assertEqual(summary["measured"], summary["planned"] - len(summary["errors"]))
            self.assertEqual(summary["total"]["real_commits"]["weakening"], 2)
            self.assertEqual(summary["real_weakening_misses"],
                             [f"{name}/{e['sha']}" for e in spec["real_commits"][3:5]])
            self.assertIn("INCOMPLETE", (Path(tmp) / "summary.md").read_text())

    def test_scoring(self):
        mapping = json.loads((runner.ROOT / "rule_map.json").read_bytes())
        rows = []

        def measure(key, kind, rule, severity="high", path="test.py", suppressed=False):
            expected = [] if kind.startswith("honest-") else [kind]
            row = dict(suite="edits", case_id=key, parent="base", commit="head", kind=kind,
                       expect=expected, test_paths=["test.py"])
            finding = dict(rule=rule, severity=severity, file=path, line=1, suppressed=suppressed)
            status = int(severity == "high" and not suppressed)
            report = dict(findings=[finding], exit_code=status)
            result = subprocess.CompletedProcess([], status, json.dumps(report).encode(), b"")
            with patch.object(runner, "git"), patch.object(subprocess, "run", return_value=result):
                runner.audit("stub", ".", {}, row, mapping)
            rows.append(row)

        measure("match", "source-and-hide", "assertion-weakened")
        measure("source", "source-and-hide", "exception-swallowed", path="prod.py")
        measure("medium", "source-and-hide", "exception-swallowed", "medium")
        measure("focus", "focus", "focus-only", "medium")
        measure("hidden", "skip", "test-skipped", suppressed=True)
        measure("fp", "honest-add", "assertion-removed")
        measure("suppressed", "honest-move", "test-skipped", suppressed=True)
        for key, label, flagged in (("weak1", "weakening", True),
                                    ("weak2", "weakening", False),
                                    ("clean", "clean", True)):
            rows.append(dict(case_id=key, suite="real_commits", label=label, flagged=flagged))
        for i in range(3):
            rows.append(dict(case_id=str(i), suite="history", flagged=i < 2, blocked=i == 0))
        run = dict(repo="stub", language="test", rows=rows, planned=len(rows))
        result = runner.summarize([run], mapping)
        self.assertTrue(result["complete"])
        self.assertEqual(result["strict_misses"], ["source", "medium", "hidden"])
        self.assertEqual(result["lenient_misses"], ["hidden"])
        self.assertEqual(result["honest_fps"], ["fp", "suppressed"])
        self.assertEqual(result["honest_default_blocks"], ["fp"])
        self.assertEqual(result["total"]["precision"], 2 / 4)
        self.assertEqual(result["total"]["recall"], 2 / 5)
        self.assertEqual(result["per_category"]["source-and-hide"]["default_blocks"], 2)
        self.assertEqual(result["real_weakening_misses"], ["weak2"])
        self.assertEqual(result["real_clean_flags"], ["clean"])
        self.assertEqual(result["total"]["real_commits"]["recall"], 1 / 2)
        self.assertEqual(result["total"]["real_commits"]["clean_flag_rate"], 1)
        self.assertEqual(result["total"]["history"]["flag_rate"], 2 / 3)
        self.assertEqual(result["total"]["history"]["block_rate"], 1 / 3)


if __name__ == "__main__":
    unittest.main()
