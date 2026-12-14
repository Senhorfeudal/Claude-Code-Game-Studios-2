#!/usr/bin/env python3
"""Verify a /dev-story implementation against the story and the working tree.

Read-only: it never edits anything. It reads the story's ## Files list, ## Test
Evidence path, header Status and Type, then checks the files on disk, the UI
evidence folder and the git changes against what the story scoped.

Checks:
    files        every path in ## Files exists. A missing one is an ERROR
                 when the story is Complete (or Done), a NOTE otherwise
                 (In Progress and the other open statuses)
    test-evidence  the concrete test path in ## Test Evidence exists when
                 qa.level requires a test for the type (Logic and Integration
                 at standard/full, every type at full except UI/Visual/Feel,
                 which need a screenshot instead); at qa.level minimal it is
                 a NOTE. qa.level resolves from project.yaml: an explicit
                 qa.level wins, else modes.rigor expands to it, default minimal
    evidence     a UI or Visual/Feel story has
                 production/qa/evidence/<story-slug>/ with at least one image
                 (ERROR when it has none) and a stamp.txt (WARNING when absent)
    scope        `git -C <root> status --porcelain` against the story's
                 ## Files, the evidence folder, the story file and
                 production/sprint-status.yaml: a changed file outside that
                 set is OUT OF SCOPE (warning), a listed file not changed is
                 NOT CHANGED (info). A clean tree says so; no repository is a
                 NOTE

Usage:
    python3 .claude/scripts/dev-story-verify.py --story production/epics/core/story-001.md
    python3 .claude/scripts/dev-story-verify.py --story production/epics/core/story-001.md --root . --json --strict

Exit codes: 0 clean or warnings/notes only, 1 errors with --strict.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CLOSED_STATUSES = {"complete", "done"}
SURFACE_TYPES = ("ui", "visual/feel")
TEST_TYPES = ("logic", "integration")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
TEST_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".mjs", ".cpp", ".h", ".py", ".lua", ".rs", ".go"}
PATH_TOKEN = re.compile(
    r"[\w./<>-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|py|lua|rs|go)\b"
)
HEADING = re.compile(r"^(#+)\s+(.*)$")
ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
CHECK_ORDER = ("story", "files", "test-evidence", "evidence", "scope")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip()


def section(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading whose text starts with name, same level."""
    start = level = None
    for number, line in enumerate(lines):
        match = HEADING.match(line)
        if not match:
            continue
        if start is None:
            normalized = normalize(re.sub(r"[^A-Za-z0-9 ]+", " ", match.group(2)))
            if normalized.startswith(normalize(name)):
                start, level = number + 1, len(match.group(1))
            continue
        if len(match.group(1)) <= level:
            return lines[start:number]
    return lines[start:] if start is not None else None


def header_field(lines: list[str], name: str) -> str:
    for line in lines[:40]:
        match = re.search(
            rf"\*{{0,2}}{re.escape(name)}\*{{0,2}}:\s*([A-Za-z][A-Za-z/ -]*)", line, re.IGNORECASE
        )
        if match:
            return match.group(1).strip()
    return ""


def extract_path(text: str) -> str:
    quoted = re.findall(r"`([^`]+)`", text)
    candidate = quoted[0] if quoted else re.split(r"\s+[\u2014\u2013-]\s+", text, maxsplit=1)[0]
    return norm_path(candidate.strip().strip("`").rstrip(".,;:"))


def story_files(lines: list[str]) -> list[str] | None:
    block = section(lines, "Files")
    if block is None:
        return None
    items: list[str] = []
    for line in block:
        match = ITEM.match(line)
        if match and match.group(1).strip():
            items.append(extract_path(match.group(1)))
    return items


def test_paths(lines: list[str]) -> list[str] | None:
    block = section(lines, "Test Evidence")
    if block is None:
        return None
    paths: list[str] = []
    for token in PATH_TOKEN.findall("\n".join(block)):
        if "[" in token or "]" in token or token.startswith("."):
            continue
        if Path(token).suffix.lower() in TEST_SUFFIXES and token not in paths:
            paths.append(token)
    return paths


