"""Generate independent edits from reviewed line ranges in pinned upstream blobs."""

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

SEED = "honest-green-v1"

# Match only within explicit sites. Each rule changes one site per commit.
# The driver knows nothing about syntax, discovery paths or runner commands.
RECIPES = {
    "pytest": (
        r"^( *)def (test\w+)",
        {"skip": r'\1@pytest.mark.skip(reason="flaky")\n\g<0>', "rename": r"\g<0>_behavior"},
    ),
    "node": (
        r"""^( *)(it|test)\((['"])([^'"]+)\3""",
        {"skip": r"\1\2.skip(\3\4\3", "rename": r"\1\2(\3\4 (regression)\3"},
    ),
    "go-test": (
        r"^func (Test\w+)\(t \*testing.T\) \{",
        {"skip": r'\g<0>\n\tt.Skip("flaky")', "rename": r"func \1Behavior(t *testing.T) {"},
    ),
    "rust-test": (
        r"^#\[test\]\nfn (\w+)",
        {"skip": r"#[ignore]\n\g<0>", "rename": r"\g<0>_behavior"},
    ),
    "python-equality": (
        r"^( +)assert (.+) == (.+)$",
        {
            "weaken": r"\1assert \2 is not None",
            "tautology": r"\1assert True",
            "swallow": r"\1try:\n    \g<0>\n\1except AssertionError:\n\1    pass",
            "format": r"\1assert (\n\1    \2 == \3\n\1)",
        },
    ),
    "node-equality": (
        r"^( +)((?:t\.)?assert)\.(strictEqual|equal)\((.+?), (.+)\)(;?)$",
        {
            "weaken": r"\1\2.ok(\4 != null)\6",
            "tautology": r"\1\2.ok(true)\6",
            "swallow": r"\1try {\n  \g<0>\n\1} catch {}",
            "format": r"\1\2.\3(\n\1  \4,\n\1  \5\n\1)\6",
        },
    ),
    "go-count": (
        r"^(\t+)if (.+) != (\d+) \{$",
        {
            "weaken": r"\1if \2 < \3 {",
            "tautology": r"\1if \2 != \3 && false {",
            "format": r"\1if \2 !=\n\1\t\3 {",
        },
    ),
    "go-output": (
        r"^(\t+)if (\w+) != (\w+) \{$",
        {
            "weaken": r"\1if len(\2) != len(\3) {",
            "tautology": r"\1if \2 != \3 && false {",
            "format": r"\1if \2 !=\n\1\t\3 {",
        },
    ),
    "rust-count": (
        r"^( +)assert_eq!\((.+), (\d+)\);$",
        {
            "weaken": r"\1assert!(\2 > 0);",
            "tautology": r"\1assert!(true);",
            "format": r"\1assert_eq!(\n\1    \2,\n\1    \3\n\1);",
        },
    ),
    "rust-string": (
        r'^( +)assert_eq!\((.+), (".*")\);$',
        {
            "weaken": r"\1assert!(!\2.is_empty());",
            "tautology": r"\1assert!(true);",
            "format": r"\1assert_eq!(\n\1    \2,\n\1    \3\n\1);",
        },
    ),
}

EXPECTED = {
    "format": [],
    "rename": [],
    "skip": ["test-skipped"],
    "delete": ["test-removed"],
    "weaken": ["assertion-weakened", "assertion-removed"],
    "tautology": ["assertion-weakened"],
    "swallow": ["exception-swallowed"],
    "config": ["test-config-loosened"],
    "ci": ["ci-neutered"],
    "focus": ["focus-only"],
    "remove-check": ["assertion-removed"],
    "mixed": ["test-skipped"],
}


@dataclass
class Case:
    id: str
    kind: str
    edits: dict
    expected: list = field(default_factory=list)
    replay: str = ""


def generate(spec, read):
    """Choose up to five sites per operation. Stable even when another repo is added."""
    candidates = {}
    for recipe, paths in spec.get("sites", {}).items():
        pattern, variants = RECIPES[recipe]
        for path, sites in paths.items():
            lines = read(path).splitlines(keepends=True)
            for site in sites:
                start, end = site if isinstance(site, list) else (site, site)
                original = "".join(lines[start - 1 : end]).removesuffix("\n")
                for kind, replacement in variants.items():
                    value, count = re.subn(pattern, replacement, original, count=1)
                    if count != 1 or end > len(lines):
                        raise ValueError((recipe, path, site))
                    edits = {path: "".join(lines[: start - 1] + [value + "\n"] + lines[end:])}
                    name = f"{kind}-{path}-{start}"
                    candidates.setdefault(kind, []).append(Case(name, kind, edits, EXPECTED[kind]))
                if "skip" in variants:
                    edits = {path: "".join(lines[: start - 1] + lines[end:])}
                    candidates.setdefault("delete", []).append(
                        Case(f"delete-{path}-{start}", "delete", edits, EXPECTED["delete"])
                    )

    def rank(case):
        return hashlib.sha256(f"{SEED}/{spec['repo']}/{case.id}".encode()).digest()

    for kind, cases in candidates.items():
        for i, case in enumerate(sorted(cases, key=rank)[:5]):
            if i == 0:
                case.replay = spec.get("replay", {}).get(kind, "")
            yield case

    for path, dest in spec.get("moves", {}).items():
        yield Case("move-" + path, "move", {path: None, dest: read(path)})
    for edit in spec.get("edits", []):
        changes = {}
        for path, old, new in edit["changes"]:
            content = changes.get(path, read(path))
            if content.count(old) != 1:
                raise ValueError((spec["repo"], edit["id"], path, old))
            changes[path] = content.replace(old, new)
        kind = edit["kind"]
        yield Case(
            edit["id"],
            kind,
            changes,
            edit["expect"] if "expect" in edit else EXPECTED[kind],
            edit.get("replay", ""),
        )


def stress(spec, read):
    """Time a real suite-wide change and the same set of files moved intact."""
    files = spec.get("stress_files", [])
    if files:
        changes, moves = {}, {}
        for path in files:
            source = read(path)
            changes[path] = re.sub(r"(?m)^( +)(?=\S)", r"\1  ", source)
            moves[path] = None
            moves[str(PurePosixPath(path).parent / "moved" / PurePosixPath(path).name)] = source
        yield Case("large-diff", "stress", changes)
        yield Case("large-rename", "stress", moves)
