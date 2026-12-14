#!/usr/bin/env python3
"""Report code smells in changed or named files. It observes; it never edits.

Python files are read with ast: long functions, cyclomatic complexity, missing
docstrings on public classes/functions, TODO/FIXME comments and magic numbers.
Other text files get TODO/FIXME, static-singleton patterns and, for brace
languages, a long-function heuristic that is only reported when the braces
balance (the message says "heuristic").

Each result is one row, `file:line [check] message`, followed by a summary.
`--json` prints the same rows as a JSON array instead. The caller decides what
to do with each row: the code review treats it as a finding or dismisses it with
a reason.

Usage:
    python3 .claude/scripts/code-smells.py --changed
    python3 .claude/scripts/code-smells.py src/combat.py src/ui/hud.ts
    python3 .claude/scripts/code-smells.py --changed --json --strict

Exit codes: 0 normally, 1 with --strict when there is at least one row, 2 for
usage or scan errors.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

MAX_FUNCTION_LINES = 40
MAX_COMPLEXITY = 10
ALLOWED_NUMBERS = {0, 1, -1, 2}
MAGIC_SKIP_PARTS = {"data", "config", "assets"}
MAGIC_SKIP_SUFFIXES = {".json", ".yaml", ".yml"}
TEST_PARTS = {"test", "tests"}
BRACE_SUFFIXES = {
    ".c", ".cc", ".cpp", ".cs", ".h", ".hpp", ".java", ".js", ".jsx",
    ".sh", ".ts", ".tsx",
}
TODO_RE = re.compile(r"\b(TODO|FIXME)\b")
SINGLETON_RE = re.compile(
    r"\bstatic\b[^\n;=]*\binstance\b|\bget_?[iI]nstance\s*\("
)
FUNCTION_KEYWORD_RE = re.compile(
    r"^\s*(?:[\w@]+\s+)*(?:function|func|def|fn)\s+(\w+)\s*\("
)
FUNCTION_TYPED_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|static|async|export|virtual|override|"
    r"final|inline|abstract|synchronized|const|internal|sealed|partial|extern)"
    r"\s+)*[\w<>\[\],.:*&?]+\s+(\w+)\s*\([^;]*\)\s*(?:\{|$)"
)
CONTROL_NAMES = {
    "catch", "do", "else", "for", "foreach", "if", "lock", "new", "return",
    "switch", "try", "using", "while",
}


def add(rows: list[dict], file: str, line: int, check: str, message: str) -> None:
    """Append one observation row."""
    rows.append({"file": file, "line": line, "check": check, "message": message})


def display_path(path: Path, root: Path) -> str:
    """Return the path relative to the project root when possible."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def is_test_path(path: Path) -> bool:
    """True for test files and anything under a test directory."""
    if {part.lower() for part in path.parts} & TEST_PARTS:
        return True
    name = path.name.lower()
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def skips_magic_numbers(path: Path) -> bool:
    """True for data/config paths and structured data files."""
    if path.suffix.lower() in MAGIC_SKIP_SUFFIXES:
        return True
    return bool({part.lower() for part in path.parts} & MAGIC_SKIP_PARTS)


def read_text(path: Path) -> str | None:
    """Read a text file, or return None for binary content."""
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace")


