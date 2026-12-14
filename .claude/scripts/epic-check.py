#!/usr/bin/env python3
"""Validate a written EPIC.md against the /create-epics template.

The epic is checked against the files on disk, not only against its own text:
the header fields, the Governing ADRs and GDD Requirements tables, the
architecture module, and the epic's row in production/epics/index.md.

Checks:
    - Layer is Foundation / Core / Feature / Presentation, the GDD path exists,
      Architecture Module is non-empty, Status is not a template placeholder,
      and a Stories line or ## Stories table is present.
    - Every Governing ADRs row names an ADR that exists in docs/architecture;
      its status is reported when it is not Accepted.
    - GDD Requirements TR ids match TR-[system]-NNN and exist in
      docs/architecture/tr-registry.yaml when that file exists. A ✅ cell needs
      an existing Accepted ADR (and at least one when it names several); a ❌
      cell may name an ADR only when it exists and is not Accepted.
    - The Architecture Module is named in docs/architecture/architecture.md
      when that file exists.
    - The epic's row exists exactly once in production/epics/index.md and its
      Stories cell agrees with the story files on disk.

Usage:
    python3 .claude/scripts/epic-check.py --epic production/epics/combat/EPIC.md
    python3 .claude/scripts/epic-check.py --epic production/epics/combat/EPIC.md --json --strict

Exit codes: 0 observations only, 1 with --strict when an ERROR was found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LAYERS = ("Foundation", "Core", "Feature", "Presentation")
HEADER_FIELDS = ("layer", "gdd", "architecture module", "status", "stories")
PLACEHOLDERS = {"", "-", "...", "tbd", "todo", "n/a", "none"}
STATUSES = ("Accepted", "Proposed", "Deprecated", "Superseded", "Rejected")
TR_ID = re.compile(r"^TR-[a-z0-9-]+-\d{3}$")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)


def relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def is_placeholder(value: str) -> bool:
    text = value.strip().strip("`").strip()
    if text.lower() in PLACEHOLDERS:
        return True
    return "[" in text and "]" in text


def header_fields(lines: list[str]) -> dict[str, tuple[str, int]]:
    fields: dict[str, tuple[str, int]] = {}
    pattern = re.compile(r"^\s*>?\s*(?:\*\*)?([A-Za-z][A-Za-z ]*?)(?:\*\*)?\s*:\s*(.*?)\s*$")
    for number, line in enumerate(lines, 1):
        match = pattern.match(line)
        if not match:
            continue
        name = match.group(1).strip().lower()
        if name in HEADER_FIELDS and name not in fields:
            fields[name] = (match.group(2).strip(), number)
    return fields


def section(lines: list[str], name: str) -> tuple[int | None, list[tuple[int, str]]]:
    """Line number of the first heading matching name, and its body lines."""
    for index, line in enumerate(lines):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match or not match.group(2).strip().lower().startswith(name.lower()):
            continue
        level = len(match.group(1))
        body: list[tuple[int, str]] = []
        for offset in range(index + 1, len(lines)):
            following = lines[offset]
            heading = re.match(r"^(#+)\s+", following)
            if heading and len(heading.group(1)) <= level:
                break
            body.append((offset + 1, following))
        return index + 1, body
    return None, []


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def section_table(body: list[tuple[int, str]]) -> list[tuple[int, list[str]]]:
    """Data rows of the first markdown table in a section (header and separator dropped)."""
    rows: list[tuple[int, list[str]]] = []
    header_seen = False
    for number, line in body:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        values = cells(stripped)
        if not any(values):
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in values if cell):
            continue
        if not header_seen:
            header_seen = True
            continue
        rows.append((number, values))
    return rows


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = ADR_ID.search(path.name)
            if match:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^\s*#+\s*Status\b\s*:?\s*(.*)$", line, re.IGNORECASE)
        if not match:
            match = re.match(r"^\s*(?:\*\*)?Status(?:\*\*)?\s*:\s*(.*)$", line, re.IGNORECASE)
        if not match:
            continue
        value = match.group(1).strip().strip("*` ")
        if not value:
            for following in lines[index + 1:]:
                if following.strip():
                    value = following.strip().strip("*` ")
                    break
        for candidate in STATUSES:
            if candidate.lower() in value.lower():
                return candidate
        return value.split("|")[0].strip()
    return ""


def registry_trs(path: Path) -> set[str]:
    ids: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = re.search(r"^\s*-?\s*id:\s*[\"']?(TR-[A-Za-z0-9_-]+)", line)
        if match:
            ids.add(match.group(1))
    return ids


def slugify(text: str) -> str:
    text = re.sub(r"[`*_]", "", str(text)).strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def markdown_table(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Header and data rows of the first markdown table whose header names Epic."""
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if not lines[index].lstrip().startswith("|"):
            index += 1
            continue
        block: list[tuple[int, str]] = []
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            block.append((index + 1, lines[index]))
            index += 1
        if len(block) < 2:
            continue
        header = cells(block[0][1])
        if "epic" not in {slugify(cell) for cell in header}:
            continue
        rows: list[tuple[int, list[str]]] = []
        for number, line in block[2:]:
            values = cells(line)
            if any(values):
                rows.append((number, values))
        return header, rows
    return [], []


