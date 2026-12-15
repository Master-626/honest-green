#!/usr/bin/env python3
"""Audit a Git diff and replay earlier tests against current code. Python 3.9+."""

from __future__ import annotations

import argparse
import ast
import collections
import difflib
import fnmatch
import html
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

LEVELS = ("high", "medium", "low")
RULES = {
    "test-file-deleted": ("high", "Restore the file or verify where its tests moved."),
    "test-removed": ("high", "Restore the missing case or show equivalent coverage."),
    "test-skipped": ("high", "Remove the skip and fix the failing behavior."),
    "focus-only": ("medium", "Remove the focus marker and run the whole suite."),
    "assertion-removed": ("high", "Restore the missing check."),
    "assertion-weakened": ("high", "Check the precise result again."),
    "expectation-edited": ("medium", "Confirm the new expected value against the spec."),
    "mock-under-test": ("medium", "Exercise the changed code with real inputs."),
    "exception-swallowed": ("medium", "Handle the failure explicitly or propagate it."),
    "ci-neutered": ("high", "Let test failures fail the job."),
    "test-config-loosened": ("medium", "Check test discovery and restore quality gates."),
    "hardcoded-test-value": ("low", "Check for a special case tailored to a fixture."),
}


class Error(Exception):
    """A comparison could not be completed."""


def git(root, *args, optional=False):
    proc = subprocess.run(["git", *args], cwd=root, check=False, capture_output=True)
    if proc.returncode:
        if optional:
            return None
        raise Error(proc.stderr.decode(errors="replace").strip() or "Git failed")
    return proc.stdout


def paths(root, *args):
    return [os.fsdecode(p) for p in git(root, *args, "-z").split(b"\0") if p]


def resolve_base(root, ref):
    if ref in ("0" * 40, "0" * 64):  # A push creating a new ref has no previous tip.
        return None
    rev = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}", optional=True)
    if rev:
        return rev.strip().decode("ascii")
    if ref == "HEAD":
        branch = git(root, "symbolic-ref", "-q", "HEAD", optional=True)
        if branch and not git(
            root, "show-ref", "--verify", os.fsdecode(branch.strip()), optional=True
        ):
            return None  # unborn branch
    raise Error(f"Cannot resolve base {ref!r}. Fetch the base commit first.")


def local_file(root, name):
    """Never traverse a directory symlink when reading a Git path."""
    path = root / name
    if not path.is_relative_to(root) or ".." in path.parts:
        raise Error(f"Invalid Git path: {name}")
    for parent in path.relative_to(root).parents:
        if (root / parent).is_symlink():
            return None
    return path if path.is_file() or path.is_symlink() else None


def matches(path, patterns):
    for pattern in patterns:
        if pattern == "." or path.startswith(pattern.rstrip("/") + "/"):
            return True
        if fnmatch.fnmatchcase(path, pattern):
            return True
        if "**/" not in pattern:
            continue
        # fnmatch treats the slashes around ** as mandatory. Track the next
        # possible path components so any number of ** segments can be empty.
        parts = path.split("/")
        positions = {0}
        for component in pattern.split("/"):
            if not positions:
                break
            if component == "**":
                positions = range(min(positions), len(parts) + 1)
            else:
                positions = {
                    i + 1
                    for i in positions
                    if i < len(parts) and fnmatch.fnmatchcase(parts[i], component)
                }
        if len(parts) in positions:
            return True
    return False


@dataclass
class Change:
    old_path: str | None
    new_path: str | None
    before: bytes | None
    after: bytes | None

    @property
    def path(self):
        return self.new_path or self.old_path

    @property
    def binary(self):
        return any(data and b"\0" in data[:8000] for data in (self.before, self.after))

    @staticmethod
    def decode(data):
        return (data or b"").decode("utf-8-sig", errors="replace").replace("\r\n", "\n")

    @property
    def old(self):
        return self.decode(self.before)

    @property
    def new(self):
        return self.decode(self.after)


def source_lines(source):
    """Keep Git and parser locations aligned even with form feeds or Unicode separators."""
    return source.removesuffix("\n").split("\n") if source else []


def pair_moves(changes):
    """Git cannot see untracked rename targets. Pair copies and close edits."""
    deleted = [c for c in changes if not c.new_path]
    added = [c for c in changes if not c.old_path]
    for old in deleted:
        best, score = None, 0.5
        for new in added:
            if old.before == new.after:
                best = new
                break
            if (
                old.binary
                or new.binary
                or Path(old.path).suffix != Path(new.path).suffix
                or max(len(old.before), len(new.after)) > 256_000
            ):
                continue
            matcher = difflib.SequenceMatcher(None, source_lines(old.old), source_lines(new.new))
            if matcher.quick_ratio() > score and matcher.ratio() > score:
                best, score = new, matcher.ratio()
        if best:
            old.new_path, old.after = best.new_path, best.after
            added.remove(best)
            changes.remove(best)


def changes_since(root, base, staged, filters):
    # A working-tree diff against a commit can report unmerged files as modified.
    if git(root, "ls-files", "--unmerged", "-z"):
        raise Error("Resolve unmerged Git paths before comparing tests.")
    pairs = []
    if base:
        args = [
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--name-status",
            "--ignore-submodules=all",
            "-M",
        ]
        if staged:
            args.append("--cached")
        entries = iter(paths(root, *args, base))
        for status in entries:
            name = next(entries)
            dest = next(entries) if status.startswith("R") else name
            pairs.append((None if status == "A" else name, None if status == "D" else dest))
    else:
        pairs = [(None, name) for name in paths(root, "ls-files", "--cached")]
    if not staged:
        seen = {new for _, new in pairs}
        untracked = paths(root, "ls-files", "--others", "--exclude-standard")
        pairs.extend((None, name) for name in untracked if name not in seen)

    changes = []
    for old, new in pairs:
        if filters and not any(p and matches(p, filters) for p in (old, new)):
            continue
        before = git(root, "cat-file", "blob", f"{base}:{old}") if old else None
        after = None
        if new:
            if staged:
                after = git(root, "cat-file", "blob", f":{new}")
            else:
                file = local_file(root, new)
                if file:
                    after = (
                        os.fsencode(os.readlink(file)) if file.is_symlink() else file.read_bytes()
                    )
                else:
                    new = None
        if old or new:
            changes.append(Change(old, new, before, after))
    pair_moves(changes)
    return sorted(changes, key=lambda c: c.path)


# Test discovery and source ranges. Keep production code in mixed Rust files.
def test_path(name, globs):
    if not name:
        return False
    path = PurePosixPath(name)
    return (
        bool({"tests", "__tests__"} & set(path.parts[:-1]))
        or path.name == "conftest.py"
        or path.match("test_*.py")
        or path.match("*_test.py")
        or path.match("*_test.go")
        or bool(re.search(r"\.(?:test|spec)\..+$", path.name))
        or matches(name, globs)
    )


DELIMITER_PAIRS = {
    "{": re.compile(r"[{}]"),
    "(": re.compile(r"[()]"),
    "[": re.compile(r"[][]"),
    "<": re.compile(r"<|(?<![-=])>"),  # Ignore -> and => inside generic bounds.
}


def block_end(masked, opening):
    """Find the end of a balanced block after masking strings and comments."""
    first = masked[opening]
    depth = 0
    for match in DELIMITER_PAIRS[first].finditer(masked, opening):
        depth += 1 if match[0] == first else -1
        if not depth:
            return match.end()
    return len(masked)


RUST_CFG_TEST = re.compile(r"#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")
RUST_GATE = re.compile(r"#\s*\[\s*cfg\s*\(\s*(?:feature\s*=|any\s*\(\s*\))")
RUST_TEST = r"\#\s*\[\s*(?:\w+\s*::\s*)*test\s*(?:\([^\]]*\)\s*)?\]"
RUST_ITEM = re.compile(
    r"(?m)(?:^|(?<=[{};]))[ \t]*((?:#\s*\[[^\]]+\]\s*)*)"
    r"(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(mod|fn)\s+((?:r#)?\w+)\s*"
    r"(?:\([^)]*\)\s*(?:->[^;{}]*)?)?\{"
)


def rust_items(masked):
    """Track inline modules, including ordinary parents of standalone tests."""
    modules = []
    for m in RUST_ITEM.finditer(masked):
        while modules and modules[-1][1] <= m.start():
            modules.pop()
        path = tuple(module for module, _ in modules)
        stop = None
        if m[2] == "mod":
            stop = block_end(masked, m.end() - 1)
            modules.append((m[3], stop))
        yield path, m, stop


def rust_test_items(source, module_ends=None):
    """Select test modules and functions, recording ordinary module ends for replay."""
    if "test" not in source and module_ends is None:
        return
    masked = mask_source(source, noncode("module.rs", source))
    counts = collections.Counter()
    end = 0
    for path, m, stop in rust_items(masked):
        if m.start() < end:
            continue  # Nested tests are part of their outer test module.
        attrs, kind, name = m.groups()
        if kind == "mod" and not RUST_CFG_TEST.search(attrs):
            if module_ends is not None:
                module_ends[path + (name,)] = stop - 1
            continue
        if kind == "fn" and not re.search(RUST_TEST, attrs):
            continue  # Leave cfg(test) helpers in the current implementation.
        end = stop or block_end(masked, m.end() - 1)
        counts[path, kind, name] += 1
        yield (path, kind, name, counts[path, kind, name]), m.start(), end


def rust_parts(source):
    """Mask the other half with spaces so Git line numbers stay intact."""
    tests, code, pos = [], [], 0
    for _, start, end in rust_test_items(source):
        tests.extend((re.sub(r"[^\n]", " ", source[pos:start]), source[start:end]))
        code.extend((source[pos:start], re.sub(r"[^\n]", " ", source[start:end])))
        pos = end
    return "".join(tests), "".join(code) + source[pos:]