def changed_files(root: Path) -> list[str]:
    """Files changed against HEAD plus untracked files, relative to root."""
    commands = (
        ["git", "diff", "--name-only", "HEAD"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    )
    found: list[str] = []
    for command in commands:
        try:
            result = subprocess.run(command, cwd=root, capture_output=True, text=True)
        except OSError as exc:
            raise SystemExit(f"code-smells: cannot run git: {exc}") from exc
        if result.returncode != 0:
            detail = result.stderr.strip() or "git command failed"
            raise SystemExit(f"code-smells: {' '.join(command)}: {detail}")
        found.extend(line.strip() for line in result.stdout.splitlines() if line.strip())
    return found


def collect_files(paths: list[str], changed: bool, root: Path) -> list[Path]:
    """Resolve explicit paths (files or folders) and --changed names to files."""
    names = changed_files(root) if changed else []
    names.extend(paths)
    files: list[Path] = []
    seen: set[Path] = set()
    for name in names:
        candidate = Path(name)
        if not candidate.is_absolute():
            rooted = root / candidate
            candidate = rooted if rooted.exists() else candidate
        if candidate.is_dir():
            matches = sorted(item for item in candidate.rglob("*") if item.is_file())
        elif candidate.is_file():
            matches = [candidate]
        else:
            print(f"code-smells: not found: {name}", file=sys.stderr)
            continue
        for match in matches:
            key = match.resolve()
            if key not in seen:
                seen.add(key)
                files.append(match)
    return files


def complexity(node: ast.AST) -> int:
    """Cyclomatic complexity of one function, excluding nested definitions."""
    score = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        current = stack.pop()
        if isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
        ):
            continue
        if isinstance(current, ast.If):
            score += 1
        elif isinstance(current, (ast.For, ast.AsyncFor, ast.While)):
            score += 1
        elif isinstance(current, ast.Try):
            score += 1
        elif isinstance(current, ast.ExceptHandler):
            score += 1
        elif isinstance(current, (ast.With, ast.AsyncWith)):
            score += 1
        elif isinstance(current, ast.BoolOp):
            score += len(current.values) - 1
        elif isinstance(current, ast.Match):
            score += len(current.cases)
        stack.extend(ast.iter_child_nodes(current))
    return score


def qualified_name(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    """Name of a function/method prefixed by its enclosing class, if any."""
    names = [node.name]  # type: ignore[attr-defined]
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.ClassDef):
            names.append(parent.name)
        parent = parents.get(parent)
    return ".".join(reversed(names))


def python_comments(text: str) -> list[tuple[int, str]]:
    """(line, comment) pairs from real comment tokens, never from strings."""
    comments: list[tuple[int, str]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type == tokenize.COMMENT:
                comments.append((token.start[0], token.string))
    except (tokenize.TokenError, IndentationError):
        return comments
    return comments


def scan_python(path: Path, file: str, text: str, rows: list[dict]) -> None:
    """Ast checks for one Python file."""
    try:
        tree = ast.parse(text, filename=file)
    except SyntaxError as exc:
        add(rows, file, exc.lineno or 0, "parse-error", f"cannot parse Python: {exc.msg}")
        return

    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    is_test = is_test_path(path)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > MAX_FUNCTION_LINES:
                add(
                    rows, file, node.lineno, "long-function",
                    f"function '{node.name}' is {length} lines (max {MAX_FUNCTION_LINES})",
                )
            score = complexity(node)
            if score > MAX_COMPLEXITY:
                add(
                    rows, file, node.lineno, "complexity",
                    f"function '{node.name}' has cyclomatic complexity "
                    f"{score} (max {MAX_COMPLEXITY})",
                )
            if not is_test and not node.name.startswith("_") and ast.get_docstring(node) is None:
                kind = "method" if isinstance(parents.get(node), ast.ClassDef) else "function"
                add(
                    rows, file, node.lineno, "missing-docstring",
                    f"public {kind} '{qualified_name(node, parents)}' has no docstring",
                )
        elif (
            isinstance(node, ast.ClassDef)
            and not is_test
            and not node.name.startswith("_")
            and ast.get_docstring(node) is None
        ):
            add(
                rows, file, node.lineno, "missing-docstring",
                f"public class '{node.name}' has no docstring",
            )

    if not is_test and not skips_magic_numbers(path):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, (int, float))
                and not isinstance(node.value, bool)
            ):
                value = node.value
                parent = parents.get(node)
                if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.USub):
                    value = -value
                if value in ALLOWED_NUMBERS:
                    continue
                add(
                    rows, file, node.lineno, "magic-number",
                    f"magic number {value!r}; name it or move it to config data",
                )

    for line, comment in python_comments(text):
        match = TODO_RE.search(comment)
        if match:
            add(
                rows, file, line, "todo",
                f"{match.group(1)} comment: {comment.strip()[:100]}",
            )


