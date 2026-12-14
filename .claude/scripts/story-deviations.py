#!/usr/bin/env python3
"""Recurring story deviations: dedupe, rank and log them as tech debt.

/story-done writes one ledger per story at production/story-done/<story-stem>.json
with the deviations it found. Seen one story at a time they look unrelated; the
same pattern ("HUD overlaps the clock") recurring across stories is the one worth
fixing. This script reads every ledger, dedupes deviations by normalized
description (falling back to the reference when the description is generic),
keeps the worst severity seen and ranks the patterns:

    priority = occurrences x severity weight   (blocking 3, advisory 2, out-of-scope 1)

--trend groups the occurrences per review date, or per sprint when the story path
carries one. --write appends the deduped rows to docs/tech-debt-register.md in the
register's table format (creating the file when absent), skipping patterns the
register already lists.

It observes: it reads the ledgers and the register, and never edits a story.

Usage:
    python3 .claude/scripts/story-deviations.py
    python3 .claude/scripts/story-deviations.py --json
    python3 .claude/scripts/story-deviations.py --trend
    python3 .claude/scripts/story-deviations.py --write     # only after the user's yes
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

LEDGER_DIR = "production/story-done"
REGISTER = "docs/tech-debt-register.md"
REGISTER_HEADER = (
    "| ID | Category | Description | Files | Effort | Impact | Priority | Status | Added | Sprint |"
)
REGISTER_SEPARATOR = (
    "|----|----------|-------------|-------|--------|--------|----------|--------|-------|--------|"
)
REGISTER_COLUMNS = (
    "id", "category", "description", "files", "effort",
    "impact", "priority", "status", "added", "sprint",
)
SEVERITY_WEIGHT = {"blocking": 3, "advisory": 2, "out-of-scope": 1}
GENERIC = {"", "-", "n/a", "na", "none", "tbd", "misc", "deviation", "see reference"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def severity_of(deviation: dict) -> str:
    return normalize(deviation.get("severity", "")) or "advisory"


def pattern_key(deviation: dict) -> str:
    """Identity of a deviation across stories: its normalized description."""
    description = normalize(deviation.get("description", ""))
    if description in GENERIC or len(description) < 4:
        reference = normalize(deviation.get("reference", ""))
        return f"ref:{reference}" if reference else f"generic:{description}"
    return description


def sprint_of(story: str) -> str:
    """The sprint segment of a story path, when it carries one."""
    for part in Path(str(story).replace("\\", "/")).parts:
        if re.search(r"sprint", part, re.IGNORECASE):
            return part
    return ""


def ledgers(root: Path):
    for path in sorted((root / LEDGER_DIR).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            print(f"story-deviations: skipped {path}: {error}", file=sys.stderr)
            continue
        if isinstance(data, dict):
            yield path, data


def deviations(ledger: dict):
    for deviation in ledger.get("deviations") or []:
        if not isinstance(deviation, dict) or deviation.get("resolved_in"):
            continue
        yield deviation


def collect(root: Path) -> list[dict]:
    patterns: dict[str, dict] = {}
    for path, ledger in ledgers(root):
        story = str(ledger.get("story") or path.stem)
        review_date = str(ledger.get("date", ""))
        for deviation in deviations(ledger):
            entry = patterns.setdefault(
                pattern_key(deviation),
                {
                    "pattern": "",
                    "occurrences": 0,
                    "worst_severity": "",
                    "stories": set(),
                    "dates": set(),
                    "references": set(),
                },
            )
            entry["occurrences"] += 1
            severity = severity_of(deviation)
            if SEVERITY_WEIGHT.get(severity, 0) > SEVERITY_WEIGHT.get(entry["worst_severity"], 0):
                entry["worst_severity"] = severity
            description = str(deviation.get("description", "")).strip()
            if description and normalize(description) not in GENERIC and not entry["pattern"]:
                entry["pattern"] = description
            if deviation.get("reference"):
                entry["references"].add(str(deviation["reference"]).strip())
            entry["stories"].add(story)
            if review_date:
                entry["dates"].add(review_date)
    result = []
    for entry in patterns.values():
        entry["worst_severity"] = entry["worst_severity"] or "advisory"
        entry["score"] = entry["occurrences"] * SEVERITY_WEIGHT.get(entry["worst_severity"], 1)
        entry["pattern"] = entry["pattern"] or next(iter(entry["references"]), "") or "(no description)"
        entry["stories"] = sorted(entry["stories"])
        entry["dates"] = sorted(entry["dates"])
        entry["references"] = sorted(entry["references"])
        result.append(entry)
    result.sort(key=lambda item: (-item["score"], normalize(item["pattern"])))
    return result


def trend(root: Path) -> list[dict]:
    buckets: dict[str, dict] = {}
    for path, ledger in ledgers(root):
        story = str(ledger.get("story") or path.stem)
        sprint = sprint_of(story)
        bucket = sprint or str(ledger.get("date", "")) or "undated"
        row = buckets.setdefault(
            bucket,
            {
                "bucket": bucket,
                "by": "sprint" if sprint else "date",
                "blocking": 0,
                "advisory": 0,
                "out-of-scope": 0,
            },
        )
        for deviation in deviations(ledger):
            severity = severity_of(deviation)
            row[severity] = row.get(severity, 0) + 1
    return [buckets[key] for key in sorted(buckets)]


def register_columns(lines: list[str]) -> list[str]:
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and cells[0].lower() == "id":
            return [cell.lower() for cell in cells]
    return list(REGISTER_COLUMNS)


def register_rows(lines: list[str]) -> list[list[str]]:
    rows = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|") or re.match(r"^\|[\s:|-]+\|$", stripped):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and cells[0].lower() == "id":
            continue
        rows.append(cells)
    return rows


def describe(pattern: dict) -> str:
    text = (
        f"{pattern['pattern']} [{pattern['worst_severity']}; "
        f"{pattern['occurrences']} occurrence(s); priority {pattern['score']}] "
        f"from {', '.join(pattern['stories']) or '-'}"
    )
    if pattern["references"]:
        text += f" (ref: {', '.join(pattern['references'])})"
    return text.replace("|", "\\|")


def already_logged(pattern: dict, lines: list[str]) -> bool:
    columns = register_columns(lines)
    index = columns.index("description") if "description" in columns else None
    needle = normalize(pattern["pattern"])
    for row in register_rows(lines):
        if index is not None and index < len(row):
            haystack = normalize(row[index])
        else:
            haystack = normalize(" ".join(row))
        if needle and needle in haystack:
            return True
    return False


def write_register(root: Path, patterns: list[dict], today: str) -> list[dict]:
    path = root / REGISTER
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    columns = register_columns(lines)
    number = 1 + max(
        (int(match.group(1)) for line in lines for match in [re.search(r"\bTD-(\d+)\b", line)] if match),
        default=0,
    )
    rows: list[str] = []
    written: list[dict] = []
    for pattern in patterns:
        if already_logged(pattern, lines + rows):
            continue
        values = {
            "id": f"TD-{number:03d}",
            "category": "Code Quality",
            "description": describe(pattern),
            "files": "-",
            "effort": "-",
            "impact": "-",
            "priority": "-",
            "status": "Open",
            "added": today,
            "sprint": "Backlog",
        }
        rows.append("| " + " | ".join(values.get(column, "-") for column in columns) + " |")
        written.append({"id": values["id"], "pattern": pattern["pattern"]})
        number += 1
    if not written:
        return []

    if not lines:
        lines = [
            "## Technical Debt Register",
            f"Last updated: {today}",
            "Total items: 0 | Estimated total effort: -",
            "",
            REGISTER_HEADER,
            REGISTER_SEPARATOR,
        ]
    updated: list[str] = []
    for line in lines:
        if re.match(r"^Last updated:", line):
            line = f"Last updated: {today}"
        elif re.match(r"^Total items:", line):
            match = re.search(r"(Total items:\s*)(\d+)", line)
            if match:
                line = (
                    line[: match.start(2)]
                    + str(int(match.group(2)) + len(written))
                    + line[match.end(2):]
                )
        updated.append(line)
    if not any(line.startswith("Last updated:") for line in updated):
        updated.insert(1, f"Last updated: {today}")
    if not any(line.startswith("Total items:") for line in updated):
        updated.insert(2, f"Total items: {len(written)} | Estimated total effort: -")
    if any(line.strip().startswith("|") for line in updated):
        last = max(index for index, line in enumerate(updated) if line.strip().startswith("|"))
        updated[last + 1:last + 1] = rows
    else:
        if updated and updated[-1].strip():
            updated.append("")
        updated += [REGISTER_HEADER, REGISTER_SEPARATOR, *rows]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(updated) + "\n", encoding="utf-8")
    return written


def print_patterns(patterns: list[dict]) -> None:
    occurrences = sum(item["occurrences"] for item in patterns)
    print(f"Story deviations: {len(patterns)} pattern(s), {occurrences} occurrence(s)")
    for item in patterns:
        print(f"- [{item['score']}] {item['pattern']}")
        print(
            f"  {item['worst_severity']} · {item['occurrences']} occurrence(s) · "
            f"stories: {', '.join(Path(story).stem for story in item['stories']) or '-'} · "
            f"dates: {', '.join(item['dates']) or '-'}"
            + (f" · ref: {', '.join(item['references'])}" if item["references"] else "")
        )


def print_trend(rows: list[dict]) -> None:
    print("Deviation trend:")
    for row in rows:
        print(
            f"- {row['bucket']} ({row['by']}): blocking {row['blocking']} · "
            f"advisory {row['advisory']} · out-of-scope {row['out-of-scope']}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dedupe and rank story deviations, and log them as tech debt."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--trend", action="store_true", help="counts by review date or sprint")
    mode.add_argument(
        "--write",
        action="store_true",
        help=f"append the rows to {REGISTER} (only after the user's yes)",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    if not (root / LEDGER_DIR).is_dir():
        print(f"Story deviations: no {LEDGER_DIR}/*.json ledgers")
        return 0

    if args.trend:
        rows = trend(root)
        if args.json:
            print(json.dumps({"trend": rows}, indent=2))
        else:
            print_trend(rows)
        return 0

    patterns = collect(root)
    written = write_register(root, patterns, date.today().isoformat()) if args.write else []
    if args.json:
        payload = {
            "patterns": patterns,
            "totals": {
                "patterns": len(patterns),
                "occurrences": sum(item["occurrences"] for item in patterns),
            },
        }
        if args.write:
            payload["written"] = written
        print(json.dumps(payload, indent=2))
    else:
        print_patterns(patterns)
        for row in written:
            print(f"WROTE {row['id']} {row['pattern']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
