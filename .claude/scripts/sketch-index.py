#!/usr/bin/env python3
"""Index and validate the architecture sketches in docs/architecture/sketches/.

Each sketch is a markdown file with a header block (Status, Owner, Supersedes,
Superseded by) and eight required sections. This script reads every sketch once
and prints one table row per file, then the problems it found:

    Sketch | Status | Supersedes | Superseded by | Missing sections | Ordering

Checks:
    status                Status is present and one of proposed/accepted/superseded
    status-placeholder    Status is still a template placeholder
                          (e.g. "proposed | accepted | superseded", "[...]", TBD)
    superseded-no-successor
                          a superseded sketch names no successor in Superseded by
    successor-missing     Superseded by names a sketch that does not exist
    supersedes-missing    Supersedes names a sketch that does not exist
    cycle                 two or more sketches supersede each other in a loop
    required-section      an accepted sketch is missing a required section
    stale-proposed        a proposed sketch was last modified more than 30 days
                          ago (WARNING; sketches carry no date, so the file
                          modification time is the age signal)
    back-pointer          one sketch names another in Supersedes/Superseded by
                          but the other does not point back (WARNING)

The fix order proposes what to resolve first: accepted sketches, then proposed
sketches with no open dependency, then blocked sketches grouped by the sketch
blocking them. A sketch is blocked when it is superseded by another sketch or
supersedes one that is still waiting: the successor is resolved first.

Usage:
    python3 .claude/scripts/sketch-index.py --root .
    python3 .claude/scripts/sketch-index.py --root . --json
    python3 .claude/scripts/sketch-index.py --root . --strict

Exit codes: 0 clean (or errors without --strict), 1 errors with --strict.
Warnings never fail the run. Never edits a sketch.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

SKETCH_DIR = "docs/architecture/sketches"
REQUIRED_SECTIONS = (
    "Context",
    "Module boundaries",
    "Interfaces (contracts)",
    "Data flow",
    "Dependency direction",
    "Risks",
    "Alternatives considered",
    "Decision",
)
STATUSES = ("proposed", "accepted", "superseded")
STALE_DAYS = 30
NONE_VALUES = {"", "-", "none", "n/a", "na", "no", "null"}
SEVERITY_ORDER = {"error": 0, "warning": 1}
FIELD = re.compile(
    r"^\s*(?:\*\*)?(status|owner|supersedes|superseded by)(?:\*\*)?\s*:\s*(?:\*\*)?\s*(.*)$",
    re.IGNORECASE,
)
HEADING = re.compile(r"^(#+)\s+(.*)$")
FENCE = re.compile(r"^(`{3,}|~{3,})")
PLACEHOLDER = re.compile(r"[\[\]<>|]|\.\.\.")
REF_SPLIT = re.compile(r"\s*(?:,|;|\band\b)\s*")
MD_NAME = re.compile(r"([A-Za-z0-9._-]+\.md)\b")
REF_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def visible_lines(lines: list[str]) -> list[tuple[int, str]]:
    """(0-based line number, line) for lines outside fenced code blocks."""
    visible: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0
    for number, line in enumerate(lines):
        match = FENCE.match(line.lstrip())
        if fence_char:
            if match and match.group(1)[0] == fence_char and len(match.group(1)) >= fence_len:
                fence_char = ""
            continue
        if match:
            fence_char, fence_len = match.group(1)[0], len(match.group(1))
            continue
        visible.append((number, line))
    return visible


def normalize_heading(text: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", text.strip().lower())
    return re.sub(r"\s+", " ", text).strip()


def header_fields(lines: list[str]) -> dict[str, str]:
    """First `Field: value` outside fences, header block before the first ## heading."""
    visible = visible_lines(lines)
    region_end = len(lines)
    for number, line in visible:
        if re.match(r"^##\s", line):
            region_end = number
            break

    fields: dict[str, str] = {}
    for start, stop in ((0, region_end), (region_end, len(lines))):
        for number, line in visible:
            if not start <= number < stop:
                continue
            match = FIELD.match(line)
            if not match:
                continue
            key = re.sub(r"\s+", " ", match.group(1).lower())
            fields.setdefault(key, match.group(2).strip())
    return fields


def references(value: str) -> list[str]:
    """Sketch names named in a Supersedes/Superseded by value; [] for none/placeholders."""
    cleaned = value.strip()
    if not cleaned or "[" in cleaned:
        return []
    names: list[str] = []
    for token in REF_SPLIT.split(cleaned):
        token = token.strip().strip("`*_ ")
        if not token or token.lower() in NONE_VALUES:
            continue
        match = MD_NAME.search(token)
        if match:
            token = match.group(1)
        else:
            token = token.split()[0]
        name = Path(token).stem if token.lower().endswith(".md") else token
        name = name.strip(".,;:`*_")
        if not name or name.lower() in NONE_VALUES or not REF_NAME.fullmatch(name):
            continue
        if name not in names:
            names.append(name)
    return names