def column(header: list[str], name: str, fallback: int) -> int:
    names = [slugify(cell) for cell in header]
    return names.index(name) if name in names else fallback


def parse_stories(cell: str) -> int | None:
    text = str(cell).strip().lower()
    if not text:
        return None
    match = re.search(r"(\d+)\s*stor", text)
    if match:
        return int(match.group(1))
    if "not yet created" in text or text in {"-", "none", "n/a"}:
        return 0
    return None


def check_coverage(
    cell: str,
    adrs: dict[str, Path],
    add,
    epic_path: Path,
    number: int,
    tr: str,
) -> None:
    named = list(dict.fromkeys(f"ADR-{int(raw):04d}" for raw in ADR_ID.findall(cell)))
    if "✅" in cell:
        if not named:
            add("ERROR", epic_path, number, f"{tr}: ✅ coverage names no ADR")
            return
        for adr in named:
            if adr not in adrs:
                add("ERROR", epic_path, number, f"{tr}: ✅ names {adr}, which does not exist")
        accepted = [adr for adr in named if adr in adrs and adr_status(adrs[adr]) == "Accepted"]
        if not accepted:
            statuses = ", ".join(
                f"{adr} {adr_status(adrs[adr]) or 'NO STATUS'}" for adr in named if adr in adrs
            )
            add(
                "ERROR",
                epic_path,
                number,
                f"{tr}: ✅ requires an Accepted ADR, got {statuses or 'none'}",
            )
    elif "❌" in cell:
        for adr in named:
            if adr not in adrs:
                add("ERROR", epic_path, number, f"{tr}: ❌ names {adr}, which does not exist")
            elif adr_status(adrs[adr]) == "Accepted":
                add("ERROR", epic_path, number, f"{tr}: ❌ names {adr}, but it is Accepted")


def check_index(epic_path: Path, root: Path, add) -> None:
    index_path = root / "production/epics/index.md"
    slug = epic_path.parent.name
    if not index_path.is_file():
        add("ERROR", index_path, None, f"index.md is missing; epic {slug!r} has no row")
        return
    header, rows = markdown_table(index_path.read_text(encoding="utf-8", errors="replace"))
    epic_column = column(header, "epic", 0)
    stories_column = column(header, "stories", 4)
    matches = []
    for number, values in rows:
        name = values[epic_column] if epic_column < len(values) else ""
        if slugify(name) == slug:
            matches.append((number, values))
    if not matches:
        add("ERROR", index_path, None, f"no row for epic {slug!r}")
        return
    if len(matches) > 1:
        add(
            "ERROR",
            index_path,
            matches[1][0],
            f"{len(matches)} rows for epic {slug!r} (first at line {matches[0][0]})",
        )
    number, values = matches[0]
    declared_cell = values[stories_column] if stories_column < len(values) else ""
    declared = parse_stories(declared_cell)
    actual = len(list(epic_path.parent.glob("story-*.md")))
    if declared is None:
        add("WARNING", index_path, number, f"Stories cell {declared_cell!r} is not a count or 'Not yet created'")
    elif declared != actual:
        add(
            "ERROR",
            index_path,
            number,
            f"Stories cell says {declared} story/stories, {actual} story file(s) on disk",
        )