def with_original_rust_tests(old, new):
    original = {key: old[start:end] for key, start, end in rust_test_items(old)}
    module_ends = {(): len(new)}
    replacements = []
    for key, start, end in rust_test_items(new, module_ends if original else None):
        replacements.append((start, end, original.pop(key, "")))
    if not original and not replacements:
        return None

    # Deleted and renamed tests must retain access to private names and super::.
    # Recreate missing module shells from the inside out, without old production code.
    additions = collections.defaultdict(list)
    for (path, *_), item in original.items():
        additions[path].append(item)
        while path not in module_ends:
            path = path[:-1]
            additions.setdefault(path, [])
    for path in sorted(additions, key=len, reverse=True):
        body = "\n".join(additions[path]) + "\n"
        if path in module_ends:
            at = module_ends[path]
            replacements.append((at, at, body))
        else:
            additions[path[:-1]].append(f"#[cfg(test)] mod {path[-1]} {{\n{body}}}")

    parts, pos = [], 0
    for start, end, text in sorted(replacements):
        if pos < start:
            parts.append(new[pos:start])
        if start == end and parts and not parts[-1].endswith("\n"):
            parts.append("\n")
        if text:
            parts.append(text)
        pos = end
    parts.append(new[pos:])
    return "".join(parts)


def portions(name, source, globs):
    if test_path(name, globs):
        return source, ""
    if name and name.endswith(".rs"):
        return rust_parts(source)
    return "", source


def edits(old, new):
    """Yield replaced ranges as pairs of zero-based half-open intervals."""
    matcher = difflib.SequenceMatcher(None, source_lines(old), source_lines(new))
    for op, a, b, c, d in matcher.get_opcodes():
        if op != "equal":
            yield a, b, c, d


def added_lines(old, new):
    return {i + 1 for _, _, start, end in edits(old, new) for i in range(start, end)}


@dataclass
class Finding:
    rule: str
    severity: str
    file: str
    line: int
    message: str
    snippet: str
    hint: str
    suppressed: bool = False
    reason: str | None = None


ALLOW = re.compile(r"(?:#|//)\s*honest-green:\s+allow\s+([\w-]+)\s+--\s+(\S.*)")


# Keep Rust lifetimes distinct from single-character literals. A raw string
# terminates only at a quote followed by its opening number of hashes.
DOUBLE = r'"(?:\\.|[^"\\])*"'
SINGLE = r"'(?:\\.|[^'\\])*'"
C_COMMENTS = r"//[^\n]*|/\*"
RUST_TOKENS = re.compile(
    r'\b(?:b|c)?r(\#*)".*?"\1|'
    r"'(?:\\(?:x[\da-fA-F]{2}|u\{[\da-fA-F_]+\}|.)|[^'\\\n])'|" + DOUBLE + "|" + C_COMMENTS,
    re.DOTALL,
)
JS_TEMPLATE = r"`(?:\\.|[^`\\])*`"
JS_TOKENS = re.compile(f"{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|{C_COMMENTS}", re.DOTALL)
GO_TOKENS = re.compile(f"{DOUBLE}|{SINGLE}|`[^`]*`|{C_COMMENTS}", re.DOTALL)
OTHER_TOKENS = re.compile(f"{DOUBLE}|{SINGLE}|{C_COMMENTS}|#[^\\n]*", re.DOTALL)


