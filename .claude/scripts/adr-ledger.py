#!/usr/bin/env python3
"""ADR ledger: deterministic state of docs/architecture/adr-*.md.

An ADR's state lives only in prose: a status changes in one file, a
`Last Verified` date ages silently, two files can claim one number, and a
dependency or requirement link is one table row away. This script reads every
ADR once and writes the machine view, so a skill can ask for transitions,
staleness and numbering problems without opening each file.

Ledger path: docs/architecture/adr-ledger.json

Ledger schema (`adrs` sorted by id, then file):
    {
      "adrs": [
        {
          "id": "ADR-0003",                 # file name first, heading as fallback
          "file": "docs/architecture/adr-0003-hitbox.md",  # root-relative
          "title": "Hitbox",                # from `# ADR-0003: Hitbox`
          "status": "Proposed",             # first word under `## Status`; "" when missing
          "date": "2026-01-02",             # first YYYY-MM-DD under `## Date`
          "last_verified": "2026-02-03",    # first YYYY-MM-DD under `## Last Verified`
          "layer": "Foundation",           # **Layer** row of `## Engine Compatibility`
          "depends_on": ["ADR-0001"],      # ids on the **Depends On** row; [] when none
          "supersedes": null,              # id(s) this record replaces, comma-joined
          "requirements": ["TR-combat-001"] # TR ids under `## GDD Requirements Addressed`
        }
      ]
    }

Empty strings and empty lists mean the section or row was missing or unfilled;
the template's `[bracket]` placeholders count as unfilled.

`supersedes` is resolved both ways: a `## Status` line `Superseded by ADR-0007`
gives ADR-0007 -> ADR-0003, and a line `Supersedes ADR-0002` gives this ADR ->
ADR-0002. Several targets are comma-joined.

Usage:
    python3 .claude/scripts/adr-ledger.py scan
    python3 .claude/scripts/adr-ledger.py scan --write
    python3 .claude/scripts/adr-ledger.py diff NEW.json
    python3 .claude/scripts/adr-ledger.py diff NEW.json --previous docs/architecture/adr-ledger.json --json
    python3 .claude/scripts/adr-ledger.py status

`diff` compares by ADR id: new, status-changed, stale (`Last Verified` older
than 90 days), removed (no entry in the new ledger), unchanged. One entry gets
one label, in that precedence order. A duplicated id is compared once, using
the first file in sorted order; `status` reports duplicates. With `--previous`
omitted, the previous ledger is docs/architecture/adr-ledger.json under the
current directory. `diff --write` saves the compared ledger back to NEW.json.

`status` reads the ADR files on disk, not the stored ledger, so it reports the
current state even when the ledger is stale: Proposed ADRs, ADRs with no
Status, stale ones, superseded ones with no successor named, duplicate numbers
and gaps in the numbering.

Reports issues; never edits an ADR. Exit code is 0 for every completed run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ADR_DIR = "docs/architecture"
LEDGER = f"{ADR_DIR}/adr-ledger.json"
STALE_DAYS = 90
LAYERS = ("Foundation", "Core", "Feature", "Presentation")
STATUS_WORDS = ("Superseded", "Accepted", "Proposed", "Deprecated")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR_ID = re.compile(r"\bADR[-_ ]?(\d{3,4})\b", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
HEADING = re.compile(r"^(#+)\s+(.*)$")
TITLE = re.compile(r"^#\s+ADR[-_ ]?\d+\s*[:.\-\u2013\u2014]\s*(.+)$", re.IGNORECASE)
SUPERSEDES = re.compile(r"supersedes\s+ADR[-_ ]?(\d+)", re.IGNORECASE)


def adr_paths(root: Path) -> list[Path]:
    directory = root / ADR_DIR
    return sorted(directory.glob("adr-*.md")) if directory.is_dir() else []


def section(lines: list[str], name: str) -> list[str]:
    """Lines under the `## name` heading, up to the next heading at its level."""
    collected: list[str] = []
    inside = False
    level = 0
    for line in lines:
        match = HEADING.match(line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            if re.sub(r"\s+", " ", match.group(2)).strip().lower() == name.lower():
                inside, level = True, len(match.group(1))
        elif inside:
            collected.append(line)
    return collected


def first_value(lines: list[str]) -> str:
    for line in lines:
        value = line.strip()
        if value and not value.startswith(">"):
            return value
    return ""


def first_date(lines: list[str]) -> str:
    for line in lines:
        match = DATE.search(line)
        if match:
            return match.group(1)
    return ""


def normalize_status(raw: str) -> str:
    value = re.sub(r"[*_`]", "", raw).strip()
    if not value or value.startswith("["):
        return ""
    lowered = value.lower()
    for word in STATUS_WORDS:
        if lowered.startswith(word.lower()) or f" {word.lower()}" in lowered:
            return word
    return value.split("|")[0].strip()


def layer_of(lines: list[str]) -> str:
    for line in section(lines, "Engine Compatibility"):
        match = re.match(r"^\|\s*\*\*Layer\*\*\s*\|(.*?)\|\s*$", line)
        if not match:
            continue
        cell = match.group(1).strip()
        if not cell or cell.startswith("["):
            return ""
        for name in LAYERS:
            if re.search(rf"\b{name}\b", cell, re.IGNORECASE):
                return name
        return cell
    return ""


def depends_on(lines: list[str], own_id: str) -> list[str]:
    found: set[str] = set()
    for line in section(lines, "ADR Dependencies"):
        if "**Depends On**" not in line:
            continue
        for match in ADR_ID.finditer(line):
            found.add(f"ADR-{int(match.group(1)):04d}")
    found.discard(own_id)
    return sorted(found)


def requirements(lines: list[str]) -> list[str]:
    return sorted(set(TR.findall("\n".join(section(lines, "GDD Requirements Addressed")))))


def parse(path: Path, root: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    heading = next((line for line in lines if re.match(r"^#\s+", line)), "")
    file_id = FILE_ID.search(path.name)
    heading_id = ADR_ID.search(heading)
    if file_id:
        adr_id = f"ADR-{int(file_id.group(1)):04d}"
    elif heading_id:
        adr_id = f"ADR-{int(heading_id.group(1)):04d}"
    else:
        adr_id = ""
    title_match = TITLE.match(heading)
    title = title_match.group(1).strip() if title_match else ""
    if title.startswith("["):
        title = ""
    status_raw = first_value(section(lines, "Status"))
    return {
        "id": adr_id,
        "file": path.relative_to(root).as_posix(),
        "title": title,
        "status": normalize_status(status_raw),
        "date": first_date(section(lines, "Date")),
        "last_verified": first_date(section(lines, "Last Verified")),
        "layer": layer_of(lines),
        "depends_on": depends_on(lines, adr_id),
        "supersedes": None,
        "requirements": requirements(lines),
        "_status_raw": status_raw,
        "_text": text,
    }


def collect(root: Path) -> list[dict]:
    return [parse(path, root) for path in adr_paths(root)]


def build_ledger(root: Path) -> dict:
    entries = collect(root)
    replaced: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        raw = entry.pop("_status_raw", "")
        if entry["status"] != "Superseded":
            continue
        for match in ADR_ID.finditer(raw):
            successor = f"ADR-{int(match.group(1)):04d}"
            if successor != entry["id"]:
                replaced[successor].add(entry["id"])
    for entry in entries:
        text = entry.pop("_text", "")
        for match in SUPERSEDES.finditer(text):
            replaced[entry["id"]].add(f"ADR-{int(match.group(1)):04d}")
    for entry in entries:
        targets = sorted(replaced.get(entry["id"], set()))
        entry["supersedes"] = ",".join(targets) if targets else None
    entries.sort(key=lambda entry: (entry["id"], entry["file"]))
    return {"adrs": entries}


def age_days(value: str) -> int | None:
    try:
        then = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return (date.today() - then).days


def cell(value: object) -> str:
    return str(value).replace("|", "\\|") if value else "-"


def scan(root: Path, write: bool, as_json: bool) -> int:
    ledger = build_ledger(root)
    entries = ledger["adrs"]
    if write:
        target = root / LEDGER
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    if as_json:
        print(json.dumps(ledger, indent=2, ensure_ascii=False))
    else:
        print(f"ADR ledger: {len(entries)} ADR(s) from {ADR_DIR}/adr-*.md")
        if entries:
            print("| ADR | Status | Layer | Date | Last Verified | Depends On | Requirements |")
            print("|---|---|---|---|---|---|---|")
            for entry in entries:
                print(
                    f"| {cell(entry['id'])} | {cell(entry['status'])} | {cell(entry['layer'])} "
                    f"| {cell(entry['date'])} | {cell(entry['last_verified'])} "
                    f"| {cell(', '.join(entry['depends_on']))} | {len(entry['requirements'])} |"
                )
        else:
            print("(no ADRs yet)")
        if write:
            print(f"Wrote {LEDGER}")
    return 0


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"adr-ledger: {path} is not a JSON object")
    data.setdefault("adrs", [])
    if not isinstance(data["adrs"], list):
        raise SystemExit(f"adr-ledger: {path} has no adrs list")
    return data


def status_key(entry: dict) -> str:
    status = str(entry.get("status", "")).strip()
    return status.split()[0].lower() if status else "no-status"


def index(entries: list[dict]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for entry in sorted(entries, key=lambda item: str(item.get("file", ""))):
        indexed.setdefault(str(entry.get("id") or entry.get("file", "")), entry)
    return indexed


def duplicated_ids(entries: list[dict]) -> set[str]:
    counts = Counter(str(entry.get("id", "")) for entry in entries)
    return {adr_id for adr_id, count in counts.items() if adr_id and count > 1}


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    if previous_path is None:
        previous_path = Path(LEDGER)
    previous = load(previous_path) if previous_path.is_file() else None
    new_map = index(new["adrs"])
    prev_map = index((previous or {}).get("adrs", []))
    counts: dict[str, int] = defaultdict(int)
    rows: list[dict] = []
    duplicates = sorted(
        duplicated_ids(new["adrs"]) | duplicated_ids((previous or {}).get("adrs", []))
    )

    for adr_id in sorted(set(new_map) | set(prev_map)):
        current = new_map.get(adr_id)
        prior = prev_map.get(adr_id)
        if current is None:
            counts["removed"] += 1
            rows.append(
                {
                    "id": adr_id,
                    "transition": "removed",
                    "status": (prior or {}).get("status", ""),
                    "file": (prior or {}).get("file", ""),
                    "title": (prior or {}).get("title", ""),
                }
            )
            continue
        days = age_days(str(current.get("last_verified", "")))
        if prior is None:
            transition = "new"
        elif status_key(prior) != status_key(current):
            transition = "status-changed"
        elif days is not None and days > STALE_DAYS:
            transition = "stale"
        else:
            transition = "unchanged"
        counts[transition] += 1
        row = {
            "id": adr_id,
            "transition": transition,
            "status": current.get("status", ""),
            "file": current.get("file", ""),
            "title": current.get("title", ""),
            "last_verified": current.get("last_verified", ""),
        }
        if transition == "status-changed":
            row["previous_status"] = (prior or {}).get("status", "")
        if days is not None:
            row["days_since_verified"] = days
        rows.append(row)

    order = ("new", "status-changed", "stale", "removed", "unchanged")
    summary = {key: counts.get(key, 0) for key in order}
    if write:
        new_path.write_text(
            json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": {
                        "previous": str(previous_path) if previous_path else None,
                        "counts": summary,
                        "duplicates": duplicates,
                    },
                    "entries": [row for row in rows if row["transition"] != "unchanged"],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"## ADR ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            f"NEW {summary['new']} · STATUS-CHANGED {summary['status-changed']} · "
            f"STALE {summary['stale']} · REMOVED {summary['removed']} · "
            f"UNCHANGED {summary['unchanged']}"
        )
        if duplicates:
            print(f"- note: duplicated id(s) compared once: {', '.join(duplicates)} (run status)")
        for row in rows:
            if row["transition"] == "unchanged":
                continue
            status = row.get("status") or "no-status"
            if row["transition"] == "status-changed":
                detail = f"[{row.get('previous_status') or 'no-status'} → {status}]"
            elif row["transition"] == "stale":
                detail = (
                    f"[{status}] last verified {row.get('last_verified') or 'never'} "
                    f"({row.get('days_since_verified')} days)"
                )
            elif row["transition"] == "removed":
                detail = f"[{status}] {row.get('file', '')}"
            else:
                detail = f"[{status}] {row.get('title', '')}"
            print(f"- {row['transition'].upper():14} {row['id']} {detail}".rstrip())
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, as_json: bool) -> int:
    entries = collect(root)
    entries.sort(key=lambda entry: (entry["id"], entry["file"]))
    proposed = [entry for entry in entries if entry["status"] == "Proposed"]
    no_status = [entry for entry in entries if not entry["status"]]
    stale = []
    for entry in entries:
        days = age_days(entry["last_verified"])
        if days is not None and days > STALE_DAYS:
            stale.append({"id": entry["id"], "last_verified": entry["last_verified"], "days": days})
    no_successor = [
        entry
        for entry in entries
        if entry["status"] == "Superseded" and not ADR_ID.search(entry["_status_raw"])
    ]
    counts = Counter(entry["id"] for entry in entries)
    duplicates = {
        adr_id: [entry["file"] for entry in entries if entry["id"] == adr_id]
        for adr_id in sorted(counts)
        if adr_id and counts[adr_id] > 1
    }
    numbers = sorted({int(entry["id"].split("-")[1]) for entry in entries if entry["id"]})
    known = set(numbers)
    gaps = [f"ADR-{number:04d}" for number in range(numbers[0], numbers[-1] + 1) if number not in known] if numbers else []

    if as_json:
        print(
            json.dumps(
                {
                    "adrs": len(entries),
                    "proposed": [entry["id"] for entry in proposed],
                    "no_status": [entry["id"] for entry in no_status],
                    "stale": stale,
                    "superseded_without_successor": [entry["id"] for entry in no_successor],
                    "duplicates": duplicates,
                    "gaps": gaps,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"ADR status: {len(entries)} ADR(s) in {ADR_DIR}")

    def block(title: str, lines: list[str]) -> None:
        print(f"\n{title} ({len(lines)}):")
        if not lines:
            print("(none)")
            return
        for line in lines:
            print(f"- {line}")

    block("Proposed", [f"{entry['id']} {entry['title']}".strip() for entry in proposed])
    block("No Status", [f"{entry['id']} {entry['file']}" for entry in no_status])
    block(
        f"Stale >{STALE_DAYS} days",
        [
            f"{item['id']} last verified {item['last_verified']} ({item['days']} days)"
            for item in stale
        ],
    )
    block(
        "Superseded with no successor named",
        [f"{entry['id']} {entry['title']}".strip() for entry in no_successor],
    )
    block("Duplicate numbers", [f"{adr_id}: {', '.join(files)}" for adr_id, files in duplicates.items()])
    block("Numbering gaps", gaps)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ADR ledger operations for /architecture-decision.")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="build the ledger from docs/architecture/adr-*.md")
    scan_parser.add_argument("--root", default=".")
    scan_parser.add_argument("--write", action="store_true")
    scan_parser.add_argument("--json", action="store_true")

    diff_parser = sub.add_parser("diff", help="classify a new ledger against the previous one")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="report ADR issues")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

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
    return status(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