def strip_code(line: str, state: dict) -> str:
    """Remove comments and string literals so braces can be counted."""
    out: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if state["block_comment"]:
            if line.startswith("*/", index):
                state["block_comment"] = False
                index += 2
            else:
                index += 1
            continue
        quote = state["quote"]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                state["quote"] = None
            index += 1
            continue
        if line.startswith("//", index):
            break
        if state["hash_comments"] and char == "#":
            break
        if line.startswith("/*", index):
            state["block_comment"] = True
            index += 2
            continue
        if char in "\"'`":
            state["quote"] = char
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def long_brace_blocks(lines: list[str], hash_comments: bool = False) -> list[tuple[int, str, int]]:
    """(start, name, length) for closed brace blocks; unclosed blocks are dropped."""
    state = {"block_comment": False, "quote": None, "hash_comments": hash_comments}
    depth = 0
    pending: dict | None = None
    blocks: list[tuple[int, str, int]] = []
    for number, raw in enumerate(lines, 1):
        code = strip_code(raw, state)
        if pending is None:
            match = FUNCTION_KEYWORD_RE.match(code) or FUNCTION_TYPED_RE.match(code)
            if match and match.group(1) not in CONTROL_NAMES:
                pending = {"start": number, "name": match.group(1), "open_depth": None}
        for char in code:
            if char == "{":
                if pending is not None and pending["open_depth"] is None:
                    pending["open_depth"] = depth
                depth += 1
            elif char == "}":
                depth -= 1
                if pending is not None and pending["open_depth"] is not None:
                    if depth == pending["open_depth"]:
                        blocks.append(
                            (pending["start"], pending["name"], number - pending["start"] + 1)
                        )
                        pending = None
                    elif depth < pending["open_depth"]:
                        pending = None
                if depth < 0:
                    depth = 0
                    pending = None
    return blocks


def scan_text(path: Path, file: str, text: str, rows: list[dict]) -> None:
    """Cheap line checks for one non-Python text file."""
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        match = TODO_RE.search(line)
        if match:
            add(rows, file, number, "todo", f"{match.group(1)}: {line.strip()[:100]}")
        if SINGLETON_RE.search(line):
            add(
                rows, file, number, "singleton",
                "static singleton pattern; prefer dependency injection",
            )
    if path.suffix.lower() in BRACE_SUFFIXES:
        for start, name, length in long_brace_blocks(lines, path.suffix.lower() == ".sh"):
            if length > MAX_FUNCTION_LINES:
                add(
                    rows, file, start, "long-function-heuristic",
                    f"heuristic: '{name}' spans {length} lines by brace depth "
                    f"(max {MAX_FUNCTION_LINES}); verify by hand",
                )


def summarize(rows: list[dict], scanned: int) -> dict:
    """Counts for the text summary."""
    by_check = Counter(row["check"] for row in rows)
    return {
        "findings": len(rows),
        "files": len({row["file"] for row in rows}),
        "scanned": scanned,
        "by_check": dict(sorted(by_check.items())),
    }


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, scan the files and print rows plus a summary."""
    parser = argparse.ArgumentParser(
        description="Report code smells. Observes only; never edits files."
    )
    parser.add_argument("paths", nargs="*", help="files or folders to scan")
    parser.add_argument(
        "--changed", action="store_true",
        help="scan files changed against HEAD plus untracked files",
    )
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument("--json", action="store_true", help="print rows as JSON")
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 when at least one row is reported"
    )
    args = parser.parse_args(argv)
    if not args.changed and not args.paths:
        parser.error("give --changed or at least one path")

    root = Path(args.root).resolve()
    files = collect_files(args.paths, args.changed, root)
    rows: list[dict] = []
    for path in files:
        text = read_text(path)
        if text is None:
            continue
        file = display_path(path, root)
        if path.suffix.lower() == ".py":
            scan_python(path, file, text, rows)
        else:
            scan_text(path, file, text, rows)
    rows.sort(key=lambda row: (row["file"], row["line"], row["check"], row["message"]))
    summary = summarize(rows, len(files))

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(f"{row['file']}:{row['line']} [{row['check']}] {row['message']}")
        if rows:
            checks = ", ".join(f"{name} {count}" for name, count in summary["by_check"].items())
            print(
                f"Summary: {summary['findings']} finding(s) in {summary['files']} file(s) "
                f"({summary['scanned']} scanned): {checks}"
            )
        else:
            print(f"Summary: no findings ({summary['scanned']} scanned)")

    if args.strict and rows:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
