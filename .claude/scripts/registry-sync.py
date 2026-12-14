#!/usr/bin/env python3
"""Compare the entity registry with one GDD and report drift.

/design-system writes registry entries in Phase 5, then the GDD keeps
changing. This script joins the two sources deterministically, without a YAML
library: it reads design/registry/entities.yaml tolerantly (sections holding
block lists; entries starting `- name:`; fields `value:`, `source:`,
`referenced_by:` as a block list or flow list, `revised:`; comments, quotes and
block scalars ignored) and compares it with the GDD text.

Findings:
- ORPHAN REGISTRY ENTRY (error): an entry whose `source:` is this GDD but whose
  name no longer appears in it.
- VALUE MISMATCH (error): an entry that lists this GDD in `referenced_by:`
  whose name appears next to a number that differs from the registry `value:`.
  Both values are shown.
- DUPLICATE NAME (warning): the same entry name registered twice.
- STALE REVISED (warning): an entry owned by this GDD whose `revised:` date is
  older than the GDD's last git commit date -- the value may have changed
  without a `revised:` update. Dates come from `git -C <root> log -1 --format=%cs`.
- CANDIDATE (info): a backticked identifier that appears 2+ times in the GDD
  and in no registry entry. Never an error: the registry only holds facts that
  cross a system boundary.

Usage:
    python3 .claude/scripts/registry-sync.py --gdd design/gdd/combat.md
    python3 .claude/scripts/registry-sync.py --gdd design/gdd/combat.md --strict --json

An empty (or missing) registry is reported as "nothing to sync" and exits 0.
Exit codes: 0 done (or errors without --strict), 1 errors with --strict or the
GDD cannot be read, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

REGISTRY = "design/registry/entities.yaml"
BACKTICK = re.compile(r"`([^`\n]+)`")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def strip_comment(value: str) -> str:
    quote = ""
    for index, char in enumerate(value):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or value[index - 1] in " \t"):
            return value[:index].rstrip()
    return value.rstrip()


def unquote(value: str) -> str:
    value = strip_comment(value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_value(value: str):
    value = strip_comment(value).strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [unquote(item) for item in inner.split(",")]
    return unquote(value)


def read_registry(path: Path) -> list[dict]:
    """Tolerant reader for the entity registry layout registry.sh documents."""
    entries: list[dict] = []
    section = ""
    current: dict | None = None
    list_field = ""
    block_indent: int | None = None
    for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        line = raw.rstrip("\r")
        stripped = line.strip()
        if block_indent is not None:
            indent = len(line) - len(line.lstrip(" "))
            if not stripped or indent > block_indent:
                continue
            block_indent = None
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0 and not stripped.startswith("- "):
            key, separator, _ = stripped.partition(":")
            if separator:
                section = key.strip()
                current = None
                list_field = ""
            continue
        if stripped.startswith("- "):
            content = stripped[2:].strip()
            key, separator, value = content.partition(":")
            if current is not None and list_field and not (separator and key.strip() == "name"):
                item = current.get(list_field)
                if isinstance(item, list):
                    item.append(unquote(content))
                continue
            current = {
                "section": section,
                "name": "",
                "referenced_by": [],
                "line": number,
            }
            entries.append(current)
            list_field = ""
            if separator and key.strip() == "name":
                current["name"] = unquote(value)
            elif separator:
                current[key.strip()] = parse_value(value)
            continue
        if current is None:
            continue
        key, separator, value = stripped.partition(":")
        if not separator:
            continue
        key = key.strip()
        value = value.strip()
        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            block_indent = indent
            list_field = ""
            continue
        if not value or value.startswith("#"):
            current[key] = []
            list_field = key
            continue
        current[key] = parse_value(value)
        list_field = ""
    return [entry for entry in entries if entry.get("name")]


def relative_path(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def normalize_ref(root: Path, value: str) -> str:
    value = unquote(str(value))
    if not value:
        return ""
    path = Path(value)
    if path.is_absolute():
        return relative_path(root, path)
    return path.as_posix().removeprefix("./")


def name_pattern(name: str) -> re.Pattern:
    # GDD prose capitalizes a name at the start of a sentence; the registry
    # stores it as an id. Match the name case-insensitively, as a whole token.
    return re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])", re.IGNORECASE)


def name_lines(lines: list[str], name: str) -> list[tuple[int, int, str]]:
    """(line number, match end, line) for each whole-token occurrence."""
    pattern = name_pattern(name)
    found: list[tuple[int, int, str]] = []
    for number, line in enumerate(lines, 1):
        for match in pattern.finditer(line):
            found.append((number, match.end(), line))
    return found


def nearest_number(line: str, position: int) -> tuple[Decimal, str] | None:
    best: tuple[int, Decimal, str] | None = None
    for match in NUMBER.finditer(line):
        text = match.group(0)
        try:
            value = Decimal(text.replace(",", ""))
        except InvalidOperation:
            continue
        distance = min(abs(match.start() - position), abs(match.end() - position))
        if best is None or distance < best[0]:
            best = (distance, value, text)
    if best is None:
        return None
    return best[1], best[2]


def last_commit_date(root: Path, gdd: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%cs", "--", str(gdd)],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    value = result.stdout.strip()
    return value if result.returncode == 0 and DATE.match(value) else ""


def as_decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def as_date(value) -> date | None:
    text = str(value).strip()
    if not DATE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the entity registry with one GDD.")
    parser.add_argument("--gdd", required=True, help="the GDD to compare")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    gdd_path = Path(args.gdd)
    if not gdd_path.is_file():
        gdd_path = root / args.gdd
    if not gdd_path.is_file():
        print(f"registry-sync: GDD not found: {args.gdd}", file=sys.stderr)
        return 1
    gdd_display = relative_path(root, gdd_path)
    lines = gdd_path.read_text(encoding="utf-8", errors="replace").splitlines()

    registry_path = root / REGISTRY
    entries = read_registry(registry_path) if registry_path.is_file() else []
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, file: str = "", line: int = 0, **extra) -> None:
        problems.append(
            {
                "severity": severity,
                "check": check,
                "message": message,
                "file": file,
                "line": line,
                **extra,
            }
        )

    if not entries:
        message = "registry empty: nothing to sync" if registry_path.is_file() else "registry not found: nothing to sync"
        counts = {"error": 0, "warning": 0, "info": 0}
        if args.json:
            print(
                json.dumps(
                    {
                        "gdd": gdd_display,
                        "registry": REGISTRY,
                        "entries": 0,
                        "counts": counts,
                        "problems": [],
                        "message": message,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"registry-sync: {gdd_display}: {message}")
        return 0

    registry_display = relative_path(root, registry_path)
    by_name: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        by_name[entry["name"]].append(entry)

    # 1. Orphans: owned by this GDD, name no longer in it.
    for entry in entries:
        if normalize_ref(root, entry.get("source", "")) != gdd_display:
            continue
        if not name_lines(lines, entry["name"]):
            add(
                "error",
                "orphan-entry",
                f"{entry['name']} is owned by this GDD but no longer appears in it",
                registry_display,
                entry["line"],
                name=entry["name"],
            )

    # 2. Value mismatches: referenced by this GDD, name next to another number.
    for entry in entries:
        references = {
            normalize_ref(root, item) for item in entry.get("referenced_by", []) or []
        }
        if gdd_display not in references:
            continue
        registry_value = as_decimal(entry.get("value", ""))
        if registry_value is None:
            continue
        for number, position, line in name_lines(lines, entry["name"]):
            nearby = nearest_number(line, position)
            if nearby is None:
                continue
            gdd_value, gdd_text = nearby
            if gdd_value != registry_value:
                add(
                    "error",
                    "value-mismatch",
                    f"{entry['name']}: registry value {entry.get('value')} differs from "
                    f"the GDD's {gdd_text}",
                    registry_display,
                    entry["line"],
                    name=entry["name"],
                    registry_value=str(entry.get("value")),
                    gdd_value=gdd_text,
                    gdd_line=number,
                )
                break

    # 3. Duplicate names.
    for name, group in by_name.items():
        if len(group) < 2:
            continue
        first = group[0]["line"]
        for entry in group[1:]:
            add(
                "warning",
                "duplicate-name",
                f"{name} is registered more than once (first at line {first})",
                registry_display,
                entry["line"],
                name=name,
            )

    # 4. Revised date older than the GDD's last commit.
    commit = last_commit_date(root, gdd_path)
    commit_date = as_date(commit)
    if commit_date is not None:
        for entry in entries:
            if normalize_ref(root, entry.get("source", "")) != gdd_display:
                continue
            revised = as_date(entry.get("revised", ""))
            if revised is None or revised >= commit_date:
                continue
            add(
                "warning",
                "stale-revised",
                f"revised {revised.isoformat()} is older than the GDD commit "
                f"{commit_date.isoformat()}: value may have changed without revised update",
                registry_display,
                entry["line"],
                name=entry["name"],
            )

    # 5. Backticked identifiers repeated in the GDD and registered nowhere.
    counts: dict[str, int] = defaultdict(int)
    first_line: dict[str, int] = {}
    for number, line in enumerate(lines, 1):
        for span in BACKTICK.findall(line):
            identifier = span.strip()
            if not IDENTIFIER.fullmatch(identifier) or identifier.endswith(".md"):
                continue
            counts[identifier] += 1
            first_line.setdefault(identifier, number)
    for identifier, count in counts.items():
        if count >= 2 and identifier not in by_name:
            add(
                "info",
                "candidate",
                f"`{identifier}` appears {count} times and is in no registry entry",
                gdd_display,
                first_line[identifier],
                name=identifier,
            )

    severity_counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        severity_counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "gdd": gdd_display,
                    "registry": registry_display,
                    "entries": len(entries),
                    "counts": severity_counts,
                    "problems": problems,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"registry-sync: {gdd_display} ({len(entries)} entries, "
            f"{severity_counts['error']} error, {severity_counts['warning']} warning, "
            f"{severity_counts['info']} info)"
        )
        for problem in problems:
            where = problem["file"]
            if problem["line"]:
                where = f"{where}:{problem['line']}"
            print(f"{problem['severity'].upper():8} {problem['check']} {where}: {problem['message']}")
        if not problems:
            print("registry in sync with the GDD")

    if args.strict and severity_counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
