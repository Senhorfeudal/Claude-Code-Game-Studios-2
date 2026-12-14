#!/usr/bin/env python3
"""ADR acceptance queue: what a Proposed ADR waits on, and what it unblocks.

Acceptance has consequences across many skills, so the order in which Proposed
ADRs can be accepted matters: an ADR whose dependencies are still Proposed is
not ready however complete it looks, and an ADR that blocks ten stories should
be accepted before one that blocks none. This script reads every ADR in
docs/architecture and prints that queue. It observes; it never changes an ADR.

For each Proposed ADR it reports one state and its impact:

    READY TO ACCEPT         every dependency is Accepted (or there is none)
                            and no required section is missing
    BLOCKED BY [ADR-X ...]  a dependency is not Accepted; each id carries its
                            status, or `missing` when no ADR file exists
    INCOMPLETE [...]        Decision, ADR Dependencies or GDD Requirements
                            Addressed is missing or empty, or the Decision
                            carries a TBD/UNRESOLVED marker

Impact: story files under production/epics (`story-*.md`) that name the ADR,
the TR ids it covers in GDD Requirements Addressed, and how many other ADRs
depend on it. READY ADRs come first, ordered by stories unblocked (most first),
then BLOCKED BY, then INCOMPLETE. Accepted ADRs are listed after, in one line.

Validation Criteria is deliberately not an INCOMPLETE reason: a READY ADR with
zero substantive Validation Criteria lines is still READY, and that is the ONLY
error `--strict` reports (exit 1). Everything else is an observation and the
exit code stays 0.

Usage:
    python3 .claude/scripts/adr-accept-queue.py
    python3 .claude/scripts/adr-accept-queue.py --json --strict

Never writes an ADR.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STATUSES = ("Proposed", "Accepted", "Deprecated", "Superseded")
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
OPEN_MARKER = re.compile(r"\b(TBD|UNRESOLVED)\b", re.IGNORECASE)
FENCE = re.compile(r"^(`{3,}|~{3,})")
SECTION = re.compile(r"^(#+)\s+(.*)$")
TABLE_ROW = re.compile(r"^\|\s*\*\*(.+?)\*\*\s*\|(.*)\|\s*$")


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def heading_index(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line number, level, title) for headings outside fenced code blocks."""
    found: list[tuple[int, int, str]] = []
    fence_char = ""
    fence_len = 0
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line.lstrip())
        if fence_char:
            if match and match.group(1)[0] == fence_char and len(match.group(1)) >= fence_len:
                fence_char = ""
            continue
        if match:
            fence_char, fence_len = match.group(1)[0], len(match.group(1))
            continue
        heading = SECTION.match(line)
        if heading:
            found.append((number, len(heading.group(1)), heading.group(2)))
    return found


def section_entries(lines: list[str], name: str) -> list[tuple[int, str]] | None:
    index = heading_index(lines)
    target = normalize_heading(name)
    for position, (number, level, title) in enumerate(index):
        if normalize_heading(title) != target:
            continue
        end = len(lines) + 1
        for next_number, next_level, _ in index[position + 1:]:
            if next_level <= level:
                end = next_number
                break
        return [(line_number, lines[line_number - 1]) for line_number in range(number + 1, end)]
    return None


def first_text(entries: list[tuple[int, str]] | None) -> str:
    for _, line in entries or []:
        value = line.strip()
        if value and not value.startswith(">"):
            return value
    return ""


def normalize_status(raw: str) -> str:
    value = re.sub(r"[*_`]", "", raw).strip()
    for candidate in STATUSES:
        if value.lower().startswith(candidate.lower()):
            return candidate
    return ""


def depends_on(lines: list[str], own_id: str) -> list[str]:
    found: set[str] = set()
    for _, line in section_entries(lines, "ADR Dependencies") or []:
        if "**Depends On**" not in line:
            continue
        for match in ADR_ID.finditer(line):
            found.add(f"ADR-{int(match.group(1)):04d}")
    found.discard(own_id)
    return sorted(found)


def adr_files(root: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("adr-*.md")):
        match = FILE_ID.search(path.name)
        if match:
            found.setdefault(f"ADR-{int(match.group(1)):04d}", []).append(path)
    return found


def substantive(line: str) -> bool:
    value = line.strip()
    if not value or value.startswith(">") or value.startswith("["):
        return False
    return value.lower() not in {"-", "none", "n/a", "tbd", "todo"}