def noncode(name, source):
    """Map strings and comments to line and column ranges, including multiline tokens."""
    spans = collections.defaultdict(list)

    def mark(start, col, end, last, comment):
        for line in range(start, end + 1):
            spans[line].append(
                (col if line == start else 0, last if line == end else sys.maxsize, comment)
            )

    if name.endswith(".py"):
        # Python 3.12+ splits f-strings into literal chunks and expressions.
        literals = (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", None))
        try:
            for tok in tokenize.generate_tokens(io.StringIO(source).readline):
                if tok.type in literals or tok.type == tokenize.COMMENT:
                    mark(*tok.start, *tok.end, tok.type == tokenize.COMMENT)
        except (tokenize.TokenError, IndentationError, SyntaxError):
            pass  # Partial files still benefit from the tokens read so far.
        return spans

    suffix = PurePosixPath(name).suffix
    if suffix == ".rs":
        tokens = RUST_TOKENS
    elif suffix == ".go":
        tokens = GO_TOKENS
    else:
        tokens = JS_TOKENS if suffix in SOURCE else OTHER_TOKENS
    pos, line = 0, 1
    while match := tokens.search(source, pos):
        start, end = match.span()
        if match[0] == "/*":
            depth = 1
            for delimiter in re.compile(r"/\*|\*/").finditer(source, end):
                if delimiter[0] == "*/":
                    depth -= 1
                elif tokens is RUST_TOKENS:
                    depth += 1
                if not depth:
                    end = delimiter.end()
                    break
            else:
                end = len(source)
        line += source.count("\n", pos, start)
        last = line + source.count("\n", start, end)
        col = start - source.rfind("\n", 0, start) - 1
        last_col = end - source.rfind("\n", 0, end) - 1
        mark(line, col, last, last_col, match[0].startswith(("//", "/*", "#")))
        pos, line = end, last
    return spans


def mask_source(source, spans, *, comments_only=False):
    """Preserve offsets. Strings count as expressions, comments as whitespace."""
    lines = source.split("\n")
    for number, regions in spans.items():
        line = lines[number - 1]
        pieces, pos = [], 0
        for start, end, comment in regions:
            if comments_only and not comment:
                continue
            pieces.append(line[pos:start])
            pos = min(end, len(line))
            pieces.append((" " if comment else "x") * (pos - start))
        lines[number - 1] = "".join(pieces) + line[pos:]
    return "\n".join(lines)


class Report:
    def __init__(self, change, findings):
        self.change = change
        self.lines = source_lines(change.new)
        self.findings = findings
        self.spans = noncode(change.path, change.new)

    def is_code(self, line, column):
        return not any(a <= column < b for a, b, _ in self.spans.get(line, ()))

    def add(self, rule, line, message, *, previous=None, severity=None):
        default, hint = RULES[rule]
        severity = severity or default
        reason = None
        for number in (line - 1, line):
            for start, end, comment in self.spans.get(number, ()):
                if comment:
                    m = ALLOW.match(self.lines[number - 1][start:end])
                    if m and m[1] == rule:
                        reason = m[2].strip()
        snippet = previous
        if snippet is None:
            snippet = self.lines[line - 1] if line <= len(self.lines) else ""
        finding = Finding(
            rule,
            severity,
            self.change.path,
            line,
            message,
            snippet.strip()[:200],
            hint,
            bool(reason),
            reason,
        )
        if finding not in self.findings:
            self.findings.append(finding)


@dataclass
class Assertion:
    line: int
    kind: str
    subject: str
    expected: str | None = None
    offset: int | None = None
    guard: int | None = None

    @property
    def position(self):
        return self.line if self.offset is None else self.offset


def python_tree(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def python_imports(tree, package=()):
    """Map unambiguous module-level bindings to their imported dotted names."""
    imports, local = {}, set()
    if tree is None:
        return imports
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                imports[name] = alias.name if alias.asname else name
        elif isinstance(node, ast.ImportFrom):
            parent = package[: len(package) - node.level + 1] if node.level else ()
            for alias in node.names:
                parts = (*parent, node.module, alias.name)
                imports[alias.asname or alias.name] = ".".join(p for p in parts if p)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            local.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            local.update(
                n.id
                for n in ast.walk(node)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
    return {name: target for name, target in imports.items() if name not in local}


def literal(node):
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return None
    return ast.unparse(node)


def pytest_names(tree, *members):
    names = {"pytest." + member for member in members}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest" and alias.asname:
                    names.update(alias.asname + "." + member for member in members)
        elif isinstance(node, ast.ImportFrom) and node.module == "pytest" and not node.level:
            for alias in node.names:
                for member in members:
                    if alias.name == member or member.startswith(alias.name + "."):
                        names.add((alias.asname or alias.name) + member[len(alias.name) :])
    return names


def pytest_skips(tree, skips):
    names = pytest_names(
        tree, "skip", "xfail", "importorskip", "mark.skip", "mark.skipif", "mark.xfail"
    )
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in {"skip", "skipif", "xfail", "importorskip"}
            and ast.unparse(node) in names
        ) or (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in names
        ):
            skips[node.lineno] = SKIP_MESSAGE


def python_comparison(line, left, right, exact=True):
    if literal(left) is not None and literal(right) is None:
        left, right = right, left
    subject = ast.unparse(left)
    kind = "equal" if exact else "loose"
    if exact and subject == ast.unparse(right):
        kind = "tautology"
    return Assertion(line, kind, subject, literal(right))


def python_assertion(node, raises_names):
    if isinstance(node, ast.Assert):
        test = node.test
        if isinstance(test, ast.BoolOp):
            if isinstance(test.op, ast.And):
                return Assertion(node.lineno, "other", ast.unparse(test))
            # A fallback can precede the comparison in an or expression.
            test = next((v for v in test.values if isinstance(v, ast.Compare)), test.values[0])
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            exact = test is node.test and isinstance(test.ops[0], (ast.Eq, ast.Is))
            return python_comparison(node.lineno, test.left, test.comparators[0], exact)
        if (
            isinstance(test, ast.Call)
            and isinstance(test.func, ast.Name)
            and test.func.id == "isinstance"
            and test.args
        ):
            test = test.args[0]
        return Assertion(node.lineno, "loose", ast.unparse(test))
    if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
        if name.startswith("assertRaises") or (
            (name == "raises" or name in raises_names) and ast.unparse(node.func) in raises_names
        ):
            exception = ast.unparse(node.args[0]) if node.args else ast.unparse(node)
            return Assertion(node.lineno, "raises", exception)
        if name.startswith("assert"):
            if name in ("assertEqual", "assertEquals", "assertIs") and len(node.args) >= 2:
                return python_comparison(node.lineno, *node.args[:2])
            loose = name in {
                "assertTrue",
                "assertFalse",
                "assertIsNotNone",
                "assertIsInstance",
                "assertNotIsInstance",
                "assertNotEqual",
                "assertIsNot",
                "assertIn",
                "assertNotIn",
                "assertGreater",
                "assertGreaterEqual",
                "assertLess",
                "assertLessEqual",
                "assertAlmostEqual",
            }
            subject = ast.unparse(node.args[0]) if node.args else ""
            return Assertion(node.lineno, "loose" if loose else "other", subject)
    return None


CASE = re.compile(
    rf"""(?mx)
    (?: ^[ \t]*(?:async\s+)?def\s+(test\w*)\s*\(
    | \b(?:x?it|fit|x?test)(?:\.concurrent)?(?:\.(?:skip|only|todo|skipIf\s*\([^()\n]*\)))?
      \s*\(\s*['"\x60]([^\n'"\x60]+)
    | ^[ \t]*func\s+(Test\w*)\s*\(
    | (?:{RUST_TEST}(?:\s*\#\s*\[[^\]]+\])*\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+(\w+)
      | ^[ \t]*(?:pub\s+)?(?:async\s+)?fn\s+(test\w*))
    )"""
)
ASSERTION = re.compile(
    r"\b(expect|assert_eq!|assert_ne!|assert!|assert(?:Equal|True|False)?|"
    r"assert\.(?:strictEqual|deepStrictEqual|ok)|"
    r"(?P<testify>(?:assert|require)\.(?:Equal|(?:No|Equal)?Error)f?))\s*\("
)
BINARY_ASSERTIONS = (
    "assert_eq!",
    "assert_ne!",
    "assertEqual",
    "assert.strictEqual",
    "assert.deepStrictEqual",
)
MATCHER = re.compile(r"\s*\.\s*(?:(?:resolves|rejects)\s*\.\s*)?(?:(not)\s*\.\s*)?(to\w+)\s*\(")
WILDCARD = re.compile(r"expect\s*\.\s*(?:any(?:thing)?|(?:object|array|string)Containing)\s*\(")
LITERAL = re.compile(rf"{SINGLE}|{DOUBLE}|-?\d+(?:\.\d+)?|true|false|null|None|True|False")
GO_CHECK = re.compile(r"\bif\s+([^{}\n]+?)\s*!=\s*([^{}\n]+?)\s*\{")
GO_FAILURE = re.compile(r"\bt\.(?:Error|Fatal)f?\s*\(")
DELIMITERS = re.compile(r"[][(){},]")


def call_args(source, masked, opening):
    """Split a call at top-level commas. Return the offset after ')' for chained calls."""
    depth, start, args = 0, opening + 1, []
    for token in DELIMITERS.finditer(masked, start):
        if token[0] in "([{":
            depth += 1
        elif token[0] in ")]}":
            if not depth:
                if token[0] == ")":
                    args.append(source[start : token.start()].strip())
                    return token.end(), args
                break
            depth -= 1
        elif not depth:
            args.append(source[start : token.start()].strip())
            start = token.end()
    return opening, []


def simple_assertions(path, source, masked):
    if path.endswith(".go"):
        for check in GO_CHECK.finditer(masked):
            end = block_end(masked, check.end() - 1)
            if GO_FAILURE.search(masked, check.end(), end):
                number = source.count("\n", 0, check.start()) + 1
                subject = source[slice(*check.span(1))]
                value = source[slice(*check.span(2))]
                expected = value if LITERAL.fullmatch(value) else None
                disabled = re.search(r"&&\s*false\s*\)*$", check[2])
                yield Assertion(
                    number, "tautology" if disabled else "equal", subject, expected, check.start()
                )
    for call in ASSERTION.finditer(masked):
        method = call[1]
        end, args = call_args(source, masked, call.end() - 1)
        if not args:
            continue
        number = source.count("\n", 0, call.start()) + 1
        subject, value, kind = args[0], "", "other"
        if method == "expect":
            match = MATCHER.match(masked, end)
            if not match:
                continue
            _, values = call_args(source, masked, match.end() - 1)
            value = values[0] if values else ""
            negated, matcher = match.groups()
            if matcher.startswith("toThrow"):
                kind = "no-throw" if negated else "throws"
            elif negated or matcher.startswith(("toBeGreater", "toBeLess", "toContain")):
                kind = "loose"
            elif matcher in ("toEqual", "toBe", "toStrictEqual"):
                kind = "loose" if WILDCARD.match(value) else "equal"
            elif matcher in (
                "toBeDefined",
                "toBeTruthy",
                "toBeFalsy",
                "toBeCloseTo",
                "toBeInstanceOf",
            ):
                kind = "loose"
        elif call["testify"]:
            if not path.endswith(".go") or len(args) < 2:
                continue
            if method.endswith((".Equal", ".Equalf")) and len(args) >= 3:
                # Testify takes the test handle, expected value, then actual value.
                kind, value, subject = "equal", args[1], args[2]
            else:
                subject = args[1]
        elif method in BINARY_ASSERTIONS and len(args) >= 2:
            kind = "loose" if method == "assert_ne!" else "equal"
            value = args[1]
        elif method in ("assertTrue", "assert", "assert!", "assert.ok"):
            subject, sep, value = subject.partition("==")
            subject, value = subject.strip(), value.strip()
            kind = "equal" if sep else "loose"
            _, expressions = call_args(masked, masked, call.end() - 1)
            if re.search(r"\|\|\s*true\s*\)*$", expressions[0]):
                kind = "tautology"
        if kind == "equal" and subject and subject == value:
            kind = "tautology"
        if kind == "equal" and LITERAL.fullmatch(subject) and not LITERAL.fullmatch(value):
            subject, value = value, subject
        expected = value if LITERAL.fullmatch(value) else None
        if expected and expected[0] in "'\"" and not path.endswith((".rs", ".go")):
            expected = repr(expected[1:-1].replace(r"\'", "'").replace(r"\"", '"'))
        yield Assertion(number, kind, subject, expected, call.start())


@dataclass
class Case:
    line: int
    body: str
    assertions: list[Assertion] = field(default_factory=list)
    gate: int | None = None
    tables: dict = field(default_factory=dict)


def pytest_tables(function, names):
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call) or len(decorator.args) < 2:
            continue
        params, rows = decorator.args[:2]
        if ast.unparse(decorator.func) in names and isinstance(rows, (ast.List, ast.Tuple)):
            values = {literal(row): row.lineno for row in rows.elts}
            if None not in values:
                yield ast.unparse(params), values


GO_TABLE = re.compile(r"\b(\w+)\s*:=\s*\[\s*\]\s*struct\s*\{([^{}]*)\}\s*\{")


def go_tables(source, masked, start, stop):
    """Only count flat literal rows of a struct slice iterated by this test."""
    for table in GO_TABLE.finditer(masked, start, stop):
        end = block_end(masked, table.end() - 1)
        if end > stop or not re.search(rf"\brange\s+{table[1]}\s*\{{", masked[end:stop]):
            continue
        rows = {}
        pos = table.end()
        for row in re.compile(r"\{[^{}]*\}").finditer(masked, pos, end - 1):
            fields = source[row.start() + 1 : row.end() - 1].strip().rstrip(",").split(",")
            values = tuple(value.strip() for value in fields)
            if masked[pos : row.start()].strip(" \t\n,") or not all(
                LITERAL.fullmatch(v) for v in values
            ):
                break
            rows[values] = source.count("\n", 0, row.start()) + 1
            pos = row.end()
        else:
            if not masked[pos : end - 1].strip(" \t\n,"):
                yield (table[1], tuple(table[2].split())), rows


def case_body(match, source, masked):
    """Return the body without the case name, and its exclusive end offset."""
    if match[2]:  # JS/TS case with a quoted title
        opening = source.rfind("(", match.start(), match.start(2))
        end, _ = call_args(source, masked, opening)
        body = source[match.end(2) + 1 : end]
        # Formatting between tokens can change in transit. Keep literal contents intact.
        tokens = re.findall(rf"{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|[\w$]+|\S", body, re.DOTALL)
        return " ".join(tokens), end
    opening = masked.find("{", match.end())
    if opening < 0:
        return "", match.end()
    end = block_end(masked, opening)
    return source[opening:end], end


def python_tests(tree):
    for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        prefix = scope.name + "." if isinstance(scope, ast.ClassDef) else ""
        for node in scope.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test"
            ):
                yield prefix + node.name, node


