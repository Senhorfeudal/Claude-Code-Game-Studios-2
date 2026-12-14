#!/usr/bin/env python3
"""Epic story coverage matrix: EPIC.md requirements vs the stories on disk.

/create-stories decomposes an epic's GDD Requirements into story files. Nothing
checks that the two agree: a requirement can be silently skipped, two stories
can cover the same one, or a story can cite a TR the epic never listed. This
script joins the epic's table with the stories in its folder and prints the
matrix, one row per TR:

    TR | requirement | stories covering it | ADR status | state

State per TR (first match wins): no-story (no story cites it), blocked (a
covering story is Blocked), duplicate (2+ stories cover it), covered.

Issues:
- no-story       warning  an epic TR has no story (never an error)
- duplicate      info     a TR is covered by 2+ stories, which are named
- story-unknown-tr warning an story cites a TR that is not in the epic table
- empty-table    warning  the epic has no GDD Requirements rows at
                          standard/full; info (expected) at minimal
- blocked        info     a Blocked story, with its ADR reason

Only TR ids count: a story title never invents a requirement.

Usage:
    python3 .claude/scripts/epic-story-coverage.py --epic combat
    python3 .claude/scripts/epic-story-coverage.py --epic production/epics/combat/EPIC.md --json
    python3 .claude/scripts/epic-story-coverage.py --epic combat --strict

--strict treats story-unknown-tr and empty-table (at standard/full) as errors
and exits 1; no-story stays a warning, duplicates and Blocked stories stay info.

Exit codes: 0 clean, 1 errors with --strict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
STRICT_ERRORS = {"story-unknown-tr", "empty-table"}


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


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


def project_workflow(root: Path) -> str:
    text = ""
    config = root / "project.yaml"
    if config.is_file():
        text = config.read_text(encoding="utf-8", errors="replace")
    workflow = yaml_scalar(text, ("modes", "workflow")) or yaml_scalar(text, ("workflow",))
    if workflow:
        return workflow
    rigor = yaml_scalar(text, ("modes", "rigor"))
    return rigor or "minimal"


def resolve_epic(value: str, root: Path) -> Path:
    path = Path(value)
    if path.suffix == ".md":
        candidate = path if path.is_absolute() else Path.cwd() / path
        if not candidate.is_file():
            candidate = root / path
        if candidate.is_file():
            return candidate
        raise SystemExit(f"epic-story-coverage: no EPIC.md at {value}")
    candidate = path if path.is_absolute() else Path.cwd() / path
    if not candidate.is_dir():
        candidate = root / "production/epics" / value
    if not (candidate / "EPIC.md").is_file():
        raise SystemExit(f"epic-story-coverage: no EPIC.md under {candidate}")
    return candidate / "EPIC.md"


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = re.search(r"ADR[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
            if match:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""
    chunk = match.group(1).strip()
    if not chunk:
        for line in text[match.end():].splitlines():
            if line.strip():
                chunk = line.strip()
                break
    value = chunk.strip().strip("`")
    if value.startswith("["):
        value = value.strip("[]").split("|")[0]
    for candidate in ("Accepted", "Proposed", "Deprecated", "Superseded"):
        if candidate.lower() in value.lower():
            return candidate
    return value.split("|")[0].strip()


def section(lines: list[str], name: str) -> dict | None:
    inside = False
    level = 0
    found: dict | None = None
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                inside = False
            normalized = normalize(heading.group(2)).lower()
            if normalized == name.lower() or normalized.startswith(name.lower() + " "):
                found = {"line": number, "entries": []}
                inside, level = True, len(heading.group(1))
            continue
        if inside and found is not None:
            found["entries"].append((number, line))
    return found


def epic_requirements(lines: list[str]) -> list[dict]:
    """TR rows of the epic's GDD Requirements table; placeholders are not TRs."""
    found = section(lines, "GDD Requirements")
    rows: list[dict] = []
    seen: set[str] = set()
    if found is None:
        return rows
    for number, line in found["entries"]:
        if not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        if cells[0].lower() in ("tr-id", "tr", "#") or cells[1].lower() == "requirement":
            continue
        for tr in TR.findall(cells[0]):
            if tr in seen:
                continue
            seen.add(tr)
            rows.append(
                {
                    "tr": tr,
                    "requirement": cells[1],
                    "adr": cells[2] if len(cells) > 2 else "",
                    "line": number,
                }
            )
    return rows


