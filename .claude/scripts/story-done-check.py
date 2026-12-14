#!/usr/bin/env python3
"""Validate a /story-done Phase 7 report against its own numbers and verdict.

The report is the record the close is decided on, so its claims must agree: a
COMPLETE verdict beside a failing criterion, an "Acceptance Criteria: 3/4" whose
rows say otherwise, a Traceability table that covers fewer criteria than the
list, an own call left pending, a missing Reviewed by, test evidence required
with no path. This script checks those mechanically, and with --story it
cross-checks the Completion Notes written after the close against the report.

Verdict precedence, first match wins (SKILL.md Phase 7):
    BLOCKED            a criterion is "[ ] ... FAILS" or a deviation is BLOCKING
    NOT ASSESSED       a "[?]" is not DEFERRED, an unchecked criterion, or a
                       named missing input (NOT ASSESSED outside the verdict and
                       the Same-seed run line)
    COMPLETE WITH NOTES  an advisory item (ADVISORY deviation, NO - ADVISORY)
    COMPLETE           every criterion "[x]" or "[?] DEFERRED", nothing advisory

Usage:
    python3 .claude/scripts/story-done-check.py --report /tmp/opencode/story-done-story-001.md --strict
    python3 .claude/scripts/story-done-check.py --report report.md --story production/epics/core/story-001.md
    cat report.md | python3 .claude/scripts/story-done-check.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("COMPLETE WITH NOTES", "NOT ASSESSED", "COMPLETE", "BLOCKED")
CRITERION_ROW = re.compile(r"^\s*[-*]\s*\[([ xX?])\]\s*(.*)$")
SEPARATOR_CELL = re.compile(r"^:?-{2,}:?$")
CHECK_ORDER = (
    "verdict",
    "verdict-precedence",
    "criteria-count",
    "traceability",
    "reviewed-by",
    "own-calls",
    "test-evidence",
    "story-notes",
    "story-status",
)


def normalize_heading(text: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", text.strip().lower())
    return re.sub(r"\s+", " ", text).strip()


def section(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading whose text starts with name, same level."""
    start = level = None
    for number, line in enumerate(lines):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match:
            continue
        if start is None:
            if normalize_heading(match.group(2)).startswith(normalize_heading(name)):
                start, level = number + 1, len(match.group(1))
            continue
        if len(match.group(1)) <= level:
            return lines[start:number]
    return lines[start:] if start is not None else None


