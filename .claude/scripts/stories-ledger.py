#!/usr/bin/env python3
"""Stories ledger: history and drift checks for one epic's story set.

/create-stories writes one story file per implementable behaviour. This script
keeps a machine view of the epic's stories, so a later run can tell a new story
from a recurring one, see a Blocked -> Ready transition, and catch the EPIC.md
Stories table drifting from the files on disk.

Ledger path, one ledger per epic:
    production/epics/<epic-slug>/stories-ledger.json

Ledger schema (`first_seen`, `runs_open` and `transition` are filled by
`diff --write`):
{
  "epic": "combat",
  "date": "2026-12-14",
  "stories": [
    {"number": "001", "path": "production/epics/combat/story-001-hitbox.md",
     "title": "Hitbox resolution", "type": "Logic", "tr": "TR-combat-001",
     "adr": "ADR-0003", "status": "Ready", "estimate": "M",
     "first_seen": "2026-12-14", "runs_open": 0, "transition": "new"}
  ],
  "counts": {
    "by_type": {"Logic": 1},
    "by_status": {"Ready": 1, "Blocked": 0}
  }
}

Story status: Ready | Blocked. A Blocked story stays open until its ADR is
accepted; `runs_open` counts the ledgers it has been open in. Identity across
runs is the story path, or `story-<number>` when the path is empty. NUMBER
REUSE is flagged when a story number points at a different path or title than
the previous ledger: it is never silently treated as the same story. A story
that disappears while Blocked is recorded as resolved with `"absent": true`.

Usage:
    python3 .claude/scripts/stories-ledger.py diff production/epics/combat/stories-ledger.json
    python3 .claude/scripts/stories-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/stories-ledger.py status
    python3 .claude/scripts/stories-ledger.py status --json
    python3 .claude/scripts/stories-ledger.py check-epic production/epics/combat

Exit codes: 0 clean, 1 check-epic found issues.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LEDGER_NAME = "stories-ledger.json"
STATUSES = ("Ready", "Blocked")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def story_number(value: object) -> str:
    """Canonical story number: 1, 01 and 001 are the same number."""
    text = normalize(value)
    match = re.search(r"\d+", text)
    if match:
        return f"{int(match.group(0)):03d}"
    return text


def story_status(value: object) -> str:
    text = normalize(value).lower()
    return "Blocked" if text.startswith("block") else "Ready"


def is_blocked(story: dict) -> bool:
    return str(story.get("status", "")).lower() == "blocked"


def story_key(story: dict) -> str:
    path = norm_path(story.get("path"))
    if path:
        return path
    return f"story-{story_number(story.get('number'))}"


def prepare(ledger: dict) -> dict:
    ledger.setdefault("epic", "")
    ledger.setdefault("date", "")
    ledger.setdefault("stories", [])
    for story in ledger["stories"]:
        story.setdefault("number", "")
        story.setdefault("path", "")
        if not story["number"] and story["path"]:
            story["number"] = story_number(Path(norm_path(story["path"])).name)
        story["number"] = story_number(story["number"])
        story.setdefault("title", "")
        story.setdefault("type", "")
        story.setdefault("tr", "")
        story.setdefault("adr", "")
        story.setdefault("status", "Ready")
        story["status"] = story_status(story["status"])
        story.setdefault("estimate", "")
        story.setdefault("first_seen", ledger["date"])
        story.setdefault("runs_open", 0)
    return ledger


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"stories-ledger: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"stories-ledger: {path} is not a JSON object")
    return prepare(data)


def tally(stories: list[dict]) -> dict:
    active = [story for story in stories if not story.get("absent")]
    by_type: dict[str, int] = defaultdict(int)
    by_status: dict[str, int] = defaultdict(int)
    for story in active:
        by_type[story.get("type") or "untyped"] += 1
        by_status[story.get("status") or "Ready"] += 1
    return {
        "by_type": {key: by_type[key] for key in sorted(by_type)},
        "by_status": {key: by_status.get(key, 0) for key in STATUSES},
    }


def latest(root: Path, exclude: Path | None = None, epic: str = "") -> Path | None:
    candidates: list[Path] = []
    for path in sorted((root / "production/epics").glob(f"*/{LEDGER_NAME}")):
        if exclude is not None and path.resolve() == exclude:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if epic and str(data.get("epic", "")) not in ("", epic) and path.parent.name != epic:
            continue
        candidates.append(path)
    return candidates[-1] if candidates else None


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    if previous_path is not None and not previous_path.is_file():
        raise SystemExit(f"stories-ledger: previous ledger not found: {previous_path}")
    if previous_path is None:
        previous_path = latest(Path("."), exclude=new_path.resolve(), epic=str(new.get("epic", "")))
    if previous_path is not None and previous_path.resolve() == new_path.resolve():
        raise SystemExit("stories-ledger: --previous must differ from the ledger being compared")
    previous = load(previous_path) if previous_path and previous_path.is_file() else None
    prior_stories = (previous or {}).get("stories", [])
    prev_map = {story_key(story): story for story in prior_stories}
    prev_by_number: dict[str, dict] = {}
    for story in prior_stories:
        number = story_number(story.get("number"))
        if number:
            prev_by_number.setdefault(number, story)
    date = new.get("date", "")
    summary: list[str] = []
    reuse: list[dict] = []

    # NUMBER REUSE: the same number now points at another path or title.
    for story in new["stories"]:
        number = story_number(story.get("number"))
        prior = prev_by_number.get(number)
        if prior is None:
            continue
        prior_path = norm_path(prior.get("path"))
        path = norm_path(story.get("path"))
        prior_title = normalize(prior.get("title"))
        title = normalize(story.get("title"))
        path_changed = bool(prior_path and path and prior_path != path)
        title_changed = bool(prior_title and title and prior_title.lower() != title.lower())
        if not (path_changed or title_changed):
            continue
        story["number_reuse"] = True
        reuse.append(
            {
                "number": number,
                "previous_path": prior_path,
                "path": path,
                "previous_title": prior_title,
                "title": title,
            }
        )
        summary.append(
            f"NUMBER REUSE {number}: {prior_path or 'story-' + number} -> "
            f"{path or 'story-' + number}"
            + (f" (title '{prior_title}' -> '{title}')" if title_changed else "")
        )

    counts: dict[str, int] = defaultdict(int)
    seen: set[str] = set()
    for story in new["stories"]:
        key = story_key(story)
        seen.add(key)
        prior = prev_map.get(key)
        blocked = is_blocked(story)
        if prior is None:
            story["transition"] = "new"
            story["first_seen"] = story.get("first_seen") or date
            story["runs_open"] = 1 if blocked else 0
        else:
            story["first_seen"] = prior.get("first_seen") or date
            prior_blocked = is_blocked(prior)
            prior_runs = int(prior.get("runs_open", 0) or 0)
            if prior_blocked:
                prior_runs = max(prior_runs, 1)
            if blocked and prior_blocked:
                story["transition"] = "recurring"
                story["runs_open"] = prior_runs + 1
            elif blocked:
                story["transition"] = "reopened"
                story["runs_open"] = prior_runs + 1
            elif prior_blocked:
                story["transition"] = "resolved"
                story["runs_open"] = 0
                story["resolved_in"] = date
            else:
                story["transition"] = "unchanged"
                story["runs_open"] = 0
        counts[story["transition"]] += 1
        if story["transition"] != "unchanged":
            summary.append(
                f"{story['transition'].upper():9} {story['number']} [{story['status']}] "
                f"{story.get('title', '')} (open {story['runs_open']} run(s))"
            )

    # A Blocked story that disappeared from the new ledger is resolved, absent.
    for key, prior in prev_map.items():
        if key in seen or not is_blocked(prior):
            continue
        entry = dict(prior)
        entry.update(
            status="Ready",
            transition="resolved",
            resolved_in=date,
            runs_open=0,
            absent=True,
        )
        new["stories"].append(entry)
        counts["resolved"] += 1
        summary.append(
            f"RESOLVED  {entry.get('number', '')} {entry.get('title', '')} (absent this run)"
        )

    new["counts"] = tally(new["stories"])
    new["ledger"] = {
        "previous": norm_path(previous_path) if previous_path else None,
        "counts": {
            key: counts.get(key, 0)
            for key in ("new", "recurring", "reopened", "resolved", "unchanged")
        },
        "number_reuse": reuse,
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(
            json.dumps(
                {"ledger": new["ledger"], "counts": new["counts"], "summary": summary},
                indent=2,
            )
        )
    else:
        print(f"## Stories ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            " · ".join(
                f"{label} {counts.get(key, 0)}"
                for key, label in (
                    ("new", "NEW"),
                    ("recurring", "RECURRING"),
                    ("reopened", "REOPENED"),
                    ("resolved", "RESOLVED"),
                    ("unchanged", "UNCHANGED"),
                )
            )
        )
        for line in summary:
            print(f"- {line}")
        if write:
            print(f"Wrote {new_path}")
    return 0


def blocked_reason(root: Path, story: dict) -> str:
    path = root / norm_path(story.get("path"))
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "BLOCKED:" in line:
                return normalize(line.lstrip("-*> "))
    adr = normalize(story.get("adr"))
    if adr:
        return f"{adr} is not Accepted"
    return "no ADR recorded"


def status(root: Path, as_json: bool) -> int:
    files = sorted((root / "production/epics").glob(f"*/{LEDGER_NAME}"))
    blocked: list[dict] = []
    for path in files:
        try:
            ledger = prepare(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as error:
            print(f"stories-ledger: skipping unreadable {path}: {error}", file=sys.stderr)
            continue
        for story in ledger["stories"]:
            if story.get("absent") or not is_blocked(story):
                continue
            blocked.append(
                {
                    "epic": ledger.get("epic") or path.parent.name,
                    "number": story["number"],
                    "path": norm_path(story["path"]),
                    "title": story["title"],
                    "adr": story["adr"],
                    "reason": blocked_reason(root, story),
                }
            )
    blocked.sort(key=lambda item: (str(item["epic"]), str(item["number"]), str(item["path"])))
    if as_json:
        print(json.dumps({"ledgers": len(files), "blocked": blocked}, indent=2))
        return 0
    print(f"{len(files)} ledger(s) · {len(blocked)} blocked story(ies)")
    for item in blocked:
        print(
            f"- {item['epic']}/{item['number']} [{item['title']}] "
            f"ADR: {item['adr'] or '-'} — {item['reason']}"
        )
    return 0


def epic_table(epic_path: Path) -> list[dict]:
    rows: list[dict] = []
    if not epic_path.is_file():
        return rows
    inside = False
    for line in epic_path.read_text(encoding="utf-8", errors="replace").splitlines():
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            if inside and level <= 2:
                inside = False
            if level <= 3 and heading.group(2).strip().lower().startswith("stories"):
                inside = True
            continue
        if not inside or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not re.search(r"\d", cells[0]):
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append(
            {
                "number": story_number(cells[0]),
                "title": cells[1],
                "type": cells[2] if len(cells) > 2 else "",
                "status": cells[3] if len(cells) > 3 else "",
                "adr": cells[4] if len(cells) > 4 else "",
            }
        )
    return rows


def check_epic(epic_dir: Path, as_json: bool) -> int:
    epic_dir = epic_dir.resolve()
    if not epic_dir.is_dir():
        raise SystemExit(f"stories-ledger: epic directory not found: {epic_dir}")
    files = sorted(epic_dir.glob("story-*.md"))
    file_numbers: dict[str, list[str]] = defaultdict(list)
    for path in files:
        match = re.search(r"story-(\d+)", path.name)
        number = story_number(match.group(1)) if match else path.stem
        file_numbers[number].append(path.name)
    rows = epic_table(epic_dir / "EPIC.md")
    table_numbers: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        table_numbers[row["number"]].append(row)

    ledger_path = epic_dir / LEDGER_NAME
    ledger: dict | None = None
    issues: list[dict] = []
    if ledger_path.is_file():
        try:
            data = json.loads(ledger_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            issues.append({"check": "ledger-unreadable", "message": f"{LEDGER_NAME}: {error}"})
        else:
            if isinstance(data, dict):
                ledger = prepare(data)
            else:
                issues.append(
                    {"check": "ledger-unreadable", "message": f"{LEDGER_NAME}: not a JSON object"}
                )

    # 1. A story file with no row in the EPIC.md Stories table.
    for number, names in sorted(file_numbers.items()):
        if number not in table_numbers:
            for name in names:
                issues.append(
                    {
                        "check": "file-missing-from-table",
                        "number": number,
                        "message": f"{name} ({number}) has no row in the EPIC.md Stories table",
                    }
                )

    # 2. A table row with no story file on disk.
    for number, table_rows in sorted(table_numbers.items()):
        if number not in file_numbers:
            for row in table_rows:
                issues.append(
                    {
                        "check": "table-row-missing-file",
                        "number": number,
                        "message": f"EPIC.md row {number} ({row['title']}) has no story file on disk",
                    }
                )

    # 3. The same story number twice in one source.
    for number, names in sorted(file_numbers.items()):
        if number and len(names) > 1:
            issues.append(
                {
                    "check": "duplicate-story-number",
                    "number": number,
                    "message": f"{number} appears in {len(names)} story files: {', '.join(names)}",
                }
            )
    for number, table_rows in sorted(table_numbers.items()):
        if number and len(table_rows) > 1:
            issues.append(
                {
                    "check": "duplicate-story-number",
                    "number": number,
                    "message": f"{number} appears in {len(table_rows)} EPIC.md Stories rows",
                }
            )
    ledger_numbers: list[str] = []
    if ledger is not None:
        grouped: dict[str, list[dict]] = defaultdict(list)
        for story in ledger["stories"]:
            if story.get("absent"):
                continue
            ledger_numbers.append(story["number"])
            grouped[story["number"]].append(story)
        for number, entries in sorted(grouped.items()):
            if number and len(entries) > 1:
                issues.append(
                    {
                        "check": "duplicate-story-number",
                        "number": number,
                        "message": f"{number} appears in {len(entries)} ledger entries",
                    }
                )

    # 4. A ledger story that is not on disk.
    if ledger is not None:
        disk_names = {path.name for path in files}
        for story in ledger["stories"]:
            if story.get("absent"):
                continue
            path = norm_path(story.get("path"))
            if path:
                if Path(path).name in disk_names:
                    continue
            elif story["number"] in file_numbers:
                continue
            issues.append(
                {
                    "check": "ledger-story-missing-file",
                    "number": story["number"],
                    "message": (
                        f"ledger {story['number']} ({path or 'no path'}) "
                        f"is not on disk in {epic_dir.name}/"
                    ),
                }
            )

    data = {
        "epic": epic_dir.name,
        "stories": [path.name for path in files],
        "table": rows,
        "ledger": None if ledger is None else ledger_numbers,
        "issues": issues,
    }
    if as_json:
        print(json.dumps(data, indent=2))
    else:
        print(f"## Epic check: {epic_dir}")
        print(
            f"Story files: {len(files)} · EPIC.md rows: {len(rows)} · "
            f"Ledger: {'absent' if ledger is None else str(len(ledger_numbers)) + ' stories'}"
        )
        for issue in issues:
            print(f"ISSUE {issue['check']}: {issue['message']}")
        if not issues:
            print("OK: story files, EPIC.md Stories table and ledger agree.")
    return 1 if issues else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stories ledger operations for /create-stories.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify stories against the previous ledger")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="blocked stories across all epic ledgers")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    check_parser = sub.add_parser("check-epic", help="compare story files, EPIC.md table and ledger")
    check_parser.add_argument("epic")
    check_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger),
            Path(args.previous) if args.previous else None,
            args.write,
            args.json,
        )
    if args.command == "status":
        return status(Path(args.root), args.json)
    return check_epic(Path(args.epic), args.json)


if __name__ == "__main__":
    sys.exit(main())