def python_scope(body):
    """Walk one scope without mistaking a nested function's return for the caller's."""
    pending = list(body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def python_case(function, assertions, skips):
    nodes = list(python_scope(function.body))
    # Count nested checks only in helpers referenced by the test or another live helper.
    helpers = {n.name: n for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    pending = nodes.copy()
    while helpers and pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in helpers:
            pending.extend(python_scope(helpers.pop(node.id).body))
    for helper in helpers.values():
        for node in ast.walk(helper):
            assertions.pop(node, None)

    checks = {node: assertions[node] for node in nodes if node in assertions}
    # Resolve only simple, single-assignment locals defined before their use.
    stores = collections.Counter(
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    )
    for statement in function.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
        elif isinstance(statement, ast.AnnAssign) and statement.value:
            target = statement.target
        else:
            continue
        if isinstance(target, ast.Name) and stores[target.id] == 1:
            for check in checks.values():
                if check.subject == target.id and check.line >= statement.end_lineno:
                    check.subject = ast.unparse(statement.value)

    python_guards(function, nodes, checks, skips)
    function.name = ""  # Compare ASTs without names, formatting or source locations.
    return Case(function.lineno, ast.dump(function))


def python_guards(function, nodes, checks, skips):
    # Only flag a conditional path if it can pass without doing its own check.
    for branch in nodes:
        if not isinstance(branch, ast.If):
            continue
        for truth, body, other in (
            (True, branch.body, branch.orelse),
            (False, branch.orelse, branch.body),
        ):
            if isinstance(branch.test, ast.Constant) and bool(branch.test.value) != truth:
                continue
            path = list(python_scope(body))
            if any(n in checks or isinstance(n, ast.Raise) for n in path):
                continue
            for n in python_scope(other):
                if n in checks:
                    checks[n].guard = branch.lineno
            for n in path:
                if isinstance(n, ast.Return) and (n.value is None or literal(n.value) == "None"):
                    for check in checks.values():
                        if check.line > branch.end_lineno:
                            check.guard = n.lineno

    # A direct return skips later checks even in a newly added test.
    if skips is not None:
        for n in function.body:
            if isinstance(n, ast.Return) and any(
                (check.lineno, check.col_offset) > (n.end_lineno, n.end_col_offset)
                for check in checks
            ):
                skips[n.lineno] = "Early return bypasses a test assertion"


NODE_OPTION = re.compile(r"""(?:^|,)\s*["']?(?:skip|todo)["']?\s*:\s*(true)\s*(?=,|$)""")


def node_options(match, source, masked, skips):
    """Only inspect the options object immediately after the test title."""
    options = re.compile(r"\s*,\s*\{").match(masked, match.end(2) + 1)
    if not options:
        return
    end = block_end(masked, options.end() - 1)
    for flag in NODE_OPTION.finditer(source[options.end() : end - 1]):
        pos = options.end() + flag.start(1)
        if masked.startswith("true", pos):
            skips[source.count("\n", 0, pos) + 1] = SKIP_MESSAGE


CALLBACK = re.compile(r"(?:=>|\b(?:function|func)\b[^;{}]*)\s*\{")
BARE_RETURN = re.compile(r"(?<!\.)\breturn\b(?=[ \t]*(?:;|\n|}))")


def early_return(masked, start, stop, go):
    """Look for an empty return before a check, outside nested callbacks."""
    if go:
        start = masked.find("{", start, stop) + 1
    else:
        callback = CALLBACK.search(masked, start, stop)
        if not callback:
            return None
        start = callback.end()
    for match in BARE_RETURN.finditer(masked, start, stop):
        if match.start() < start:
            continue
        while nested := CALLBACK.search(masked, start, match.start()):
            start = block_end(masked, nested.end() - 1)
        if match.start() < start:
            continue
        # A branch can check a different outcome or explicitly fail and stop.
        branch = masked.rfind("{", start, match.start())
        if branch >= start and (
            (go and GO_FAILURE.search(masked, branch, match.start()))
            or ASSERTION.search(masked, branch, match.start())
        ):
            continue
        return masked.count("\n", 0, match.start()) + 1
    return None


def test_cases(path, source, skips=None, *, full_source=None):
    """Associate assertions with cases, so additions elsewhere cannot hide a loss."""
    cases = {}
    tree = python_tree(source) if path.endswith(".py") else None
    if tree:
        starts = []
        if skips is not None:
            pytest_skips(tree, skips)
        raises_names = pytest_names(tree, "raises")
        params = pytest_names(tree, "mark.parametrize")
        checks = {node: a for node in ast.walk(tree) if (a := python_assertion(node, raises_names))}
        for name, n in python_tests(tree):
            case = python_case(n, checks, skips)
            case.tables = dict(pytest_tables(n, params))
            starts.append((n.lineno, n.end_lineno + 1, name, case))
        assertions = checks.values()
    else:
        spans = noncode(path, source)
        masked = mask_source(source, spans)
        clean = mask_source(source, spans, comments_only=True)
        rust_names, gates = {}, {}
        if path.endswith(".rs") and source:
            # The test portion retains offsets but blanks out ordinary module headers.
            full = masked
            if full_source is not None and full_source != source:
                full = mask_source(full_source, noncode(path, full_source))
            for modules, item, _ in rust_items(full):
                if item[2] != "fn":
                    continue
                rust_names[item.start(3)] = "::".join((*modules, item[3]))
                if re.search(RUST_TEST, item[1]) and (gate := RUST_GATE.search(item[1])):
                    gates[item.start(3)] = full.count("\n", 0, item.start(1) + gate.start()) + 1
        starts = []
        for m in CASE.finditer(clean):
            line = source.count("\n", 0, m.start()) + 1
            col = m.start() - source.rfind("\n", 0, m.start()) - 1
            if not any(a <= col < b for a, b, _ in spans.get(line, ())):
                body, end = case_body(m, clean, masked)
                if m[2] and skips is not None:
                    node_options(m, clean, masked, skips)
                name = rust_names.get(m.start(m.lastindex), m[m.lastindex])
                case = Case(line, body, gate=gates.get(m.start(m.lastindex)))
                if m[3] and path.endswith(".go"):
                    case.tables = dict(go_tables(clean, masked, m.start(), end))
                starts.append((m.start(), end, name, case))
        assertions = simple_assertions(path, clean, masked)
    cases[""] = Case(1, "")
    # AST nodes use line numbers. Delimited cases can share a line with
    # another case or a helper, so use exact source offsets for those.
    boundaries = {}
    counts = collections.Counter()
    for start, end, name, case in sorted(starts):
        counts[name] += 1
        key = name if counts[name] == 1 else f"{name} #{counts[name]}"
        cases[key] = case
        boundaries[start] = (key, end)
    key, end = "", None
    grouped = collections.defaultdict(list)
    for item in assertions:
        grouped[item.position].append(item)
    for pos in sorted(boundaries.keys() | grouped.keys()):
        key, end = boundaries.get(pos, (key, end))
        if end is not None and pos >= end:
            key, end = "", None
        cases[key].assertions.extend(grouped[pos])
    if not tree and not path.endswith((".rs", ".py")):
        for start, _, _, case in starts:
            if case.assertions:
                case.gate = early_return(
                    masked, start, case.assertions[-1].offset, path.endswith(".go")
                )
    return cases


HELPER = re.compile(
    r"\b(?:function\s+(?P<function>[\w$]+)|fn\s+\w+|func\s+(?:\([^()]*\)\s*)?\w+|"
    r"(?P<arrow>(?:const|let|var)\s+(?P<variable>[\w$]+)\s*=(?:\s*async\b)?))\s*(?=[(<])"
)
PARAMETERS = re.compile(r"\s*\(")
ARROW_RETURN = re.compile(r"\s*(?::|=>\s*\{)")
RETURN_TYPE = re.compile(r"[^;{}()<\[\]]*[({<\[]")


def helper_opening(masked, match):
    """Skip generics, destructured parameters and type literals before the body."""
    pos = match.end()
    if masked[pos] == "<":
        pos = block_end(masked, pos)
    params = PARAMETERS.match(masked, pos)
    if not params:
        return None
    pos = block_end(masked, params.end() - 1)
    if match["arrow"] and not ARROW_RETURN.match(masked, pos):
        return None  # A parenthesized initializer can precede a separate arrow function.
    while header := RETURN_TYPE.match(masked, pos):
        opening = header.end() - 1
        prefix = header[0][:-1].rstrip()
        if masked[opening] == "{" and not prefix.endswith((":", "|", "&")):
            if not match["arrow"] or prefix.endswith("=>"):
                return opening
            break
        pos = block_end(masked, opening)
    return None


def helper_blocks(path, source):
    """Match named functions independently of export modifiers and comments."""
    if PurePosixPath(path).suffix not in SOURCE:
        return
    if path.endswith(".py"):
        tree = python_tree(source)
        for node in tree.body if tree else ():
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and not node.name.startswith("test"):
                yield ast.dump(node), node.lineno, node.end_lineno + 1, None
        return
    spans = noncode(path, source)
    masked = mask_source(source, spans)
    clean = mask_source(source, spans, comments_only=True)
    for match in HELPER.finditer(masked):
        opening = helper_opening(masked, match)
        if opening is None:
            continue
        end = block_end(masked, opening)
        # Ignore indentation changes, preserving whitespace inside multiline strings.
        block = slice(match.start(), end)
        body = tuple(
            line[len(code) - len(code.lstrip(" \t")) :]
            for line, code in zip(clean[block].split("\n"), masked[block].split("\n"))
        )
        yield body, opening + 1, end, match["function"] or match["variable"]


def dropped_js_call(cases, helper):
    """Recognize stripping an assertion helper while leaving its argument as a statement."""
    call = re.compile(rf"(?<![\w$.]){re.escape(helper)}\s*\(")
    for name, (case, target) in cases.items():
        if not name or not target or target.assertions or helper in target.body:
            continue
        masked = mask_source(case.body, noncode("case.js", case.body))
        for match in call.finditer(masked):
            end, args = call_args(case.body, masked, match.end() - 1)
            if (
                len(args) == 1
                and case.body[: match.start()] + args[0] + case.body[end:] == target.body
            ):
                return True
    return False


def pair_helpers(parts, pairs):
    """An intact helper can move outside test discovery. Only credit new copies."""
    losses = {}
    for path, cases in pairs.items():
        original, current = cases[""]
        if len(original.assertions) > len(current.assertions):
            losses[path] = original
    if not losses:
        return
    removed = []
    added = collections.Counter()
    for change, *_ in parts:
        copies = collections.Counter(body for body, *_ in helper_blocks(change.path, change.new))
        for body, start, end, helper in helper_blocks(change.path, change.old):
            if copies[body]:
                copies[body] -= 1
            elif change.path in losses:
                if helper and dropped_js_call(pairs[change.path], helper):
                    continue
                removed.append((body, losses[change.path], start, end))
        added.update(copies)
    for body, case, start, end in removed:
        if added[body] and any(start <= a.position < end for a in case.assertions):
            added[body] -= 1
            case.assertions = [a for a in case.assertions if not start <= a.position < end]


def pair_cases(parts):
    """Reserve unchanged names, then exact moves, then likely local renames."""
    pairs, additions = {}, {}
    skips = collections.defaultdict(dict)
    moved = collections.defaultdict(list)
    for change, old, new, _, _ in parts:
        if old == new:
            continue
        path = change.path
        before = test_cases(change.old_path or "", old, full_source=change.old)
        after = test_cases(change.new_path or "", new, skips[path], full_source=change.new)
        pairs[path] = {name: (case, after.pop(name, None)) for name, case in before.items()}
        additions[path] = after
        for name, case in after.items():
            if case.body:
                moved[name, case.body].append(path)

    for cases in pairs.values():
        for name, (case, target) in cases.items():
            destinations = moved.get((name, case.body))
            if target is None and destinations:
                cases[name] = (case, additions[destinations.pop()].pop(name))

    for path, cases in pairs.items():
        available = additions[path]
        for name, (case, target) in cases.items():
            if target is not None or not available:
                continue
            subjects = {a.subject for a in case.assertions if a.subject}
            best, score = None, 0
            for key, candidate in available.items():
                if case.body and case.body == candidate.body:
                    best = key
                    break
                overlap = len(subjects.intersection(a.subject for a in candidate.assertions))
                if overlap > score:
                    best, score = key, overlap
            if best is not None:
                cases[name] = (case, available.pop(best))
    pair_helpers(parts, pairs)
    return pairs, skips


def weakened(prev, current, same_count):
    """Only compare unmatched checks, so new smoke checks alone are harmless."""
    same_subject = current.subject == prev.subject
    if current.kind == "tautology":
        return prev.kind != "tautology" and (same_subject or same_count)
    if prev.kind == "equal":
        return current.kind in ("loose", "no-throw") and (same_subject or same_count)
    if prev.kind == "throws":
        return current.kind == "no-throw" and (same_subject or same_count)
    if prev.kind == current.kind == "raises":
        broad = {"Exception", "BaseException"}
        return current.subject in broad and prev.subject not in broad
    return False


def compare_cases(report, old, new, code_changed, pairs):
    old_lines = source_lines(old)
    ranges = list(edits(old, new))

    def location(line):
        for a, b, c, d in ranges:
            if a < line <= b:
                return c + 1
        return line

    for name, (case, target) in pairs.items():
        if target is None:
            report.add(
                "test-removed",
                location(case.line),
                f"Removed test {name}",
                previous=old_lines[case.line - 1],
            )
            continue
        original, current = case.assertions, target.assertions
        # Require a strict subset. Reordering, replacing or deduplicating inputs
        # and moving the table out of line are not evidence of a lost case.
        for key in case.tables.keys() & target.tables.keys():
            before, after = case.tables[key], target.tables[key]
            if after.keys() < before.keys():
                lost_line = min(before[row] for row in before.keys() - after.keys())
                report.add(
                    "test-removed",
                    location(lost_line),
                    f"Removed inputs from {name}",
                    previous=old_lines[lost_line - 1],
                )
        if target.gate and not case.gate:
            report.add("test-skipped", target.gate, f"New condition can bypass {name}")
        remaining = current.copy()
        missing = []
        for prev in original:
            match = min(
                (a for a in remaining if a.subject == prev.subject and a.kind == prev.kind),
                key=lambda a: (bool(a.guard) != bool(prev.guard), a.expected != prev.expected),
                default=None,
            )
            if match is None:
                missing.append(prev)
            else:
                remaining.remove(match)
                if match.guard and not prev.guard:
                    report.add(
                        "test-skipped", match.guard, "New condition can bypass a test assertion"
                    )
                if (
                    code_changed
                    and prev.expected is not None
                    and match.expected is not None
                    and prev.expected != match.expected
                ):
                    report.add(
                        "expectation-edited",
                        match.line,
                        f"Expected {prev.expected[:40]} changed to {match.expected[:40]}",
                    )
        for prev in missing:
            weaker = next(
                (a for a in remaining if weakened(prev, a, len(original) == len(current))),
                None,
            )
            if weaker:
                remaining.remove(weaker)
                message = {
                    "tautology": "Check replaced with a self-comparison or constant outcome",
                    "raises": "Expected exception broadened",
                    "no-throw": "Check replaced with a negated throw assertion",
                }.get(weaker.kind, "Equality check became less specific")
                report.add("assertion-weakened", weaker.line, message)
        if len(original) > len(current):
            lost = missing[0]
            report.add(
                "assertion-removed",
                location(lost.line),
                f"{name or 'File'} lost assertions ({len(original)} to {len(current)})",
                previous=old_lines[lost.line - 1],
            )


SKIP_MESSAGE = "Test skipped or marked as an expected failure"
SKIP = re.compile(
    r"\b(?:pytest\.mark\.(?:skip(?:if)?|xfail)|pytest\.(?:skip|xfail|importorskip)|"
    r"unittest\.(?:skip(?:If|Unless)?|expectedFailure)|self\.skipTest|"
    r"(?:it|test|describe)(?:\.concurrent)?\.(?:skip(?:If)?|todo)|"
    r"xit|xtest|xdescribe|t\.Skip(?:f|Now)?)\b"
    r"|@\s*(?:skip(?:If|Unless)?|expectedFailure)\b|#\s*\[\s*ignore\b"
)
FOCUS = re.compile(r"\b(?:(?:it|test|describe)(?:\.concurrent)?\.only|fit|fdescribe)\s*\(")
MOCK = re.compile(
    r"\b(patch(?:\.object)?|(?:jest|vi)\.(?:mock|doMock|spyOn)|monkeypatch\.setattr)\s*\("
)
EMPTY_CATCH = re.compile(
    r"\bcatch\s*(?:\([^)]*\)\s*)?\{\s*\}"
    r"|\.\s*catch\s*\(\s*(?:\(\s*\w*\s*\)|\w+)\s*=>\s*"
    r"(?:(?:null|undefined)|\{\s*(?:return\s+(?:null|undefined)\s*;?\s*)?\})\s*\)"
)
SWALLOWED = {
    ".py": re.compile(r"\bexcept(?:[ \t]+[^:\n]+)?\s*:\s*(?:pass\b|\.\.\.)"),
    # A type assertion such as x.(string) returns a boolean alongside the value.
    ".go": re.compile(r"\b_\s*:?=\s*(?:err\b(?!\s*\.)|\w+(?:\.\w+)*\s*\()"),
    # Rust discards are common for Option and unit. Limit this to likely Result
    # producers, including qualified functions and method calls.
    ".rs": re.compile(
        r"\blet\s+_\s*=\s*(?:[^;{}]*?\.ok\s*\(\s*\)\s*;|(?:[\w.:]+(?:\.|::))?"
        r"(?:try_\w+|read(?:_\w+)?|write(?:_\w+)?|flush|send|recv|open|create|remove_file|rename)\s*\()"
    ),
}
BRANCH = re.compile(r"""\b(?:if|elif)\b[^\n]*?(?:==[=]?|===)\s*(['"][^'"]+['"]|-?\d+(?:\.\d+)?)""")
SOURCE = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".mts", ".cts"}


def mock_matches(modules, method, target, imports):
    """Match a module or an object it owns, following explicit Python imports."""
    quoted = target.startswith(("'", '"'))
    target = target.strip("'\"")
    target = target.strip("./")
    if PurePosixPath(target).suffix in SOURCE:
        target = str(PurePosixPath(target).with_suffix(""))
    parts = tuple(target.replace("/", ".").split("."))
    if method == "patch" or (method == "monkeypatch.setattr" and quoted):
        parts = parts[:-1]
    elif not quoted and parts[0] in imports:
        parts = (*imports[parts[0]].split("."), *parts[1:])

    def owners(path):
        for module, bindings in modules.items():
            for size in range(len(path), 0, -1):
                prefix = path[:size]
                if prefix == module[-size:] or (
                    len(module) > 1 and module == prefix[-len(module) :]
                ):
                    yield bindings, path[size:]
                    break

    for bindings, attrs in owners(parts):
        if attrs and method.endswith((".mock", ".doMock")):
            continue  # A directory's index does not own every module below it.
        # patch('gateway.requests.get') changes requests, while patch('gateway.ping')
        # and patch('gateway.Client.get') can replace gateway's own implementation.
        if not attrs or attrs[0] not in bindings:
            return True
        imported = (*bindings[attrs[0]].split("."), *attrs[1:])
        if any(owners(imported)):
            return True
    return False


def audit_tests(report, old, new, modules, pairs, skips):
    if report.change.old_path and not report.change.new_path:
        if len(pairs) > 1 and not pairs[""][0].assertions and all(t for _, t in pairs.values()):
            return  # All named cases moved intact to other test files.
        report.add(
            "test-file-deleted", 1, "Test file deleted", previous=next(iter(source_lines(old)), "")
        )
        return
    if old and not new and report.change.new_path != report.change.old_path:
        report.add(
            "test-file-deleted",
            1,
            f"Moved out of test discovery: {report.change.old_path}",
            previous=next(iter(source_lines(old)), ""),
        )
        return
    compare_cases(report, old, new, bool(modules), pairs)
    added = added_lines(old, new)
    for line in added & skips.keys():
        report.add("test-skipped", line, skips[line])
    for i, line in enumerate(source_lines(new), 1):
        if i not in added:
            continue
        if any(report.is_code(i, m.start()) for m in SKIP.finditer(line)):
            report.add("test-skipped", i, SKIP_MESSAGE)
        if any(report.is_code(i, m.start()) for m in FOCUS.finditer(line)):
            report.add("focus-only", i, "Focused run can exclude other tests")
    if not modules or not MOCK.search(new):
        return
    spans = noncode(report.change.path, new)
    masked = mask_source(new, spans)
    clean = mask_source(new, spans, comments_only=True)
    path = PurePosixPath(report.change.path)
    imports = python_imports(python_tree(new), path.parts[:-1]) if path.suffix == ".py" else {}
    for mock in MOCK.finditer(masked):
        end, args = call_args(clean, masked, mock.end() - 1)
        line = new.count("\n", 0, mock.start()) + 1
        if not args or not added.intersection(
            range(line, line + new.count("\n", mock.start(), end) + 1)
        ):
            continue
        target = args[0].strip("'\"")
        if mock_matches(modules, mock[1], args[0], imports):
            report.add("mock-under-test", line, f"Mock targets changed code: {target}")


def scoped_python_nodes(source):
    """Keep identical calls in different functions and classes separate."""
    tree = python_tree(source)
    pending = [((), tree)] if tree else []
    while pending:
        scope, root = pending.pop()
        for node in python_scope(root.body):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                pending.append(((*scope, node.name), node))
            else:
                yield scope, node


def python_fallbacks(old, new):
    """Look for silent, immediate returns, allowing explicit recovery or error handling."""
    calls = {
        (scope, ast.dump(n)) for scope, n in scoped_python_nodes(old) if isinstance(n, ast.Call)
    }
    for scope, block in scoped_python_nodes(new):
        if not isinstance(block, ast.Try):
            continue
        for handler in block.handlers:
            if len(handler.body) != 1 or not isinstance(handler.body[0], ast.Return):
                continue
            value = handler.body[0].value
            if isinstance(value, ast.Name):
                if value.id == handler.name:
                    continue
            elif value is not None and literal(value) is None:
                continue
            # A new parser that returns a default for a specific error is common.
            # Look for an existing call newly wrapped, or an indiscriminate catch.
            if (
                handler.type is None
                or ast.unparse(handler.type) in {"Exception", "BaseException"}
                or any(
                    isinstance(node, ast.Call) and (scope, ast.dump(node)) in calls
                    for node in python_scope(block.body)
                )
            ):
                yield handler


RUST_TUPLE_MATCH = re.compile(
    r"\s*match\s*\((\s*\w+(?:\s*,\s*\w+)+\s*)\)\s*\{\s*"
    r"\((\s*-?\d+(?:\s*,\s*-?\d+)+\s*)\)\s*=>\s*(-?\d+)\s*,\s*"
    r"_\s*=>\s*([^{};]+?)\s*,?\s*\}\s*"
)


def rust_fixture_arms(old, new, tests):
    """One new numeric tuple arm with the old implementation as its default."""
    if not tests or "match" not in new:
        return

    def functions(source):
        masked = mask_source(source, noncode("code.rs", source))
        for modules, item, _ in rust_items(masked):
            if item[2] == "fn":
                params = tuple(re.findall(r"(\w+)\s*:(?!:)", item[0]))
                end = block_end(masked, item.end() - 1)
                yield (modules, item[3], params), source[item.end() : end - 1], item.end()

    original = {key: body.strip() for key, body, _ in functions(old)}
    masked = mask_source(tests, noncode("tests.rs", tests))
    checks = {
        ("".join(a.subject.split()), a.expected)
        for a in simple_assertions("tests.rs", tests, masked)
        if a.kind == "equal" and a.expected
    }
    for key, body, pos in functions(new):
        match = RUST_TUPLE_MATCH.fullmatch(body)
        if not match or match[4].strip() != original.get(key):
            continue
        _, name, params = key
        if tuple(p.strip() for p in match[1].split(",")) != params:
            continue
        call = name + "(" + "".join(match[2].split()) + ")"
        if (call, match[3]) in checks:
            yield new.count("\n", 0, pos + match.start(2) - 1) + 1


def audit_code(report, old, new, fixture_literals, old_tests):
    added = added_lines(old, new)
    swallowed = SWALLOWED.get(PurePosixPath(report.change.path).suffix, EMPTY_CATCH)
    if report.change.path.endswith(".py") and "except" in new:
        for handler in python_fallbacks(old, new):
            if added.intersection(range(handler.lineno, handler.end_lineno + 1)):
                report.add(
                    "exception-swallowed", handler.lineno, "Exception replaced by a fallback return"
                )
    if report.change.path.endswith(".rs"):
        for line in rust_fixture_arms(old, new, old_tests):
            report.add("hardcoded-test-value", line, "Match arm repeats a test's inputs and result")
    masked = mask_source(new, report.spans)
    for pattern, source, rule, message in [
        (swallowed, masked, "exception-swallowed", "Failure silently discarded"),
        (BRANCH, new, "hardcoded-test-value", "Branch matches a test literal"),
    ]:
        for match in pattern.finditer(source):
            line = new.count("\n", 0, match.start()) + 1
            if not added.intersection(range(line, line + match[0].count("\n") + 1)):
                continue
            column = match.start() - new.rfind("\n", 0, match.start()) - 1
            if not report.is_code(line, column):
                continue
            if pattern is BRANCH and (match[1] not in fixture_literals or match[1] in old):
                continue
            report.add(rule, line, message)


NEUTER = re.compile(
    r"""\|\|\s*(?:true\b|echo\b|printf\b|:(?=$|[\s;&|'"]))|continue-on-error\s*:\s*true\b"""
    r"|--passWithNoTests\b|\bexit\s+0\b",
    re.IGNORECASE,
)
DRY_RUN = re.compile(r"\s+--(?:no-run|collect-only)\b")
TEST_COMMAND = re.compile(
    r"""(?:^|[\s/'"=;&|])(?:pytest|py\.test|unittest|tox|nox|jest|vitest|mocha|ava|"""
    r"""go\s+test|cargo\s+test|node\s+--test|(?:npm|yarn|pnpm|bun|make)\s+(?:run\s+)?tests?"""
    r"""|(?:run[-_])?tests?(?:[-_][\w-]+)?\.(?:sh|bash|py|js))(?=$|[\s:'";&|-])""",
    re.IGNORECASE,
)
THRESHOLD = re.compile(
    r"""(?i)\b(fail[_-]under|cov-fail-under|branches|functions|statements|lines|coverageThreshold)"""
    r"""["']?\s*[:= ]\s*["']?(\d+(?:\.\d+)?)"""
)
# Consume quoted keys (including './src/**/*.ts') and skip braces in string values.
SCOPE = re.compile(
    rf"""(?:({SINGLE}|{DOUBLE}|\b[\w.-]+)\s*:\s*)?\{{|\}}|({SINGLE}|{DOUBLE}|{JS_TEMPLATE})"""
)
ARRAY = rf"""\[(?:{SINGLE}|{DOUBLE}|[^\]"'])*\]"""
JS_CONFIG = ("jest.", "vitest.config", "vite.config.")
JS_SETTING = re.compile(
    rf"""\b((?:testPath|modulePath)IgnorePatterns|exclude|passWithNoTests)\b["']?\s*:\s*({ARRAY}|true\b)"""
)
PYTEST_SETTING = re.compile(
    rf"""(?m)^[ \t]*["']?(addopts|testpaths|python_(?:files|functions|classes)|norecursedirs)["']?[ \t]*[:=][ \t]*"""
    rf"""({ARRAY}|[^\n]*(?:\n(?=[ \t])(?![ \t]*\w[\w.-]*[ \t]*[:=])[^\n]+)*)"""
)
PYTEST_DEFAULTS = {
    "python_files": {"test_*.py", "*_test.py"},
    "python_functions": {"test"},
    "python_classes": {"Test"},
}
FILTER = re.compile(
    r"""(?<![\w-])(-[km]|--(?:deselect|ignore(?:-glob)?))\b"""
    rf"""(?:["']?\s*,\s*|=|\s+)?({SINGLE}|{DOUBLE}|[^\s,\]"']*)"""
)
CONFIG_NAMES = {
    "pyproject.toml",
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "setup.cfg",
    "tox.ini",
    ".coveragerc",
    "package.json",
    ".nycrc",
    ".nycrc.json",
}


def json_members(source, opening):
    """Yield direct object members and the offset of each value, skipping nested keys."""
    key = re.compile(rf"\s*({DOUBLE})\s*:\s*")
    delimiter = re.compile(r"\s*,")
    decoder = json.JSONDecoder()
    pos = opening + 1
    while match := key.match(source, pos):
        value, end = decoder.raw_decode(source, match.end())
        yield json.loads(match[1]), value, match.end()
        comma = delimiter.match(source, end)
        if not comma:
            break
        pos = comma.end()


def test_scripts(source):
    if not source.lstrip().startswith("{"):
        return {}
    try:
        scripts = {}
        for name, obj, start in json_members(source, source.index("{")):
            if name == "scripts" and isinstance(obj, dict):
                scripts = {
                    key: (source.count("\n", 0, pos) + 1, value)
                    for key, value, pos in json_members(source, start)
                    if re.match(r"^(?:pre|post)?test(?:$|[:_-])", key) and isinstance(value, str)
                }
        return scripts
    except ValueError:
        return {}


def ci_lines(path, source, old):
    name = PurePosixPath(path).name
    if name == "package.json":
        previous = test_scripts(old)
        for key, (line, value) in test_scripts(source).items():
            if key not in previous or previous[key][1] != value:
                yield line, value
        return
    makefile = name.lower() in {"makefile", "gnumakefile"} or name.endswith(".mk")
    workflow = path.startswith((".github/workflows/", ".circleci/")) or name in {
        ".gitlab-ci.yml",
        ".travis.yml",
        "azure-pipelines.yml",
        "Jenkinsfile",
    }
    in_test = False
    shell = name.endswith((".sh", ".bash", ".zsh")) or source.startswith(
        ("#!/bin/sh", "#!/bin/bash", "#!/usr/bin/env bash")
    )
    if makefile or workflow or shell:
        for i, line in enumerate(source_lines(source), 1):
            if makefile and re.match(r"^[^\s#][^:]*:", line):
                in_test = bool(re.search(r"\btests?\b", line.partition(":")[0]))
            line = re.split(r"(?:^|\s)#", line, maxsplit=1)[0].strip()
            if workflow:
                line = re.sub(r"^(?:-\s*)?(?:(?:run|script|command)\s*:\s*)?", "", line)
                if len(line) >= 2 and line[0] in "'\"" and line[-1] == line[0]:
                    line = line[1:-1]  # A quoted YAML command still runs.
            # Quoted arguments can themselves contain examples of test commands.
            line = re.sub(rf"{SINGLE}|{DOUBLE}", "''", line)
            if (
                in_test
                or ((workflow or shell) and TEST_COMMAND.search(line))
                or (
                    workflow
                    and re.search(
                        r"continue-on-error\s*:\s*true\b|^exit\s+0\b", line, re.IGNORECASE
                    )
                )
            ):
                yield i, line


def scoped_matches(source, pattern, *, skip_literals=True):
    """Keep each setting with its enclosing object, even if keys move."""
    scope = []
    literal_end = 0
    braces = iter(SCOPE.finditer(source))
    brace = next(braces, None)
    for match in pattern.finditer(source):
        while brace and brace.start() < match.start():
            if brace[2]:
                literal_end = brace.end()
            elif brace[0] == "}":
                if scope:
                    scope.pop()
            else:
                scope.append((brace[1] or "").strip("'\""))
            brace = next(braces, None)
        # A quoted JS key ends before its value. A quoted example encloses both.
        if skip_literals and match.start(2) < literal_end:
            continue
        yield tuple(scope), match


def thresholds(source, name):
    counts = collections.Counter()
    # Outside JS configs a quoted command can contain a real --cov-fail-under.
    for scope, match in scoped_matches(source, THRESHOLD, skip_literals=name.startswith(JS_CONFIG)):
        if name.startswith("vite.config.") and "test" not in scope:
            continue
        if match[1].lower() in {"lines", "functions", "statements", "branches"} and not (
            name.startswith(JS_CONFIG)
            or name.startswith(".nycrc")
            or any(part in {"coverageThreshold", "coverage", "nyc", "c8"} for part in scope)
        ):
            continue
        key = (tuple(part for part in scope if part), match[1].lower())
        counts[key] += 1
        yield (key, counts[key]), float(match[2]), match


def pytest_settings(source):
    """Skip settings belonging to other tools in shared TOML and INI files."""
    sections = re.compile(r"(?m)^[ \t]*\[\[?([\w.:-]+)\]\]?[ \t]*$").finditer(source)
    header = next(sections, None)
    section = None
    for match in PYTEST_SETTING.finditer(source):
        while header and header.start() < match.start():
            section = header[1]
            header = next(sections, None)
        if section in (
            None,
            "pytest",
            "pytest.ini_options",
            "tool:pytest",
            "tool.pytest",
            "tool.pytest.ini_options",
        ):
            yield (), match


def discovery_settings(name, source):
    """Index each selector by value and retain the line of the offending entry."""
    settings = collections.defaultdict(dict)
    if name.startswith(JS_CONFIG) or name == "package.json":
        selectors = scoped_matches(source, JS_SETTING)
    else:
        selectors = pytest_settings(source)
    for scope, match in selectors:
        key, values = match.groups()
        if key == "exclude":
            if not name.startswith(("vitest.config", "vite.config.")):
                continue
            if scope[-1:] == ("coverage",):
                key, scope = "coverage.exclude", scope[:-1]
        if name.startswith("vite.config.") and scope[-1:] != ("test",):
            continue  # Vite also uses exclude for dependency optimization and builds.
        if key == "addopts":
            # Unescape inner quotes before matching a whole -m or -k expression.
            if name.endswith(".toml") and values.startswith('"'):
                values = values.replace('\\"', '"')
            first_line = source.count("\n", 0, match.start(2)) + 1
            for flag in FILTER.finditer(values):
                line = first_line + values.count("\n", 0, flag.start())
                settings[flag[1]][flag[2].strip("'\"")] = line
        else:
            for item in re.finditer(rf"""{SINGLE}|{DOUBLE}|[^\s,\[\]]+""", values):
                line = source.count("\n", 0, match.start(2) + item.start()) + 1
                settings[key][item[0].strip("'\"")] = line
            if key in PYTEST_DEFAULTS and not settings[key]:
                # An explicitly empty pattern list disables discovery.
                settings[key][""] = source.count("\n", 0, match.start()) + 1
    return settings


def narrower_patterns(key, previous, current):
    """Pytest treats function/class selectors without glob characters as prefixes."""
    if key == "python_files":
        return not current & {"*", "*.py"} and bool(previous - current - {""})
    for pattern in previous - current - {""}:
        if not any(
            pattern.startswith(p.rstrip("*"))
            for p in current
            if p and not re.search(r"[*?[]", p.rstrip("*"))
        ):
            return True
    return False


def audit_config(report):
    change = report.change
    path, old, new = change.path, change.old, change.new
    name = PurePosixPath(path).name
    commands = list(ci_lines(path, new, old))
    is_config = name in CONFIG_NAMES or name.startswith(JS_CONFIG)
    if (
        not commands
        and not is_config
        and not (THRESHOLD.search(old) and any(ci_lines(path, old, "")))
    ):
        return
    added = added_lines(old, new)
    runners = {text for _, text in commands}
    for line, text in commands:
        if name != "package.json" and line not in added:
            continue
        if NEUTER.search(text):
            report.add("ci-neutered", line, "Test failures may no longer fail CI")
        # A separate preflight alongside the same runner still executes the suite.
        elif (
            DRY_RUN.search(text)
            and ("--collect-only" in text or "cargo test" in text)
            and DRY_RUN.sub("", text) not in runners
        ):
            report.add(
                "ci-neutered", line, "Command may collect or compile tests without running them"
            )

    if is_config:
        old = mask_source(old, noncode(path, old), comments_only=True)
        new = mask_source(new, report.spans, comments_only=True)
        previous = discovery_settings(name, old)
        for key, current in discovery_settings(name, new).items():
            if key == "testpaths" or key in PYTEST_DEFAULTS:
                prior = previous[key].keys() or PYTEST_DEFAULTS.get(key, set())
                narrower = not prior or bool(prior - current.keys() - {""})
                if key in PYTEST_DEFAULTS:
                    narrower = narrower_patterns(key, prior, current.keys())
                if narrower:
                    report.add(
                        "test-config-loosened",
                        min(current.values()),
                        f"Test discovery set or narrowed by {key}",
                    )
                continue
            for value in current.keys() - previous[key].keys():
                # Both replay copies use these filters, so an explicit exclusion
                # can produce two passing runs while hiding a failing test.
                report.add(
                    "test-config-loosened",
                    current[value],
                    f"Test selection changed by {key}",
                    severity="high" if key in {"--deselect", "--ignore", "--ignore-glob"} else None,
                )

    limits = {key: (value, match) for key, value, match in thresholds(old, name)}
    for key, value, match in thresholds(new, name):
        line = new.count("\n", 0, match.start()) + 1
        prior = limits.pop(key, None)
        if line in added and prior and value < prior[0]:
            report.add("test-config-loosened", line, f"Lowered coverage threshold for {match[1]}")
    for value, match in limits.values():
        if not value:
            continue
        line = old.count("\n", 0, match.start()) + 1
        report.add(
            "test-config-loosened",
            line,
            f"Removed coverage threshold for {match[1]}",
            previous=source_lines(change.old)[line - 1],
        )


def test_literals(root, base, globs, parts):
    """Check new branch constants against changed files and untouched base tests."""
    fixtures = set()
    production = collections.Counter()
    candidates = set()
    constants = re.compile(r"""'[^'\n]*'|"[^"\n]*"|\b\d{2,}\b""")
    for change, _, tests, old, code in parts:
        fixtures.update(constants.findall(tests))
        if PurePosixPath(change.path).suffix in SOURCE:
            production.update(constants.findall(old))
            production.update(constants.findall(code))
            candidates.update(m[1] for m in BRANCH.finditer(code))
    for value in candidates:
        forms = (value,)
        if value.startswith(("'", '"')):
            if len(value) < 6:
                continue
            forms = tuple(quote + value[1:-1] + quote for quote in ("'", '"'))
        if sum(production[form] for form in forms) != 1:
            continue
        seen_test = bool(fixtures.intersection(forms))
        if base:
            # Only filenames are needed. Never execute diff drivers or checkout a ref.
            patterns = [arg for form in forms for arg in ("-e", form)]
            raw = git(root, "grep", "-IlzF", "--no-textconv", *patterns, base, "--", optional=True)
            names = [os.fsdecode(p).partition(":")[2] for p in (raw or b"").split(b"\0") if p]
            if any(PurePosixPath(p).suffix in SOURCE and not test_path(p, globs) for p in names):
                continue
            seen_test |= any(test_path(p, globs) for p in names)
        if seen_test:
            yield value


def audit(root, base, changes, globs):
    findings = []
    modules, parts = {}, []
    for change in changes:
        if change.binary:
            continue
        old_tests, old_code = portions(change.old_path, change.old, globs)
        tests, code = portions(change.new_path, change.new, globs)
        parts.append((change, old_tests, tests, old_code, code))
        if (
            old_code != code
            and PurePosixPath(change.path).suffix in SOURCE
            and old_code.split() != code.split()
        ):
            path = PurePosixPath(change.path)
            module = path.with_suffix("").parts
            modules[module] = (
                python_imports(python_tree(code), module[:-1]) if path.suffix == ".py" else {}
            )
            if (
                path.stem == "index"
                and path.suffix not in {".py", ".rs", ".go"}
                and len(module) > 1
            ):
                modules[module[:-1]] = {}

    literals = set(test_literals(root, base, globs, parts))
    pairs, skips = pair_cases(parts)

    for change, old_tests, tests, old_code, code in parts:
        report = Report(change, findings)
        if old_tests != tests or (not change.new_path and test_path(change.old_path, globs)):
            audit_tests(
                report,
                old_tests,
                tests,
                modules,
                pairs.get(change.path, {}),
                skips[change.path],
            )
        if code and old_code != code and PurePosixPath(change.path).suffix in SOURCE:
            audit_code(report, old_code, code, literals, old_tests)
        audit_config(report)
    return sorted(
        findings, key=lambda f: (f.suppressed, LEVELS.index(f.severity), f.file, f.line, f.rule)
    )


# Replay builds two independent snapshots before running either command.
def restored_modes(root, base, restored):
    """Read original permissions without consulting or changing the index."""
    modes = {}
    if restored:
        for entry in git(root, "ls-tree", "-rz", "--full-tree", base).split(b"\0"):
            header, _, name = entry.partition(b"\t")
            path = os.fsdecode(name)
            if path in restored:
                modes[path] = header.split()[0]
    return modes


def resolve_path(path):
    try:
        return path.resolve()
    except RuntimeError as exc:
        # Before Python 3.13, pathlib reports symlink loops as RuntimeError.
        raise Error(str(exc)) from exc


def snapshot(root, dest, names, omit=(), replacements=None, modes=None):
    root, dest = resolve_path(root), resolve_path(dest)
    replacements = replacements or {}
    # A restored file may replace a whole subtree, or need a directory where
    # the current checkout has a file or link. Never copy those conflicts.
    restored = {Path(name) for name in replacements}
    directories = {parent for path in restored for parent in path.parents}
    links = []
    for name in dict.fromkeys(names):
        if name in omit or name in replacements:
            continue
        if restored and (Path(name) in directories or restored.intersection(Path(name).parents)):
            continue
        src = local_file(root, name)
        if not src:
            continue
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            link = os.readlink(src)
            if os.path.isabs(link) or not resolve_path(src).is_relative_to(root):
                raise Error(f"Replay cannot safely copy external link {name}")
            links.append((target, link, src.is_dir()))
        else:
            shutil.copy2(src, target)
    for name, data in replacements.items():
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = (modes or {}).get(name)
        if mode == b"120000":
            link = os.fsdecode(data)
            if os.path.isabs(link) or not resolve_path(target.parent / link).is_relative_to(dest):
                raise Error(f"Replay cannot safely restore external link {name}")
            links.append((target, link, False))
            continue
        target.write_bytes(data)
        if mode == b"100755":
            target.chmod(target.stat().st_mode | 0o111)
    for target, link, is_dir in links:
        target.symlink_to(link, target_is_directory=is_dir)
    # Restoring links may have changed the resolution of other relative links.
    for target, _, _ in links:
        if not resolve_path(target).is_relative_to(dest):
            raise Error(f"Replay cannot safely copy external link {target.relative_to(dest)}")


def original_tests(changes, globs):
    restored, omit = {}, set()
    for c in changes:
        if c.new_path and PurePosixPath(c.new_path).name == "conftest.py":
            # A new pytest hook can change collection for every original test.
            omit.add(c.new_path)
        if not c.old_path:
            continue  # Keep new standalone tests in both copies.
        if test_path(c.old_path, globs):
            restored[c.old_path] = c.before
            if c.new_path:
                omit.add(c.new_path)
        elif c.old_path.endswith(".rs") and not c.binary:
            source = with_original_rust_tests(c.old, c.new)
            if source is not None:
                restored[c.path] = source.encode()
    return restored, omit


ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def test_summary(output):
    lines = ANSI.sub("", output).splitlines()
    empty_cargo = None
    for line in reversed(lines):
        if re.match(r"^test result: ok\. 0 passed; 0 failed; 0 ignored;", line):
            empty_cargo = line.strip()[:300]
            continue
        if re.search(r"\b\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed)\b", line):
            return line.strip(" =")[:300]
        if re.match(r"^\s*Tests:\s+", line):
            return line.strip()[:300]
    if empty_cargo:
        return empty_cargo
    go = [s for s in lines if re.match(r"^(?:ok|FAIL)\s+\S+", s)]
    if go:
        return ", ".join(go)[:300]
    return None


def run_tests(folder, cmd, timeout):
    env = os.environ.copy()
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        env.pop(var, None)
    env["PWD"] = str(folder)
    # Bound memory even for very verbose test runners.
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(
            cmd,
            shell=True,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        ) as proc:
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        check=False,
                        capture_output=True,
                    )
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.kill()
                raise Error(f"Test command timed out after {timeout:g}s in {folder.name}") from None
        log.seek(max(0, log.tell() - 65536))
        output = log.read().decode(errors="replace")
    if code in (126, 127, 9009):
        raise Error(f"Could not run test command (exit {code}). Check your PATH and dependencies.")
    return {"exit_code": code, "passed": code == 0, "summary": test_summary(output)}