def parse_fields(lines: list[str]) -> dict[str, tuple[str, int]]:
    """Field name -> (value, line), from the header and Context before the first ---."""
    fields: dict[str, tuple[str, int]] = {}
    for number, line in enumerate(lines, 1):
        if re.match(r"^---\s*$", line):
            break
        matches = list(re.finditer(r"\*\*([^*]+?)\*\*:\s*", line))
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
            value = line[start:end].strip().strip("|").strip()
            fields.setdefault(match.group(1).strip().lower(), (value, number))
    return fields


def field(fields: dict[str, tuple[str, int]], *names: str) -> str:
    for name in names:
        if name in fields:
            return fields[name][0]
    return ""


def first_adr(value: str) -> str:
    match = ADR.search(value)
    return f"ADR-{int(match.group(1)):04d}" if match else ""


def story_facts(path: Path, root: Path, adrs: dict[str, Path]) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    fields = parse_fields(lines)
    requirement = field(fields, "requirement")
    trs = list(dict.fromkeys(TR.findall(requirement)))
    adr_field = field(fields, "adr governing implementation", "adr")
    adr_ids = [f"ADR-{int(match.group(1)):04d}" for match in ADR.finditer(adr_field)]
    status_text = field(fields, "status")
    status = status_text.split()[0].strip("`*") if status_text else ""
    number = re.search(r"story-(\d+)", path.name)
    reason = ""
    if status.lower() == "blocked":
        for line in lines:
            if "BLOCKED:" in line:
                reason = normalize(line.lstrip("-*> "))
                break
        if not reason:
            adr = adr_ids[0] if adr_ids else ""
            path_adr = adrs.get(adr)
            if path_adr is not None:
                reason = f"{adr} is {adr_status(path_adr) or 'NO STATUS'}"
            elif adr:
                reason = f"{adr} has no file under docs/architecture/"
            else:
                reason = "no ADR reason recorded"
    return {
        "name": path.name,
        "number": number.group(1) if number else "",
        "trs": trs,
        "adrs": adr_ids,
        "status": status,
        "type": field(fields, "type"),
        "blocked_reason": reason,
    }


def adr_coverage(cell: str, adrs: dict[str, Path]) -> str:
    ids = list(dict.fromkeys(f"ADR-{int(match.group(1)):04d}" for match in ADR.finditer(cell)))
    if not ids:
        return "No ADR"
    parts = []
    for adr in ids:
        path = adrs.get(adr)
        if path is None:
            parts.append(f"{adr} missing")
        else:
            parts.append(f"{adr} {adr_status(path) or 'NO STATUS'}")
    return "; ".join(parts)