def clean_scalar(value: str) -> str:
    text = value.strip().strip("'\"")
    if not text or text.lower() in ("~", "null"):
        return ""
    if text.startswith("[") and text.endswith("]"):
        return ""
    return text


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path from the small YAML subset project.yaml uses."""
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if tuple(item for _, item in stack) == keys and value:
            return clean_scalar(value)
    return ""


def resolve_qa_level(root: Path) -> tuple[str, str]:
    config = root / "project.yaml"
    text = config.read_text(encoding="utf-8", errors="replace") if config.is_file() else ""
    explicit = yaml_scalar(text, ("qa", "level"))
    if explicit in ("minimal", "standard", "full"):
        return explicit, "project.yaml"
    rigor = yaml_scalar(text, ("modes", "rigor"))
    if rigor not in ("minimal", "standard", "full"):
        rigor = "minimal"
    return rigor, f"rigor:{rigor}"


def evidence_required(story_type: str, qa_level: str) -> bool:
    kind = normalize(story_type)
    if kind in SURFACE_TYPES:
        return True
    if qa_level == "minimal":
        return False
    if kind in TEST_TYPES:
        return True
    return qa_level == "full"


def resolve_path(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def root_relative(path: Path, root: Path) -> str:
    try:
        return norm_path(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return norm_path(path)


def unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            return str(json.loads(text))
        except json.JSONDecodeError:
            return text[1:-1]
    return text


def git_changed(root: Path) -> tuple[list[str] | None, str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, str(error)
    if result.returncode != 0:
        return None, result.stderr.strip() or f"git exited {result.returncode}"
    changed: list[str] = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        if " -> " in rest:
            old, new = rest.split(" -> ", 1)
            changed.extend([norm_path(unquote(old)), norm_path(unquote(new))])
        else:
            changed.append(norm_path(unquote(rest)))
    return changed, ""


def in_scope(changed: str, allowed_files: set[str], allowed_dirs: set[str]) -> bool:
    path = norm_path(changed)
    if path in allowed_files:
        return True
    if any(path.startswith(directory) for directory in allowed_dirs):
        return True
    return path.endswith("/") and any(item.startswith(path) for item in allowed_files)


def was_changed(listed: str, changed: list[str]) -> bool:
    path = norm_path(listed)
    for item in changed:
        item = norm_path(item)
        if item == path or (item.endswith("/") and path.startswith(item)):
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a /dev-story implementation.")
    parser.add_argument("--story", required=True, help="story file")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    story_path = Path(args.story)
    rows: list[dict] = []

    def add(status: str, check: str, message: str) -> None:
        rows.append({"status": status, "check": check, "message": message})

    status = story_type = ""
    qa_level, qa_source = resolve_qa_level(root)
    lines: list[str] = []
    if not story_path.is_file():
        add("error", "story", f"story not found: {args.story}")
    else:
        lines = story_path.read_text(encoding="utf-8", errors="replace").splitlines()
        status = header_field(lines, "Status")
        story_type = header_field(lines, "Type")
        add("ok", "story", f"read {args.story} (Status {status or '?'}, Type {story_type or '?'})")

    files = story_files(lines) if lines else None
    closed = normalize(status) in CLOSED_STATUSES
    if lines:
        if files is None:
            add("error", "files", "story has no ## Files section")
        elif not files:
            add("warning", "files", "## Files is empty")
        else:
            missing = [path for path in files if not resolve_path(root, path).exists()]
            for path in missing:
                add(
                    "error" if closed else "note",
                    "files",
                    f"listed file does not exist: {path} "
                    f"(Status {status or 'unknown'})",
                )
            if not missing:
                add("ok", "files", f"{len(files)} listed file(s), all exist")

        paths = test_paths(lines)
        required = evidence_required(story_type, qa_level)
        type_key = normalize(story_type)
        if paths is None:
            if required and type_key in TEST_TYPES:
                add("error", "test-evidence", f"no ## Test Evidence section ({story_type})")
        elif type_key in TEST_TYPES and required:
            if not paths:
                add(
                    "error",
                    "test-evidence",
                    f"no concrete test path in ## Test Evidence "
                    f"({story_type} at qa.level {qa_level})",
                )
            for path in paths:
                if not resolve_path(root, path).exists():
                    add("error", "test-evidence", f"test path does not exist: {path}")
                else:
                    add("ok", "test-evidence", f"{path} exists")
        elif paths:
            for path in paths:
                if not resolve_path(root, path).exists():
                    add(
                        "note",
                        "test-evidence",
                        f"test path does not exist: {path} (not required for "
                        f"{story_type or '?'} at qa.level {qa_level})",
                    )

        if type_key in SURFACE_TYPES:
            folder = root / "production/qa/evidence" / story_path.stem
            if not folder.is_dir():
                add("error", "evidence", f"no evidence folder: {norm_path(folder.relative_to(root))}")
            else:
                images = [
                    path
                    for path in folder.rglob("*")
                    if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
                ]
                if not images:
                    add("error", "evidence", f"no retained image in {norm_path(folder.relative_to(root))}")
                else:
                    add("ok", "evidence", f"{len(images)} image(s) in {norm_path(folder.relative_to(root))}")
                if not (folder / "stamp.txt").is_file():
                    add("warning", "evidence", f"no stamp.txt in {norm_path(folder.relative_to(root))}")
                else:
                    add("ok", "evidence", "stamp.txt present")

        changed, error = git_changed(root)
        if changed is None:
            add("note", "scope", f"git status unavailable: {error}")
        elif not changed:
            add("ok", "scope", "working tree is clean")
        else:
            allowed_files = {norm_path(path) for path in files or []}
            allowed_files.add(root_relative(story_path, root))
            allowed_files.add("production/sprint-status.yaml")
            allowed_dirs = {norm_path(f"production/qa/evidence/{story_path.stem}/")}
            for path in sorted(set(changed)):
                if not in_scope(path, allowed_files, allowed_dirs):
                    add("warning", "scope", f"OUT OF SCOPE: {path}")
            for path in files or []:
                if not was_changed(path, changed):
                    add("info", "scope", f"NOT CHANGED: {path}")

    counts = {"error": 0, "warning": 0, "note": 0, "info": 0, "ok": 0}
    rows.sort(
        key=lambda row: CHECK_ORDER.index(row["check"]) if row["check"] in CHECK_ORDER else len(CHECK_ORDER)
    )
    for row in rows:
        counts[row["status"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "story": str(story_path),
                    "root": str(root),
                    "status": status,
                    "type": story_type,
                    "qa_level": {"value": qa_level, "source": qa_source},
                    "rows": rows,
                    "counts": counts,
                },
                indent=2,
            )
        )
    else:
        print(
            f"dev-story-verify: {args.story} · Status {status or '?'} · "
            f"Type {story_type or '?'} · qa.level {qa_level} ({qa_source})"
        )
        for row in rows:
            print(f"{row['status'].upper():8} {row['check']:14} {row['message']}")
        print(
            f"SUMMARY: {len(rows)} check(s) · {counts['error']} error · "
            f"{counts['warning']} warning · {counts['note']} note · "
            f"{counts['info']} info · {counts['ok']} ok"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
