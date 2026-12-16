#!/usr/bin/env python3
"""Requirement coverage matrix across the TR registry, epics, ADRs and stories.

Each source lives in a different file type, so a requirement can look covered
in one document and be orphaned in another. This script joins them:

    - docs/architecture/tr-registry.yaml entries (id, system, requirement text);
    - every production/epics/*/EPIC.md GDD Requirements row;
    - the ADR files under docs/architecture and their ## Status;
    - every story (production/epics/**/story-*.md) citing a TR id.

It prints one matrix row per TR: TR | system | epics | ADR(s) + status | stories
| state, where state is covered, epic-only, blocked (Proposed), orphan (no epic)
or no-registry.

Issues:
    ERROR   a TR in an epic but not in the registry
    WARNING a registry TR no epic covers
    WARNING a TR whose only ADRs are not Accepted (each is named)
    WARNING an epic with zero GDD Requirements rows
    WARNING a story citing a TR no epic covers

An absent registry is reported as "no registry: cross-check skipped" and every
row is no-registry: it is never read as full coverage.

Usage:
    python3 .claude/scripts/epic-coverage.py
    python3 .claude/scripts/epic-coverage.py --json --strict

Exit codes: 0 observations only, 1 with --strict when an ERROR was found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
TR_ID = re.compile(r"^TR-([a-z0-9-]+)-\d{3}$")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
STATUSES = ("Accepted", "Proposed", "Deprecated", "Superseded", "Rejected")
STATES = ("covered", "epic-only", "blocked (Proposed)", "orphan (no epic)", "no-registry")


def relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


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


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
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
        return body
    return []


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def section_table(body: list[tuple[int, str]]) -> list[tuple[int, list[str]]]:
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


def registry_entries(path: Path) -> dict[str, dict]:
    entries: dict[str, dict] = {}
    current: dict | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = re.match(r"^\s*-?\s*id:\s*[\"']?(TR-[A-Za-z0-9_-]+)", line)
        if match:
            current = {"tr": match.group(1), "system": "", "requirement": ""}
            entries[current["tr"]] = current
            continue
        if current is None:
            continue
        match = re.match(r"^\s*(system|requirement):\s*(.*)$", line)
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        current[match.group(1)] = value
    return entries


def epic_records(root: Path) -> tuple[list[dict], list[str]]:
    records: list[dict] = []
    empty: list[str] = []
    directory = root / "production/epics"
    if not directory.is_dir():
        return records, empty
    for path in sorted(directory.glob("*/EPIC.md")):
        slug = path.parent.name
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        count = 0
        for number, values in section_table(section(lines, "GDD Requirements")):
            match = TR.search(values[0] if values else "")
            if not match:
                continue
            count += 1
            coverage = next(
                (cell for cell in values if "✅" in cell or "❌" in cell),
                values[-1] if values else "",
            )
            records.append(
                {
                    "epic": slug,
                    "tr": match.group(0),
                    "requirement": values[1] if len(values) > 1 else "",
                    "adrs": list(dict.fromkeys(f"ADR-{int(raw):04d}" for raw in ADR_ID.findall(coverage))),
                    "line": number,
                }
            )
        if count == 0:
            empty.append(slug)
    return records, empty


def story_records(root: Path) -> dict[str, list[Path]]:
    mapping: dict[str, list[Path]] = defaultdict(list)
    directory = root / "production/epics"
    if directory.is_dir():
        for path in sorted(directory.rglob("story-*.md")):
            text = path.read_text(encoding="utf-8", errors="replace")
            for tr in sorted(set(TR.findall(text))):
                mapping[tr].append(path)
    return mapping


def adr_records(adrs: dict[str, Path]) -> dict[str, list[dict]]:
    mapping: dict[str, list[dict]] = defaultdict(list)
    for adr, path in sorted(adrs.items()):
        status = adr_status(path) or "NO STATUS"
        text = path.read_text(encoding="utf-8", errors="replace")
        for tr in sorted(set(TR.findall(text))):
            mapping[tr].append({"adr": adr, "status": status})
    return mapping


def state_for(registry_present: bool, in_registry: bool, epics: list[str], adrs: list[dict]) -> str:
    if not registry_present or not in_registry:
        return "no-registry"
    if not epics:
        return "orphan (no epic)"
    if any(entry["status"] == "Accepted" for entry in adrs):
        return "covered"
    if adrs:
        return "blocked (Proposed)"
    return "epic-only"


def issues_for(rows: list[dict], registry_present: bool, registry: dict[str, dict], empty_epics: list[str]) -> list[dict]:
    issues: list[dict] = []
    for row in rows:
        tr = row["tr"]
        if registry_present and row["epics"] and tr not in registry:
            issues.append(
                {
                    "severity": "ERROR",
                    "check": "epic-tr-not-registered",
                    "tr": tr,
                    "message": f"{tr} is in epic(s) {', '.join(row['epics'])} but not in the TR registry",
                }
            )
        if registry_present and tr in registry and not row["epics"]:
            issues.append(
                {
                    "severity": "WARNING",
                    "check": "registry-tr-orphan",
                    "tr": tr,
                    "message": f"{tr} is registered but no epic covers it",
                }
            )
        if row["adrs"] and not any(entry["status"] == "Accepted" for entry in row["adrs"]):
            named = ", ".join(f"{entry['adr']} ({entry['status']})" for entry in row["adrs"])
            issues.append(
                {
                    "severity": "WARNING",
                    "check": "adr-not-accepted",
                    "tr": tr,
                    "message": f"{tr} has only non-Accepted ADRs: {named}",
                }
            )
        if row["stories"] and not row["epics"]:
            issues.append(
                {
                    "severity": "WARNING",
                    "check": "story-tr-uncovered",
                    "tr": tr,
                    "message": f"{tr} is cited by {len(row['stories'])} story/stories but no epic covers it",
                }
            )
    for slug in empty_epics:
        issues.append(
            {
                "severity": "WARNING",
                "check": "epic-no-requirements",
                "tr": "",
                "message": f"epic {slug} has no GDD Requirements rows",
            }
        )
    return issues


def build(root: Path) -> dict:
    registry_path = root / "docs/architecture/tr-registry.yaml"
    registry_present = registry_path.is_file()
    registry = registry_entries(registry_path) if registry_present else {}
    adrs = adr_files(root)
    adr_map = adr_records(adrs)
    epics, empty_epics = epic_records(root)
    stories = story_records(root)

    all_trs = set(registry) | {record["tr"] for record in epics} | set(stories)
    rows = []
    for tr in sorted(all_trs):
        tr_epics = sorted({record["epic"] for record in epics if record["tr"] == tr})
        entries = list(adr_map.get(tr, []))
        known = {entry["adr"] for entry in entries}
        for record in epics:
            if record["tr"] != tr:
                continue
            for adr in record["adrs"]:
                if adr in known:
                    continue
                known.add(adr)
                entries.append(
                    {"adr": adr, "status": adr_status(adrs[adr]) if adr in adrs else "MISSING"}
                )
        entries.sort(key=lambda entry: entry["adr"])
        derived = ""
        id_match = TR_ID.fullmatch(tr)
        if id_match:
            derived = id_match.group(1)
        rows.append(
            {
                "tr": tr,
                "system": str(registry.get(tr, {}).get("system", "")) or derived,
                "epics": tr_epics,
                "adrs": entries,
                "stories": [relative(path, root) for path in stories.get(tr, [])],
                "state": state_for(registry_present, tr in registry, tr_epics, entries),
            }
        )

    issues = issues_for(rows, registry_present, registry, empty_epics)
    states = {state: 0 for state in STATES}
    for row in rows:
        states[row["state"]] += 1
    errors = sum(1 for issue in issues if issue["severity"] == "ERROR")
    warnings = sum(1 for issue in issues if issue["severity"] == "WARNING")
    if not rows:
        verdict, reason = "NOT ASSESSED", "no TR registry entries and no epic requirements"
    elif all(row["state"] == "no-registry" for row in rows):
        verdict, reason = "NOT ASSESSED", "no TR registry entries (populate tr-registry.yaml first)"
    elif errors:
        verdict, reason = "FAIL", f"{errors} error(s)"
    elif warnings:
        verdict, reason = "CONCERNS", f"{warnings} warning(s)"
    else:
        verdict, reason = "PASS", "every requirement covered"
    return {
        "registry": relative(registry_path, root) if registry_present else None,
        "rows": rows,
        "issues": issues,
        "verdict": {"verdict": verdict, "reason": reason},
        "summary": {
            "total": len(rows),
            "states": states,
            "errors": errors,
            "warnings": warnings,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Requirement coverage matrix for /create-epics.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 on FAIL or NOT ASSESSED (never a silent empty pass)",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    data = build(root)
    summary = data["summary"]
    verdict = data["verdict"]

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        if data["registry"] is None:
            print("no registry: cross-check skipped (docs/architecture/tr-registry.yaml absent)")
        print("| TR | System | Epics | ADR(s) | Stories | State |")
        print("|---|---|---|---|---|---|")
        for row in data["rows"]:
            adrs = ", ".join(f"{entry['adr']} ({entry['status']})" for entry in row["adrs"]) or "-"
            epics = ", ".join(row["epics"]) or "-"
            print(
                f"| {row['tr']} | {row['system'] or '-'} | {epics} | {adrs} | "
                f"{len(row['stories'])} | {row['state']} |"
            )
        if not data["rows"]:
            print("(no requirements found)")
        for issue in data["issues"]:
            print(f"{issue['severity']:7} {issue['check']}: {issue['message']}")
        states = summary["states"]
        print(
            f"{summary['total']} TR(s) · covered {states['covered']} · epic-only {states['epic-only']} · "
            f"blocked {states['blocked (Proposed)']} · orphan {states['orphan (no epic)']} · "
            f"no-registry {states['no-registry']} · {summary['errors']} error(s), {summary['warnings']} warning(s)"
        )
        if states["blocked (Proposed)"]:
            print("Blocked requirements: run /architecture-decision to accept or write their ADR.")
        print(f"VERDICT: {verdict['verdict']} — {verdict['reason']}")
    if args.strict and verdict["verdict"] in ("FAIL", "NOT ASSESSED"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