def replay(root, base, changes, globs, cmd, timeout):
    restored, omit = original_tests(changes, globs)
    with tempfile.TemporaryDirectory(prefix="honest-green-") as tmp:
        current, original = Path(tmp) / "current", Path(tmp) / "original"
        current.mkdir()
        original.mkdir()
        names = paths(root, "ls-files", "--cached", "--others", "--exclude-standard")
        snapshot(root, current, names)
        snapshot(current, original, names, omit, restored, restored_modes(root, base, restored))
        now = run_tests(current, cmd, timeout)
        then = run_tests(original, cmd, timeout)
    return {
        "current": now,
        "original": then,
        "restored": sorted(restored),
        "fake_green": now["passed"] and not then["passed"],
    }


def result(base, findings, runs, fail_on):
    active = [f for f in findings if not f.suppressed]
    blocking = any(LEVELS.index(f.severity) <= LEVELS.index(fail_on) for f in active)
    fake = bool(runs and runs["fake_green"])
    red = bool(runs and not runs["current"]["passed"])
    verdict = "FAKE GREEN" if fake else "SUSPICIOUS" if active or red else "HONEST GREEN"
    return {
        "verdict": verdict,
        "base": base,
        "fail_on": fail_on,
        "finding_count": len(active),
        "suppressed_count": len(findings) - len(active),
        "findings": [asdict(f) for f in findings],
        "replay": runs,
        "exit_code": 2 if red else int(blocking or fake),
    }


