#!/usr/bin/env python3
"""Validate the mandatory external scan before /brainstorm proceeds.

`/brainstorm` runs one sector scan in both branches (game and app/tool) before
any concept question, and writes it to `design/external-scan.md` (human view)
with `design/external-scan.json` as its machine view when present. This checker
is the mechanical half of that step, following `.claude/docs/external-scan.md`.
It reads the artifact on disk, never the conversation, and validates:

- the scan file exists (ERROR when absent: the scan is mandatory in both
  branches);
- the header names the sector and the decision the scan had to inform, and
  carries a `Scanned:` date;
- the Sources table has at least one row with a URL and a parseable
  date/recency;
- staleness: the scan is older than 30 days from `Scanned:`, or a source's
  recency is older than 12 months (WARNING; the same rule the spy skill uses);
- every Reapplication proposals row has a Status (`proposed`, `applied` or
  `declined`) and a declined row keeps its reason in `Applied to` (ERROR);
- when the JSON view exists: its proposals carry ids and their statuses agree
  with the markdown rows (WARNING on mismatch).

Recency accepts an ISO date (`2026-12-14`), a month (`2026-06`), a year
(`2025`), relative text (`3 months ago`, `2 weeks ago`, `today`) or any text
containing one of those. Unparseable recency is a WARNING: staleness cannot be
assessed.

Usage:
    python3 .claude/scripts/scan-check.py
    python3 .claude/scripts/scan-check.py --strict
    python3 .claude/scripts/scan-check.py --root /path/to/project --json

Exit codes: 0 done (or problems without --strict), 1 errors with --strict, 2
usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

SCAN_MD = "design/external-scan.md"
SCAN_JSON = "design/external-scan.json"
STATUSES = ("proposed", "applied", "declined")
SCAN_STALE_DAYS = 30
SOURCE_STALE_DAYS = 365
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
YEAR = re.compile(r"\b(\d{4})\b")
RELATIVE = re.compile(r"(\d+)\s*(day|week|month|year)s?\s+ago", re.IGNORECASE)
URL = re.compile(r"https?://\S+")


def normalize(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def content_lines(lines: list[str]) -> list[tuple[int, str]]:
    """(line number, text) with HTML comments removed."""
    result: list[tuple[int, str]] = []
    in_comment = False
    for number, line in enumerate(lines, 1):
        text = line
        if in_comment:
            end = text.find("-->")
            if end == -1:
                result.append((number, ""))
                continue
            text = text[end + 3:]
            in_comment = False
        while True:
            start = text.find("<!--")
            if start == -1:
                break
            end = text.find("-->", start + 4)
            if end == -1:
                text = text[:start]
                in_comment = True
                break
            text = text[:start] + text[end + 3:]
        result.append((number, text))
    return result


def find_section(
    entries: list[tuple[int, str]], name: str
) -> tuple[int, list[tuple[int, str]]] | None:
    wanted = normalize(name)
    for index, (number, line) in enumerate(entries):
        heading = HEADING.match(line)
        if not heading or normalize(heading.group(2)) != wanted:
            continue
        level = len(heading.group(1))
        body: list[tuple[int, str]] = []
        for body_number, text in entries[index + 1:]:
            match = HEADING.match(text)
            if match and len(match.group(1)) <= level:
                break
            body.append((body_number, text))
        return number, body
    return None


def header_value(entries: list[tuple[int, str]], name: str) -> tuple[int, str]:
    """Line and value of a `- Name: value` header line, (0, "") when absent."""
    pattern = re.compile(rf"^\s*[-*]?\s*{re.escape(name)}\s*:\s*(.*)$", re.IGNORECASE)
    for number, text in entries:
        match = pattern.match(text)
        if match:
            return number, match.group(1).strip()
    return 0, ""


def table_rows(body: list[tuple[int, str]]) -> list[dict]:
    """Data rows of the first markdown table in a section."""
    rows: list[dict] = []
    header: list[str] | None = None
    for number, text in body:
        stripped = text.strip()
        if not stripped.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(re.fullmatch(r"[-: ]*", cell) for cell in cells):
            continue
        if header is None:
            header = [normalize(cell) for cell in cells]
            continue
        row = {header[i]: cells[i] for i in range(min(len(header), len(cells)))}
        rows.append({"line": number, "cells": cells, "row": row})
    return rows


def parse_date(text: str) -> date | None:
    match = DATE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def parse_recency(text: str, today: date) -> date | None:
    parsed = parse_date(text)
    if parsed:
        return parsed
    match = MONTH.search(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), 1)
        except ValueError:
            return None
    match = YEAR.search(text)
    if match:
        return date(int(match.group(1)), 1, 1)
    match = RELATIVE.search(text)
    if match:
        count = int(match.group(1))
        days = {"day": 1, "week": 7, "month": 30, "year": 365}[match.group(2).lower()]
        return today - timedelta(days=count * days)
    if re.search(r"\b(today|this week|this month)\b", text, re.IGNORECASE):
        return today
    return None


def check_header(entries: list[tuple[int, str]], today: date, add) -> None:
    for name, check in (("Sector", "sector"), ("Decision informed", "decision")):
        number, value = header_value(entries, name)
        if not value:
            add("error", f"{check}-missing", f"{name}: is missing or empty", line=number)
    number, value = header_value(entries, "Scanned")
    if not value:
        add("error", "scan-date", "Scanned: date is missing (expected YYYY-MM-DD)", line=number)
        return
    scanned = parse_date(value)
    if scanned is None:
        add("error", "scan-date", f"Scanned date is not YYYY-MM-DD: {value[:60]}", line=number)
    elif (today - scanned).days > SCAN_STALE_DAYS:
        add(
            "warning",
            "scan-stale",
            f"scan is {(today - scanned).days} days old (stale after {SCAN_STALE_DAYS}); offer a re-scan",
            line=number,
        )


def check_sources(entries: list[tuple[int, str]], today: date, add) -> None:
    section = find_section(entries, "Sources")
    if section is None:
        add("error", "sources-missing", "Sources section missing")
        return
    rows = table_rows(section[1])
    if not rows:
        add("error", "sources-empty", "Sources table has no data row", line=section[0])
        return
    valid = 0
    for row in rows:
        url = row["row"].get("url", "").strip()
        recency = row["row"].get("recency", "").strip()
        parsed = parse_recency(recency, today) if recency else None
        if URL.search(url) and parsed is not None:
            valid += 1
        elif recency and parsed is None:
            add(
                "warning",
                "source-recency",
                f"source recency is not a date, staleness not assessed: {recency[:60]}",
                line=row["line"],
            )
        if parsed is not None and (today - parsed).days > SOURCE_STALE_DAYS:
            add(
                "warning",
                "source-stale",
                f"source is older than 12 months: {recency[:60]}",
                line=row["line"],
            )
    if not valid:
        add(
            "error",
            "sources-empty",
            "Sources has no row with a URL and a date/recency",
            line=section[0],
        )


def check_proposals(entries: list[tuple[int, str]], add) -> list[dict]:
    section = find_section(entries, "Reapplication proposals")
    if section is None:
        add("error", "proposals-missing", "Reapplication proposals section missing")
        return []
    proposals: list[dict] = []
    for row in table_rows(section[1]):
        status = row["row"].get("status", "").strip()
        applied = row["row"].get("applied to", "").strip()
        reason = applied if applied.lower() not in {"-", "—", "n/a", "none", "(none)"} else ""
        proposal = row["row"].get("proposal", "").strip()
        if not status:
            add(
                "error",
                "proposal-status",
                f"proposal row has no Status: {proposal[:90]}",
                line=row["line"],
            )
        elif normalize(status) not in STATUSES:
            add(
                "error",
                "proposal-status",
                f"unknown Status {status!r} (expected proposed, applied or declined)",
                line=row["line"],
            )
        elif normalize(status) == "declined" and not reason:
            add(
                "error",
                "proposal-reason",
                f"declined proposal keeps no reason in Applied to: {proposal[:90]}",
                line=row["line"],
            )
        proposals.append(
            {
                "line": row["line"],
                "type": row["row"].get("type", ""),
                "proposal": proposal,
                "status": status,
            }
        )
    return proposals


def proposal_key(kind: str, text: str) -> tuple[str, str]:
    return normalize(kind), normalize(text)


def check_json_view(json_path: Path, md_rows: list[dict], add) -> None:
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        add("warning", "json-view", f"machine view is not readable JSON: {error}")
        return
    proposals = data.get("proposals") if isinstance(data, dict) else None
    if not isinstance(proposals, list):
        add("warning", "json-view", "machine view has no proposals list")
        return

    json_map: dict[tuple[str, str], dict] = {}
    for proposal in proposals:
        if not isinstance(proposal, dict):
            add("warning", "json-view", "machine view has a non-object proposal")
            continue
        if not proposal.get("id"):
            add(
                "warning",
                "json-id",
                f"machine view proposal has no id: {str(proposal.get('proposal', ''))[:90]}",
            )
        status = str(proposal.get("status", ""))
        if normalize(status) not in STATUSES:
            add(
                "warning",
                "json-status",
                f"machine view proposal has no valid status: {proposal.get('id') or str(proposal.get('proposal', ''))[:90]}",
            )
        json_map[proposal_key(str(proposal.get("type", "")), str(proposal.get("proposal", "")))] = proposal

    md_map: dict[tuple[str, str], dict] = {}
    for row in md_rows:
        key = proposal_key(row["type"], row["proposal"])
        if key in md_map:
            add(
                "warning",
                "md-duplicate",
                f"markdown proposal row is duplicated: {row['proposal'][:90]}",
                line=row["line"],
            )
        md_map[key] = row

    for key, row in md_map.items():
        proposal = json_map.get(key)
        if proposal is None:
            add(
                "warning",
                "json-missing",
                f"markdown proposal missing from the machine view: {row['proposal'][:90]}",
                line=row["line"],
            )
            continue
        if normalize(str(proposal.get("status", ""))) != normalize(row["status"]):
            add(
                "warning",
                "json-status",
                f"status differs for {row['proposal'][:60]}: markdown {row['status'] or '(none)'} vs machine view {proposal.get('status') or '(none)'}",
                line=row["line"],
            )
    for key, proposal in json_map.items():
        if key not in md_map:
            add(
                "warning",
                "json-extra",
                f"machine view proposal not in the markdown table: {proposal.get('id') or str(proposal.get('proposal', ''))[:90]}",
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the external scan before /brainstorm proceeds."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    scan_path = root / SCAN_MD
    json_path = root / SCAN_JSON
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "file": SCAN_MD, "line": line}
        )

    if not scan_path.is_file():
        add(
            "error",
            "scan-missing",
            f"external scan missing: {SCAN_MD}; the /brainstorm scan is mandatory in both branches",
        )
    else:
        lines = scan_path.read_text(encoding="utf-8", errors="replace").splitlines()
        entries = content_lines(lines)
        today = date.today()
        check_header(entries, today, add)
        check_sources(entries, today, add)
        proposals = check_proposals(entries, add)
        if json_path.is_file():
            check_json_view(json_path, proposals, add)

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "scan": SCAN_MD,
                    "json_view": SCAN_JSON if json_path.is_file() else None,
                    "counts": counts,
                    "problems": problems,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"scan-check: {SCAN_MD} "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = problem["file"]
            if problem["line"]:
                where = f"{where}:{problem['line']}"
            print(f"{problem['severity'].upper():8} {problem['check']} {where}: {problem['message']}")

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
