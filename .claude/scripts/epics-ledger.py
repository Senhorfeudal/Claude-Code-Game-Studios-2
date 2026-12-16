#!/usr/bin/env python3
"""Epic ledger: requirement coverage history and epics index check.

Each epic keeps `production/epics/<epic-slug>/epic-ledger.json`, the machine
view of its EPIC.md `## GDD Requirements` table. Requirement identity is the TR
id, so a later run can say deterministically whether an untraced requirement is
new, recurring, or reopened (an Accepted ADR was lost), and whether it was
resolved (an ADR now covers it, or the TR left the epic).

Ledger schema::

    {
      "epic": "combat",                 # epic slug, the folder name
      "layer": "Core",                  # Foundation | Core | Feature | Presentation
      "system": "Combat",               # GDD system name
      "gdd": "design/gdd/combat.md",     # source GDD path
      "status": "Ready",                # EPIC.md Status
      "adrs": ["ADR-0003"],             # governing ADR ids
      "requirements": [
        {"tr": "TR-combat-001", "status": "covered", "adr": "ADR-0003",
         "reason": "Accepted ADR covers it"}
      ],
      "stories": 3,                     # story files in the epic folder
      "date": "2026-12-14",
      "verdict": "COMPLETE"
    }

Requirement `status` is `covered` (an Accepted ADR addresses the TR) or
`untraced` (no ADR, or only a non-Accepted one). `adr` names the ADR seen and
`reason` says why the requirement is untraced.

`diff --write` enriches the ledger in place: each requirement gains
`transition` (new / recurring / reopened / resolved / unchanged), `first_seen`
and `runs_open`; a `ledger` summary holds the previous path and the counts; and
a previously untraced TR that is absent from the new ledger is listed under
`resolved` with its `resolved_in` date.

Usage:
    python3 .claude/scripts/epics-ledger.py scan --root . --write
    python3 .claude/scripts/epics-ledger.py diff production/epics/combat/epic-ledger.json
    python3 .claude/scripts/epics-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/epics-ledger.py status
    python3 .claude/scripts/epics-ledger.py check-index

`scan` builds each ledger from its EPIC.md (never hand-written), so the JSON
cannot be silently skipped; it exits 2 with `NOT ASSESSED` when there is no
epic. `check-index` observes and never edits `production/epics/index.md`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

COVERED = "covered"
UNTRACED = "untraced"
STATUSES = (COVERED, UNTRACED)
TRANSITIONS = ("new", "recurring", "reopened", "resolved")


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"epics-ledger: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"epics-ledger: {path} is not a JSON object")
    data.setdefault("requirements", [])
    return data


def prepare(ledger: dict) -> dict:
    date = str(ledger.get("date", ""))
    for index, requirement in enumerate(ledger["requirements"], 1):
        requirement.setdefault("tr", f"TR-{index:03d}")
        status = str(requirement.get("status", UNTRACED)).lower()
        requirement["status"] = status if status in STATUSES else UNTRACED
        requirement.setdefault("adr", None)
        requirement.setdefault("reason", "")
        requirement.setdefault("first_seen", date)
        requirement.setdefault("runs_open", 0 if requirement["status"] == COVERED else 1)
    return ledger


def project_root(path: Path) -> Path:
    for parent in path.resolve().parents:
        if (parent / "production/epics").is_dir():
            return parent
    return Path(".")


def latest(root: Path, epic: str, exclude: Path | None = None) -> Path | None:
    directory = root / "production/epics"
    if not directory.is_dir():
        return None
    candidates = []
    for path in sorted(directory.rglob("epic-ledger.json")):
        if exclude is not None and path.resolve() == exclude:
            continue
        if epic and path.parent.name != epic:
            continue
        candidates.append(path)
    return candidates[-1] if candidates else None


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        previous_path = latest(project_root(new_path), str(new.get("epic", "")), exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    prev_map = {str(item["tr"]): item for item in (previous or {}).get("requirements", [])}
    date = str(new.get("date", ""))
    counts: dict[str, int] = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()

    for requirement in new["requirements"]:
        key = str(requirement["tr"])
        seen.add(key)
        prior = prev_map.get(key)
        covered = requirement["status"] == COVERED
        if prior is None:
            requirement["transition"] = "new"
            requirement["runs_open"] = 0 if covered else 1
        else:
            requirement["first_seen"] = prior.get("first_seen") or date
            prior_covered = prior.get("status") == COVERED
            prior_runs = int(prior.get("runs_open", 0))
            if covered:
                requirement["transition"] = "unchanged" if prior_covered else "resolved"
                requirement["runs_open"] = 0
            elif prior_covered:
                requirement["transition"] = "reopened"
                requirement["runs_open"] = max(prior_runs, 0) + 1
            else:
                requirement["transition"] = "recurring"
                requirement["runs_open"] = max(prior_runs, 1) + 1
        counts[requirement["transition"]] += 1
        if requirement["transition"] != "unchanged":
            summary.append(
                f"{requirement['transition'].upper():9} {key} [{requirement['status']}] "
                f"{requirement.get('reason', '')} (open {requirement['runs_open']} run(s))"
            )

    resolved_absent = []
    for key, prior in prev_map.items():
        if key in seen or prior.get("status") == COVERED:
            continue
        resolved_absent.append(
            {
                "tr": key,
                "adr": prior.get("adr"),
                "reason": prior.get("reason", ""),
                "resolved_in": date,
            }
        )
        counts["resolved"] += 1
        summary.append(f"RESOLVED  {key} (absent from this ledger)")
    if resolved_absent:
        known = {str(entry.get("tr")) for entry in new.get("resolved", [])}
        new["resolved"] = list(new.get("resolved", [])) + [
            entry for entry in resolved_absent if entry["tr"] not in known
        ]

    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in TRANSITIONS},
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(
            json.dumps(
                {
                    "ledger": new["ledger"],
                    "counts": new["ledger"]["counts"],
                    "summary": summary,
                    "requirements": new["requirements"],
                },
                indent=2,
            )
        )
    else:
        print(f"## Epic ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **new["ledger"]["counts"]
            )
        )
        for line in summary:
            print(f"- {line}")
        untraced = [item for item in new["requirements"] if item["status"] != COVERED]
        print(f"UNTRACED: {len(untraced)} of {len(new['requirements'])} requirement(s)")
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, as_json: bool) -> int:
    directory = root / "production/epics"
    paths = sorted(directory.rglob("epic-ledger.json")) if directory.is_dir() else []
    rows = []
    for path in paths:
        ledger = prepare(load(path))
        untraced = [str(item["tr"]) for item in ledger["requirements"] if item["status"] != COVERED]
        if untraced:
            rows.append(
                {"epic": ledger.get("epic") or path.parent.name, "ledger": str(path), "untraced": untraced}
            )
    if as_json:
        print(
            json.dumps(
                {"epics": rows, "total_untraced": sum(len(row["untraced"]) for row in rows)}, indent=2
            )
        )
    elif not rows:
        print(f"epics-ledger: no untraced requirement in {len(paths)} epic ledger(s)")
    else:
        print(f"## Epic ledgers with untraced requirements ({len(rows)})")
        for row in rows:
            print(f"- {row['epic']} ({row['ledger']}): {', '.join(row['untraced'])}")
    return 0


def slugify(text: str) -> str:
    text = re.sub(r"[`*_]", "", str(text)).strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def table_rows(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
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


def check_index(root: Path, as_json: bool) -> int:
    index_path = root / "production/epics/index.md"
    directory = root / "production/epics"
    folders: dict[str, Path] = {}
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_dir() and ((path / "EPIC.md").is_file() or (path / "epic-ledger.json").is_file()):
                folders[path.name] = path

    problems: list[dict] = []
    rows: list[dict] = []
    if not index_path.is_file():
        if folders:
            problems.append(
                {
                    "check": "missing-index",
                    "epic": "",
                    "message": f"{index_path} does not exist while {len(folders)} epic folder(s) do",
                }
            )
    else:
        header, data = table_rows(index_path.read_text(encoding="utf-8", errors="replace"))
        epic_column = column(header, "epic", 0)
        stories_column = column(header, "stories", 4)
        seen: dict[str, list[int]] = defaultdict(list)
        for number, values in data:
            name = values[epic_column] if epic_column < len(values) else ""
            key = slugify(name)
            if not key:
                continue
            seen[key].append(number)
            rows.append(
                {
                    "line": number,
                    "epic": name,
                    "slug": key,
                    "stories": values[stories_column] if stories_column < len(values) else "",
                }
            )
        for key, lines_seen in sorted(seen.items()):
            if len(lines_seen) > 1:
                problems.append(
                    {
                        "check": "duplicate-row",
                        "epic": key,
                        "message": f"{key} has {len(lines_seen)} rows "
                        f"(lines {', '.join(str(number) for number in lines_seen)})",
                    }
                )
        for key in sorted(seen):
            if key not in folders:
                problems.append(
                    {
                        "check": "missing-folder",
                        "epic": key,
                        "message": f"row {key} (line {seen[key][0]}) has no production/epics/{key}/EPIC.md",
                    }
                )
        for key in sorted(folders):
            if key not in seen:
                problems.append(
                    {
                        "check": "missing-row",
                        "epic": key,
                        "message": f"production/epics/{key}/EPIC.md has no row in index.md",
                    }
                )
        for row in rows:
            folder = folders.get(row["slug"])
            if folder is None:
                continue
            actual = len(list(folder.glob("story-*.md")))
            declared = parse_stories(row["stories"])
            if declared is not None and declared != actual:
                problems.append(
                    {
                        "check": "stories-mismatch",
                        "epic": row["slug"],
                        "message": f"{row['slug']} line {row['line']}: index says "
                        f"{row['stories']!r}, {actual} story file(s) on disk",
                    }
                )

    for key, folder in sorted(folders.items()):
        ledger_path = folder / "epic-ledger.json"
        if not ledger_path.is_file():
            continue
        ledger = load(ledger_path)
        epic = str(ledger.get("epic", ""))
        if epic and slugify(epic) != key:
            problems.append(
                {
                    "check": "ledger-mismatch",
                    "epic": key,
                    "message": f"{ledger_path}: ledger epic {epic!r} disagrees with the folder {key!r}",
                }
            )

    report = {
        "index": str(index_path) if index_path.is_file() else None,
        "rows": len(rows),
        "folders": len(folders),
        "problems": problems,
    }
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        source = str(index_path) if index_path.is_file() else "index.md absent"
        print(f"## Epics index check ({source})")
        print(f"{len(rows)} row(s) · {len(folders)} epic folder(s) · {len(problems)} problem(s)")
        for problem in problems:
            print(f"- {problem['check'].upper():15} {problem['message']}")
    return 0


def adr_statuses(root: Path) -> dict[str, str]:
    """ADR id -> Status word, for the coverage cell's named ADRs."""
    statuses: dict[str, str] = {}
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return statuses
    for path in directory.rglob("*.md"):
        match = re.search(r"ADR[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
        if not match:
            continue
        adr = f"ADR-{int(match.group(1)):04d}"
        text = path.read_text(encoding="utf-8", errors="replace")
        found = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
        value = found.group(1).strip().strip("`") if found else ""
        if not value:
            statuses[adr] = "NO STATUS"
            continue
        for candidate in ("Accepted", "Proposed", "Deprecated", "Superseded"):
            if candidate.lower() in value.lower():
                statuses[adr] = candidate
                break
        else:
            statuses[adr] = value.split("|")[0].strip() or "NO STATUS"
    return statuses


def parse_epic(path: Path, adr_status: dict[str, str]) -> dict:
    """Build one epic's ledger from its EPIC.md."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    header: dict[str, str] = {}
    for line in lines:
        match = re.match(
            r"^>\s*\*\*(Layer|GDD|Architecture Module|Status|Stories)\*\*:\s*(.*)$", line
        )
        if match:
            header[match.group(1)] = match.group(2).strip()
    title = next(
        (re.sub(r"^#\s+Epic:\s*", "", line).strip() for line in lines if line.startswith("# Epic:")),
        path.parent.name,
    )

    adrs: list[str] = []
    requirements: list[dict] = []
    state = ""
    for line in lines:
        heading = re.match(r"^##\s+(.*)$", line)
        if heading:
            name = heading.group(1).strip().lower()
            state = "adrs" if name.startswith("governing adrs") else (
                "requirements" if name.startswith("gdd requirements") else ""
            )
            continue
        if state == "adrs":
            adrs.extend(re.findall(r"ADR-\d{3,4}", line))
        elif state == "requirements" and line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue
            if not cells or not re.match(r"TR-", cells[0]):
                continue
            if cells[0].lower() in ("tr-id", "tr", "tr id"):
                continue
            coverage = cells[2] if len(cells) > 2 else ""
            named = re.findall(r"ADR-\d{3,4}", coverage)
            accepted = [adr for adr in named if adr_status.get(adr) == "Accepted"]
            if accepted:
                requirements.append(
                    {"tr": cells[0], "status": COVERED, "adr": accepted[0],
                     "reason": "Accepted ADR covers it"}
                )
            else:
                adr = named[0] if named else ""
                reason = (
                    f"{adr} is {adr_status.get(adr, 'MISSING')}" if adr else "No ADR named"
                )
                requirements.append(
                    {"tr": cells[0], "status": UNTRACED, "adr": adr, "reason": reason}
                )

    return {
        "epic": path.parent.name,
        "layer": header.get("Layer", ""),
        "system": title,
        "gdd": header.get("GDD", ""),
        "status": header.get("Status", ""),
        "adrs": sorted(set(adrs)),
        "requirements": requirements,
        "stories": len(list(path.parent.glob("story-*.md"))),
        "date": date.today().isoformat(),
        "verdict": "COMPLETE",
    }


def scan(root: Path, write: bool, as_json: bool) -> int:
    epics = sorted((root / "production/epics").glob("*/EPIC.md"))
    if not epics:
        print("NOT ASSESSED: no epics under production/epics/")
        return 2
    adr_status = adr_statuses(root)
    ledgers = []
    for path in epics:
        ledger = parse_epic(path, adr_status)
        ledgers.append(ledger)
        target = path.parent / "epic-ledger.json"
        if write:
            target.write_text(
                json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        untraced = sum(1 for item in ledger["requirements"] if item["status"] != COVERED)
        if not as_json:
            print(
                f"{ledger['epic']}: {len(ledger['requirements'])} requirement(s), "
                f"{untraced} untraced, {ledger['stories']} story file(s)"
                + (f" -> {target}" if write else "")
            )
    if as_json:
        print(json.dumps(ledgers, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Epic ledger and index check for /create-epics.")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="build each epic ledger from its EPIC.md")
    scan_parser.add_argument("--root", default=".")
    scan_parser.add_argument("--write", action="store_true")
    scan_parser.add_argument("--json", action="store_true")

    diff_parser = sub.add_parser("diff", help="classify requirements against the previous ledger")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="epics whose ledger has untraced requirements")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    index_parser = sub.add_parser("check-index", help="compare index.md rows with epic folders and ledgers")
    index_parser.add_argument("--root", default=".")
    index_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "scan":
        return scan(Path(args.root).resolve(), args.write, args.json)
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    if args.command == "status":
        return status(Path(args.root).resolve(), args.json)
    return check_index(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