def parse_status(raw: str) -> tuple[str, str, str]:
    """(status, check, message); check is empty when the status is valid."""
    cleaned = re.sub(r"[*_`]", "", raw).strip()
    if not cleaned:
        return "", "status", "missing Status line"
    if PLACEHOLDER.search(cleaned) or cleaned.lower() in {"tbd", "todo"}:
        return "", "status-placeholder", f"Status is still a template placeholder: {cleaned}"
    word = cleaned.split()[0].strip(".,;:").lower()
    if word not in STATUSES:
        return "", "status-unknown", (
            f"Status must be proposed/accepted/superseded: got {cleaned}"
        )
    return word, "", ""


def parse_sketch(root: Path, path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    fields = header_fields(lines)
    status, status_check, status_message = parse_status(fields.get("status", ""))

    present = {
        normalize_heading(match.group(2))
        for _, line in visible_lines(lines)
        if (match := HEADING.match(line))
    }
    missing = [name for name in REQUIRED_SECTIONS if normalize_heading(name) not in present]
    age = max(0, (date.today() - date.fromtimestamp(path.stat().st_mtime)).days)
    try:
        display = path.relative_to(root).as_posix()
    except ValueError:
        display = path.as_posix()

    return {
        "name": path.stem,
        "file": display,
        "status": status,
        "status_check": status_check,
        "status_message": status_message,
        "owner": fields.get("owner", ""),
        "supersedes": references(fields.get("supersedes", "")),
        "superseded_by": references(fields.get("superseded by", "")),
        "missing_sections": missing,
        "age_days": age,
        "ordering": "",
        "problems": [],
    }


def find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    """Supersession cycles as closed paths (a -> b -> a), each cycle once."""
    cycles: list[list[str]] = []
    seen: set[frozenset[str]] = set()
    color: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        color[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if color.get(nxt, 0) == 0:
                visit(nxt)
            elif color.get(nxt) == 1:
                cycle = stack[stack.index(nxt):]
                key = frozenset(cycle)
                if key not in seen:
                    seen.add(key)
                    cycles.append([*cycle, nxt])
        stack.pop()
        color[node] = 2

    for node in sorted(graph):
        if color.get(node, 0) == 0:
            visit(node)
    return cycles


def build_order(sketches: dict[str, dict], blocked: dict[str, set[str]]) -> list[tuple[str, str]]:
    """Fix order: accepted, then ready proposed, then blocked by blocking sketch."""
    order: list[tuple[str, str]] = []
    placed: set[str] = set()

    for name in sorted(n for n, s in sketches.items() if s["status"] == "accepted"):
        order.append((name, "accepted"))
        placed.add(name)
    for name in sorted(
        n for n, s in sketches.items() if s["status"] == "proposed" and not blocked.get(n)
    ):
        order.append((name, "ready"))
        placed.add(name)

    remaining = [name for name in sketches if name not in placed]
    while remaining:
        progressed = False
        for name in sorted(remaining, key=lambda n: (sorted(blocked.get(n, ())) or [""], n)):
            blockers = blocked.get(name, set())
            if all(blocker in placed or blocker not in sketches for blocker in blockers):
                reason = "blocked by " + ", ".join(sorted(blockers)) if blockers else "pending"
                order.append((name, reason))
                placed.add(name)
                remaining.remove(name)
                progressed = True
                break
        if not progressed:
            for name in sorted(remaining):
                blockers = blocked.get(name, set())
                reason = "blocked by " + ", ".join(sorted(blockers)) if blockers else "pending"
                order.append((name, reason))
            break
    return order


def print_table(sketches: dict[str, dict]) -> None:
    header = ["Sketch", "Status", "Supersedes", "Superseded by", "Missing sections", "Ordering"]
    rows = [header]
    for name in sorted(sketches):
        sketch = sketches[name]
        rows.append(
            [
                f"{name}.md",
                sketch["status"] or "-",
                ", ".join(sketch["supersedes"]) or "-",
                ", ".join(sketch["superseded_by"]) or "-",
                ", ".join(sketch["missing_sections"]) or "-",
                sketch["ordering"],
            ]
        )
    widths = [max(len(row[index]) for row in rows) for index in range(len(header))]
    for row in rows:
        cells = [cell.ljust(width) for cell, width in zip(row, widths, strict=True)]
        print("  ".join(cells).rstrip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index and validate architecture sketches.")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    directory = root / SKETCH_DIR
    paths = (
        sorted(p for p in directory.glob("*.md") if p.name.lower() != "readme.md")
        if directory.is_dir()
        else []
    )
    sketches = {sketch["name"]: sketch for sketch in (parse_sketch(root, p) for p in paths)}

    for sketch in sketches.values():
        if sketch["status_check"]:
            sketch["problems"].append(
                {
                    "severity": "error",
                    "check": sketch["status_check"],
                    "message": sketch["status_message"],
                }
            )
        if sketch["status"] == "superseded" and not sketch["superseded_by"]:
            sketch["problems"].append(
                {
                    "severity": "error",
                    "check": "superseded-no-successor",
                    "message": "superseded sketch names no successor in Superseded by",
                }
            )
        for target in sketch["superseded_by"]:
            if target not in sketches:
                sketch["problems"].append(
                    {
                        "severity": "error",
                        "check": "successor-missing",
                        "message": f"Superseded by names '{target}', which does not exist",
                    }
                )
        for target in sketch["supersedes"]:
            if target not in sketches:
                sketch["problems"].append(
                    {
                        "severity": "error",
                        "check": "supersedes-missing",
                        "message": f"Supersedes names '{target}', which does not exist",
                    }
                )
        if sketch["status"] == "accepted" and sketch["missing_sections"]:
            sketch["problems"].append(
                {
                    "severity": "error",
                    "check": "required-section",
                    "message": "accepted sketch is missing required section(s): "
                    + ", ".join(sketch["missing_sections"]),
                }
            )
        if sketch["status"] == "proposed" and sketch["age_days"] > STALE_DAYS:
            sketch["problems"].append(
                {
                    "severity": "warning",
                    "check": "stale-proposed",
                    "message": f"proposed sketch is {sketch['age_days']} days old "
                    f"(limit {STALE_DAYS})",
                }
            )

    for name, sketch in sketches.items():
        for target in sketch["supersedes"]:
            if target in sketches and name not in sketches[target]["superseded_by"]:
                sketch["problems"].append(
                    {
                        "severity": "warning",
                        "check": "back-pointer",
                        "message": f"{name} supersedes {target} but {target} does not "
                        "name it in Superseded by",
                    }
                )
        for target in sketch["superseded_by"]:
            if target in sketches and name not in sketches[target]["supersedes"]:
                sketch["problems"].append(
                    {
                        "severity": "warning",
                        "check": "back-pointer",
                        "message": f"{name} is superseded by {target} but {target} does not "
                        "name it in Supersedes",
                    }
                )

    blocked: dict[str, set[str]] = {name: set() for name in sketches}
    for name, sketch in sketches.items():
        for target in sketch["superseded_by"]:
            blocked[name].add(target)
        for target in sketch["supersedes"]:
            if target in blocked:
                blocked[target].add(name)

    for cycle in find_cycles(blocked):
        sketches[cycle[0]]["problems"].append(
            {
                "severity": "error",
                "check": "cycle",
                "message": "supersession cycle: " + " -> ".join(cycle),
            }
        )

    order = build_order(sketches, blocked)
    for index, (name, reason) in enumerate(order, 1):
        sketches[name]["ordering"] = f"#{index} {reason}"

    problems = [problem for name in sorted(sketches) for problem in sketches[name]["problems"]]
    problems.sort(
        key=lambda p: (SEVERITY_ORDER[p["severity"]], p["check"], p["message"])
    )
    counts = {"error": 0, "warning": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "sketches": [
                        {
                            "name": name,
                            "file": sketch["file"],
                            "status": sketch["status"],
                            "owner": sketch["owner"],
                            "supersedes": sketch["supersedes"],
                            "superseded_by": sketch["superseded_by"],
                            "missing_sections": sketch["missing_sections"],
                            "ordering": sketch["ordering"],
                            "blocked_by": sorted(blocked[name]),
                            "age_days": sketch["age_days"],
                            "problems": sketch["problems"],
                        }
                        for name, sketch in sorted(sketches.items())
                    ],
                    "problems": problems,
                    "counts": counts,
                    "fix_order": [{"sketch": f"{name}.md", "reason": reason} for name, reason in order],
                },
                indent=2,
            )
        )
    else:
        if sketches:
            print_table(sketches)
        else:
            print(f"No sketches under {SKETCH_DIR}")
        for problem in problems:
            print(f"{problem['severity'].upper():7} {problem['check']:24} {problem['message']}")
        if order:
            print()
            print("Fix order:")
            for index, (name, reason) in enumerate(order, 1):
                print(f"{index}. {name}.md ({reason})")
        print()
        print(
            f"sketch-index: {len(sketches)} sketch(es), "
            f"{counts['error']} error, {counts['warning']} warning"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