def build(epic_file: Path, root: Path, strict: bool) -> dict:
    epic_dir = epic_file.parent
    workflow = project_workflow(root)
    requirements = epic_requirements(
        epic_file.read_text(encoding="utf-8", errors="replace").splitlines()
    )
    adrs = adr_files(root)
    stories = [story_facts(path, root, adrs) for path in sorted(epic_dir.glob("story-*.md"))]
    by_tr: dict[str, list[dict]] = defaultdict(list)
    for story in stories:
        for tr in story["trs"]:
            by_tr[tr].append(story)
    table = {row["tr"] for row in requirements}
    issues: list[dict] = []
    rows: list[dict] = []

    def add(severity: str, check: str, message: str, **extra) -> None:
        if strict and check in STRICT_ERRORS and severity == "warning":
            severity = "error"
        issues.append({"severity": severity, "check": check, "message": message, **extra})

    for requirement in requirements:
        tr = requirement["tr"]
        covering = by_tr.get(tr, [])
        blocked = [story for story in covering if story["status"].lower() == "blocked"]
        names = [story["name"] for story in covering]
        if not covering:
            state = "no-story"
            add(
                "warning",
                "no-story",
                f"{tr} ({requirement['requirement']}) has no story",
                tr=tr,
            )
        elif blocked:
            state = "blocked"
        elif len(covering) > 1:
            state = "duplicate"
        else:
            state = "covered"
        if len(covering) > 1:
            add(
                "info",
                "duplicate",
                f"{tr} is covered by {len(covering)} stories: {', '.join(names)}",
                tr=tr,
                stories=names,
            )
        for story in blocked:
            add(
                "info",
                "blocked",
                f"{story['name']} is Blocked: {story['blocked_reason']}",
                tr=tr,
                stories=[story["name"]],
            )
        rows.append(
            {
                "tr": tr,
                "requirement": requirement["requirement"],
                "stories": names,
                "adr": adr_coverage(requirement["adr"], adrs),
                "state": state,
            }
        )

    for story in stories:
        unknown = [tr for tr in story["trs"] if tr not in table]
        if unknown:
            add(
                "warning",
                "story-unknown-tr",
                f"{story['name']} cites {', '.join(unknown)}, "
                "not in the epic's GDD Requirements table",
                stories=[story["name"]],
                trs=unknown,
            )

    if not requirements:
        if workflow == "minimal":
            add(
                "info",
                "empty-table",
                "no GDD Requirements table: expected at minimal (the brief's Features are the plan)",
            )
        else:
            add(
                "warning",
                "empty-table",
                f"the epic has no GDD Requirements rows at workflow {workflow}",
            )

    summary = {
        "trs": len(rows),
        "covered": sum(1 for row in rows if row["state"] == "covered"),
        "no_story": sum(1 for row in rows if row["state"] == "no-story"),
        "duplicate": sum(1 for row in rows if row["state"] == "duplicate"),
        "blocked": sum(1 for row in rows if row["state"] == "blocked"),
        "stories": len(stories),
        "unknown_tr": sum(
            1 for issue in issues if issue["check"] == "story-unknown-tr"
        ),
        "errors": sum(1 for issue in issues if issue["severity"] == "error"),
        "warnings": sum(1 for issue in issues if issue["severity"] == "warning"),
        "info": sum(1 for issue in issues if issue["severity"] == "info"),
    }
    return {
        "epic": epic_dir.name,
        "epic_file": str(epic_file),
        "workflow": workflow,
        "stories": stories,
        "rows": rows,
        "issues": issues,
        "summary": summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Epic story coverage matrix.")
    parser.add_argument("--epic", required=True, help="epic slug, folder or EPIC.md path")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    epic_file = resolve_epic(args.epic, root)
    data = build(epic_file, root, args.strict)

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        summary = data["summary"]
        print(f"## Epic story coverage: {data['epic']}")
        print(
            f"Epic: {data['epic_file']} · workflow: {data['workflow']} · "
            f"{summary['stories']} stories · {summary['trs']} TRs"
        )
        print()
        if data["rows"]:
            print("| TR | Requirement | Stories | ADR status | State |")
            print("|----|-------------|---------|------------|-------|")
            for row in data["rows"]:
                requirement = row["requirement"].replace("|", "\\|")
                if len(requirement) > 60:
                    requirement = requirement[:57] + "..."
                stories = ", ".join(row["stories"]) or "-"
                print(
                    f"| {row['tr']} | {requirement} | {stories} | "
                    f"{row['adr']} | {row['state']} |"
                )
            print()
        else:
            print("No GDD Requirements rows.")
            print()
        if data["issues"]:
            print("Issues:")
            for issue in data["issues"]:
                print(f"- {issue['severity'].upper():7} {issue['check']}: {issue['message']}")
        else:
            print("Issues: none")
        no_story = [row["tr"] for row in data["rows"] if row["state"] == "no-story"]
        if no_story:
            print(f"No story: {', '.join(no_story)}")
        print(
            f"Summary: {summary['trs']} TRs · {summary['covered']} covered · "
            f"{summary['no_story']} no-story · {summary['duplicate']} duplicate · "
            f"{summary['blocked']} blocked · {summary['unknown_tr']} unknown TR"
        )
        print(
            f"Issues: {summary['errors']} error · {summary['warnings']} warning · "
            f"{summary['info']} info"
        )
    if args.strict and data["summary"]["errors"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