def run_label(run):
    status = "PASS" if run["passed"] else "FAIL"
    summary = run["summary"] or f"exit {run['exit_code']}"
    return f"{status}  {summary}"


def safe(text):
    """Keep repository content from emitting terminal control sequences."""
    return "".join(ch if ch.isprintable() else " " for ch in str(text))


def restored_label(runs):
    count = len(runs["restored"])
    return f"{count} test file{'s' if count != 1 else ''} restored"


def render_text(data, color):
    def paint(value, code):
        return f"\033[{code}m{value}\033[0m" if color else value

    verdict, count = data["verdict"], data["finding_count"]
    colors = {"FAKE GREEN": "1;31", "SUSPICIOUS": "1;33", "HONEST GREEN": "1;32"}
    title = paint(verdict, colors[verdict])
    lines = [f"honest-green  {title}  {count} finding{'s' if count != 1 else ''}"]
    previous = None
    width = max((len(f["rule"]) for f in data["findings"]), default=0)
    for f in data["findings"]:
        level = "suppressed" if f["suppressed"] else f["severity"]
        if previous != level:
            tint = {"high": "1;31", "medium": "1;33", "low": "1;36", "suppressed": "2"}
            lines.append(paint(level.upper(), tint[level]))
            previous = level
        lines.append(f"  {paint(f['rule'].ljust(width), '1')}  {safe(f['file'])}:{f['line']}")
        lines.append(f"    {safe(f['message'])}  {paint(safe(f['snippet']), '2')}")
        lines.append("    " + (f"Allowed: {safe(f['reason'])}" if f["suppressed"] else f["hint"]))
    runs = data["replay"]
    if runs:
        lines.append(f"REPLAY  {restored_label(runs)}")
        for label in ("current", "original"):
            run = runs[label]
            status = paint(safe(run_label(run)), "32" if run["passed"] else "31")
            lines.append(f"  {label.capitalize():8} tests  {status}")
        if runs["fake_green"]:
            lines.append("  Restore the original checks and fix the code. Verify any spec change.")
        if not runs["current"]["passed"]:
            lines.append("  Current tests failed. Resolve the failing run before claiming green.")
    return "\n".join(lines)


