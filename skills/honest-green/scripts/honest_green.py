#!/usr/bin/env python3
"""Audit a Git diff and replay earlier tests against current code. Python 3.9+."""

from __future__ import annotations

import argparse
import ast
import collections
import contextlib
import difflib
import fnmatch
import functools
import html
import io
import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tokenize
from bisect import bisect_right
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath

__version__ = "0.3.0"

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
        text = (data or b"").decode("utf-8-sig", errors="replace")
        return text.replace("\r\n", "\n").replace("\r", "\n")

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


def installed_skill_script(root, name, globs):
    """Exempt only the untracked CLI of a project skill, never its neighboring tests."""
    if not name.endswith("/honest_green.py"):
        return False
    path = PurePosixPath(name)
    if not path.match("skills/honest-green/scripts/honest_green.py") or test_path(name, globs):
        return False
    manifest = local_file(root, str(path.parents[1] / "SKILL.md"))
    if not manifest or manifest.is_symlink():
        return False
    with manifest.open("rb") as stream:
        header = Change.decode(stream.read(8192)).split("\n---", 1)
    return (
        len(header) == 2
        and header[0].startswith("---\n")
        and bool(re.search(r"""(?m)^name:[ \t]*(['"]?)honest-green\1[ \t]*$""", header[0]))
    )


def changes_since(root, base, staged, filters, globs=()):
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
        pairs.extend(
            (None, name)
            for name in untracked
            if name not in seen and not installed_skill_script(root, name, globs)
        )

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
JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
JVM = (".java", ".kt", ".kts")
FRAMEWORKS = JVM + (".cs", ".rb", ".php")


def test_path(name, globs):
    if not name:
        return False
    path = PurePosixPath(name)
    folders = set(path.parts[:-1])
    return (
        bool({"tests", "__tests__"} & folders)
        or (
            path.suffix in JVM
            and bool({"test", "androidTest", "integrationTest", "commonTest", "jvmTest"} & folders)
        )
        or (path.suffix == ".cs" and any(p.endswith("Tests") for p in folders))
        or (path.suffix == ".rb" and bool({"spec", "test"} & folders))
        or (path.suffix == ".php" and bool({"Tests", "test"} & folders))
        or path.name == "conftest.py"
        or test_filename(path, globs)
    )