def parse(path: Path, root: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    match = FILE_ID.search(path.name)
    adr_id = f"ADR-{int(match.group(1)):04d}" if match else ""
    heading = next((line for line in lines if re.match(r"^#\s+", line)), "")
    title_match = re.match(r"^#\s+ADR[-_ ]?\d+\s*:\s*(.+)$", heading, re.IGNORECASE)
    title = title_match.group(1).strip() if title_match else path.stem
    if title.startswith("["):
        title = path.stem

    decision_entries = section_entries(lines, "Decision")
    decision_text = "\n".join(line for _, line in decision_entries or [])
    markers = sorted({marker.upper() for marker in OPEN_MARKER.findall(decision_text)})
    gdd_entries = section_entries(lines, "GDD Requirements Addressed")
    gdd_text = "\n".join(line for _, line in gdd_entries or []).strip()
    validation_entries = section_entries(lines, "Validation Criteria")
    criteria = sum(1 for _, line in validation_entries or [] if substantive(line))

    missing: list[str] = []
    if decision_entries is None:
        missing.append("Decision")
    elif not decision_text.strip():
        missing.append("Decision (empty)")
    else:
        missing.extend(f"Decision: {marker}" for marker in markers)
    if section_entries(lines, "ADR Dependencies") is None:
        missing.append("ADR Dependencies")
    if gdd_entries is None:
        missing.append("GDD Requirements Addressed")
    elif not gdd_text:
        missing.append("GDD Requirements Addressed (empty)")

    return {
        "id": adr_id,
        "file": path.relative_to(root).as_posix(),
        "title": title,
        "status": normalize_status(first_text(section_entries(lines, "Status"))),
        "depends_on": depends_on(lines, adr_id),
        "missing": missing,
        "blocked_by": [],
        "stories": [],
        "requirements": sorted(set(TR.findall(gdd_text))),
        "dependents": 0,
        "validation_criteria": criteria,
    }


def story_refs(root: Path) -> dict[str, set[str]]:
    refs: dict[str, set[str]] = {}
    directory = root / "production/epics"
    if not directory.is_dir():
        return refs
    for path in sorted(directory.rglob("story-*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        refs[path.relative_to(root).as_posix()] = {
            f"ADR-{int(match.group(1)):04d}" for match in ADR_ID.finditer(text)
        }
    return refs


def rank(entry: dict) -> int:
    if entry["state"].startswith("READY"):
        return 0
    return 1 if entry["state"].startswith("BLOCKED") else 2


def build(root: Path) -> dict:
    files = adr_files(root)
    entries = [parse(path, root) for paths in files.values() for path in paths]
    entries.sort(key=lambda entry: entry["id"])
    known: dict[str, str] = {}
    for entry in entries:
        known.setdefault(entry["id"], entry["status"] or "no status")
    stories = story_refs(root)

    for entry in entries:
        entry["blocked_by"] = [
            {"id": dependency, "status": known.get(dependency, "missing")}
            for dependency in entry["depends_on"]
            if known.get(dependency) != "Accepted"
        ]
        entry["stories"] = sorted(
            path for path, ids in stories.items() if entry["id"] in ids
        )
        entry["story_count"] = len(entry["stories"])
        entry["dependents"] = sum(
            1
            for other in entries
            if other["id"] != entry["id"] and entry["id"] in other["depends_on"]
        )
        if entry["missing"]:
            entry["state"] = f"INCOMPLETE [{', '.join(entry['missing'])}]"
        elif entry["blocked_by"]:
            blocked = ", ".join(f"{item['id']} {item['status']}" for item in entry["blocked_by"])
            entry["state"] = f"BLOCKED BY [{blocked}]"
        else:
            entry["state"] = "READY TO ACCEPT"

    proposed = [entry for entry in entries if entry["status"] == "Proposed"]
    accepted = [entry for entry in entries if entry["status"] == "Accepted"]
    proposed.sort(key=lambda entry: (rank(entry), -len(entry["stories"]) if rank(entry) == 0 else 0, entry["id"]))
    accepted.sort(key=lambda entry: entry["id"])
    strict_errors = [
        f"{entry['id']} is READY TO ACCEPT with no Validation Criteria"
        for entry in proposed
        if rank(entry) == 0 and entry["validation_criteria"] == 0
    ]
    return {
        "queue": proposed,
        "accepted": accepted,
        "strict_errors": strict_errors,
        "counts": {
            "proposed": len(proposed),
            "accepted": len(accepted),
            "ready": sum(1 for entry in proposed if rank(entry) == 0),
            "blocked": sum(1 for entry in proposed if rank(entry) == 1),
            "incomplete": sum(1 for entry in proposed if rank(entry) == 2),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the ADR acceptance queue.")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    data = build(Path(args.root).resolve())
    queue = data["queue"]
    counts = data["counts"]

    if args.json:
        print(
            json.dumps(
                {
                    "counts": counts,
                    "queue": queue,
                    "accepted_adrs": [entry["id"] for entry in data["accepted"]],
                    "strict_errors": data["strict_errors"],
                },
                indent=2,
            )
        )
    else:
        print(
            f"ADR acceptance queue: {counts['proposed']} Proposed · "
            f"{counts['accepted']} Accepted "
            f"({counts['ready']} ready, {counts['blocked']} blocked, "
            f"{counts['incomplete']} incomplete)"
        )
        groups = (
            ("READY TO ACCEPT", [entry for entry in queue if rank(entry) == 0]),
            ("BLOCKED BY", [entry for entry in queue if rank(entry) == 1]),
            ("INCOMPLETE", [entry for entry in queue if rank(entry) == 2]),
        )
        for heading, group in groups:
            print(f"\n{heading} ({len(group)})")
            if not group:
                print("(none)")
                continue
            for entry in group:
                impact = f"stories {len(entry['stories'])} · GDD requirements {len(entry['requirements'])}"
                if entry["requirements"]:
                    impact += f" ({', '.join(entry['requirements'])})"
                impact += f" · dependents {entry['dependents']}"
                if rank(entry) == 0 and entry["validation_criteria"] == 0:
                    impact += " · NO VALIDATION CRITERIA"
                print(f"- {entry['id']} {entry['title']} {entry['state']} · {impact}")
        accepted = ", ".join(f"{entry['id']} {entry['title']}" for entry in data["accepted"])
        print(f"\nAccepted ({len(data['accepted'])}): {accepted or 'none'}")
        if args.strict:
            print(f"\nSTRICT: {len(data['strict_errors'])} error(s)")
            for error in data["strict_errors"]:
                print(f"- {error}")

    if args.strict and data["strict_errors"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