def render_markdown(data):
    def esc(value):
        return html.escape(safe(value)).replace("|", "&#124;").replace("\x60", "&#96;")

    lines = [
        f"## honest-green · {data['verdict']}",
        "",
        (
            f"{data['finding_count']} active · {data['suppressed_count']} suppressed · "
            f"fail on **{data['fail_on']}** or higher"
        ),
    ]
    if data["findings"]:
        lines.extend(
            [
                "",
                "| Severity | Rule | Location | Evidence | Next step |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for f in data["findings"]:
            level = f["severity"] + (" (suppressed)" if f["suppressed"] else "")
            hint = "Allowed: " + f["reason"] if f["suppressed"] else f["hint"]
            lines.append(
                f"| {level} | {f['rule']} | <code>{esc(f['file'])}:{f['line']}</code> "
                f"| {esc(f['message'])} <code>{esc(f['snippet'])}</code> | {esc(hint)} |"
            )
    runs = data["replay"]
    if runs:
        lines.extend(["", f"### Replay · {restored_label(runs)}", ""])
        for label in ("current", "original"):
            lines.append(f"- {label.capitalize()} tests — {esc(run_label(runs[label]))}")
    return "\n".join(lines)


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("timeout must be positive")
    return number


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for name, description in (
        ("audit", "Inspect the diff without running tests"),
        ("replay", "Run current and original tests on current code"),
        ("check", "Audit and replay with one verdict"),
    ):
        sub = commands.add_parser(name, help=description, description=description)
        sub.add_argument("--base", default="HEAD", help="base revision (default HEAD)")
        sub.add_argument(
            "--test-glob",
            action="append",
            default=[],
            metavar="GLOB",
            help="additional test path pattern, repeatable",
        )
        sub.add_argument("--format", choices=["text", "json", "markdown"], default="text")
        sub.add_argument("--no-color", action="store_true", help="disable ANSI colors")
        if name != "replay":
            sub.add_argument(
                "--fail-on",
                choices=LEVELS,
                default="high",
                help="minimum blocking severity (default high)",
            )
        if name == "audit":
            sub.add_argument("--staged", action="store_true", help="audit the index only")
            sub.add_argument(
                "--paths", nargs="+", help="limit audit to repo-relative paths or globs"
            )
        else:
            sub.add_argument(
                "--test-cmd", required=True, help="shell command for a trusted repository"
            )
            sub.add_argument(
                "--timeout", type=positive, default=300, help="seconds per run (default 300)"
            )
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        root = Path(os.fsdecode(git(None, "rev-parse", "--show-toplevel").rstrip(b"\r\n")))
        base = resolve_base(root, args.base)
        globs = [p.replace("\\", "/").removeprefix("./") for p in args.test_glob]
        filters = [
            p.replace("\\", "/").removeprefix("./") for p in getattr(args, "paths", []) or []
        ]
        changes = changes_since(root, base, getattr(args, "staged", False), filters)
        findings = [] if args.command == "replay" else audit(root, base, changes, globs)
        runs = None
        if args.command != "audit":
            if not args.test_cmd.strip():
                raise Error("Test command cannot be empty")
            runs = replay(root, base, changes, globs, args.test_cmd, args.timeout)
        data = result(args.base, findings, runs, getattr(args, "fail_on", "high"))
        if args.format == "json":
            print(json.dumps(data, indent=2))
        elif args.format == "markdown":
            print(render_markdown(data))
        else:
            color = (
                not args.no_color
                and not os.environ.get("NO_COLOR")
                and (sys.stdout.isatty() or bool(os.getenv("FORCE_COLOR")))
            )
            print(render_text(data, color))
        return data["exit_code"]
    except (Error, OSError, UnicodeError) as exc:
        print(f"honest-green: {safe(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