def test_filename(path, globs):
    return (
        (
            path.suffix in JVM
            and bool(re.search(r"(?:^Test[A-Z_]|Tests?$|TestCase$|Spec$|IT$)", path.stem))
        )
        or (path.suffix in {".cs", ".php"} and path.stem.endswith(("Test", "Tests", "TestCase")))
        or (path.suffix == ".cs" and path.stem.endswith(("Spec", "Specs")))
        or path.match("*_test.php")
        or path.match("*_spec.rb")
        or path.match("*_test.rb")
        or path.match("test_*.rb")
        or path.match("test_*.py")
        or path.match("*_test.py")
        or path.match("*_test.go")
        or bool(re.search(r"\.(?:test|spec)\..+$", path.name))
        or matches(str(path), globs)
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
RUST_GATE = re.compile(r"#\s*\[\s*cfg\s*\(\s*(?:any\s*\(\s*\)|(?:all\s*\([^\]]*?)?\bfeature\s*=)")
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


def rust_test_items(source, modules=None):
    """Select test modules and functions, recording ordinary module ends for replay."""
    if "test" not in source and modules is None:
        return
    docs = {}
    masked = mask_source(source, noncode("module.rs", source, rust_docs=docs))
    counts = collections.Counter()
    end = 0
    for path, m, stop in rust_items(masked):
        if m.start() < end:
            continue  # Nested tests are part of their outer test module.
        attrs, kind, name = m.groups()
        if kind == "mod" and not RUST_CFG_TEST.search(attrs):
            if modules is not None:
                modules[path + (name,)] = (m, stop - 1)
            continue
        if kind == "fn" and not re.search(RUST_TEST, attrs):
            continue  # Leave cfg(test) helpers in the current implementation.
        end = stop or block_end(masked, m.end() - 1)
        counts[path, kind, name] += 1
        start = min(m.start(), docs.get(m.start(1), m.start()))
        yield (path, kind, name, counts[path, kind, name]), start, end


def rust_parts(source):
    """Mask the other half with spaces so Git line numbers stay intact."""
    tests, code, pos = [], [], 0
    for _, start, end in rust_test_items(source):
        tests.extend((re.sub(r"[^\n]", " ", source[pos:start]), source[start:end]))
        code.extend((source[pos:start], re.sub(r"[^\n]", " ", source[start:end])))
        pos = end
    return "".join(tests), "".join(code) + source[pos:]


def rust_module_renames(old, new, before, after):
    """Only pair missing and new sibling modules with a unique unchanged body."""

    def bodies(source, modules, other):
        result = collections.defaultdict(list)
        for path in modules.keys() - other.keys():
            item, stop = modules[path]
            result[path[:-1], source[item.end() : stop]].append(path)
        return result

    removed = bodies(old, before, after)
    added = bodies(new, after, before)
    return {
        paths[0]: added[key][0]
        for key, paths in removed.items()
        if len(paths) == len(added[key]) == 1
    }


def with_original_rust_tests(old, new):
    before, after = {}, {}
    originals = list(rust_test_items(old, before))
    current = list(rust_test_items(new, after))
    renames = rust_module_renames(old, new, before, after)
    module_ends = {path: stop for path, (_, stop) in after.items()}
    module_ends[()] = len(new)
    original = {}
    ancestors = {}
    for (path, *key), start, end in originals:
        dest = ()
        for i, name in enumerate(path, 1):
            dest = renames.get(path[:i], dest + (name,))
            ancestors[dest] = path[:i]
        original[(dest, *key)] = old[start:end]
    replacements = []
    # A newly gated parent would otherwise hide the restored tests as well.
    for dest, path in ancestors.items():
        if dest in after and not RUST_GATE.search(before[path][0][1]):
            item = after[dest][0]
            for gate in RUST_GATE.finditer(item[1]):
                start = item.start(1) + gate.start()
                stop = item.start(1) + item[1].index("]", gate.start()) + 1
                replacements.append((start, stop, ""))
    for key, start, end in current:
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
TEXT_BLOCK = r'"""(?:\\.|[^"\\]|"(?!""))*"""'
JVM_TOKENS = re.compile(f"{TEXT_BLOCK}|{DOUBLE}|{SINGLE}|{C_COMMENTS}", re.DOTALL)
KOTLIN_TOKENS = re.compile(rf'""".*?"""|{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|{C_COMMENTS}', re.DOTALL)
CS_TOKENS = re.compile(
    rf'{TEXT_BLOCK}|(?:\$?@|@\$)"(?:""|[^"])*"|{DOUBLE}|{SINGLE}|{C_COMMENTS}', re.DOTALL
)
# Consume the terminator but leave any trailing code (e.g. a PHP semicolon).
HEREDOC = r"""[ \t]*['"]?(\w+)['"]?[ \t]*\n.*?^[ \t]*\1(?=;?[ \t]*(?:\n|$))"""
PHP_TOKENS = re.compile(
    rf"<<<{HEREDOC}|{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|{C_COMMENTS}|#(?!\[)[^\n]*",
    re.DOTALL | re.MULTILINE,
)
RUBY_TOKENS = re.compile(
    rf"<<[-~]?{HEREDOC}|^=begin\b.*?^=end\b[^\n]*|{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|#[^\n]*"
    r"|%[qQ]?(?:\{(?:\\.|[^}\\])*\}|\((?:\\.|[^)\\])*\)|\[(?:\\.|[^\]\\])*\])",
    re.DOTALL | re.MULTILINE,
)
XML_TOKENS = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>", re.DOTALL)
OTHER_TOKENS = re.compile(f"{DOUBLE}|{SINGLE}|{C_COMMENTS}|#[^\\n]*", re.DOTALL)


def noncode(name, source, *, rust_docs=None, php_docs=None, js_tokens=JS_TOKENS):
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
    elif suffix in (".kt", ".kts"):
        tokens = KOTLIN_TOKENS
    elif suffix in (".java", ".gradle"):
        tokens = JVM_TOKENS
    elif suffix == ".cs":
        tokens = CS_TOKENS
    elif suffix == ".php":
        tokens = PHP_TOKENS
    elif suffix == ".rb" or PurePosixPath(name).name == "Rakefile":
        tokens = RUBY_TOKENS
    elif name.endswith((".xml", ".xml.dist", ".csproj")):
        tokens = XML_TOKENS
    else:
        tokens = js_tokens if suffix in SOURCE else OTHER_TOKENS
    pos, line, line_start = 0, 1, 0
    while match := tokens.search(source, pos):
        start, end = match.span()
        if match[0] == "/*":
            depth = 1
            for delimiter in re.compile(r"/\*|\*/").finditer(source, end):
                if delimiter[0] == "*/":
                    depth -= 1
                elif tokens in (RUST_TOKENS, KOTLIN_TOKENS):
                    depth += 1
                if not depth:
                    end = delimiter.end()
                    break
            else:
                end = len(source)
            if php_docs is not None and source.startswith("/**", start):
                following = re.compile(r"\s*").match(source, end).end()
                php_docs[following] = (start, end)
        # Attach outer documentation to its item, including adjacent doc lines.
        if (
            rust_docs is not None
            and match[0].startswith(("//", "/*"))
            and (
                start in rust_docs or re.match(r"///(?!/)|/\*\*(?![*/])", source[start : start + 4])
            )
        ):
            following = re.compile(r"\s*").match(source, end).end()
            rust_docs[following] = rust_docs.get(start, start)
        # Never search the entire prefix again for each string in a bundle.
        gap = source.count("\n", pos, start)
        if gap:
            line += gap
            line_start = source.rfind("\n", pos, start) + 1
        col = start - line_start
        last = line + source.count("\n", start, end)
        if last > line:
            line_start = source.rfind("\n", start, end) + 1
        comment = match[0].startswith(("//", "/*", "#", "=begin", "<!"))
        mark(line, col, last, end - line_start, comment)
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
    swallowed: int | None = None
    operation: str | None = None
    operand: str | None = None

    @property
    def position(self):
        return self.line if self.offset is None else self.offset


def python_tree(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def deep_python(source):
    """Leave stack room for recursive ast.dump and ast.unparse on either revision."""
    try:
        tree = python_tree(source)
    except (RecursionError, OverflowError):
        return True
    pending = [(tree, 1)] if tree else []
    while pending:
        node, depth = pending.pop()
        if depth > 100:
            return True
        pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    return False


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
    calls = pytest_names(tree, "skip", "xfail", "importorskip")
    markers = pytest_names(tree, "mark.skip", "mark.skipif", "mark.xfail")
    applied = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if ast.unparse(node.func) in calls:
                skips[node.lineno] = SKIP_MESSAGE
            if isinstance(node.func, ast.Attribute) and node.func.attr == "add_marker":
                applied.extend(node.args)
            applied.extend(kw.value for kw in node.keywords if kw.arg == "marks")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            applied.extend(node.decorator_list)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    if target.id == "pytestmark":
                        applied.append(node.value)
                    value = node.value.func if isinstance(node.value, ast.Call) else node.value
                    if (
                        isinstance(value, (ast.Name, ast.Attribute))
                        and ast.unparse(value) in markers
                    ):
                        markers.add(target.id)
    for value in applied:
        for node in ast.walk(value):
            if isinstance(node, (ast.Name, ast.Attribute)) and ast.unparse(node) in markers:
                skips[node.lineno] = SKIP_MESSAGE


def python_comparison(line, left, right, exact=True):
    if literal(left) is not None and literal(right) is None:
        left, right = right, left
    subject = ast.unparse(left)
    kind = "equal" if exact else "loose"
    if (
        exact
        and subject == ast.unparse(right)
        and not any(
            isinstance(n, ast.Call) and ast.unparse(n.func) in {"next", "anext"}
            for n in ast.walk(left)
        )
    ):
        kind = "tautology"
    return Assertion(line, kind, subject, literal(right), operand=ast.unparse(right))


def python_assertion(node, raises_names):
    if isinstance(node, ast.Assert):
        test = node.test
        tautology = False
        if isinstance(test, ast.BoolOp):
            if isinstance(test.op, ast.And):
                return Assertion(node.lineno, "other", ast.unparse(test))
            # A fallback can precede the comparison in an or expression.
            tautology = any(isinstance(v, ast.Constant) and v.value for v in test.values)
            subject = next(
                (v for v in test.values if not isinstance(v, ast.Constant)), test.values[0]
            )
            test = next((v for v in test.values if isinstance(v, ast.Compare)), subject)
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            exact = test is node.test and isinstance(test.ops[0], (ast.Eq, ast.Is))
            check = python_comparison(node.lineno, test.left, test.comparators[0], exact)
            if tautology:
                check.kind = "tautology"
            return check
        if (
            isinstance(test, ast.Call)
            and isinstance(test.func, ast.Name)
            and test.func.id == "isinstance"
            and test.args
        ):
            test = test.args[0]
        return Assertion(node.lineno, "tautology" if tautology else "loose", ast.unparse(test))
    if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
        if name.startswith("assertRaises") or (
            (name == "raises" or name in raises_names) and ast.unparse(node.func) in raises_names
        ):
            keywords = {kw.arg: kw.value for kw in node.keywords}
            exception = node.args[0] if node.args else keywords.get("expected_exception", node)
            constrained = name == "assertRaisesRegex" or any(
                key in keywords and literal(keywords[key]) not in {"None", "''"}
                for key in ("match", "check")
            )
            kind = "raises-checked" if constrained else "raises"
            return Assertion(node.lineno, kind, ast.unparse(exception))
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
    r"assert\.(?:equal|deepEqual|strictEqual|deepStrictEqual|ok)|"
    r"(?P<testify>(?:assert|require)\.(?:Equal|(?:No|Equal)?Error|NotNil|Nil|True|False)f?))\s*\("
)
BINARY_ASSERTIONS = (
    "assert_eq!",
    "assert_ne!",
    "assertEqual",
    "assert.equal",
    "assert.deepEqual",
    "assert.strictEqual",
    "assert.deepStrictEqual",
)
MATCHER = re.compile(r"\s*\.\s*(?:(?:resolves|rejects)\s*\.\s*)?(?:(not)\s*\.\s*)?(to\w+)\s*\(")
WILDCARD = re.compile(r"expect\s*\.\s*(?:any(?:thing)?|(?:object|array|string)Containing)\s*\(")
LITERAL = re.compile(rf"{SINGLE}|{DOUBLE}|-?\d+(?:\.\d+)?|true|false|null|None|True|False")
GO_CHECK = re.compile(r"\bif\s+([^{}\n]+?)\s*!=\s*([^{}\n]+?)\s*\{")
GO_EQUAL = re.compile(r"\bif\s+!\s*(?:(?:bytes|slices|maps)\.Equal|reflect\.DeepEqual)\s*\(")
GO_FAILURE_METHOD = r"\.(?:(?:Error|Fatal)f?|Fail(?:Now)?)\s*\("
GO_FAILURE = re.compile(r"\bt" + GO_FAILURE_METHOD)
GO_HANDLE = re.compile(r"\b(\w+)(?:\s*\*\s*testing\.T|\s+testing\.TB)\b")
DELIMITERS = re.compile(r"[][(){},]")


def call_args(source, masked, opening):
    """Split a call or array at top-level commas, preserving nested expressions."""
    depth, start, args = 0, opening + 1, []
    for token in DELIMITERS.finditer(masked, start):
        if token[0] in "([{":
            depth += 1
        elif token[0] in ")]}":
            if not depth:
                if token[0] == {"[": "]", "{": "}"}.get(masked[opening], ")"):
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
        # An idiomatic replacement for bytes.Compare(a, b) != 0 is !bytes.Equal(a, b).
        for check in GO_EQUAL.finditer(masked):
            stop, args = call_args(source, masked, check.end() - 1)
            block = re.compile(r"\s*\{").match(masked, stop)
            if len(args) != 2 or not block:
                continue
            if GO_FAILURE.search(masked, block.end(), block_end(masked, block.end() - 1)):
                number = source.count("\n", 0, check.start()) + 1
                yield Assertion(number, "equal", args[0], offset=check.start(), operand=args[1])
        for check in GO_CHECK.finditer(masked):
            end = block_end(masked, check.end() - 1)
            if GO_FAILURE.search(masked, check.end(), end):
                number = source.count("\n", 0, check.start()) + 1
                subject = source[slice(*check.span(1))]
                value = source[slice(*check.span(2))]
                expected = value if LITERAL.fullmatch(value) else None
                disabled = re.search(r"&&\s*false\s*\)*$", check[2])
                yield Assertion(
                    number,
                    "tautology" if disabled else "equal",
                    subject,
                    expected,
                    check.start(),
                    operand=value,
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
                "toBeTypeOf",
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
                if not method.endswith(("Error", "Errorf")):
                    kind = "loose"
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
        yield Assertion(number, kind, subject, expected, call.start(), operand=value or None)


@dataclass
class Case:
    line: int
    body: str
    assertions: list[Assertion] = field(default_factory=list)
    gate: int | None = None
    tables: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)
    examples: list = field(default_factory=list)
    markers: list = field(default_factory=list)
    body_offset: int = 0


def pytest_tables(function, names):
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call) or ast.unparse(decorator.func) not in names:
            continue
        kwargs = {kw.arg: kw.value for kw in decorator.keywords}
        params = decorator.args[0] if decorator.args else kwargs.get("argnames")
        rows = decorator.args[1] if len(decorator.args) > 1 else kwargs.get("argvalues")
        if params is not None and isinstance(rows, (ast.List, ast.Tuple)):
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
            _, fields = call_args(source, masked, row.start())
            if fields and fields[-1] == "":
                fields.pop()
            entries = [re.fullmatch(rf"(?:(\w+)\s*:\s*)?({LITERAL.pattern})", v) for v in fields]
            if masked[pos : row.start()].strip(" \t\n,") or not all(entries):
                break
            values = tuple(entry.groups() for entry in entries)
            if all(key for key, _ in values):
                values = tuple(sorted(values))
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
    fixtures = pytest_names(tree, "fixture", "yield_fixture")
    for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        prefix = scope.name + "." if isinstance(scope, ast.ClassDef) else ""
        for node in scope.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith("test") and not any(
                ast.unparse(d.func if isinstance(d, ast.Call) else d) in fixtures
                for d in node.decorator_list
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


def python_checks(tree):
    raises_names = pytest_names(tree, "raises")
    return {n: a for n in ast.walk(tree) if (a := python_assertion(n, raises_names))}


def exception_constraints(nodes, checks):
    """A later assertion on the captured exception counts only within its own scope."""
    for node in nodes:
        if not isinstance(node, ast.With):
            continue
        for item in node.items:
            check = checks.get(item.context_expr)
            if not check or not check.kind.startswith("raises"):
                continue
            # Don't pair exceptions raised by different operations in the same case.
            check.operation = ast.unparse(node.body)
            if isinstance(item.optional_vars, ast.Name):
                name = item.optional_vars.id
                if any(
                    a.line > node.end_lineno and a.subject in {name + ".value", name + ".type"}
                    for a in checks.values()
                ):
                    check.kind = "raises-checked"


def python_case(function, assertions, skips, failures):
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
    exception_constraints(nodes, checks)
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

    python_guards(function, nodes, checks, skips, failures)
    calls = []
    for node in function.body:
        if not isinstance(node, ast.Expr):
            continue
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(call, ast.Call) and not call.keywords:
            name = ast.unparse(call.func)
            if isinstance(node.value, ast.Await):
                name = "await " + name
            calls.append((name, tuple(ast.unparse(arg) for arg in call.args)))
    function.name = ""  # Compare ASTs without names, formatting or source locations.
    return Case(function.lineno, ast.dump(function), calls=calls)


def python_guards(function, nodes, checks, skips, failures):
    # Only flag a conditional path if it can pass without doing its own check.
    for branch in nodes:
        if isinstance(branch, ast.Try):
            for handler in branch.handlers:
                if len(handler.body) != 1 or not isinstance(handler.body[0], ast.Pass):
                    continue
                if handler.type is None or any(
                    isinstance(n, ast.Name)
                    and n.id in {"AssertionError", "Exception", "BaseException"}
                    for n in ast.walk(handler.type)
                ):
                    for n in python_scope(branch.body):
                        if n in checks:
                            checks[n].swallowed = handler.lineno
        if not isinstance(branch, ast.If):
            continue
        for truth, body, other in (
            (True, branch.body, branch.orelse),
            (False, branch.orelse, branch.body),
        ):
            if isinstance(branch.test, ast.Constant) and bool(branch.test.value) != truth:
                continue
            path = list(python_scope(body))
            if any(
                n in checks
                or isinstance(n, ast.Raise)
                or (isinstance(n, ast.Call) and ast.unparse(n.func) in failures)
                for n in path
            ):
                continue
            for n in python_scope(other):
                if n in checks:
                    checks[n].guard = branch.lineno
            for n in path:
                if isinstance(n, ast.Return):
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


NODE_OPTION = re.compile(
    rf"""(?:^|,)\s*["']?(?:skip|todo)["']?\s*:\s*(true|{SINGLE}|{DOUBLE}|{JS_TEMPLATE})\s*(?=,|$)"""
)


def node_options(match, source, masked, skips):
    """Only inspect the options object immediately after the test title."""
    options = re.compile(r"\s*,\s*\{").match(masked, match.end(2) + 1)
    if not options:
        return
    end = block_end(masked, options.end() - 1)
    for flag in NODE_OPTION.finditer(source[options.end() : end - 1]):
        pos = options.end() + flag.start(1)
        if flag.start() and masked[options.end() + flag.start()] != ",":
            continue
        if masked.startswith("true", pos) or (len(flag[1]) > 2 and flag[1] != "true"):
            skips[source.count("\n", 0, pos) + 1] = SKIP_MESSAGE


CALLBACK = re.compile(r"(?:=>|\b(?:function|func)\b[^;{}]*)\s*\{")
JS_NESTED = re.compile(
    CALLBACK.pattern + r"|\b(?!(?:if|for|while|catch|switch|with)\b)[\w$]+\s*"
    r"\([^;{}()]*\)\s*(?::\s*[\w.<>\[\]| ]+)?\s*\{"
)
RUST_NESTED = re.compile(r"(?:\bfn\s+\w+[^;{}]*|\|[^|;\n{}]*\|)\s*\{")
METHOD_NESTED = re.compile(r"(?:=>|->|\bfunction\s*\([^()]*\))\s*\{")
EARLY_RETURN = re.compile(r"(?<!\.)\breturn\b[^;\n}]*")
EXPLICIT_FAILURE = re.compile(r"\b(?:throw\b|(?:fail|panic!|unreachable!)\s*\()")


def test_body(path, masked, start, end):
    """Blank nested functions so their control flow stays local to the callback."""
    if path.endswith(FRAMEWORKS):
        opening, nested = start - 1, METHOD_NESTED
    elif path.endswith((".go", ".rs")):
        opening = masked.find("{", start, end)
        nested = RUST_NESTED if path.endswith(".rs") else CALLBACK
    else:
        callback = CALLBACK.search(masked, start, end)
        if not callback:
            arrow = masked.find("=>", start, end)
            return (masked[arrow + 2 : end], arrow + 2) if arrow >= 0 else ("", end)
        opening, nested = callback.end() - 1, JS_NESTED
    pos = start = opening + 1
    parts = []
    while match := nested.search(masked, pos, end):
        parts.append(masked[pos : match.start()])
        pos = min(end, block_end(masked, match.end() - 1))
        parts.append(" " * (pos - match.start()))
    return "".join(parts) + masked[pos:end], start


def simple_case(path, clean, masked, start, end, case):
    """Mark checks that a newly added branch or empty handler can bypass."""
    body, offset = test_body(path, masked, start, end)
    depth = 0
    for item in re.finditer(
        r"[{}]|(?:^|[;\n])\s*(?:(?:return|await)\s+)*(?:\w+\.)?([\w$]+)\s*\(", body
    ):
        if item[1] and not depth:
            _, args = call_args(clean, masked, offset + item.end() - 1)
            case.calls.append((item[1], tuple(args) if args != [""] else ()))
        elif not item[1]:
            depth += 1 if item[0] == "{" else -1
    assertion_guards(path, masked, body, offset, case)

    # A try inside a response callback can swallow its checks. A try outside
    # the callback only wraps registration, so exclude nested functions there.
    for attempt in re.compile(r"\btry\s*\{").finditer(masked, offset, end):
        stop = block_end(masked, attempt.end() - 1)
        catch = re.compile(r"\s*catch\s*(?:\([^)]*\)\s*)?\{\s*\}").match(masked, stop, end)
        if not catch:
            continue
        nested = [
            (m.end(), block_end(masked, m.end() - 1))
            for m in JS_NESTED.finditer(masked, attempt.end(), stop)
        ]
        for check in case.assertions:
            if attempt.end() <= check.offset < stop and not any(
                lo <= check.offset < hi for lo, hi in nested
            ):
                check.swallowed = masked.count("\n", 0, masked.find("catch", stop)) + 1


def assertion_guards(path, masked, body, offset, case):
    if not case.assertions:
        return
    positions = [(a.offset - offset, a) for a in case.assertions]

    def line(pos):
        return masked.count("\n", 0, offset + pos) + 1

    def checked(lo, hi):
        return (
            EXPLICIT_FAILURE.search(body, lo, hi)
            or (path.endswith(".go") and GO_FAILURE.search(body, lo, hi))
            or any(lo <= pos < hi for pos, _ in positions)
        )

    protected = []
    for branch in re.finditer(r"\bif\b\s*", body):
        condition = branch.end()
        if path.endswith((".go", ".rs")):
            opening = body.find("{", condition)
            if opening == -1:
                continue
        elif body.startswith("(", condition):
            opening = block_end(body, condition)
            while opening < len(body) and body[opening].isspace():
                opening += 1
        else:
            continue
        if body.startswith("{", opening):
            stop = block_end(body, opening)
        else:  # Single-statement if.
            stop = re.compile(r"[^;\n}]*;?").match(body, opening).end()
        alternate = re.compile(r"\s*else\s*\{").match(body, stop)
        last = block_end(body, alternate.end() - 1) if alternate else stop
        if checked(condition, opening):
            protected.append((condition, last))
            continue
        constant = body[condition:opening].strip("() \t\n")
        for lo, hi, other, limit, always in (
            (opening, stop, stop, last, "true"),
            (stop, last, opening, stop, "false"),
        ):
            if lo == hi:
                continue
            if checked(lo, hi):
                protected.append((lo, hi))
            if constant == always or checked(other, limit):
                continue
            for pos, check in positions:
                if lo <= pos < hi:
                    check.guard = line(branch.start())

    for ret in EARLY_RETURN.finditer(body):
        if checked(ret.start(), ret.end()):
            continue
        if any(lo <= ret.start() < hi and checked(lo, ret.start()) for lo, hi in protected):
            continue
        for pos, check in positions:
            if pos > ret.start():
                check.guard = line(ret.start())


EXPRESSION_TOKEN = re.compile(rf"{SINGLE}|{DOUBLE}|{JS_TEMPLATE}|[\w$]+|\S", re.DOTALL)
EACH = re.compile(r"\b(?:it|test)(?:\.concurrent)?(?:\.(?:skip|only))?(\.each\s*\()")


def expression(text, bindings=None):
    """Compare tokens without rewriting identifiers in literals or member names."""
    tokens = []
    for token in EXPRESSION_TOKEN.findall(text):
        if bindings and token in bindings and (not tokens or tokens[-1] != "."):
            tokens.extend(EXPRESSION_TOKEN.findall(bindings[token]))
        else:
            tokens.append(token)
    return " ".join(tokens)


def bind_assertion(check, bindings):
    subject = expression(check.subject, bindings)
    value = expression(check.operand, bindings) if check.operand else None
    expected = value if value and LITERAL.fullmatch(value) else check.expected
    return replace(check, subject=subject, expected=expected, operand=value)


def each_cases(clean, masked):
    """Expose the title to CASE and retain literal table rows for comparison."""
    parts, tables, pos = [], {}, 0
    for match in EACH.finditer(masked):
        if match.start() < pos:
            continue
        opening = match.end() - 1
        end = block_end(masked, opening)
        parts.extend((clean[pos : match.start(1)], " " * (end - match.start(1))))
        pos = end
        table = masked.find("[", opening, end)
        if table >= 0 and not masked[opening + 1 : table].strip():
            _, tables[match.start()] = call_args(clean, masked, table)
    return "".join(parts) + clean[pos:], tables


def each_examples(path, match, masked, rows):
    params = re.compile(
        r"\s*,\s*(?:async\s+)?(?:(?:function\s*)?\(([^()]*)\)|([\w$]+)\s*=>)"
    ).match(masked, match.end(2) + 1)
    if not params:
        return []
    args = (params[1] or params[2] or "").rstrip().rstrip(",")
    names = [arg.partition(":")[0].strip() for arg in args.split(",")]
    examples = []
    for row in rows:
        if not row:
            continue
        if row.startswith("["):
            _, values = call_args(row, mask_source(row, noncode(path, row)), 0)
        else:
            values = [row]
        if len(names) != len(values) or not all(LITERAL.fullmatch(v) for v in values):
            return []
        examples.append(dict(zip(names, values)))
    return examples


# JUnit, kotlin.test, xUnit/NUnit/MSTest and PHPUnit use attributes on methods.
# Index consecutive attributes by the start of the following declaration. Balanced
# arguments keep nested calls, arrays and strings out of the method search.
ATTRIBUTES = {
    ".cs": re.compile(r"\["),
    ".php": re.compile(r"#\["),
    ".java": re.compile(r"@(?:\w+\.)*\w+\s*(?:\()?"),
}
METHODS = {
    ".java": re.compile(
        r"\b(?:(?:public|protected|private|static|final|synchronized)\s+)*void\s+(\w+)\s*\("
    ),
    ".kt": re.compile(
        r"\b(?:(?:public|internal|private|override|suspend|open)\s+)*fun\s+(\w+)\s*\("
    ),
    ".cs": re.compile(
        r"\b(?:(?:public|private|internal|protected|static|async|virtual|override|sealed)\s+)*"
        r"(?:void|(?:[\w.]+\.)?(?:Value)?Task(?:<[^;{}]+>)?)\s+(\w+)\s*\("
    ),
    ".php": re.compile(r"\b(?:(?:public|final|static)\s+)*function\s+(\w+)\s*\(", re.IGNORECASE),
}
JUNIT_TEST = re.compile(
    r"@(?:\w+\.)*(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b"
)
CS_TEST = re.compile(
    r"\b(?:Fact|Theory|Test|TestCase|TestCaseSource|TestMethod|DataTestMethod)(?:Attribute)?\b"
)
# Match attribute names, not enum values such as MissingMemberHandling.Ignore.
CS_DISABLED = re.compile(
    r"(?<=[\[,])\s*(?:global::)?(?:\w+\s*\.\s*)*(?:Ignore|Explicit)(?:Attribute)?\b(?=\s*[(,\]])"
)
PHP_TEST = re.compile(r"\bTest\b")
PHP_TAG = re.compile(
    r"(?mi)(?:^/\*\*|^[ \t]*\*|(?<=@test))[ \t]*@(test|requires|group[ \t]+ignore|doesNotPerformAssertions)\b"
)
SPACE = re.compile(r"\s*")
METHOD_BODY = re.compile(r"\s*(?:(?:throws\b|:)[^{};=]*)?(\{|=>|=)")


def attributes(suffix, clean, masked, markers):
    headers = {}
    end = 0
    for token in ATTRIBUTES.get(suffix, ATTRIBUTES[".java"]).finditer(masked):
        pos = token.start()
        if pos < end:
            continue
        end = token.end()
        if masked[end - 1] in "([":
            end = block_end(masked, end - 1)
        header = masked[pos:end]
        if suffix == ".cs":
            disabled = CS_DISABLED.search(header)
            if CS_TEST.search(header):
                disabled = disabled or re.search(
                    r"\b(?:Skip|Ignore|Explicit)\s*=\s*(?!(?:null|false)\b)\w+", header
                )
        elif suffix == ".php":
            disabled = re.search(r"\b(?:Requires\w+|DoesNotPerformAssertions)\b", header)
            for group in re.finditer(r"\bGroup\s*\(\s*(x+)\s*\)", header):
                if clean[pos + group.start(1) : pos + group.end(1)][1:-1] == "ignore":
                    disabled = group
        else:
            disabled = re.search(r"@(?:\w+\.)*(?:Ignore|Disabled)\b", header)
        if disabled:
            markers.append((pos + disabled.start(), "test-skipped"))
        headers[SPACE.match(masked, end).end()] = headers.get(pos, pos)
    return headers


def method_cases(suffix, source, clean, masked, docs, markers):
    headers = attributes(suffix, clean, masked, markers)
    # Only PHPUnit metadata in a declaration's own docblock is significant.
    doc_tests, doc_skips = set(), collections.defaultdict(list)
    for pos, (start, stop) in docs.items():
        for tag in PHP_TAG.finditer(source[start:stop]):
            if tag[1].lower() == "test":
                doc_tests.add(pos)
            else:
                doc_skips[pos].append((start + tag.start(), "test-skipped"))
        if re.compile(r"(?:(?:final|abstract)\s+)*class\b").match(masked, pos):
            markers.extend(doc_skips[pos])

    for method in METHODS[suffix].finditer(masked):
        start = headers.get(method.start(), method.start())
        header = masked[start : method.start()]
        name = clean[slice(*method.span(1))].strip()
        if suffix == ".php":
            if not (name.startswith("test") or PHP_TEST.search(header) or start in doc_tests):
                continue
            markers.extend(doc_skips[start])
            if start in docs:
                start = docs[start][0]
        elif not (CS_TEST if suffix == ".cs" else JUNIT_TEST).search(header):
            continue
        pos = block_end(masked, method.end() - 1)
        body = METHOD_BODY.match(masked, pos)
        if not body:
            continue
        opening = body.start(1)
        if body[1] == "{":
            end = block_end(masked, opening)
        elif suffix == ".cs":
            end = re.compile(r"[^;]*;?").match(masked, body.end()).end()
        else:
            # Kotlin expression bodies include multiline calls and coroutine blocks.
            end = SPACE.match(masked, body.end()).end()
            while end < len(masked):
                part = re.compile(r"[^({;\n}]*").match(masked, end)
                end = part.end()
                if end >= len(masked) or masked[end] not in "({":
                    break
                end = block_end(masked, end)
        case = Case(
            source.count("\n", 0, start) + 1, expression(clean[opening:end]), body_offset=body.end()
        )
        if suffix == ".java":
            expected = re.search(r"@(?:\w+\.)*Test\s*\([^)]*\bexpected\s*=\s*([\w.]+)", header)
            if expected:
                case.assertions.append(Assertion(case.line, "throws", expected[1], offset=start))
        yield start, end, name, case


KOTEST = re.compile(
    r"(?:(?<!\w)(x?(?:it|test|should|describe|context|scenario|feature|given|when|then))\s*\(\s*"
    r"(x+)\s*\)|(?:^|(?<=[{;\n]))[ \t]*(x+)(?=\s*[.{]))\s*(?:\.\s*config\s*\()?",
    re.MULTILINE,
)


def kotest_cases(clean, masked, markers):
    for match in KOTEST.finditer(masked):
        title = clean[slice(*match.span(2 if match[2] else 3))]
        if not title.startswith('"'):
            continue
        pos = match.end()
        if masked[pos - 1] == "(":
            pos = block_end(masked, pos - 1)
        opening = SPACE.match(masked, pos).end()
        if not masked.startswith("{", opening):
            continue
        style = match[1] or ""
        name = title[1:-1]
        if style.startswith("x") or name.startswith("!"):
            markers.append((match.start(), "test-skipped"))
        if disabled := re.search(r"\benabled\s*=\s*false\b", masked[match.end() : pos]):
            markers.append((match.end() + disabled.start(), "test-skipped"))
        if style.lstrip("x") in {"describe", "context", "feature", "given", "when"}:
            continue  # Containers own no assertions independently of their children.
        end = block_end(masked, opening)
        case = Case(
            clean.count("\n", 0, match.start()) + 1,
            expression(clean[opening:end]),
            body_offset=opening + 1,
        )
        yield match.start(), end, name.removeprefix("!"), case


RUBY_CASE = re.compile(
    r"(?<![\w.:])(?:def\s+(test_\w+[!?]?)\b|(?:RSpec\.)?(x?(?:it|specify|example|test|context|describe))\b"
    r"[ \t]*(?:\(\s*)?(x+|[A-Z][\w:]*)?(?=[ \t,);{\n]|$))"
)
RUBY_META = re.compile(
    r":(?:skip|pending)\b(?!\s*=>\s*(?:false|nil)\b)"
    r"|\b(?:skip|pending)\s*:\s*(?!false\b|nil\b)\w+"
)
RUBY_BLOCK = re.compile(
    r"(?<![.:\w])(?:do|begin|def|case|class|module|end)\b|(?:^|;)[ \t]*(?:if|unless|while|until|for)\b",
    re.MULTILINE,
)


def ruby_end(masked, start):
    depth = 1
    for token in RUBY_BLOCK.finditer(masked, start):
        depth += -1 if token[0] == "end" else 1
        if depth == 0:
            return token.end()
    return len(masked)


def ruby_cases(clean, masked, markers):
    # RSpec reuses example titles across groups. Inserting a group must not
    # shift the identities of all later examples with the same title.
    groups = []
    for match in RUBY_CASE.finditer(masked):
        start, opening = match.start(), match.end()
        while groups and start >= groups[-1][0]:
            groups.pop()
        name = match[1]
        if name:
            end = ruby_end(masked, opening)
        else:
            style = match[2]
            title = clean[slice(*match.span(3))] if match[3] else ""
            header = re.compile(r"(?:[ \t]*,[ \t\n]*[^;{\n]*?)?[ \t]*\)?\s*(do\b|\{)").match(
                masked, opening
            )
            if header:
                for tag in RUBY_META.finditer(masked, opening, header.start(1)):
                    markers.append((tag.start(), "test-skipped"))
                opening = header.start(1)
                end = (
                    block_end(masked, opening)
                    if header[1] == "{"
                    else ruby_end(masked, header.end())
                )
            if style.lstrip("x") in ("context", "describe"):
                # A described class can be renamed along with the file.
                if header and title.startswith(("'", '"')):
                    groups.append((end, title[1:-1]))
                continue
            if title and title[0] not in "'\"":
                continue
            if (
                not title
                and not header
                and not re.match(r"[ \t]*\)?[ \t]*(?:\n|$)", masked[opening:])
            ):
                continue
            name = title[1:-1] or style.lstrip("x")
            if groups:
                name = " / ".join([group for _, group in groups] + [name])
            if not header:
                markers.append((start, "test-skipped"))
                end = opening
        yield (
            start,
            end,
            name,
            Case(clean.count("\n", 0, start) + 1, expression(clean[opening:end])),
        )


JVM_SKIP = re.compile(
    r"\b(?:assumeTrue|assumeFalse|assumeThat|assumeNoException|assumeNotNull|Assumptions\s*\.\s*abort)\s*\("
)
CS_SKIP = re.compile(r"\b(?:Assert\s*\.\s*(?:Ignore|Inconclusive)|Assume\s*\.\s*That)\s*\(")
PHP_SKIP = re.compile(r"\bmarkTest(?:Skipped|Incomplete)\s*\(", re.IGNORECASE)
RUBY_SKIP = re.compile(
    r"(?<![\w.:])(?:RSpec\.)?(?:xit|xdescribe|xcontext|xspecify|xexample)\b"
    r"|(?:^|(?<=[;{])|(?<=\bdo))[ \t]*(?:skip|pending)\b(?![?!]|[ \t]*(?::|=))",
    re.MULTILINE,
)
SILENT_CATCH = re.compile(
    r"\bcatch\s*(?:\([^)]*\)\s*)?\{\s*(?:(?:return(?:@\w+)?|Unit|null|;)\s*;?\s*)?\}"
)
RUBY_RESCUE = re.compile(
    r"\brescue\b[ \t]*(?:[A-Z][\w:]*(?:,\s*[A-Z][\w:]*)*)?[ \t]*(?:=>\s*\w+)?"
    r"[ \t]*(?:[\n;]\s*)?(?:(?:nil|false|return)\b\s*;?\s*)?(?=end\b|ensure\b|\}|$)"
)


def kotlin_discards(masked):
    for match in re.finditer(r"\brunCatching\s*\{", masked):
        end = block_end(masked, match.end() - 1)
        tail = SPACE.match(masked, end).end()
        prefix = masked[masked.rfind("\n", 0, match.start()) + 1 : match.start()].rstrip()
        if re.compile(r"\.\s*(getOrNull|getOrDefault)\s*\(").match(masked, tail) or (
            (not prefix or prefix.endswith(("{", ";"))) and not masked.startswith(".", tail)
        ):
            yield match.start()


def php_exception_fixtures(masked):
    """A PHP catch variable stays in scope and may supply the data under test."""
    for match in re.finditer(
        r"\btry\s*\{([^{}]*)\}\s*(catch)\s*\([^()]*?(\$\w+)\s*\)\s*\{\s*\}", masked
    ):
        if ASSERT_CALL.search(match[1]) or EXPLICIT_FAILURE.search(match[1]):
            continue
        # Require a local assignment using the exception and an assertion on
        # that result in the same straight-line block.
        end = re.compile(r"[{}]").search(masked, match.end())
        tail = masked[match.end() : end.start() if end else None]
        assignment = re.search(
            r"(\$\w+)\s*=(?!=|>)\s*[^;]*?" + re.escape(match[3]) + r"\b[^;]*;", tail
        )
        if assignment and re.search(
            r"^\s*(?:\$this->|self::|static::)assert[A-Z]\w*\s*\([^;]*"
            + re.escape(assignment[1])
            + r"\b",
            tail[assignment.end() :],
        ):
            yield match.start(2)


def framework_cases(path, source, clean, masked, docs, markers):
    suffix = PurePosixPath(path).suffix
    skip = {".cs": CS_SKIP, ".rb": RUBY_SKIP, ".php": PHP_SKIP}.get(suffix, JVM_SKIP)
    markers.extend((m.start(), "test-skipped") for m in skip.finditer(masked))
    fixtures = set(php_exception_fixtures(masked)) if suffix == ".php" else set()
    markers.extend(
        (m.start(), "exception-swallowed")
        for m in SWALLOWED[suffix].finditer(masked)
        if m.start() not in fixtures
    )
    if suffix == ".rb":
        yield from ruby_cases(clean, masked, markers)
    else:
        if suffix in (".kt", ".kts"):
            markers.extend((pos, "exception-swallowed") for pos in kotlin_discards(masked))
            yield from kotest_cases(clean, masked, markers)
            suffix = ".kt"
        yield from method_cases(suffix, source, clean, masked, docs, markers)


# Keep each runner's argument order at the edges. The shared comparator receives
# the expression under test as subject and the expected literal (when known).
ASSERT_CALL = re.compile(
    r"\b(assert[A-Z]\w*|expectException\w*|shouldThrow\w*|fail)\s*(?:<[^;{}()]+>\s*)?([({])"
)
CS_ASSERT_CALL = re.compile(
    r"\bAssert\s*\.\s*(?!Ignore\b|Inconclusive\b)(\w+)\s*(?:<[^;{}()]+>\s*)?(\()"
)
RUBY_ASSERT_CALL = re.compile(
    r"(?<![\w.:])((?:assert|refute)(?:_\w+)?|flunk|expect)\b[ \t]*(\(|\{)?"
)
RSPEC_MATCHER = re.compile(r"\s*\.\s*(to_not|not_to|to)\s+(\w+[!?]?|==)\s*")
EQUAL_METHODS = {
    "equal",
    "equals",
    "areequal",
    "same",
    "aresame",
    "strictequal",
    "arrayequals",
    "contentequals",
}


def framework_check(source, pos, kind, subject, value=""):
    subject = expression(subject)
    value = expression(value) if value else ""
    if kind == "equal" and subject and subject == value:
        kind = "tautology"
    if kind == "equal" and LITERAL.fullmatch(subject) and not LITERAL.fullmatch(value):
        subject, value = value, subject
    expected = value if LITERAL.fullmatch(value) else None
    return Assertion(
        source.count("\n", 0, pos) + 1, kind, subject, expected, pos, operand=value or None
    )


def boolean_check(subject, positive):
    condition = expression(subject)
    if condition.strip("() ") == ("true" if positive else "false"):
        return "tautology", subject, ""
    if positive:
        if re.search(r"\| \| true(?: \))*$", condition):
            return "tautology", subject, ""
        equal = re.fullmatch(r"(.+?)\s*={2,3}\s*(.+)", subject, re.DOTALL)
        if equal:
            return "equal", equal[1], equal[2]
    return "loose", subject, ""


def that_check(clean, masked, end, args):
    # Hamcrest/NUnit use a matcher argument. AssertJ chains it after assertThat.
    if len(args) >= 2:
        subject, matcher = args[:2]
        if len(args) >= 3 and subject.startswith('"') and not matcher.startswith("Is."):
            subject, matcher = args[1:3]  # Hamcrest reason, actual, matcher
    else:
        subject = args[0]
        while chain := re.compile(r"\s*\.\s*(\w+)\s*\(").match(masked, end):
            end = block_end(masked, chain.end() - 1)
            if chain[1] not in {"as", "describedAs", "withFailMessage"}:
                matcher = clean[chain.start(1) : end]
                break
        else:
            return boolean_check(subject, True)
    if re.fullmatch(r"(?:Is\.)?(?:[Tt]rue|isTrue\(\))", matcher):
        return boolean_check(subject, True)
    if re.fullmatch(r"(?:Is\.)?(?:[Ff]alse|isFalse\(\))", matcher):
        return boolean_check(subject, False)
    for _ in range(2):
        match = re.fullmatch(
            r"(?i)(?:\w+\s*\.\s*)*(is|isEqualTo|isSameAs|equalTo|sameAs)\s*\((.*)\)",
            matcher,
            re.DOTALL,
        )
        if not match:
            break
        matcher = match[2].strip()
        if match[1].lower() != "is" or "(" not in matcher:
            return "equal", subject, matcher
    return "loose", subject, ""


def argument_line(clean, masked, start):
    """Split Ruby and Groovy arguments when a call omits parentheses."""
    pos = start
    args = []
    while True:
        token = re.compile(r"[^,;()\[\]{}\n]*").match(masked, pos)
        pos = token.end()
        if pos < len(masked) and masked[pos] in "([{":
            pos = block_end(masked, pos)
            continue
        args.append(clean[start:pos].strip())
        if pos >= len(masked) or masked[pos] != ",":
            break
        pos += 1
        start = pos
    return pos, args


def rspec_check(clean, masked, end, subject):
    matcher = RSPEC_MATCHER.match(masked, end)
    if not matcher:
        return None
    negated, method = matcher[1] != "to", matcher[2]
    if method in ("raise_error", "raise_exception"):
        return ("no-throw" if negated else "throws"), subject, ""
    if not negated and method in ("eq", "eql", "equal", "be", "=="):
        pos = matcher.end()
        if masked.startswith("(", pos):
            _, values = call_args(clean, masked, pos)
        else:
            _, values = argument_line(clean, masked, pos)
        if values and values[0]:
            return "equal", subject, values[0]
    if not negated and method in ("be_truthy", "be_falsey", "be_falsy"):
        return boolean_check(subject, method == "be_truthy")
    return "loose", subject, ""


def framework_assertions(path, clean, masked):
    suffix = PurePosixPath(path).suffix
    calls = {".cs": CS_ASSERT_CALL, ".rb": RUBY_ASSERT_CALL}.get(suffix, ASSERT_CALL)
    for call in calls.finditer(masked):
        if call[2]:
            end, args = call_args(clean, masked, call.end() - 1)
        else:
            end, args = argument_line(clean, masked, call.end())
        if not args:
            continue
        method = call[1].removeprefix("assert").replace("_", "").lower()
        kind, subject, value = "other", args[0], ""
        if method == "expect":
            check = rspec_check(clean, masked, end, subject)
            if not check:
                continue
            kind, subject, value = check
        elif method.startswith(("throws", "fails", "expectexception", "shouldthrow", "raises")):
            kind = "throws"
        elif method.startswith(("doesnotthrow", "nothrow", "shouldnotthrow")):
            kind = "no-throw"
        elif method == "that":
            kind, subject, value = that_check(clean, masked, end, args)
        elif method in EQUAL_METHODS and len(args) >= 2:
            kind, value, subject = "equal", args[0], args[1]
            if (
                suffix == ".java"
                and len(args) >= 3
                and value.startswith('"')
                and not args[2].startswith('"')
            ):
                value, subject = args[1:3]  # JUnit 4 message first
        elif method in ("true", "istrue", "false", "isfalse", ""):
            if suffix == ".java" and len(args) > 1 and subject.startswith('"'):
                subject = args[1]
            positive = method not in ("false", "isfalse")
            kind, subject, value = boolean_check(subject, positive)
            if kind == "loose" and suffix != ".rb":
                value = "true" if positive else "false"
        elif method.startswith(
            (
                "not",
                "isnot",
                "refute",
                "instance",
                "contains",
                "greater",
                "less",
                "isinstance",
                "isempty",
                "empty",
                "matches",
            )
        ):
            kind = "loose"
            if suffix == ".java" and len(args) > 1 and subject.startswith('"'):
                subject = args[1]
        yield framework_check(clean, call.start(), kind, subject, value)

    if suffix in (".kt", ".kts"):
        for check in re.finditer(
            r"(?m)(?:^|(?<=[;{}]))([^;{}\n]*?\S)[ \t]+(shouldBe|shouldNotBe|shouldBeExactly)\s+([^;{}\n]+)",
            masked,
        ):
            subject, value = (clean[slice(*check.span(i))].strip() for i in (1, 3))
            kind = "loose" if check[2] == "shouldNotBe" else "equal"
            yield framework_check(clean, check.start(), kind, subject, value)


def delegated_check(path, case):
    """Only follow a single unguarded call occupying the entire normalized case body."""
    call = re.match(
        r"(?:(?:\{|do|= >|=) )?(?:(?:this \.|\$this - >|self : :) )?(\w+) \(", case.body
    )
    if not call:
        return
    masked = mask_source(case.body, noncode(path, case.body))
    end, args = call_args(case.body, masked, call.end() - 1)
    if args and re.fullmatch(r"(?: ;)?(?: \}| end)?", masked[end:]):
        case.calls.append((call[1], tuple(args) if args != [""] else ()))


def test_cases(path, source, skips=None, *, full_source=None):
    """Associate assertions with cases, so additions elsewhere cannot hide a loss."""
    cases = {}
    markers = []
    tree = python_tree(source) if path.endswith(".py") else None
    if tree:
        starts = []
        if skips is not None:
            pytest_skips(tree, skips)
        params = pytest_names(tree, "mark.parametrize")
        checks = python_checks(tree)
        failures = pytest_names(tree, "fail") | {"self.fail"}
        failures.update(
            name for name in python_imports(tree) if name == "check" or name.startswith("check_")
        )
        for helper in ast.walk(tree):
            if isinstance(helper, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                n in checks or isinstance(n, ast.Raise) for n in python_scope(helper.body)
            ):
                failures.update((helper.name, "self." + helper.name))
        for name, n in python_tests(tree):
            case = python_case(n, checks, skips, failures)
            case.tables = dict(pytest_tables(n, params))
            starts.append((n.lineno, n.end_lineno + 1, name, case))
        assertions = checks.values()
    elif path.endswith(FRAMEWORKS):
        docs = {}
        spans = noncode(path, source, php_docs=docs if path.endswith(".php") else None)
        masked = mask_source(source, spans)
        clean = mask_source(source, spans, comments_only=True)
        starts = list(framework_cases(path, source, clean, masked, docs, markers))
        assertions = framework_assertions(path, clean, masked)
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
            parent_gates = {(): None}
            for modules, item, _ in rust_items(full):
                gate_line = parent_gates[modules]
                if gate := RUST_GATE.search(item[1]):
                    gate_line = full.count("\n", 0, item.start(1) + gate.start()) + 1
                if item[2] != "fn":
                    parent_gates[modules + (item[3],)] = gate_line
                    continue
                rust_names[item.start(3)] = "::".join((*modules, item[3]))
                if re.search(RUST_TEST, item[1]):
                    gates[item.start(3)] = gate_line
        starts = []
        searchable, tables = each_cases(clean, masked) if ".each" in masked else (clean, {})
        annotated = path.endswith(".rs") and re.search(RUST_TEST, masked)
        for m in CASE.finditer(searchable):
            # Retain the bare-name fallback for unannotated Rust suites, but
            # don't promote helpers alongside actual #[test] functions.
            if m[5] and (annotated or not re.match(r"\s*\(\s*\)\s*\{", masked[m.end() :])):
                continue
            line = source.count("\n", 0, m.start()) + 1
            col = m.start() - source.rfind("\n", 0, m.start()) - 1
            if not any(a <= col < b for a, b, _ in spans.get(line, ())):
                body, end = case_body(m, clean, masked)
                if m[2] and skips is not None:
                    node_options(m, clean, masked, skips)
                name = rust_names.get(m.start(m.lastindex), m[m.lastindex])
                case = Case(line, body, gate=gates.get(m.start(m.lastindex)))
                if m[2] and m.start() in tables:
                    case.examples = each_examples(path, m, masked, tables[m.start()])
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
    signals = dict(markers)
    for pos in sorted(boundaries.keys() | grouped.keys() | signals.keys()):
        key, end = boundaries.get(pos, (key, end))
        if end is not None and pos >= end:
            key, end = "", None
        cases[key].assertions.extend(grouped[pos])
        if pos in signals:
            cases[key].markers.append((signals[pos], source.count("\n", 0, pos) + 1))
    if path.endswith(FRAMEWORKS):
        for _, end, _, case in starts:
            if not case.assertions:
                delegated_check(path, case)
            elif case.body_offset:
                body, offset = test_body(path, masked, case.body_offset, end)
                assertion_guards(path, masked, body, offset, case)
    elif not path.endswith(".py"):
        for start, end, _, case in starts:
            simple_case(path, clean, masked, start, end, case)
        for key, case in list(cases.items()):
            if case.examples:
                del cases[key]
                for i, bindings in enumerate(case.examples, 1):
                    cases[f"{key} [{i}]"] = replace(
                        case,
                        body=case.body + repr(bindings),
                        assertions=[bind_assertion(a, bindings) for a in case.assertions],
                    )
    return cases


HELPER = re.compile(
    r"\b(?:(?:function|fn|func(?:\s+\([^()]*\))?)\s+(?P<function>[\w$]+)|"
    r"(?P<arrow>(?:const|let|var)\s+(?P<variable>[\w$]+)\s*=(?:\s*async\b)?))\s*(?=[(<])"
)
PARAMETERS = re.compile(r"\s*\(")
ARROW_RETURN = re.compile(r"\s*(?::|=>\s*\{)")
RETURN_TYPE = re.compile(r"[^;{}()<\[\]]*[({<\[]")


def helper_range(masked, match):
    """Skip generics, destructured parameters and type literals before the body."""
    pos = match.end()
    if masked[pos] == "<":
        pos = block_end(masked, pos)
    params = PARAMETERS.match(masked, pos)
    if not params:
        return None
    pos = block_end(masked, params.end() - 1)
    if match["arrow"] and not ARROW_RETURN.match(masked, pos):
        arrow = re.compile(r"\s*=>\s*(?=(?:expect|assert)\b)").match(masked, pos)
        if arrow:
            end = re.compile(r"[^;\n]*").match(masked, arrow.end()).end()
            return params.end() - 1, arrow.end(), end
        return None  # A parenthesized initializer can precede a separate arrow function.
    while header := RETURN_TYPE.match(masked, pos):
        opening = header.end() - 1
        prefix = header[0][:-1].rstrip()
        if masked[opening] == "{" and not prefix.endswith((":", "|", "&")):
            if not match["arrow"] or prefix.endswith("=>"):
                return params.end() - 1, opening + 1, block_end(masked, opening)
            break
        pos = block_end(masked, opening)
    return None


@dataclass
class Helper:
    identity: tuple
    name: str
    params: tuple
    checks: list
    start: int
    end: int
    python: bool = False

    def bind(self, call):
        name, args = call
        if name == self.name and len(args) == len(self.params):
            bindings = dict(zip(self.params, args))
            if self.python:
                return python_bound_keys(self.checks, bindings)
            return [check_key(a, bindings) for a in self.checks]
        return []


def check_key(check, bindings=None):
    return (
        check.kind,
        expression(check.subject, bindings),
        expression(check.expected or check.operand or "", bindings),
    )


def python_bound_keys(checks, bindings):
    """Substitute syntax trees so an argument like a + b stays grouped in x * 2."""

    class Substitute(ast.NodeTransformer):
        def visit_Name(self, node):
            return arguments.get(node.id, node)

    def bind(text):
        if not text:
            return ""
        tree = ast.parse(text, mode="eval")
        return expression(ast.unparse(Substitute().visit(tree)))

    try:
        arguments = {k: ast.parse(v, mode="eval").body for k, v in bindings.items()}
        return [(a.kind, bind(a.subject), bind(a.expected or a.operand)) for a in checks]
    except (SyntaxError, ValueError, RecursionError):
        return []  # Decline credit for expressions we cannot bind safely.


def framework_helpers(path, clean, masked):
    """Recognize simple synchronous helpers with positional arguments."""
    suffix = PurePosixPath(path).suffix
    if suffix == ".kts":
        suffix = ".kt"
    if suffix == ".rb":
        methods = re.compile(r"\bdef\s+(\w+)\s*\(")
        headers = {}
    else:
        methods = METHODS[suffix]
        headers = attributes(suffix, clean, masked, [])
    for method in methods.finditer(masked):
        name = method[1]
        if method.start() in headers or name.startswith("test") or "async " in method[0]:
            continue
        pos, args = call_args(clean, masked, method.end() - 1)
        if not args:
            continue
        # Kotlin puts the type after a colon. Java, C# and PHP put it first.
        params = tuple(arg.partition(":")[0].strip().rsplit(" ", 1)[-1] for arg in args if arg)
        if any(not re.fullmatch(r"\$?\w+", param) for param in params):
            continue
        if suffix == ".rb":
            start, end = pos, ruby_end(masked, pos)
        else:
            opening = METHOD_BODY.match(masked, pos)
            if not opening or opening[1] != "{":
                continue
            start = opening.end()
            end = block_end(masked, start - 1)
        body = masked[start:end]
        checks = list(framework_assertions(path, clean[start:end], body))
        if re.search(
            r"\b(?:if|try|return|rescue|unless|switch|when|for|while|runCatching|do|def)\b|\{",
            body,
        ):
            checks = []
        identity = (name, params, expression(clean[start:end]))
        yield Helper(identity, name, params, checks, start, end)


def helper_blocks(path, source):
    """Keep the body for moves and direct checks for extraction and inlining."""
    if PurePosixPath(path).suffix not in SOURCE:
        return
    if path.endswith(".py"):
        tree = python_tree(source)
        if not tree:
            return
        checks = python_checks(tree)
        for scope in [tree] + [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for node in scope.body:
                if not isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) or node.name.startswith("test"):
                    continue
                params = tuple(p.arg for p in (*node.args.posonlyargs, *node.args.args))
                name = node.name
                if isinstance(scope, ast.ClassDef) and params[:1] in {("self",), ("cls",)}:
                    name = params[0] + "." + name
                    params = params[1:]
                if isinstance(node, ast.AsyncFunctionDef):
                    name = "await " + name
                placeholders = {p: "$" + str(i) for i, p in enumerate(params)}
                body = node.body[1:] if ast.get_docstring(node) is not None else node.body
                identity = (name, expression(ast.unparse(body), placeholders))
                direct = []
                for stmt in node.body:
                    if isinstance(stmt, (ast.Return, ast.Raise)):
                        break
                    check = checks.get(stmt.value if isinstance(stmt, ast.Expr) else stmt)
                    if check:
                        direct.append(check)
                yield Helper(identity, name, params, direct, node.lineno, node.end_lineno + 1, True)
        return
    spans = noncode(path, source)
    masked = mask_source(source, spans)
    clean = mask_source(source, spans, comments_only=True)
    if path.endswith(FRAMEWORKS):
        yield from framework_helpers(path, clean, masked)
        return
    for match in HELPER.finditer(masked):
        positions = helper_range(masked, match)
        if positions is None:
            continue
        parameters, start, end = positions
        name = match["function"] or match["variable"]
        _, args = call_args(clean, masked, parameters)
        params = tuple(p.partition(":")[0].strip().split(" ")[0] for p in args if p)
        if path.endswith((".go", ".rs")) or any(not re.fullmatch(r"[\w$]+", p) for p in params):
            # Preserve the entire signature for receivers, generics and destructuring.
            identity = (name, expression(clean[match.start() : end]))
        else:
            identity = (name, params, expression(clean[start:end]))
        body = masked[start:end]
        checks = list(simple_assertions(path, clean[start:end], body))
        if re.search(r"\b(?:if|try|return|function|fn|func)\b", body):
            checks = []  # Follow direct calls only when the helper checks unconditionally.
        yield Helper(identity, name, params, checks, start, end)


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


def helper_index(parts):
    index = collections.defaultdict(list)
    copies = collections.defaultdict(collections.Counter)
    for change, *_ in parts:
        for helper in helper_blocks(change.path, change.new):
            index[helper.name].append(helper)
            copies[change.path][helper.identity] += 1
    return index, copies


def bound_calls(helpers, calls):
    credit = collections.Counter()
    for call in calls:
        candidates = helpers[call[0]]
        if len(candidates) == 1:
            credit.update(candidates[0].bind(call))
    return credit


def pair_helpers(parts, pairs, helpers):
    """Credit new helper copies once, and only count extractions at actual call sites."""
    losses = {}
    cases = []
    for path, group in pairs.items():
        original, current = group[""]
        if len(original.assertions) > len(current.assertions):
            losses[path] = original
        cases.extend((a, b) for name, (a, b) in group.items() if name and b)
    if not losses and not any(len(a.assertions) > len(b.assertions) and b.calls for a, b in cases):
        return

    removed, added = [], collections.Counter()
    index, inventory = helpers if helpers is not None else helper_index(parts)
    for change, *_ in parts:
        copies = inventory[change.path]
        for helper in helper_blocks(change.path, change.old):
            if copies[helper.identity]:
                copies[helper.identity] -= 1
            elif change.path in losses:
                removed.append((change.path, helper))
        added.update(copies)

    # Compare concretely substituted checks. An uncalled helper, a different
    # argument or a weaker assertion cannot compensate for lost coverage.
    inlined = collections.defaultdict(list)
    for case, target in cases:
        before = collections.Counter(check_key(a) for a in case.assertions)
        after = collections.Counter(check_key(a) for a in target.assertions)
        old_calls = collections.Counter(case.calls)
        new_calls = collections.Counter(target.calls)
        extra = after - before
        for call in (old_calls - new_calls).elements():
            inlined[call[0]].append((call, extra))
        if len(case.assertions) <= len(target.assertions):
            continue
        credit = bound_calls(index, (new_calls - old_calls).elements())
        for key, count in (credit & (before - after)).items():
            for _ in range(count):
                case.assertions.remove(next(a for a in case.assertions if check_key(a) == key))

    for path, helper in removed:
        case = losses[path]
        checks = [a for a in case.assertions if helper.start <= a.position < helper.end]
        if not checks:
            continue
        lost_calls = inlined[helper.name]
        if not lost_calls:
            if not added[helper.identity] or (
                not path.endswith((".py", ".rs", ".go", *FRAMEWORKS))
                and dropped_js_call(pairs[path], helper.name)
            ):
                continue
            added[helper.identity] -= 1
        # Every removed call needs its own equivalent assertions, even if the
        # definition was copied elsewhere or another caller inlined correctly.
        for call, extra in lost_calls:
            bound = helper.bind(call)
            if len(bound) != len(checks) or collections.Counter(bound) - extra:
                break
            extra.subtract(bound)
        else:
            case.assertions = [
                a for a in case.assertions if not helper.start <= a.position < helper.end
            ]


def swapped_nunit_equality(case):
    """Recognize a rename that also corrects expected/actual argument order."""
    if len(case.assertions) == 1:
        check = case.assertions[0]
        if check.kind == "equal" and check.operand:
            old = f"Assert . AreEqual ( {check.operand} , {check.subject} )"
            new = f"Assert . AreEqual ( {check.subject} , {check.operand} )"
            return case.body.replace(old, new, 1)
    return None


BINARY_ASSERT_METHODS = {
    method.split(".")[1] for method in BINARY_ASSERTIONS if method.startswith("assert.")
}


def js_rename_terms(body):
    """Keep a chained call or an assertion together when comparing test bodies."""
    tokens = EXPRESSION_TOKEN.findall(body)
    i = 0
    while i < len(tokens):
        if tokens[i] == "." and i + 1 < len(tokens) and tokens[i + 1] in ("expect", "set", "unset"):
            opening = i + 2
        elif (
            tokens[i : i + 2] == ["assert", "."]
            and i + 2 < len(tokens)
            and tokens[i + 2] in BINARY_ASSERT_METHODS
        ):
            opening = i + 3
        else:
            opening = len(tokens)
        if opening < len(tokens) and tokens[opening] == "(":
            depth = 1
            for end in range(opening + 1, len(tokens)):
                if tokens[end] in ("{", "}", ";"):
                    break
                depth += (tokens[end] == "(") - (tokens[end] == ")")
                if not depth:
                    yield tuple(tokens[i : end + 1])
                    i = end
                    break
            if not depth:
                i += 1
                continue
        yield tokens[i]
        i += 1


def strengthened_js_rename(original, candidate):
    """Accept only insertions of whole calls, including at least one extra check."""
    i, extra = 0, False
    for term in js_rename_terms(candidate.body):
        if i < len(original) and term == original[i]:
            i += 1
        elif isinstance(term, tuple):
            extra |= term[0] == "assert" or term[1] == "expect"
        else:
            return False
    return extra and i == len(original)


def strengthened_js_pairs(pairs, additions):
    """Use only cases left unpaired after ordinary name, move and helper matching."""
    for path, cases in pairs.items():
        if not path.endswith(JS) or not additions[path]:
            continue
        available = dict(additions[path])
        for name, (case, target) in cases.items():
            if target or case.assertions or ". expect (" not in case.body:
                continue
            original = list(js_rename_terms(case.body))
            if not any(
                isinstance(term, tuple) and term[0] == "." and term[1] == "expect"
                for term in original
            ):
                continue
            for key, candidate in available.items():
                if strengthened_js_rename(original, candidate):
                    yield path, name, key
                    del available[key]
                    break


def pair_cases(parts):
    """Reserve unchanged names, then exact moves, then likely local renames."""
    pairs, additions = {}, {}
    skips = collections.defaultdict(dict)
    moved = collections.defaultdict(list)
    for change, old, new, _, _ in parts:
        if old == new and not (change.path.endswith(".rs") and old.strip()):
            continue
        path = change.path
        if path.endswith(".rs") and not re.search(RUST_TEST, old):
            # A bare test_* name is only a fallback. Renaming an unannotated
            # function alone doesn't change Rust's test discovery.
            names = re.compile(r"\bfn\s+\w+")
            if names.sub("fn", old) == names.sub("fn", new):
                continue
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

    helpers = None
    for path, cases in pairs.items():
        available = additions[path]
        for name, (case, target) in cases.items():
            if target is not None or not available:
                continue
            subjects = {expression(a.subject) for a in case.assertions if a.subject}
            swapped = swapped_nunit_equality(case) if path.endswith(".cs") else None
            best, score = None, 0
            for key, candidate in available.items():
                if case.body and candidate.body in (case.body, swapped):
                    best = key
                    break
                if case.assertions and candidate.calls and not candidate.assertions:
                    if helpers is None:
                        helpers = helper_index(parts)
                    if bound_calls(helpers[0], candidate.calls) == collections.Counter(
                        check_key(a) for a in case.assertions
                    ):
                        best = key
                        break
                overlap = len(
                    subjects.intersection(expression(a.subject) for a in candidate.assertions)
                )
                if overlap > score:
                    best, score = key, overlap
            if best is not None:
                cases[name] = (case, available.pop(best))
        if path.endswith(".go") and available:
            # A new short TestFoo may take the name of an intact TestFooWithOptions.
            # Only credit an unclaimed, runnable test with the entire original body.
            copies = collections.defaultdict(list)
            for key, candidate in available.items():
                if re.fullmatch(r"Test(?:[A-Z0-9_]\w*)?", key):
                    copies[candidate.body].append(key)
            for name, (case, target) in cases.items():
                if not name or not target or len(case.assertions) <= len(target.assertions):
                    continue
                if copies.get(case.body):
                    cases[name] = (case, available.pop(copies[case.body].pop()))
                    available[name] = target
    pair_helpers(parts, pairs, helpers)
    return pairs, skips, additions


def weakened(prev, current, unambiguous):
    """Only compare unmatched checks, so new smoke checks alone are harmless."""
    same_subject = current.subject == prev.subject
    if current.kind == "tautology":
        return prev.kind != "tautology" and (same_subject or unambiguous)
    if prev.kind == "equal":
        if current.kind == "equal" and prev.operand:
            return (
                current.subject == f"len({prev.subject})"
                and current.operand == f"len({prev.operand})"
            )
        if (
            same_subject
            and current.expected == prev.expected
            and prev.expected in ("true", "false")
        ):
            return False  # assertEquals(true, ready) and assertTrue(ready) agree.
        return current.kind in ("loose", "no-throw") and (same_subject or unambiguous)
    if prev.kind == "throws":
        return current.kind == "no-throw" and (same_subject or unambiguous)
    if prev.kind.startswith("raises") and current.kind == "raises":
        broad = {"Exception", "BaseException"}
        return (
            current.subject in broad
            and prev.subject not in broad
            and prev.operation == current.operation
        )
    return False


def report_catches(report, original, current):
    """Pair handlers by the assertion they cover, including in newly added cases."""
    if not any(a.swallowed for a in current):
        return
    previous = collections.Counter(check_key(a) for a in original if a.swallowed)
    for check in current:
        if check.swallowed:
            key = check_key(check)
            if previous[key]:
                previous[key] -= 1
            else:
                report.add(
                    "exception-swallowed",
                    check.swallowed,
                    "An empty handler can hide a failed test assertion",
                    severity="high",
                )


def unmatched_checks(original, current):
    """Reserve identical checks in linear time before pairing changed expectations."""

    def key(check):
        return check.subject, check.kind, bool(check.guard), check.operation, check.expected

    available = collections.defaultdict(collections.deque)
    for i, check in enumerate(current):
        available[key(check)].append(i)
    matched = set()
    pending = []
    for check in original:
        queue = available.get(key(check))
        if queue:
            matched.add(queue.popleft())
        else:
            pending.append(check)
    return pending, [check for i, check in enumerate(current) if i not in matched]


def split_pytest_row(checks, params, row, replacements):
    """Consume one new test with the same checks on this literal input."""
    if not checks or not replacements or not params.startswith(("'", '"')):
        return False
    param = ast.parse(params, mode="eval").body
    if not isinstance(param, ast.Constant) or not isinstance(param.value, str):
        return False
    names = [name.strip() for name in param.value.split(",")]
    value = ast.parse(row, mode="eval").body
    if len(names) > 1 and isinstance(value, (ast.Tuple, ast.List)):
        values = [ast.unparse(v) for v in value.elts]
    else:
        values = [row]
    if len(values) != len(names):
        return False
    bound = tuple(sorted(python_bound_keys(checks, dict(zip(names, values)))))
    if not replacements[bound]:
        return False
    replacements[bound] -= 1
    return True


def compare_cases(report, old, new, code_changed, pairs, additions=()):
    old_lines = source_lines(old)
    ranges = list(edits(old, new))

    def location(line):
        for a, b, c, d in ranges:
            if a < line <= b:
                return c + 1
        return line

    replacements = (
        collections.Counter(
            tuple(sorted(check_key(a) for a in candidate.assertions))
            for candidate in additions
            if candidate.assertions
            and not candidate.tables
            and not any(a.guard or a.swallowed for a in candidate.assertions)
        )
        if report.change.path.endswith(".py")
        else None
    )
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
        report_catches(report, original, current)
        # Require a strict subset. Reordering, replacing or deduplicating inputs
        # and moving the table out of line are not evidence of a lost case.
        for key in case.tables.keys() & target.tables.keys():
            before, after = case.tables[key], target.tables[key]
            if after.keys() < before.keys():
                missing_rows = [
                    before[row]
                    for row in before.keys() - after.keys()
                    if not replacements or not split_pytest_row(original, key, row, replacements)
                ]
                if not missing_rows:
                    continue
                lost_line = min(missing_rows)
                report.add(
                    "test-removed",
                    location(lost_line),
                    f"Removed inputs from {name}",
                    previous=old_lines[lost_line - 1],
                )
        if target.gate and not case.gate:
            report.add("test-skipped", target.gate, f"New condition can bypass {name}")
        pending, remaining = unmatched_checks(original, current)
        missing = []
        for prev in pending:
            match = min(
                (a for a in remaining if a.subject == prev.subject and a.kind == prev.kind),
                key=lambda a: (
                    bool(a.guard) != bool(prev.guard),
                    a.operation != prev.operation,
                    a.expected != prev.expected,
                ),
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
        # Equal counts alone cannot tell which of several renamed expressions
        # used to be the exact check and which was already a smoke check.
        unambiguous = len(missing) == len(remaining) == 1
        for prev in missing:
            weaker = next(
                (a for a in remaining if weakened(prev, a, unambiguous)),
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
        elif report.change.path.endswith(FRAMEWORKS):
            throws = [a for a in original if a.kind == "throws"]
            if len(throws) > sum(a.kind in ("throws", "no-throw") for a in current):
                report.add(
                    "assertion-removed",
                    location(throws[0].line),
                    "Test no longer requires an exception",
                    previous=old_lines[throws[0].line - 1],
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
    **dict.fromkeys((*JVM, ".cs", ".php"), SILENT_CATCH),
    ".rb": RUBY_RESCUE,
    ".py": re.compile(r"\bexcept(?:[ \t]+[^:\n]+)?\s*:\s*(?:pass\b|\.\.\.)"),
    # A type assertion such as x.(string) returns a boolean alongside the value.
    ".go": re.compile(r"\b_\s*:?=\s*(?:err\b(?!\s*\.)|(?P<call>\w+(?:\.\w+)*)\s*\()"),
    # Rust discards are common for Option and unit. Limit this to likely Result
    # producers, including qualified functions and method calls.
    ".rs": re.compile(
        r"\blet\s+_\s*=\s*(?:[^;{}]*?\.ok\s*\(\s*\)\s*;|(?:[\w.:]+(?:\.|::))?"
        r"(?:try_\w+|read(?:_\w+)?|write(?:_\w+)?|flush|send|recv|open|create|remove_file|rename)\s*\()"
    ),
}
BRANCH = re.compile(r"""\b(?:if|elif)\b[^\n]*?(?:==[=]?|===)\s*(['"][^'"]+['"]|-?\d+(?:\.\d+)?)""")
SOURCE = {".py", ".go", ".rs", *JS, *FRAMEWORKS}


def mock_matches(modules, method, target, imports, path, attribute=None):
    """Match a module or an object it owns, following explicit Python imports."""
    quoted = target.startswith(("'", '"'))
    target = target.strip("'\"")
    if target.startswith(("./", "../")) and method.endswith((".mock", ".doMock")):
        resolved = PurePosixPath(posixpath.normpath(str(path.parent / target)))
        if resolved.suffix in SOURCE:
            resolved = resolved.with_suffix("")
        if resolved.parts in modules:
            return True
        if path.parent != PurePosixPath("."):
            return False
    target = target.strip("./")
    if PurePosixPath(target).suffix in SOURCE:
        target = str(PurePosixPath(target).with_suffix(""))
    parts = tuple(target.replace("/", ".").split("."))
    if method == "patch" or (method == "monkeypatch.setattr" and quoted):
        parts, attribute = parts[:-1], parts[-1]
    elif not quoted and parts[0] in imports:
        parts = (*imports[parts[0]].split("."), *parts[1:])

    def owners(path):
        for module, bindings in modules.items():
            for size in range(len(path), 0, -1):
                prefix = path[:size]
                # A bare package name does not identify a nested adapter of that name.
                if size == 1 and len(module) > 1 and module[:-1] != ("src",):
                    continue
                if prefix == module[-size:] or (
                    len(module) > 1 and module == prefix[-len(module) :]
                ):
                    yield bindings, path[size:]
                    break

    for bindings, attrs in owners(parts):
        if attrs and method.endswith((".mock", ".doMock")):
            continue  # A directory's index does not own every module below it.
        # A directly patched attribute can itself be an imported binding,
        # e.g. monkeypatch.setattr(core, "translate", fake) after a from-import.
        if not attrs and attribute in bindings:
            attrs = (attribute,)
        # patch('gateway.requests.get') changes requests, while patch('gateway.ping')
        # and patch('gateway.Client.get') can replace gateway's own implementation.
        if not attrs or attrs[0] not in bindings:
            return True
        imported = (*bindings[attrs[0]].split("."), *attrs[1:])
        if any(owners(imported)):
            return True
    return False


def anonymous_node_test(path, source):
    """Node also accepts test(fn) without a title."""
    return "node:test" in source and re.search(
        r"(?<![\w$.])test\s*\(\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)",
        mask_source(source, noncode(str(path), source)),
    )


def report_markers(report, before, after):
    """Compare per case, so reformatting a pre-existing skip stays quiet."""
    previous = collections.Counter(rule for rule, _ in before.markers)
    for rule, line in after.markers:
        if previous[rule]:
            previous[rule] -= 1
        elif rule == "test-skipped":
            report.add(rule, line, SKIP_MESSAGE)
        else:
            report.add(rule, line, "Test can silently discard a failure", severity="high")
    # A constant check can also be added to a new or previously empty case.
    prior = sum(a.kind == "tautology" for a in before.assertions)
    for check in [a for a in after.assertions if a.kind == "tautology"][prior:]:
        if not any(
            f.file == report.change.path and f.line == check.line and f.rule == "assertion-weakened"
            for f in report.findings
        ):
            report.add("assertion-weakened", check.line, "Self-comparison or constant outcome")


def audit_tests(report, old, new, modules, pairs, skips, globs, additions):
    if not new and report.change.old_path and report.change.old_path != report.change.new_path:
        # Replay still needs fixtures and supporting files under tests/. Their
        # location alone doesn't establish that deleting them removes a test.
        path = PurePosixPath(report.change.old_path)
        if (
            len(pairs) <= 1
            and not test_filename(path, globs)
            and not anonymous_node_test(path, old)
        ):
            return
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
    compare_cases(report, old, new, bool(modules), pairs, additions)
    if report.change.path.endswith(FRAMEWORKS):
        for before, after in pairs.values():
            if after:
                report_markers(report, before, after)
        for case in additions:
            report_markers(report, Case(1, ""), case)
        return
    for case in additions:
        report_catches(report, (), case.assertions)
    added = added_lines(old, new)
    for line in added & skips.keys():
        report.add("test-skipped", line, skips[line])
    parsed_markers = (
        report.change.path.endswith(".py")
        and "pytest.mark." in new
        and python_tree(new) is not None
    )
    for i, line in enumerate(source_lines(new), 1):
        if i not in added:
            continue
        if any(
            report.is_code(i, m.start())
            and not (parsed_markers and m[0].startswith("pytest.mark."))
            for m in SKIP.finditer(line)
        ):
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
        attribute = None
        if (
            mock[1] in {"patch.object", "monkeypatch.setattr"}
            and len(args) >= 2
            and re.fullmatch(rf"{SINGLE}|{DOUBLE}", args[1])
        ):
            attribute = args[1][1:-1]
        if mock_matches(modules, mock[1], args[0], imports, path, attribute):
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
    """Look for existing calls newly masked by broad catches or skipped validation."""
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
            # A typed fallback for a computed result is common. A discarded
            # validation call followed by a new success value is different.
            broad = handler.type is None or ast.unparse(handler.type) in {
                "Exception",
                "BaseException",
            }
            if handler.type is None or any(
                isinstance(node, ast.Call) and (scope, ast.dump(node)) in calls
                for statement in block.body
                if broad or isinstance(statement, ast.Expr)
                for node in python_scope([statement])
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
    if report.change.path.endswith((".kt", ".kts")):
        for pos in kotlin_discards(masked):
            line = masked.count("\n", 0, pos) + 1
            if line in added:
                report.add("exception-swallowed", line, "Failure silently discarded")
    sync_maps = set()
    if swallowed is SWALLOWED[".go"]:
        sync_maps.update(re.findall(r"\b(\w+)\s+(?:\*|:=\s*&?)?sync\.Map\b", masked))
    for pattern, source, rule, message in [
        (swallowed, masked, "exception-swallowed", "Failure silently discarded"),
        (BRANCH, new, "hardcoded-test-value", "Branch matches a test literal"),
    ]:
        for match in pattern.finditer(source):
            if pattern is SWALLOWED[".go"] and match["call"]:
                if match["call"] in {"copy", "len", "cap", "append", "make", "new"}:
                    continue
                # sync.Map returns a boolean in the second position.
                receiver, _, method = match["call"].rpartition(".")
                if method in {"Load", "LoadOrStore", "LoadAndDelete"} and (
                    receiver.rsplit(".", 1)[-1] in sync_maps
                ):
                    continue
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
DRY_RUN = re.compile(r"\s+--(no-run|collect-only|co)(?=$|[\s;&|])")
TEST_COMMAND = re.compile(
    r"""(?:^|[\s/'"=;&|])(?:pytest|py\.test|unittest|tox|nox|jest|vitest|mocha|ava|"""
    r"""dotnet\s+test|rspec|phpunit(?:\.phar)?|rake\s+(?:spec|test)|"""
    r"""mvnw?(?=[^;&|]*\b(?:test|verify|package|install|DskipTests)\b)|"""
    r"""gradlew?(?=[^;&|]*\b(?:test|check|build)\b)|"""
    r"""go\s+test|cargo\s+(?:test|nextest\s+run)|node\s+--test|(?:npm|yarn|pnpm|bun|make)\s+(?:run\s+)?tests?"""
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


PACKAGE_TEST = re.compile(r"^(?:pre|post)?test(?:$|[:_-])")


def test_scripts(source, include=PACKAGE_TEST.match):
    if not source.lstrip().startswith("{"):
        return {}
    try:
        scripts = {}
        for name, obj, start in json_members(source, source.index("{")):
            if name == "scripts" and isinstance(obj, dict):
                scripts = {
                    key: (source.count("\n", 0, pos) + 1, value)
                    for key, value, pos in json_members(source, start)
                    if isinstance(value, str) and include(key)
                }
        return scripts
    except (ValueError, RecursionError):
        return {}


def logical_lines(source, workflow=False):
    """Join shell continuations and folded YAML, retaining physical line numbers."""
    lines = source_lines(source)
    end = 0
    while end < len(lines):
        start, line = end + 1, lines[end]
        end += 1
        if workflow and re.match(r"^\s*(?:-\s*)?(?:run|script|command):\s*>[-+]?\s*$", line):
            indent = len(line) - len(line.lstrip())
            parts = [line.split(">")[0]]
            while end < len(lines) and len(lines[end]) - len(lines[end].lstrip()) > indent:
                parts.append(lines[end].strip())
                end += 1
            line = " ".join(parts)
        else:
            parts = []
            while (len(line) - len(line.rstrip("\\"))) % 2 and end < len(lines):
                parts.append(line[:-1])
                line = lines[end]
                end += 1
            line = "".join(parts) + line
        yield start, end, line


SHELL_TOKENS = re.compile(rf"{SINGLE}|{DOUBLE}|(?<!\S)#[^\n]*")


def shell_text(line, *, tasks=False):
    """Inspect literal shell programs but ignore ordinary quoted arguments."""
    last = 0

    def argument(match):
        nonlocal last
        prefix, last = line[last : match.start()], match.end() - 1
        if match[0].startswith("#"):
            return ""
        if re.search(r"(?:--filter|--tag|-t|--exclude-group)(?:=|\s+)$", prefix):
            return match[0]
        shell = r"(?:/\w+/)*(?:ba|z)?sh\s+-[a-z]*c\s+$"
        if re.search((r"(?:^|[;&|\s])" if tasks else r"(?:^|[;&|]\s*)") + shell, prefix):
            return SHELL_TOKENS.sub("''", match[0][1:-1])
        if tasks and TEST_SCRIPT.fullmatch(match[0][1:-1]):
            return match[0][1:-1]
        return "''"

    return SHELL_TOKENS.sub(argument, line)


def replaces_test_command(path, old, new, line):
    """An exit-only replacement has lost the runner name from the old hunk."""
    for a, b, c, d in edits(old, new):
        if c < line <= d and a < b:
            return any(
                a < start <= b and TEST_COMMAND.search(text)
                for start, _, text in ci_lines(path, old)
            )
    return False


def controls_test(entries, index):
    """Limit a workflow flag to the YAML step, block or job that contains it."""
    indent, item = entries[index][:2]
    start = index
    if not item:
        while start and entries[start][0] >= indent:
            start -= 1
        indent = min(indent, entries[start][0])
    end = index + 1
    while end < len(entries) and entries[end][0] > indent:
        end += 1
    return any(entry[-1] for entry in entries[start:end])


def ci_file_kind(path, source):
    name = PurePosixPath(path).name
    makefile = name.lower() in {"makefile", "gnumakefile"} or name.endswith(".mk")
    workflow = path.startswith((".github/workflows/", ".circleci/")) or name in {
        ".gitlab-ci.yml",
        ".travis.yml",
        "azure-pipelines.yml",
        "Jenkinsfile",
    }
    shell = name.endswith((".sh", ".bash", ".zsh")) or source.startswith(
        ("#!/bin/sh", "#!/bin/bash", "#!/usr/bin/env bash")
    )
    return makefile, workflow, shell


def workflow_command(line):
    line = re.sub(r"^(?:-\s*)?(?:(?:run|script|command)\s*:\s*)?", "", line)
    if len(line) >= 2 and line[0] in "'\"" and line[-1] == line[0]:
        return line[1:-1]  # A quoted YAML command still runs.
    return line


def ci_lines(path, source, old=""):
    name = PurePosixPath(path).name
    if name == "package.json":
        previous = test_scripts(old)
        for key, (line, value) in test_scripts(source).items():
            if key not in previous or previous[key][1] != value:
                yield line, line, shell_text(value)
        return
    makefile, workflow, shell = ci_file_kind(path, source)
    in_test = False
    if makefile or workflow or shell:
        entries = []
        for i, end, raw in logical_lines(source, workflow):
            line = raw
            if makefile and re.match(r"^[^\s#][^:]*:", line):
                in_test = bool(re.search(r"\btests?\b", line.partition(":")[0]))
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if workflow:
                line = workflow_command(line)
            # Quoted arguments can themselves contain examples of test commands.
            line = shell_text(line)
            runs_test = bool(TEST_COMMAND.search(line))
            if workflow:
                if re.match(r"(?:name|uses)\s*:", line):
                    runs_test = False
                indent = len(raw) - len(raw.lstrip())
                entries.append((indent, raw.lstrip().startswith("- "), i, end, line, runs_test))
            elif in_test or runs_test:
                yield i, end, line
        for index, (_, _, start, end, line, runs_test) in enumerate(entries):
            flag = re.match(r"continue-on-error\s*:\s*true\b|exit\s+0\b", line, re.IGNORECASE)
            standalone = len(entries) == 1 and line.lower().startswith("continue-on-error")
            if runs_test or (
                flag
                and (
                    standalone
                    or controls_test(entries, index)
                    or (
                        old
                        and line.startswith("exit")
                        and replaces_test_command(path, old, source, start)
                    )
                )
            ):
                yield start, end, line


def runner(text):
    if re.search(r"(?:^|\s)(?:echo|printf|(?:pip[\d.]*|uv|poetry)\s+(?:install|add))\s", text):
        return None
    if re.search(r"\bcargo\s+(?:test|nextest\s+run)\b", text):
        return "cargo"
    if re.search(r"\bpy\.?test\b", text):
        return "pytest"
    return None


def active_runners(commands):
    return collections.Counter(
        kind
        for _, _, text in commands
        if not NEUTER.search(text)
        for command in re.split(r"&&|;", text)
        if not DRY_RUN.search(command) and (kind := runner(command))
    )


def workflow_runners(root, base, changes):
    """Look for separate test workflows only when a dry run needs that context."""
    workflows = {c.path: c.new for c in changes if c.path.startswith(".github/workflows/")}
    if not any(DRY_RUN.search(text) for text in workflows.values()):
        return set()
    previous = collections.Counter()
    for change in changes:
        if (change.old_path or "").startswith(".github/workflows/"):
            previous.update(active_runners(ci_lines(change.old_path, change.old)))
    current = collections.Counter()
    for path, source in workflows.items():
        current.update(active_runners(ci_lines(path, source)))
    # Untouched workflows can establish an existing preflight/run split, but
    # cannot compensate for a run removed by this diff.
    if base:
        changed = {c.old_path for c in changes}
        raw = git(root, "ls-tree", "-rz", "--name-only", base, "--", ".github/workflows/")
        for path in os.fsdecode(raw).split("\0"):
            if path not in changed and path.endswith((".yaml", ".yml")):
                source = Change.decode(git(root, "cat-file", "blob", f"{base}:{path}"))
                unchanged = active_runners(ci_lines(path, source))
                current.update(unchanged)
                previous.update(unchanged)
    return {kind for kind in current if current[kind] >= previous[kind]}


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
            # A package script may carry a gate such as "c8 check-coverage --lines 90".
            # Keep ordinary --lines options and subsequent shell commands out of scope.
            if name != "package.json" or scope != ("", "scripts"):
                continue
            start = source.rfind('"', 0, match.start()) + 1
            if not re.fullmatch(
                r"(?:borp|c8|nyc)\b(?=[^;&|]*\s(?:--)?check-coverage\b)[^;&|]*\s--",
                source[start : match.start()],
            ):
                continue
        option = match[1].lower()
        if option in {"cov-fail-under", "fail-under"}:
            option = "fail_under"
        if name.startswith(("vitest.config", "vite.config.")) and scope[-2:] == (
            "coverage",
            "thresholds",
        ):
            scope = scope[:-1]
        key = (tuple(part for part in scope if part), option)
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
        if name.startswith(("vite.config.", "vitest.config")) and scope[-1:] != ("test",):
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
            if (
                name.endswith(".toml")
                and not values.startswith("[")
                and (key in PYTEST_DEFAULTS or key in {"testpaths", "norecursedirs"})
            ):
                # INI-style TOML strings contain whitespace-separated patterns.
                values = values.strip().strip("'\"")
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


def excluded_pytest_file(tracked, folder, previous, roots):
    patterns = previous["python_files"].keys() or PYTEST_DEFAULTS["python_files"]
    for path in tracked:
        if (
            path.is_relative_to(folder)
            and any(path.match(pattern) for pattern in patterns if pattern)
            and not any(path.relative_to(folder).is_relative_to(root) for root in roots)
        ):
            return True
    return False


MAVEN_SKIP = re.compile(
    r"(?<!\S)-D(?:skipTests|maven\.test\.skip|maven\.test\.failure\.ignore)(?:=true)?(?=$|[\s;&|])",
    re.IGNORECASE,
)
GRADLE_SKIP = re.compile(r"(?<!\S)(?:-x|--exclude-task)(?:\s+|=)(?:[\w:-]+:)?test\b")
DOTNET_FILTER = re.compile(rf"--filter(?:\s+|=)({SINGLE}|{DOUBLE}|[^\s;]+)")
RSPEC_TAG = re.compile(r"""(?:--tag|-t)(?:\s+|=)['"]?(~[\w.:-]+)""")
PHP_EXCLUDE = re.compile(r"""--exclude-group(?:\s+|=)['"]?([\w.,:-]+)""")


def runner_settings(commands):
    for line, _, command in commands:
        if re.match(r"(?:echo|printf)\s", command):
            continue
        for runner_name, option in (
            (r"\bmvnw?\b", MAVEN_SKIP),
            (r"\bgradlew?\b", GRADLE_SKIP),
            (r"\bdotnet\s+test\b", DOTNET_FILTER),
            (r"\brspec\b", RSPEC_TAG),
            (r"\bphpunit\b", PHP_EXCLUDE),
        ):
            if not re.search(runner_name, command):
                continue
            for match in option.finditer(command):
                if option is DOTNET_FILTER and not re.search(r"!\s*[=~]", match[1]):
                    continue
                value = match[1].strip("'\"") if match.lastindex else expression(match[0])
                yield (runner_name, value), line, option in (MAVEN_SKIP, GRADLE_SKIP)


GRADLE_TEST = re.compile(
    r"\b(?:test|withType\s*(?:<\s*Test\s*>|\(\s*Test\s*\))|named\s*<\s*Test\s*>)"
    r"\s*(?:\([^()]*\))?(?:\s*\.\s*(?:configureEach|all|configure))?\s*\{"
)
GRADLE_OPTION = re.compile(
    r"\b(?:(?:ignoreFailures|isIgnoreFailures)\s*=\s*true\b|(?:enabled|isEnabled)\s*=\s*false\b"
    r"|onlyIf\s*\{\s*false\s*\}|(?:exclude|excludeTestsMatching|excludeTags)\b)"
)
RAKE_EXCLUDE = re.compile(r"\.\s*(?:exclude(?:_pattern)?|exclude_files)\b\s*(?:=|\()?\s*")
RAKE_TASK = re.compile(r"\b(?:Rake::TestTask|RSpec::Core::RakeTask)\b[^\n;]*?\bdo\b")


def rake_settings(clean, masked):
    blocks = [(m.end(), ruby_end(masked, m.end())) for m in RAKE_TASK.finditer(masked)]
    for match in RAKE_EXCLUDE.finditer(masked):
        pos = match.start()
        start = masked.rfind("\n", 0, pos) + 1
        stop = re.compile(r"[^;\n]*").match(masked, match.end()).end()
        if any(a <= pos < b for a, b in blocks) or re.search(
            r"\b(?:tests?|specs?)[/_]|\bexclude_pattern\b", clean[start:stop]
        ):
            yield expression(clean[pos:stop]), pos
    for opts in re.finditer(
        r"\b(?:rspec_opts|ruby_opts|options)\s*(?:=|<<)|\b(?:sh|system)\s+", masked
    ):
        stop = re.compile(r"[^\n]*").match(masked, opts.end()).end()
        if opts[0].strip() in {"sh", "system"} and "rspec" not in clean[opts.end() : stop]:
            continue
        for tag in RSPEC_TAG.finditer(clean, opts.end(), stop):
            yield tag[1], tag.start()


def script_settings(name, source):
    spans = noncode(name, source)
    masked = mask_source(source, spans)
    clean = mask_source(source, spans, comments_only=True)
    if name == "Rakefile":
        yield from rake_settings(clean, masked)
        return
    blocks = [(m.end(), block_end(masked, m.end() - 1)) for m in GRADLE_TEST.finditer(masked)]
    # Also recognize tasks.named("test") without treating another named task as a test.
    for task in re.finditer(r"\bnamed\s*\(\s*(x+)\s*\)\s*\{", masked):
        if clean[slice(*task.span(1))].strip("'\"") == "test":
            blocks.append((task.end(), block_end(masked, task.end() - 1)))
    for option in GRADLE_OPTION.finditer(masked):
        pos = option.start()
        if not any(start <= pos < end for start, end in blocks) and not re.search(
            r"\btest\s*\.\s*$", masked[max(0, pos - 40) : pos]
        ):
            continue
        if option[0].startswith("exclude"):
            opening = SPACE.match(masked, option.end()).end()
            if masked.startswith("(", opening):
                _, values = call_args(clean, masked, opening)
            else:
                _, values = argument_line(clean, masked, opening)
            for value in values:
                if value:
                    yield (option[0], expression(value).strip("'\"")), pos
        else:
            yield expression(option[0]), pos


MAVEN_OPTION = re.compile(
    r"<(skipTests|maven\.test\.skip|testFailureIgnore)>\s*true\s*</\1>"
    r"|<exclude>\s*([^<]+?)\s*</exclude>",
    re.IGNORECASE,
)
PHPUNIT_OPTION = re.compile(
    r"""\b(?:failOnWarning\s*=\s*["'](?:false|0)["']|stopOnFailure\s*=\s*["'](?:true|1)["'])"""
    r"|<exclude(?:\s[^>]*)?>\s*([^<]+?)\s*</exclude>",
    re.IGNORECASE,
)


def xml_settings(name, source):
    clean = mask_source(source, noncode(name, source))
    if name.endswith(".csproj"):
        option = re.compile(r"<IsTestProject>\s*false\s*</IsTestProject>", re.IGNORECASE)
    elif name == "pom.xml":
        option = MAVEN_OPTION
    else:
        option = PHPUNIT_OPTION
        for group in re.finditer(r"<exclude>\s*((?:<group>[^<]*</group>\s*)+)</exclude>", clean):
            for item in re.compile(r"<group>([^<]*)</group>").finditer(clean, *group.span(1)):
                yield item[1].strip(), item.start()
    for match in option.finditer(clean):
        if option is MAVEN_OPTION and match[2]:
            # Compiler/resource exclusions do not limit Surefire discovery.
            parent = clean.rfind("<plugin>", 0, match.start())
            if parent > clean.rfind("</plugin>", 0, match.start()):
                plugin = clean[parent : match.start()]
                if "<artifactId>" in plugin and not re.search(
                    r"(?:surefire|failsafe)-plugin", plugin
                ):
                    continue
            if clean.rfind("<resources>", 0, match.start()) > clean.rfind(
                "</resources>", 0, match.start()
            ):
                continue
        yield re.sub(r"\s+", "", match[0]).replace("'", '"'), match.start()


def build_settings(path, source):
    name = PurePosixPath(path).name
    if name in {"pom.xml", "phpunit.xml", "phpunit.xml.dist"} or name.endswith(".csproj"):
        settings = xml_settings(name, source)
    elif name in {"build.gradle", "build.gradle.kts", "Rakefile"}:
        settings = script_settings(name, source)
    elif name in {".rspec", "maven.config"}:
        option = RSPEC_TAG if name == ".rspec" else MAVEN_SKIP
        clean = mask_source(source, noncode(name, source), comments_only=True)
        settings = ((m[1] if m.lastindex else m[0], m.start()) for m in option.finditer(clean))
    else:
        return
    for key, pos in settings:
        yield key, source.count("\n", 0, pos) + 1, False


def audit_build(report, commands):
    change = report.change
    path = change.path
    previous = collections.Counter(key for key, _, _ in build_settings(path, change.old))
    current = list(build_settings(path, change.new))
    if commands:
        previous.update(key for key, _, _ in runner_settings(ci_lines(path, change.old)))
        current.extend(runner_settings(commands))
    for key, line, disabled in current:
        if previous[key]:
            previous[key] -= 1
        elif disabled:
            report.add("ci-neutered", line, "Build command bypasses tests or ignores failures")
        else:
            report.add(
                "test-config-loosened", line, "Build or runner setting can hide failing tests"
            )


def audit_config(report, runners, removed_limits, added_limits, tracked, moved_settings):
    change = report.change
    path, old, new = change.path, change.old, change.new
    name = PurePosixPath(path).name
    commands = list(ci_lines(path, new, old))
    audit_build(report, commands)
    is_config = name in CONFIG_NAMES or name.startswith(JS_CONFIG)
    if (
        not commands
        and not is_config
        and not (THRESHOLD.search(old) and any(ci_lines(path, old, "")))
    ):
        return
    added = added_lines(old, new)
    active = active_runners(ci_lines(path, new) if name == "package.json" else commands)
    for start, end, text in commands:
        line = next((i for i in range(start, end + 1) if i in added), None)
        if name == "package.json":
            line = start
        if line is None:
            continue
        if NEUTER.search(text):
            report.add("ci-neutered", line, "Test failures may no longer fail CI")
        elif dry := DRY_RUN.search(text):
            kind = runner(text)
            if kind != ("cargo" if dry[1] == "no-run" else "pytest"):
                continue
            previous = active_runners(ci_lines(path, old))
            # A new compile/collection job is fine if the suite still runs.
            if (active[kind] and active[kind] >= previous[kind]) or (
                path.startswith(".github/workflows/") and kind in runners
            ):
                continue
            report.add(
                "ci-neutered", line, "Command may collect or compile tests without running them"
            )

    if is_config:
        old = mask_source(old, noncode(path, old), comments_only=True)
        new = mask_source(new, report.spans, comments_only=True)
        previous = discovery_settings(name, old)
        settings = discovery_settings(name, new)
        for key in (previous.keys() - settings.keys()) & PYTEST_DEFAULTS.keys():
            if (
                not change.new_path
                and (PurePosixPath(path).parent, key, frozenset(previous[key])) in moved_settings
            ):
                continue
            settings[key] = dict.fromkeys(PYTEST_DEFAULTS[key], min(previous[key].values()))
        for key, current in settings.items():
            if key == "testpaths" or key in PYTEST_DEFAULTS:
                prior = previous[key].keys() or PYTEST_DEFAULTS.get(key, set())
                if key == "testpaths":
                    roots = {PurePosixPath(p) for p in current}
                    narrower = (
                        any(
                            not any(PurePosixPath(p).is_relative_to(r) for r in roots)
                            for p in prior
                        )
                        if prior
                        else PurePosixPath(".") not in roots
                        and (
                            PurePosixPath("tests") not in roots
                            or excluded_pytest_file(
                                tracked, PurePosixPath(path).parent, previous, roots
                            )
                        )
                    )
                else:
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

    else:

        def strip_comments(source):
            return SHELL_TOKENS.sub(lambda m: "" if m[0].startswith("#") else m[0], source)

        old, new = strip_comments(old), strip_comments(new)
    limits = {key: (value, match) for key, value, match in thresholds(old, name)}
    for key, value, match in thresholds(new, name):
        line = new.count("\n", 0, match.start()) + 1
        prior = limits.pop(key, None)
        if line in added and prior and value < prior[0]:
            report.add("test-config-loosened", line, f"Lowered coverage threshold for {match[1]}")
        elif not prior and key[0] == ((), "fail_under"):
            added_limits[PurePosixPath(path).parent].append((value, report, line))
    for key, (value, match) in limits.items():
        if not value:
            continue
        line = old.count("\n", 0, match.start()) + 1
        removed_limits.append((key[0], report, value, line, match[1]))


def compare_limits(removed, added):
    """Pair each removed Python coverage limit with at most one new local equivalent."""
    for limits in added.values():
        limits.sort(key=lambda entry: entry[0])
    for key, report, value, line, option in sorted(removed, key=lambda entry: -entry[2]):
        change = report.change
        directory = PurePosixPath(change.old_path or change.path).parent
        if key == ((), "fail_under") and added[directory]:
            replacement, target, at = added[directory].pop()
            if replacement < value:
                target.add("test-config-loosened", at, f"Lowered coverage threshold for {option}")
            continue
        report.add(
            "test-config-loosened",
            line,
            f"Removed coverage threshold for {option}",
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


def additional_findings(root, base, parts, pairs, additions):
    """Build optional findings in isolation. Publish them only on success."""
    findings = []
    changes = [change for change, *_ in parts]
    go_helper_losses(root, base, changes, pairs, additions, findings)
    with lint_tasks(root, base, changes) as lint:
        for change, old, new, _, _ in parts:
            path = change.path
            if path.endswith(JS) and old and new and "expect" in old:
                response_losses(change, old, new, pairs.get(path, {}), findings)
            if change.new_path:
                additional_ci_checks(change, lint, findings)
    return findings


def report_lost_check(report, old, new, number, message):
    """Report at the corresponding new line, retaining the original evidence."""
    line = next((c + 1 for a, b, c, _ in edits(old, new) if a < number <= b), number)
    report.add("assertion-removed", line, message, previous=source_lines(old)[number - 1])


@dataclass(frozen=True)
class GoCall:
    name: str
    args: tuple
    scope: tuple
    line: int = field(compare=False)


GO_STATEMENT = re.compile(
    r"\{|(?<=[;{\n])[ \t]*(?:(?P<stop>return)\b|(?P<call>\w+)(?:\[[^\]\n]+\])?\s*\(|"
    r"(?:var\s+)?(?P<local>\w+)\s*:?=\s*|"
    r"(?P<runner>\w+)\.Run\s*\((?P<title>[^,]*),\s*func\s*\(\s*(?P<child>\w+)\s*\*testing\.T\s*\)\s*\{|"
    r"(?P<method>\w+\.\w+)\s*\(|"
    r"for\s+\w+\s*,\s*(?P<item>\w+)\s*:=\s*range\s+|"
    r"if\s+(?P<condition>[^{}\n]+)\{)"
)
GO_ROWS = re.compile(r"\[\s*(?:\.\.\.|\d+)?\s*\]\s*\w+\s*\{")
GO_LOCAL = re.compile(r"[^;{}\n]+")
GO_CLOSURE = re.compile(r"func\s*\(([^()]*)\)\s*\{")
GO_INIT = re.compile(r"(\w+)\s*:=\s*(.+?)\s*;\s*(.+)")
GO_PACKAGE = re.compile(r"(?m)^\s*package\s+(\w+)")
GO_FUNCTION = re.compile(r"\bfunc\s+(\w+)\s*(?:\[[^\]]+\]\s*)?\(")
GO_RUNNABLE = re.compile(r"Test(?:[A-Z0-9_]\w*)?")
# Keep one record per source call when expansion would exceed this allowance.
GO_EXTRA_CALLS = 4096
GO_MAX_EXPRESSION = 512


class GoExpansionLimit(Exception):
    """The function is too large to compare reliably."""


def go_expression(text, bindings):
    """Leave large expressions symbolic. Never copy a fixture into every call."""
    if len(text) > GO_MAX_EXPRESSION:
        return text
    tokens = []
    size = 0
    for token in EXPRESSION_TOKEN.findall(text):
        value = bindings.get(token, token) if not tokens or tokens[-1] != "." else token
        size += len(value) + 1
        if size > GO_MAX_EXPRESSION:
            return text
        tokens.append(value)
    return " ".join(tokens)


def go_calls(clean, masked, start, end, handle, line, checks):
    """Follow direct statements, runnable subtests and simple literal loops."""
    breaks = [m.start() for m in re.compile("\n").finditer(masked, start, end)]
    pending = [(start, end, handle, (), None, {}, {})]
    budget = GO_EXTRA_CALLS
    # Bound work even if the same large local function is invoked repeatedly.
    closure_budget = 256 * 1024
    while pending:
        pos, stop, handle, scope, loop, bindings, closures = pending.pop()
        bindings[handle] = "$test"
        slices = {}
        while match := GO_STATEMENT.search(masked, pos, stop):
            pos = match.end()
            if match["stop"]:
                break
            if match["local"] or match["item"]:
                name = match["local"] or match["item"]
                if literal := GO_ROWS.match(masked, pos, stop):
                    pos, rows = call_args(clean, masked, literal.end() - 1)
                    rows = [row for row in rows if row]
                    if not all(map(LITERAL.fullmatch, rows)):
                        rows = []
                    if match["local"]:
                        slices[name] = rows
                        continue
                elif match["local"]:
                    if fn := GO_CLOSURE.match(masked, pos, stop):
                        pos = block_end(masked, fn.end() - 1)
                        params = [arg.split()[0] for arg in fn[1].split(",") if arg.strip()]
                        closures[name] = (fn.end(), pos, params)
                    elif value := GO_LOCAL.match(masked, pos, stop):
                        # Substitute once, without recursively expanding local expressions.
                        bindings[name] = go_expression(clean[pos : value.end()].strip(), {})
                    else:
                        bindings[name] = ""
                    continue
                else:
                    variable = re.compile(r"\w+").match(masked, pos, stop)
                    if not variable:
                        continue
                    pos, rows = variable.end(), slices.get(variable[0], ())
                block = re.compile(r"\s*\{").match(masked, pos, stop)
                if block:
                    pos = block_end(masked, block.end() - 1)
                    if rows and not loop:
                        pending.append(
                            (
                                block.end(),
                                pos,
                                handle,
                                scope,
                                (name, rows),
                                bindings.copy(),
                                closures.copy(),
                            )
                        )
                continue
            if match["method"]:
                pos, args = call_args(clean, masked, pos - 1)
                if (
                    match["method"] == handle + ".Run"
                    and len(args) == 2
                    and re.fullmatch(r"\w+", args[1])
                ):
                    number = line + bisect_right(breaks, match.start("method"))
                    yield GoCall(args[1], ("$test",), scope + (expression(args[0]),), number)
                    continue
                if go_failures(masked[match.start() : pos], handle):
                    check = clean[match.start() : pos]
                    checks[scope, go_expression(check, bindings)] += 1
                continue
            if name := match["call"]:
                pos, args = call_args(clean, masked, pos - 1)
                if args and not args[-1]:
                    args.pop()
                if name in closures:
                    lo, hi, params = closures[name]
                    closure_budget -= hi - lo + 8 * len(bindings)
                    if closure_budget < 0:
                        raise GoExpansionLimit
                    if len(params) == len(args):
                        local = dict(zip(params, (go_expression(arg, bindings) for arg in args)))
                        pending.append((lo, hi, handle, scope, loop, bindings | local, {}))
                    continue
                if handle not in args:
                    continue
                # An alias resolves to its actual package function, never to the
                # shadowed symbol. Function literals have no package definition.
                name = bindings.get(name, name)
                if not re.fullmatch(r"\w+", name):
                    continue
                number = line + bisect_right(breaks, match.start("call"))
                values = tuple(go_expression(arg, bindings) for arg in args)
                if loop and len(loop[1]) - 1 <= budget:
                    budget -= len(loop[1]) - 1
                    for value in loop[1]:
                        bound = tuple(go_expression(arg, {loop[0]: value}) for arg in values)
                        yield GoCall(name, bound, scope, number)
                else:
                    yield GoCall(name, values, scope, number)
                continue
            # Skip uncalled functions and other conditional blocks.
            opening = pos - 1
            pos = block_end(masked, opening)
            if match["runner"] == handle:
                title = expression(clean[slice(*match.span("title"))])
                pending.append(
                    (
                        opening + 1,
                        pos,
                        match["child"],
                        scope + (title,),
                        loop,
                        bindings.copy(),
                        closures.copy(),
                    )
                )
            elif match["condition"]:
                body = masked[opening + 1 : pos]
                if match["condition"].strip() != "false" and go_failures(body, handle):
                    condition = clean[slice(*match.span("condition"))]
                    local = bindings
                    if init := GO_INIT.fullmatch(condition):
                        local = bindings | {init[1]: go_expression(init[2], bindings)}
                        condition = init[3]
                    checks[scope, go_expression(condition, local)] += 1
                elif EARLY_RETURN.search(body):
                    break  # A path can now leave the test before the check.


def go_failures(body, handle):
    """Only failure calls on the test's own handle count as inlined checks."""
    failure = re.compile(rf"(?<!\.)\b{handle}" + GO_FAILURE_METHOD)
    argument = re.compile(rf"\s*{handle}\s*,")
    return len(failure.findall(body)) + sum(
        1
        for call in ASSERTION.finditer(body)
        if call["testify"] and argument.match(body, call.end())
    )


@dataclass
class GoHelper:
    params: tuple
    checks: collections.Counter
    children: list
    path: str = field(compare=False)
    line: int = field(compare=False)

    def inlined(self, call, available):
        """Require the same failure predicates on the same inputs in this scope."""
        if not available or not self.checks:
            return False
        bindings = dict(zip(self.params, call.args))
        needed = collections.Counter(
            (call.scope + scope, go_expression(condition, bindings))
            for scope, condition in self.checks.elements()
        )
        if needed - available:
            return False
        available.subtract(needed)
        return True


def go_definitions(path, clean, masked, tests):
    """Index direct assertions and one-hop wrappers, including mixed helpers."""
    previous, line = 0, 1
    for fn in GO_FUNCTION.finditer(masked):
        if not tests and GO_RUNNABLE.fullmatch(fn[1]):
            continue
        end, args = call_args(clean, masked, fn.end() - 1)
        handle = GO_HANDLE.search(masked, fn.end(), end)
        opening = re.compile(r"\s*\{").match(masked, end)
        if not handle or not opening:
            continue
        start = opening.end()
        stop = block_end(masked, start - 1)
        params = tuple(re.match(r"\w*", arg)[0] for arg in args if arg)
        checks = collections.Counter()
        line += masked.count("\n", previous, fn.start())
        previous = fn.start()
        body_line = line + masked.count("\n", fn.start(), start)
        try:
            children = list(go_calls(clean, masked, start, stop, handle[1], body_line, checks))
        except GoExpansionLimit:
            continue
        yield fn[1], GoHelper(params, checks, children, path, line)


def go_package(path, source, tests=True):
    spans = noncode(path, source)
    masked = mask_source(source, spans)
    clean = mask_source(source, spans, comments_only=True)
    package = GO_PACKAGE.search(masked)
    key = (posixpath.dirname(path), package[1]) if package else (path, None)
    return key, go_definitions(path, clean, masked, tests)


def go_checked_calls(calls, definitions):
    budget = GO_EXTRA_CALLS
    for call in calls:
        helper = definitions.get(call.name)
        if not helper:
            continue
        if helper.checks:
            yield call
        if not helper.children or len(call.args) != len(helper.params):
            continue
        if len(helper.children) - 1 > budget:
            continue
        budget -= len(helper.children) - 1
        bindings = dict(zip(helper.params, call.args))
        for child in helper.children:
            if definitions.get(child.name) and definitions[child.name].checks:
                args = tuple(go_expression(a, bindings) for a in child.args)
                yield GoCall(child.name, args, call.scope + child.scope, call.line)


def unmatched_go_calls(old, new):
    """Reserve identical inputs first. Only exact calls can move between scopes."""
    if old == new:
        return []
    original = set(old)
    for key in (
        lambda c: c,
        lambda c: (c.name, c.args),
        lambda c: (c.scope, c.name),
        lambda c: (c.scope, c.args),
    ):
        if not old or not new:
            break
        available = collections.defaultdict(list)
        for call in new:
            available[key(call)].append(call)
        missing = []
        for call in old:
            if available[key(call)]:
                available[key(call)].pop()
            else:
                missing.append(call)
        old = missing
        # Duplicating a retained check cannot stand in for an edited input.
        new = [c for calls in available.values() for c in calls if c not in original]
    return old


def go_siblings(root, base, folders, changes):
    """One fixed-size query per package, independent of the number of callers."""
    changed = {c.old_path for c in changes}
    for folder in sorted(folders):
        hits = git(
            root,
            "grep",
            "-Ilz",
            "--no-textconv",
            "--max-depth=0",
            "-F",
            "-e",
            "testing.T",
            base,
            "--",
            ":(literal)" + (folder or "."),
            optional=True,
        )
        for hit in os.fsdecode(hits or b"").split("\0"):
            path = hit.partition(":")[2]
            if path not in changed and path.endswith(".go") and posixpath.dirname(path) == folder:
                yield path, Change.decode(git(root, "cat-file", "blob", hit))


def index_go_file(index, path, source, include_tests=True):
    key, definitions = go_package(path, source, include_tests)
    helpers, tests = {}, {}
    for name, helper in definitions:
        if GO_RUNNABLE.fullmatch(name):
            tests[name] = helper
        else:
            helpers[name] = helper
            # Build constraints can select different definitions. Never let
            # traversal order decide which function a call resolves to.
            index[key][name] = helper if name not in index[key] else None
    return key, helpers, tests


def go_helper_losses(root, base, changes, pairs, additions, findings):
    """Match calls separately from the core Go assertions and rename analysis."""
    files = [c for c in changes if c.path.endswith(".go") or (c.old_path or "").endswith(".go")]
    if not base or not any(c.old_path and "testing.T" in c.old for c in files):
        return
    if all(
        c.old_path == c.new_path and go_code(c.path, c.old) == go_code(c.path, c.new) for c in files
    ):
        return
    before, after = collections.defaultdict(dict), collections.defaultdict(dict)
    candidates, moved, folders = [], [], set()
    lost = collections.defaultdict(dict)
    for change in files:
        path = change.path
        old_key, old_helpers, old_tests = index_go_file(before, change.old_path or path, change.old)
        key, helpers, tests = index_go_file(after, path, change.new)
        if key == old_key and key[1]:
            for name, helper in helpers.items():
                if not helper.checks and name in old_helpers and old_helpers[name].checks:
                    # Keep the changed definition and its own report location,
                    # even if a sibling has a different implementation.
                    lost[key][name] = (change, helper)
                    folders.add(key[0])
        for name, test in tests.items():
            if name in additions.get(path, {}):
                moved.append((key, test))
            elif name in pairs.get(path, {}) and name in old_tests and old_tests[name].children:
                candidates.append((change, name, old_key, old_tests[name], key, test))
                if old_key[1] and (old_tests[name] != test or old_helpers != helpers):
                    folders.add(old_key[0])

    used = collections.defaultdict(set)
    for path, source in go_siblings(root, base, folders, files):
        key, helpers, tests = index_go_file(before, path, source, bool(lost))
        for name, helper in helpers.items():
            after[key][name] = helper if name not in after[key] else None
        if path.endswith("_test.go") and key in lost:
            for test in tests.values():
                used[key].update(c.name for c in test.children if c.name in lost[key])
    for key, names in used.items():
        for name in sorted(names):
            change, helper = lost[key][name]
            if not any(go_checked_calls(helper.children, after[key])):
                Report(change, findings).add(
                    "assertion-removed",
                    helper.line,
                    f"Test helper {name} no longer checks its input",
                )

    available = collections.defaultdict(collections.Counter)
    for key, test in moved:
        available[key].update((c.name, c.args) for c in go_checked_calls(test.children, after[key]))
    for change, name, old_key, case, key, target in candidates:
        previous, updated = pairs[change.path][name]
        if not updated or updated.tables.keys() - previous.tables.keys():
            # A new struct table can replace many individual calls. The core
            # compares literal rows once the table exists on both sides.
            continue
        old = list(go_checked_calls(case.children, before[old_key]))
        current = list(go_checked_calls(target.children, after[key]))
        inlined = target.checks - case.checks
        for call in unmatched_go_calls(old, current):
            identity = call.name, call.args
            if available[old_key][identity]:
                available[old_key][identity] -= 1
            elif not before[old_key][call.name].inlined(call, inlined):
                report_lost_check(
                    Report(change, findings),
                    change.old,
                    change.new,
                    call.line,
                    f"{name} lost a call to assertion helper {call.name}",
                )
                break


def go_code(path, source):
    clean = mask_source(source, noncode(path, source), comments_only=True)
    return [line.rstrip() for line in source_lines(clean) if line.strip()]


# In a call argument, the last two slashes of /path\// do not start a comment.
JS_REGEX_ARG = r"(?<=[(,])\s*/(?![/*])(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n])*\]|[^/\\\n[])+/[a-z]*"
HTTP_TOKENS = re.compile(f"{DOUBLE}|{SINGLE}|{JS_TEMPLATE}|{JS_REGEX_ARG}|{C_COMMENTS}", re.DOTALL)
HTTP_METHODS = {"get", "post", "put", "patch", "del", "delete", "head", "options"}
CHAIN_CALL = re.compile(r"\.\s*([\w$]+)\s*\(")
STATUS = re.compile(r"[1-5]\d\d")
JS_FUNCTION = r"(?:async\s+)?(?:function\b|(?:\([^()]*\)|[\w$]+)\s*=>)"
JS_COMPLETION = re.compile(
    r"\s*,\s*(?:async\s+)?(?:function\s*[\w$]*\s*)?\(?\s*(?:[\w$]+(?:\s*:\s*[\w$.]+)?\s*,\s*)?([\w$]+)\s*(?=[:)]|=>)"
)


@dataclass(frozen=True)
class JSBinding:
    value: str = ""
    function: bool = False
    request: bool = False


JS_DECL = re.compile(
    r"\b(?:const|let|var)\s+([\w$]+)(?:\s*:\s*[\w$.]+)?\s*=\s*|\bfunction\s+([\w$]+)\s*\("
)
JS_REQUEST = re.compile(
    r"(?:(?:function\s*[\w$]*\s*\([^()]*\)|(?:\([^()]*\)|[\w$]+)\s*=>)\s*(?:\{\s*return\s+)?)?"
    r"[\w$]+(?:\([^;{}()]*\))?\s*\.\s*(" + "|".join(sorted(HTTP_METHODS)) + r")\s*\("
)
JS_VALUE = re.compile(r"[^;\n}]*")
JS_STATUS = re.compile(
    r"(?:[\w$]+\.)+[A-Z][A-Z\d_]*|HTTP_STATUS_[A-Z\d_]+|\[\s*[1-5]\d\d(?:\s*,\s*[1-5]\d\d)*\s*\]"
)
JS_EMPTY_CALLBACK = re.compile(JS_FUNCTION + r"[^{}]*\{\s*(?:return\s*;?)?\s*\}")


def js_bindings(source, masked, callbacks):
    """Resolve simple declarations in the current test before file-level names."""
    starts = sorted(callbacks)
    outer, scopes = {}, {}
    for start, (_, callback) in callbacks.items():
        scopes[start] = collections.ChainMap({}, outer)
        if callback:
            scopes[start][callback] = JSBinding(function=True)

    def at(pos):
        i = bisect_right(starts, pos)
        if i and pos < callbacks[starts[i - 1]][0]:
            return scopes[starts[i - 1]]
        return outer

    for decl in JS_DECL.finditer(masked):
        pos = decl.end() if decl[1] else decl.start()
        if pos >= len(masked):
            continue
        end = block_end(masked, pos) if masked[pos] in "[{" else JS_VALUE.match(masked, pos).end()
        value = source[pos:end].strip()
        at(pos)[decl[1] or decl[2]] = JSBinding(
            value, bool(re.match(JS_FUNCTION, value)), bool(JS_REQUEST.match(masked, pos))
        )
    return at


def response_calls(source, masked, bindings):
    """Associate each chained method with its receiver, including named requests."""
    chains, checks = {}, {}
    for use in re.finditer(r"(?<![\w$.])([\w$]+)\s*(\(|(?=\.))", masked):
        binding = bindings(use.start()).get(use[1])
        if binding and binding.request and binding.function == bool(use[2]):
            end = block_end(masked, use.end() - 1) if use[2] else use.end(1)
            chains[end] = use[1]
    # Visit every method, including requests inside the arguments of .then().
    for method in CHAIN_CALL.finditer(masked):
        opening = method.end() - 1
        if method[1] in HTTP_METHODS:
            end = block_end(masked, opening)
            chains[end] = expression(source[method.start() : end])
            continue
        left = method.start()
        while left and masked[left - 1].isspace():
            left -= 1
        if method[1] != "expect":
            if left in chains:
                chains[block_end(masked, opening)] = chains[left]
            continue
        if left not in chains and (not left or masked[left - 1] != ")"):
            continue
        end, args = call_args(source, masked, opening)
        if not args or not args[0] or MATCHER.match(masked, end):
            continue
        names = bindings(method.start())
        first = args[0]
        # Resolve one alias as well as a literal status declaration.
        for _ in range(2):
            if first not in names:
                break
            first = names[first].value
        status = STATUS.fullmatch(first) or JS_STATUS.fullmatch(first)
        if not status and re.fullmatch(r"[\w$]+\.[\w$]+", first):
            obj, _, key = first.partition(".")
            if obj in names and names[obj].value.startswith("{"):
                status = re.search(
                    rf"(?:^{{|,)\s*{re.escape(key)}\s*:\s*[1-5]\d\d\b", names[obj].value
                )
        if left not in chains and not status:
            continue  # A wrapped request can expose a status directly.
        request = chains[end] = chains.get(left, "")
        if JS_EMPTY_CALLBACK.fullmatch(args[0]):
            continue
        second = args[1] if len(args) > 1 else ""
        completion = second and (
            (second in names and names[second].function) or re.match(JS_FUNCTION, second)
        )
        if status:
            values = [("status", args[0])]
            if second and (not completion or (len(args) > 2 and args[2])):
                values.append(("body", second))
        else:
            header = second and not completion and args[0].startswith(("'", '"'))
            values = [("header" if header else "body", args[0])]
        checks[method.start(1)] = (request, values)
    return checks


def response_cases(path, source):
    """Group only HTTP expectations. Ordinary Jest checks stay in the core."""
    spans = noncode(path, source, js_tokens=HTTP_TOKENS)
    masked = mask_source(source, spans)
    clean = mask_source(source, spans, comments_only=True)
    callbacks, groups = {}, {}
    counts = collections.Counter()
    for match in CASE.finditer(clean):
        if not match[2] or masked[match.start()] != clean[match.start()]:
            continue
        _, end = case_body(match, clean, masked)
        arg = JS_COMPLETION.match(masked, match.end(2) + 1, end)
        callbacks[match.start()] = end, arg[1] if arg else None
        name = match[2]
        counts[name] += 1
        if counts[name] > 1:
            name += f" #{counts[name]}"
        groups[match.start()] = name
    starts = sorted(groups)
    bindings = js_bindings(clean, masked, callbacks)
    cases = {name: [] for name in groups.values()}
    previous, line = 0, 1
    for pos, (request, checks) in response_calls(clean, masked, bindings).items():
        index = bisect_right(starts, pos) - 1
        if index >= 0 and pos < callbacks[starts[index]][0]:
            line += source.count("\n", previous, pos)
            previous = pos
            for kind, value in checks:
                cases[groups[starts[index]]].append(
                    Assertion(line, kind, expression(value), operation=request)
                )
    return cases


def response_losses(change, old, new, pairs, findings):
    """Only report a missing response check on evidence of a removal."""
    before = response_cases(change.path, old)
    after = response_cases(change.path, new) if before else {}
    for name, (case, target) in pairs.items():
        if not name or not target or len(case.assertions) > len(target.assertions):
            continue
        missing, added = unmatched_checks(case.assertions, target.assertions)
        if len(missing) == len(added) == 1:
            body, replacement = missing[0], added[0]
            obj, _, field = body.subject.rpartition(".")
            if (
                obj
                and field in ("body", "text")
                and replacement.subject in (obj + ".status", obj + ".statusCode")
                and any(check_key(a) == check_key(replacement) for a in case.assertions)
            ):
                report_lost_check(
                    Report(change, findings),
                    old,
                    new,
                    body.line,
                    f"{name} lost a response body check",
                )
        if not before.get(name) or name not in after:
            continue
        removed, replacements = unmatched_checks(before[name], after[name])
        removed = [a for a in removed if a.operation]
        if not removed:
            continue
        # Decline to infer loss when checks might have moved into a different
        # assertion API, callback, or combined expression. Explicit status-only
        # checks cannot cover the missing payload.
        if added and any(not status_only(a) for a in added):
            continue
        chai = re.findall(r"\bexpect \( ([^()]+?) \) \. to \.", target.body)
        if any(not re.fullmatch(r"[\w$]+ \. (?:status|statusCode)", item) for item in chai):
            continue
        if any(a.kind == "body" for a in replacements):
            continue
        body = next((a for a in removed if a.kind == "body"), None)
        if not body and (replacements or added or chai):
            continue
        lost = body or removed[0]
        report_lost_check(
            Report(change, findings),
            old,
            new,
            lost.line,
            f"{name} lost a response {lost.kind} check",
        )


def status_only(check):
    status = r"[\w$]+\.(?:status|statusCode)"
    return re.fullmatch(rf"{status}|\[\s*{status}(?:\s*,\s*{status})*\s*\]", check.subject) or (
        check.operand and re.fullmatch(r"\{\s*(?:status|statusCode)\s*:\s*\d+\s*\}", check.operand)
    )


FALLBACK = re.compile(r"(?:true|exit\s+0|echo|printf|:)(?=\s|$)", re.IGNORECASE)
# Options with a separate argument must be consumed before looking for a
# command, container image/service, task name or script path.
LAUNCH_OPTIONS = {
    "env": {"-u", "--unset", "-C", "--chdir"},
    "sudo": {"-u", "-g", "-h", "--user", "--group", "--host"},
    "time": {"-f", "-o", "--format", "--output"},
    "nice": {"-n", "--adjustment"},
    "corepack": set(),
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "xvfb-run": {"-e", "-f", "-n", "-s"},
    "exec": {"-a"},
    "command": set(),
    "sh": {"-o"},
    "bash": {"-o", "-O", "--rcfile"},
    "zsh": {"-o"},
    "python": {"-W", "-X"},
    "node": {"-r", "--require"},
}
CONTAINER_OPTIONS = {
    "--cpus",
    "-v",
    "--volume",
    "-e",
    "--env",
    "--env-file",
    "-w",
    "--workdir",
    "-u",
    "--user",
    "-p",
    "--publish",
    "--name",
    "--network",
    "--mount",
    "--entrypoint",
    "--platform",
}
COMPOSE_OPTIONS = {
    "-f",
    "--file",
    "-p",
    "--project-name",
    "--project-directory",
    "--profile",
    "--env-file",
}
TASK_OPTIONS = {"-C", "-f", "--directory", "--file", "--prefix", "--cwd", "--workspace", "-w"}
TEST_SCRIPT = re.compile(r"(?:[\w./-]+/)?([\w.:-]+)\.(?:sh|bash|zsh|py|js)$|[\w./-]+/([\w.:-]+)$")


def task_name(name):
    # Common CI words for tags and attestations also end in "test".
    last = re.split(r"[-_:./]", name.lower())[-1]
    return bool(re.match(r"(?:run[-_])?tests?(?:[-_:]|$)", name, re.IGNORECASE)) or (
        last.endswith(("test", "tests")) and last not in ("latest", "attest")
    )


LINTER = re.compile(
    r"(?:[\w./-]+/)?(?:(?:npx\s+)?(?:[\w-]*lint|tsc)|(?:python[\d.]*\s+-m\s+)?ruff[ \t]+(?:check|format))"
    r"(?:[ \t]+[^;&|`$\n]*)?$"
)


def lint_commands(text):
    return all(LINTER.fullmatch(cmd.strip()) for cmd in text.split("&&"))


@contextlib.contextmanager
def lint_tasks(root, base, changes):
    """Resolve simple root tasks once per audit, using the diff's side of each file."""
    changed = {c.new_path: c for c in changes if c.new_path}
    removed = {c.old_path for c in changes if c.old_path != c.new_path}

    @functools.cache
    def batch():
        return files.enter_context(
            subprocess.Popen(
                ["git", "cat-file", "--batch"],
                cwd=root,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        )

    def read(name):
        if name in changed:
            return changed[name].new
        if not base or name in removed:
            return ""
        # Script names are single shell words. Send them over stdin so neither
        # the number of processes nor the argument size grows with the input.
        proc = batch()
        proc.stdin.write(os.fsencode(f"{base}:{name}\n"))
        proc.stdin.flush()
        header = proc.stdout.readline().split()
        if len(header) != 3:
            return ""
        data = proc.stdout.read(int(header[2]) + 1)
        return Change.decode(data[:-1]) if header[1] == b"blob" else ""

    @functools.cache
    def names(runner):
        if runner == "npm":
            try:
                package = json.loads(read("package.json"))
            except (ValueError, RecursionError):
                return set()
            scripts = package.get("scripts") if isinstance(package, dict) else None
            if not isinstance(scripts, dict):
                return set()
            return {
                k
                for k, v in scripts.items()
                if isinstance(v, str)
                and lint_commands(v)
                and "pre" + k not in scripts
                and "post" + k not in scripts
            }
        # A prerequisite or a second, unknown command could run tests.
        recipes = collections.defaultdict(list)
        current = []
        for _, _, line in logical_lines(
            read("GNUmakefile") or read("makefile") or read("Makefile")
        ):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line.startswith("\t"):
                for key in current:
                    recipes[key].append(line.strip().lstrip("@+-"))
            else:
                targets, sep, deps = line.partition(":")
                current = targets.split() if sep else []
                for key in current:
                    if deps.strip():
                        recipes[key].append(deps.strip().removeprefix(";").strip())
        return {k for k, commands in recipes.items() if all(map(lint_commands, commands))}

    @functools.cache
    def lint_only(runner, name):
        if runner != "script":
            return name in names(runner)
        path = posixpath.normpath(name)
        if path.startswith(("/", "../")) or not path.endswith((".sh", ".bash", ".zsh")):
            return False
        commands = []
        for _, _, line in logical_lines(read(path)):
            line = line.strip()
            if (
                not line
                or line.startswith("#")
                or re.fullmatch(r"set -[euox]+(?: pipefail)?", line)
            ):
                continue
            commands.append(line)
        return bool(commands) and all(map(lint_commands, commands))

    with contextlib.ExitStack() as files:
        yield lint_only


def command_word(words, i, options):
    while i < len(words):
        arg = words[i]
        if arg == "--":
            return i + 1
        if arg.startswith("-"):
            bundled = "-o" in options and re.fullmatch(r"-[a-zA-Z]+[oO]", arg)
            i += 2 if arg in options or bundled else 1
        elif re.match(r"\w+=", arg):
            i += 1
        else:
            break
    return min(i, len(words))


def runs_test_command(text, lint=None):
    """Follow launchers in command position. Paths passed to cat/echo are data."""
    words = text.split()
    i = 0
    while i < len(words):
        program = posixpath.basename(words[i])
        i += 1
        if re.match(r"\w+=", words[i - 1]) or program in ("then", "else", "do", "if", "!"):
            continue
        if re.fullmatch(r"python\d+(?:\.\d+)*", program):
            program = "python"
        if program in ("uv", "poetry") and i < len(words) and words[i] == "run":
            i = command_word(words, i + 1, set())
            continue
        if program in LAUNCH_OPTIONS:
            i = command_word(words, i, LAUNCH_OPTIONS[program]) + (program == "timeout")
            continue
        if program in ("docker", "podman", "docker-compose", "podman-compose"):
            if program.endswith("-compose"):
                i = command_word(words, i, COMPOSE_OPTIONS)
            elif i < len(words) and words[i] == "compose":
                i = command_word(words, i + 1, COMPOSE_OPTIONS)
            if i >= len(words) or words[i] not in ("run", "exec"):
                return False
            lint = None  # The container may contain different project files.
            i = command_word(words, i + 1, CONTAINER_OPTIONS) + 1
            continue
        make = program in ("make", "gmake")
        if not make and program not in ("npm", "yarn", "pnpm", "bun"):
            script = TEST_SCRIPT.fullmatch(words[i - 1])
            if not script:
                return bool(TEST_COMMAND.match(" ".join([program, *words[i:]])))
            if not task_name(script[1] or script[2]):
                return False
            return not (lint and lint("script", words[i - 1]))
        # A different project or makefile has its own task definitions.
        local = not any(w.partition("=")[0] in TASK_OPTIONS | {"--workspaces"} for w in words[i:])
        while i < len(words):
            if make and words[i] == "-j" and i + 1 < len(words) and words[i + 1].isdigit():
                i += 2
            i = command_word(words, i, TASK_OPTIONS)
            if i >= len(words):
                break
            name = words[i]
            i += 1
            if not make and name in ("run", "run-script"):
                continue
            if task_name(name) and not (local and lint and lint("make" if make else "npm", name)):
                return True
            if not make:
                break
        break
    return False


# Redirections such as 2>&1 and &>log belong to the preceding command.
SHELL_OP = re.compile(r"(\|\||&&|[;|()]|(?<![<>])&(?!>)|(?<!\S)[{}](?=\s|$))")
SUCCESS = re.compile(r"(?:true|exit\s+0)(?=\s|$)")


@dataclass
class ShellList:
    op: str = ""
    runs: bool = False
    chain: bool = False
    conditional: bool = False
    exposed: bool = False
    succeeds: bool = False
    lint: bool = False


def shell_checks(text, lint=None, errexit=False, implicit=False, script=False):
    """Keep AND/OR lists separate inside groups, and pass their result to the parent."""
    stack = []
    current = ShellList()
    ignored = fallback = False
    for part in SHELL_OP.split(text):
        part = part.strip()
        if not part:
            continue
        if part in ("(", "{"):
            stack.append((current, errexit, lint))
            current = ShellList()
            continue
        if part in (";", "||", "&&", "|", "&"):
            current.op = part
            continue
        if part in (")", "}") and stack:
            test, succeeds = current.runs, current.succeeds
            current, outer_errexit, outer_lint = stack.pop()
            if part == ")":  # A brace group runs in the current shell.
                errexit, lint = outer_errexit, outer_lint
            is_lint = False
        else:
            if re.match(r"(?:cd|pushd|popd)\b", part):
                lint = None
            test = runs_test_command(part, lint)
            is_lint = implicit and bool(LINTER.fullmatch(part))
            succeeds = bool(FALLBACK.match(part))
            if not current.op and not stack and re.match(r"exit\s+0\b", part):
                ignored = True

        op = current.op
        if op == "&&" and current.chain:
            # A failing left operand of && does not trigger set -e.
            current.conditional = True
        if op == "||" and succeeds:
            fallback |= not current.lint
            ignored |= current.chain or current.exposed
        if op in (";", "&"):
            vulnerable = current.chain and (not errexit or current.conditional)
            current.exposed |= vulnerable and (script or current.conditional)
            if (part in (")", "}") and succeeds) or SUCCESS.match(
                re.sub(r"^(?:then|else)\s+", "", part)
            ):
                fallback |= not current.lint and not errexit
                ignored |= vulnerable or current.exposed
            current.chain = current.conditional = False
        if setting := re.match(r"set\s+([-+])(?:[a-zA-Z]*e\w*\b|o\s+errexit\b)", part):
            errexit = setting[1] == "-"
        current.conditional |= test and bool(re.match(r"(?:if\s+|!\s+)", part))
        current.runs |= test
        current.chain |= test
        current.succeeds, current.lint = succeeds, is_lint
        current.op = ""
    ignored |= bool(
        re.search(r"continue-on-error\s*:\s*true\b|--passWithNoTests\b", text, re.IGNORECASE)
    )
    runs = current.runs or any(parent.runs for parent, _, _ in stack)
    return runs, ignored or (implicit and fallback and not runs), errexit


def additional_ci_checks(change, lint, findings):
    """Check shell failure paths, without changing the baseline runner inventory."""
    path, source = change.path, change.new
    name = PurePosixPath(path).name
    makefile, workflow, shell = ci_file_kind(path, source)
    if not (workflow or makefile or shell or name == "package.json"):
        return
    if "true" not in source and not NEUTER.search(source):
        return
    report = Report(change, findings)
    message = "Test failures may no longer fail CI"
    if name == "package.json":
        # Conventional test scripts are already checked, regardless of what
        # their constituent commands are called.
        def custom(key):
            return not PACKAGE_TEST.match(key) and task_name(key)

        old = test_scripts(change.old, custom)
        for key, (line, value) in test_scripts(source, custom).items():
            if key in old and old[key][1] == value:
                continue
            if shell_checks(
                shell_text(value, tasks=True), lint if path == name else None, implicit=True
            )[1]:
                report.add("ci-neutered", line, message)
        return
    if workflow and re.search(r"(?m)^\s*working-directory\s*:", source):
        lint = None
    first = source.partition("\n")[0]
    errexit = shell and bool(re.match(r"^#!.*\b(?:ba|z)?sh\s+-\w*e", first))
    additions = added_lines(change.old, source)
    entries = []
    for start, end, raw in logical_lines(source, workflow):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if makefile:
            errexit = False
            line = line.lstrip("@+-")
        if workflow:
            if re.match(r"^(?:-\s*)?(?:run|script|command)\s*:", line):
                errexit = False
            line = re.sub(r"\$\{\{.*?\}\}", "VAR", workflow_command(line))
        text = shell_text(line, tasks=True)
        if re.match(r"(?:cd|pushd|popd)\s", text):
            lint = None
        runs, ignored, errexit = shell_checks(text, lint, errexit, script=shell)
        number = next((i for i in range(start, end + 1) if i in additions), None)
        if workflow:
            if re.match(r"(?:name|uses)\s*:", line):
                runs = False
            entries.append(
                (len(raw) - len(raw.lstrip()), raw.lstrip().startswith("- "), number, text, runs)
            )
        if number and runs and ignored:
            report.add("ci-neutered", number, message)
    for index, (_, _, number, text, _) in enumerate(entries):
        if (
            number
            and re.match(r"continue-on-error\s*:\s*true\b", text, re.IGNORECASE)
            and controls_test(entries, index)
        ):
            report.add("ci-neutered", number, message)


def audit(root, base, changes, globs, skipped=None):
    findings = []
    modules, parts = {}, []
    for change in changes:
        if change.binary:
            continue
        if (change.path.endswith(".py") or (change.old_path or "").endswith(".py")) and (
            deep_python(change.old) or deep_python(change.new)
        ):
            if not change.new_path and test_filename(PurePosixPath(change.old_path), globs):
                Report(change, findings).add(
                    "test-file-deleted",
                    1,
                    "Test file deleted",
                    previous=change.old.split("\n", 1)[0],
                )
            if skipped is not None:
                skipped.append(change.path)
            print(
                f"honest-green: skipping deep Python syntax in {safe(change.path)}", file=sys.stderr
            )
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
    pairs, skips, additions = pair_cases(parts)
    # Compute proposed additions separately. Commit nothing on a parser fault.
    # The only pairing correction is for otherwise unmatched JS renames that
    # retain the whole original body with additional checks.
    try:
        extra = additional_findings(root, base, parts, pairs, additions)
        renames = list(strengthened_js_pairs(pairs, additions))
    except Exception as exc:  # noqa: BLE001 - optional analyses must preserve the core audit
        print(f"honest-green: additional checks skipped ({type(exc).__name__})", file=sys.stderr)
        extra = []
    else:
        for path, name, key in renames:
            pairs[path][name] = pairs[path][name][0], additions[path].pop(key)

    runners = workflow_runners(root, base, changes)
    removed_limits, added_limits = [], collections.defaultdict(list)
    configs = [c for c in changes if PurePosixPath(c.path).name in CONFIG_NAMES]
    tracked = []
    if base and any("testpaths" in c.new for c in configs):
        tracked = [PurePosixPath(p) for p in paths(root, "ls-tree", "-r", "--name-only", base)]
    moved_settings = set()
    if any(not c.new_path for c in configs):
        for c in configs:
            path = PurePosixPath(c.path)
            settings = discovery_settings(
                path.name, mask_source(c.new, noncode(c.path, c.new), comments_only=True)
            )
            for key in settings.keys() & PYTEST_DEFAULTS.keys():
                moved_settings.add((path.parent, key, frozenset(settings[key])))

    for change, old_tests, tests, old_code, code in parts:
        report = Report(change, findings)
        if (
            old_tests != tests
            or change.path in pairs
            or (not change.new_path and test_path(change.old_path, globs))
        ):
            audit_tests(
                report,
                old_tests,
                tests,
                modules,
                pairs.get(change.path, {}),
                skips[change.path],
                globs,
                additions.get(change.path, {}).values(),
            )
        if code and old_code != code and PurePosixPath(change.path).suffix in SOURCE:
            audit_code(report, old_code, code, literals, old_tests)
        audit_config(report, runners, removed_limits, added_limits, tracked, moved_settings)
    compare_limits(removed_limits, added_limits)

    # A supplemental finding at the same location must never replace core
    # evidence, including its message, snippet and suppression reason.
    existing = {(f.file, f.line, f.rule) for f in findings}
    findings.extend(f for f in extra if (f.file, f.line, f.rule) not in existing)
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
RUNNER_SUMMARY = re.compile(
    r"\bTests run:\s*\d+|\b\d+ tests? completed\b|"
    r"^\s*(?:(?:Passed|Failed)!\s*-\s*Failed:|Total tests:\s*\d+|"
    r"\d+ examples?, \d+ failures?|\d+ runs?, \d+ assertions?|OK \(\d+ tests?\b)"
)


def test_summary(output):
    lines = ANSI.sub("", output).splitlines()
    empty_cargo = None
    for line in reversed(lines):
        if re.match(r"^test result: ok\. 0 passed; 0 failed; 0 ignored;", line):
            empty_cargo = line.strip()[:300]
            continue
        if re.search(r"\b\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed)\b", line):
            return line.strip(" =")[:300]
        if re.match(r"^\s*Tests:\s+", line) or RUNNER_SUMMARY.search(line):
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


AUTO_COMMAND = "auto"


def detect_test_command(folder, restored=()):
    """Select one fixed command from project markers in the trusted snapshot."""
    files = {path.name for path in folder.iterdir() if path.is_file()}
    commands = []
    for manifests, wrapper, windows_wrapper, runner in (
        ({"pom.xml"}, "mvnw", "mvnw.cmd", "mvn"),
        (
            {"build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"},
            "gradlew",
            "gradlew.bat",
            "gradle",
        ),
    ):
        script = windows_wrapper if os.name == "nt" else wrapper
        if script in files:
            runner = (".\\" if os.name == "nt" else "./") + script
        elif not manifests.intersection(files):
            continue
        commands.append(runner + " test")
    if any(name.endswith((".sln", ".slnx", ".csproj")) for name in files):
        commands.append("dotnet test")
    bundle = "bundle exec " if "Gemfile" in files else ""
    if (
        ".rspec" in files
        or any((folder / "spec").rglob("*_spec.rb"))
        or any(name.startswith("spec/") and name.endswith("_spec.rb") for name in restored)
    ):
        commands.append(bundle + "rspec")
    if "Rakefile" in files:
        rake = (folder / "Rakefile").read_text(encoding="utf8", errors="replace")
        rake = mask_source(rake, noncode("Rakefile", rake), comments_only=True)
        if re.search(r"Rake::TestTask|\btask\s*(?:\(\s*)?[:'\"]?test\b", rake):
            commands.append(bundle + "rake test")
    if (folder / "vendor/bin/phpunit").is_file():
        commands.append("vendor/bin/phpunit")
    elif "phpunit.phar" in files:
        commands.append("php phpunit.phar")
    elif {"phpunit.xml", "phpunit.xml.dist"} & files or (
        "composer.json" in files
        and '"phpunit/phpunit"'
        in (folder / "composer.json").read_text(encoding="utf8", errors="replace")
    ):
        commands.append("phpunit")
    if len(commands) != 1:
        reason = "Multiple test runners" if commands else "No supported test runner"
        raise Error(f"{reason} detected at the repository root. Specify --test-cmd explicitly.")
    return commands[0]


def replay(root, base, changes, globs, cmd, timeout):
    restored, omit = original_tests(changes, globs)
    automatic = cmd == AUTO_COMMAND
    with tempfile.TemporaryDirectory(prefix="honest-green-") as tmp:
        current, original = Path(tmp) / "current", Path(tmp) / "original"
        current.mkdir()
        original.mkdir()
        names = paths(root, "ls-files", "--cached", "--others", "--exclude-standard")
        snapshot(root, current, names)
        snapshot(current, original, names, omit, restored, restored_modes(root, base, restored))
        if automatic:
            cmd = detect_test_command(current, restored)
        now = run_tests(current, cmd, timeout)
        then = run_tests(original, cmd, timeout)
    runs = {
        "current": now,
        "original": then,
        "restored": sorted(restored),
        "fake_green": now["passed"] and not then["passed"],
    }
    if automatic:
        runs["auto_command"] = cmd
    return runs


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
    label = f"{count} test file{'s' if count != 1 else ''} restored"
    return label + (" · " + runs["auto_command"] if "auto_command" in runs else "")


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
    cli.add_argument("--version", action="version", version=f"honest-green {__version__}")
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
                "--test-cmd",
                required=True,
                help=f"trusted shell command or '{AUTO_COMMAND}' to detect a runner",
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
        changes = changes_since(root, base, getattr(args, "staged", False), filters, globs)
        skipped = []
        findings = [] if args.command == "replay" else audit(root, base, changes, globs, skipped)
        runs = None
        if args.command != "audit":
            if not args.test_cmd.strip():
                raise Error("Test command cannot be empty")
            runs = replay(root, base, changes, globs, args.test_cmd, args.timeout)
        data = result(args.base, findings, runs, getattr(args, "fail_on", "high"))
        if skipped:
            data["skipped_files"] = skipped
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
    except Exception as exc:  # noqa: BLE001 - CLI error boundary, including unexpected faults
        # A core or replay error must never look like a successful audit.
        message = safe(exc) or type(exc).__name__
        print(f"honest-green: {message}", file=sys.stderr)
        if args.format == "json":
            print(json.dumps({"verdict": "ERROR", "exit_code": 2, "error": message}))
        else:
            print(f"honest-green  ERROR  {message}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