def read(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8", errors="replace")


def declared_verdict(text: str) -> tuple[str | None, str]:
    """The last valid Verdict value, and the raw line for the message."""
    raw = ""
    for line in text.splitlines():
        match = re.search(r"Verdict\*{0,2}:\s*(.+)", line, re.IGNORECASE)
        if match:
            raw = match.group(1).strip()
    for verdict in VERDICTS:
        if re.search(rf"\b{re.escape(verdict)}\b", raw, re.IGNORECASE):
            return verdict, raw
    return None, raw


def table_rows(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and all(SEPARATOR_CELL.match(cell.replace(" ", "")) for cell in cells):
            continue
        rows.append(cells)
    if rows and any("criterion" in cell.lower() for cell in rows[0]):
        rows = rows[1:]
    return rows


def story_status(lines: list[str]) -> str:
    for line in lines[:20]:
        match = re.search(r"\*{0,2}Status\*{0,2}:\s*([A-Za-z][A-Za-z -]*)", line)
        if match:
            return match.group(1).strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a story-done Phase 7 report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--story", help="story file: cross-check its Completion Notes")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    rows: list[dict] = []

    def add(status: str, check: str, message: str) -> None:
        rows.append({"status": status, "check": check, "message": message})

    text = read(args.report)
    lines = text.splitlines()
    verdict, raw_verdict = declared_verdict(text)

    if verdict:
        add("ok", "verdict", verdict)
    elif raw_verdict:
        add("error", "verdict", f"invalid Verdict value: {raw_verdict[:80]}")
    else:
        add("error", "verdict", "no 'Verdict: COMPLETE|COMPLETE WITH NOTES|NOT ASSESSED|BLOCKED' line")

    criteria_lines = section(lines, "Acceptance Criteria")
    criteria: list[tuple[str, str]] = []
    for line in criteria_lines or []:
        match = CRITERION_ROW.match(line)
        if match:
            criteria.append((match.group(1).lower(), match.group(2).strip()))
    passed = sum(1 for mark, _ in criteria if mark == "x")
    total = len(criteria)

    blocking: list[str] = []
    not_assessed: list[str] = []
    advisory: list[str] = []
    for mark, text_criterion in criteria:
        lowered = text_criterion.lower()
        if mark == " " and "fails" in lowered:
            blocking.append(f"criterion fails: {text_criterion[:80]}")
        elif mark == " ":
            not_assessed.append(f"criterion unchecked: {text_criterion[:80]}")
        elif mark == "?" and "deferred" not in lowered:
            not_assessed.append(f"criterion untested: {text_criterion[:80]}")

    deviations = section(lines, "Deviations") or []
    for line in deviations:
        if not re.match(r"^\s*(?:[-*]|\d+\.)\s+\S", line):
            continue
        if re.search(r"\bBLOCKING\b", line, re.IGNORECASE):
            blocking.append(f"blocking deviation: {line.strip()[:80]}")
        elif re.search(r"\bADVISORY\b", line, re.IGNORECASE):
            advisory.append(f"advisory deviation: {line.strip()[:80]}")

    evidence = section(lines, "Test Evidence") or []
    required_match = re.search(r"Required\*{0,2}:\s*(.+)", "\n".join(evidence), re.IGNORECASE)
    found_match = re.search(r"Found\*{0,2}:\s*(.+)", "\n".join(evidence), re.IGNORECASE)
    required = required_match.group(1).strip() if required_match else ""
    found = found_match.group(1).strip() if found_match else ""
    if re.match(r"NO\b", found, re.IGNORECASE):
        if re.search(r"ADVISORY", found, re.IGNORECASE):
            advisory.append(f"test evidence missing (advisory): {found[:80]}")
        elif re.search(r"BLOCKING", found, re.IGNORECASE):
            blocking.append(f"test evidence missing (blocking): {found[:80]}")
        else:
            not_assessed.append(f"test evidence missing: {found[:80]}")

    own_section = section(lines, "Own calls")
    own_items: list[str] = []
    if own_section is not None:
        for line in own_section:
            stripped = line.strip()
            if not stripped or "none beyond the design" in stripped.lower():
                continue
            if re.match(r"^(?:[-*]|\d+\.)\s+\S", stripped) or "not assessed" in stripped.lower():
                own_items.append(stripped)
    own_errors: list[str] = []
    for line in own_items:
        lowered = line.lower()
        if "not assessed" in lowered:
            not_assessed.append(f"own call not assessed: {line[:80]}")
        elif "pending" in lowered:
            own_errors.append(f"own call left pending: {line[:80]}")
        elif "kept" not in lowered and "change to" not in lowered:
            own_errors.append(f"own call has no kept/change to decision: {line[:80]}")
    if own_section is None:
        add("error", "own-calls", "no Own calls section")
    elif own_errors:
        for message in own_errors:
            add("error", "own-calls", message)
    else:
        add("ok", "own-calls", f"{len(own_items)} line(s), all decided")

    if verdict:
        if blocking:
            computed = "BLOCKED"
        elif not_assessed:
            computed = "NOT ASSESSED"
        elif advisory:
            computed = "COMPLETE WITH NOTES"
        else:
            computed = "COMPLETE"
        if verdict == computed:
            add("ok", "verdict-precedence", f"{verdict} follows the report's items")
        else:
            reason = (blocking or not_assessed or advisory or ["nothing"])[0]
            add(
                "error",
                "verdict-precedence",
                f"verdict is {verdict} but the items compute {computed} ({reason})",
            )

    declared = re.search(r"Acceptance Criteria:\s*(\d+)\s*/\s*(\d+)", text, re.IGNORECASE)
    if not declared:
        add("error", "criteria-count", "no 'Acceptance Criteria: X/Y' line")
    elif (int(declared.group(1)), int(declared.group(2))) != (passed, total):
        add(
            "error",
            "criteria-count",
            f"report says {declared.group(1)}/{declared.group(2)} but the rows are {passed}/{total}",
        )
    else:
        add("ok", "criteria-count", f"{passed}/{total} rows match the declared count")

    traceability = section(lines, "Traceability")
    if traceability is None:
        add("error", "traceability", "no Traceability section")
    else:
        covered = len(table_rows(traceability))
        if covered != total:
            add(
                "error",
                "traceability",
                f"{covered} row(s) for {total} criterion row(s)",
            )
        else:
            add("ok", "traceability", f"{covered} row(s) for {total} criterion row(s)")

    review = section(lines, "Review") or []
    reviewed = re.search(r"Reviewed by\*{0,2}:\s*(.+)", "\n".join(review), re.IGNORECASE)
    value = reviewed.group(1).strip() if reviewed else ""
    if not value or value in ("[value]", "`[value]`"):
        add("error", "reviewed-by", "Reviewed by is missing or empty")
    else:
        add("ok", "reviewed-by", value)

    if not required:
        add("error", "test-evidence", "no Test Evidence 'Required:' line")
    elif re.search(r"waived|none required|not required|no test evidence", required, re.IGNORECASE):
        add("ok", "test-evidence", f"waived: {required[:80]}")
    elif re.match(r"YES\b", found, re.IGNORECASE) and re.search(r"[-\u2014:]\s*\S", found):
        add("ok", "test-evidence", found[:80])
    else:
        add("error", "test-evidence", f"required ({required[:50]}) but Found names no path: {found or 'missing'}")

    if args.story:
        story_path = Path(args.story)
        if not story_path.is_file():
            add("error", "story-notes", f"story not found: {args.story}")
        else:
            story_lines = story_path.read_text(encoding="utf-8", errors="replace").splitlines()
            notes = section(story_lines, "Completion Notes")
            status = story_status(story_lines)
            if notes is None:
                add("note", "story-notes", "the story has no ## Completion Notes yet")
            else:
                notes_text = "\n".join(notes)
                notes_criteria = re.search(r"Criteria\*{0,2}:\s*(\d+)\s*/\s*(\d+)", notes_text)
                if not notes_criteria:
                    add("error", "story-notes", "Completion Notes have no '**Criteria**: X/Y' line")
                elif (int(notes_criteria.group(1)), int(notes_criteria.group(2))) != (passed, total):
                    add(
                        "error",
                        "story-notes",
                        f"Completion Notes say {notes_criteria.group(1)}/{notes_criteria.group(2)} "
                        f"but the report rows are {passed}/{total}",
                    )
                else:
                    add("ok", "story-notes", f"{passed}/{total} matches the Completion Notes")
            if status.lower() == "complete" and verdict not in ("COMPLETE", "COMPLETE WITH NOTES"):
                add(
                    "error",
                    "story-status",
                    f"Status is Complete with verdict {verdict or '?'}",
                )
            elif status.lower() == "complete":
                add("ok", "story-status", "Status Complete matches the verdict")
            elif notes is not None and verdict in ("COMPLETE", "COMPLETE WITH NOTES"):
                add(
                    "note",
                    "story-status",
                    f"Completion Notes written but Status is {status or 'unknown'}",
                )
            else:
                add("ok", "story-status", f"Status {status or 'unknown'} (story not closed)")

    counts = {"ok": 0, "note": 0, "error": 0}
    rows.sort(key=lambda row: CHECK_ORDER.index(row["check"]) if row["check"] in CHECK_ORDER else len(CHECK_ORDER))
    for row in rows:
        counts[row["status"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "report": args.report,
                    "verdict": verdict,
                    "criteria": {"passed": passed, "total": total},
                    "rows": rows,
                    "counts": counts,
                },
                indent=2,
            )
        )
    else:
        print(f"story-done-check: {args.report} · verdict={verdict or '?'}")
        for row in rows:
            print(f"{row['status'].upper():6} {row['check']:17} {row['message']}")
        print(
            f"SUMMARY: {len(rows)} check(s) · {counts['error']} error · "
            f"{counts['note']} note · {counts['ok']} ok"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