def check(epic_path: Path, root: Path) -> list[dict]:
    findings: list[dict] = []

    def add(severity: str, path: Path, line: int | None, message: str) -> None:
        findings.append(
            {"severity": severity, "file": relative(path, root), "line": line, "message": message}
        )

    if not epic_path.is_file():
        add("ERROR", epic_path, None, "EPIC.md does not exist")
        return findings

    lines = epic_path.read_text(encoding="utf-8", errors="replace").splitlines()
    fields = header_fields(lines)

    layer, layer_line = fields.get("layer", ("", 1))
    if not any(layer.strip().lower() == candidate.lower() for candidate in LAYERS):
        add("ERROR", epic_path, layer_line, f"Layer {layer!r} must be one of {', '.join(LAYERS)}")

    gdd, gdd_line = fields.get("gdd", ("", 1))
    if not gdd:
        add("ERROR", epic_path, gdd_line, "missing **GDD** header field")
    elif is_placeholder(gdd):
        add("ERROR", epic_path, gdd_line, f"GDD {gdd!r} is still a template placeholder")
    elif not (root / gdd.strip("`")).resolve().is_file():
        add("ERROR", epic_path, gdd_line, f"GDD {gdd!r} does not exist")

    module, module_line = fields.get("architecture module", ("", 1))
    if not module or is_placeholder(module):
        add("ERROR", epic_path, module_line, "missing or placeholder **Architecture Module**")
    else:
        architecture = root / "docs/architecture/architecture.md"
        if architecture.is_file():
            text = re.sub(r"\s+", " ", architecture.read_text(encoding="utf-8", errors="replace")).lower()
            if re.sub(r"\s+", " ", module).strip().lower() not in text:
                add(
                    "WARNING",
                    architecture,
                    None,
                    f"Architecture Module {module!r} is not named in architecture.md",
                )

    status, status_line = fields.get("status", ("", 1))
    if "status" not in fields:
        add("ERROR", epic_path, status_line, "missing **Status** header field")
    elif is_placeholder(status):
        add("ERROR", epic_path, status_line, f"Status {status!r} is still a template placeholder")

    stories_line = fields.get("stories", ("", None))[1]
    stories_start, _ = section(lines, "Stories")
    if stories_line is None and stories_start is None:
        add("ERROR", epic_path, 1, "no **Stories** line and no ## Stories table")

    adrs = adr_files(root)

    start, body = section(lines, "Governing ADRs")
    if start is None:
        add("WARNING", epic_path, None, "no ## Governing ADRs section")
    else:
        rows = section_table(body)
        if not rows and "none" not in " ".join(line for _, line in body).lower():
            add("ERROR", epic_path, start, "Governing ADRs table has no rows and no 'none' note")
        for number, values in rows:
            cell = values[0] if values else ""
            named = list(dict.fromkeys(f"ADR-{int(raw):04d}" for raw in ADR_ID.findall(cell)))
            if not named:
                severity = "ERROR" if is_placeholder(cell) else "WARNING"
                add(severity, epic_path, number, f"no ADR id in Governing ADRs row: {cell!r}")
                continue
            for adr in named:
                if adr not in adrs:
                    add("ERROR", epic_path, number, f"{adr} does not exist in docs/architecture")
                    continue
                adr_value = adr_status(adrs[adr]) or "NO STATUS"
                if adr_value != "Accepted":
                    add("WARNING", epic_path, number, f"{adr} is {adr_value}, not Accepted")

    registry_path = root / "docs/architecture/tr-registry.yaml"
    registry = registry_trs(registry_path) if registry_path.is_file() else None
    start, body = section(lines, "GDD Requirements")
    if start is None:
        add("WARNING", epic_path, None, "no ## GDD Requirements section (expected at standard and full)")
    else:
        rows = section_table(body)
        if not rows:
            add("WARNING", epic_path, start, "GDD Requirements table has no rows")
        seen: set[str] = set()
        for number, values in rows:
            tr_cell = values[0] if values else ""
            tr = tr_cell.strip().strip("`")
            if not TR_ID.fullmatch(tr):
                severity = "ERROR"
                detail = (
                    "GDD Requirements row is still a template placeholder"
                    if is_placeholder(tr_cell)
                    else f"TR id {tr!r} does not match TR-[system]-NNN"
                )
                add(severity, epic_path, number, detail)
                continue
            if tr in seen:
                add("WARNING", epic_path, number, f"duplicate requirement row {tr}")
            seen.add(tr)
            if registry is not None and tr not in registry:
                add("ERROR", epic_path, number, f"{tr} is not in docs/architecture/tr-registry.yaml")
            coverage = [(position, cell) for position, cell in enumerate(values) if "✅" in cell or "❌" in cell]
            if not coverage:
                add("WARNING", epic_path, number, f"{tr} has no ✅/❌ coverage cell")
                continue
            for _, cell in coverage:
                check_coverage(cell, adrs, add, epic_path, number, tr)

    check_index(epic_path, root, add)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a written EPIC.md against the template.")
    parser.add_argument("--epic", required=True, help="path to the EPIC.md to check")
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 when an ERROR is found")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    epic_path = Path(args.epic)
    if not epic_path.is_absolute() and not epic_path.exists():
        epic_path = root / epic_path
    epic_path = epic_path.resolve()

    findings = check(epic_path, root)
    errors = sum(1 for finding in findings if finding["severity"] == "ERROR")
    warnings = sum(1 for finding in findings if finding["severity"] == "WARNING")

    if args.json:
        print(
            json.dumps(
                {"epic": str(epic_path), "errors": errors, "warnings": warnings, "findings": findings},
                indent=2,
            )
        )
    else:
        print(f"## EPIC check ({relative(epic_path, root)})")
        for finding in findings:
            location = finding["file"]
            if finding["line"]:
                location = f"{location}:{finding['line']}"
            print(f"{finding['severity']:7} {location} {finding['message']}")
        print(f"epic-check: {errors} error(s), {warnings} warning(s)")
    return 1 if args.strict and errors else 0


if __name__ == "__main__":
    sys.exit(main())
