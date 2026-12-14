#!/usr/bin/env python3
"""Validate the /dev-story Phase 7 reply against the story and the workflow tier.

The reply is the record the handoff is decided on, so its claims must agree: an
"Implementation Complete" headline over an INCOMPLETE story, an acceptance
criteria list that does not match the story's, a Files changed block naming a
file that does not exist or that the story never scoped, a Run result line that
is missing, doubled or malformed, a UI story reported NOT VERIFIED, a checkpoint
missing a field, or a Next step that skips the tier's route. This script checks
those mechanically.

Checks:
    acceptance-criteria  count equals the story's ## Acceptance Criteria (with
                         --story); every row is [x], or [ ] with a DEFERRED
                         reason; a row with no status is an error
    files                ## Files or the Files changed block is non-empty and
                         every path exists; with --story each path is in the
                         story's ## Files or is an evidence file
    run-result           exactly one plain "Run result:" line, matching
                         "Run result: (OBSERVED|NOT VERIFIED|N/A) - <text>"; a
                         UI or Visual/Feel story needs OBSERVED; an N/A reason
                         of "it's a Logic story" is an error
    checkpoint           the checkpoint block has Updated, Branch, Current
                         task, Next step, Blocked on, Files in progress, Run
                         result, Same-seed run, Own calls and Open questions
    next-step            the closing Next step follows the status and the tier:
                         minimal -> /story-done, standard/full -> /code-review
                         then /story-done, INCOMPLETE -> /dev-story to resume,
                         BLOCKED -> the unblocking action
    complete-claim       "Implementation Complete" is never printed for an
                         INCOMPLETE or BLOCKED story

Usage:
    python3 .claude/scripts/dev-story-check.py --report /tmp/opencode/dev-story-story-001.md --story production/epics/core/story-001.md --tier standard --strict
    python3 .claude/scripts/dev-story-check.py --report reply.md --tier minimal --json
    cat reply.md | python3 .claude/scripts/dev-story-check.py --tier full

Exit codes: 0 clean (or errors without --strict), 1 errors with --strict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CHECK_ORDER = (
    "story",
    "acceptance-criteria",
    "files",
    "run-result",
    "checkpoint",
    "next-step",
    "complete-claim",
)
CHECKPOINT_FIELDS = (
    "Updated",
    "Branch",
    "Current task",
    "Next step",
    "Blocked on",
    "Files in progress",
    "Run result",
    "Same-seed run",
    "Own calls",
    "Open questions",
)
SURFACE_TYPES = ("ui", "visual/feel")
EVIDENCE_ROOT = "production/qa/evidence/"

HEADING = re.compile(r"^(#+)\s+(.*)$")
ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
CHECKBOX = re.compile(r"^\[([ xX?])\]\s*(.*)$")
BOLD_LABEL = re.compile(r"^\s*\*\*([A-Za-z][A-Za-z /()-]*?):?\*\*\s*:?\s*(.*)$")
RUN_RESULT = re.compile(r"^Run result:\s*(.*)$")
RUN_RESULT_VALUE = re.compile(r"^(OBSERVED|NOT VERIFIED|N/A)\s*[\u2014\u2013-]\s*(.+)$")
PLAIN_NEXT = re.compile(r"^Next step:\s*(.*)$")
PLAIN_STORY = re.compile(r"^Story:\s*(.*)$")
LOGIC_EXCUSE = re.compile(r"(\bit'?s\b|\bit is\b)\s+(a\s+)?logic\b|\blogic\s+story\b", re.IGNORECASE)


def normalize_heading(text: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", text.strip().lower())
    return re.sub(r"\s+", " ", text).strip()


def section(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading whose text starts with name, same level."""
    start = level = None
    for number, line in enumerate(lines):
        match = HEADING.match(line)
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


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip()


def extract_path(text: str) -> str:
    quoted = re.findall(r"`([^`]+)`", text)
    candidate = quoted[0] if quoted else re.split(r"\s+[\u2014\u2013-]\s+", text, maxsplit=1)[0]
    return norm_path(candidate.strip().strip("`").rstrip(".,;:"))


def story_type(lines: list[str]) -> str:
    for line in lines[:30]:
        match = re.search(r"\*{0,2}Type\*{0,2}:\s*([A-Za-z][A-Za-z/ ]*)", line)
        if match:
            return match.group(1).strip()
    return ""


def story_criteria(lines: list[str]) -> list[str] | None:
    block = section(lines, "Acceptance Criteria")
    if block is None:
        return None
    items: list[str] = []
    for line in block:
        match = ITEM.match(line)
        if match and CHECKBOX.match(match.group(1).strip()):
            items.append(match.group(1).strip())
    return items


def story_files(lines: list[str]) -> list[str] | None:
    block = section(lines, "Files")
    if block is None:
        return None
    items: list[str] = []
    for line in block:
        match = ITEM.match(line)
        if match and match.group(1).strip():
            items.append(extract_path(match.group(1)))
    return items


def report_criteria(lines: list[str]) -> list[tuple[int, str]] | None:
    start = None
    for number, line in enumerate(lines):
        if re.match(r"^\s*(?:\*\*|#+)\s*acceptance criteria", line, re.IGNORECASE):
            start = number + 1
            break
    if start is None:
        return None
    items: list[tuple[int, str]] = []
    for number in range(start, len(lines)):
        line = lines[number]
        if HEADING.match(line) or BOLD_LABEL.match(line):
            break
        match = ITEM.match(line)
        if match and match.group(1).strip():
            items.append((number + 1, match.group(1).strip()))
    return items


def report_files(lines: list[str]) -> list[tuple[int, str]] | None:
    start = mode = None
    for number, line in enumerate(lines):
        if re.match(r"^##+\s+Files\b", line, re.IGNORECASE):
            start, mode = number + 1, "section"
            break
    if start is None:
        for number, line in enumerate(lines):
            if re.match(r"^\s*\*\*Files changed:?\*\*", line, re.IGNORECASE):
                start, mode = number + 1, "block"
                break
    if start is None:
        return None
    items: list[tuple[int, str]] = []
    for number in range(start, len(lines)):
        line = lines[number]
        if HEADING.match(line) or (mode == "block" and BOLD_LABEL.match(line)):
            break
        match = ITEM.match(line)
        if match and match.group(1).strip():
            items.append((number + 1, extract_path(match.group(1))))
    return items


def checkpoint_region(lines: list[str]) -> tuple[int, int] | tuple[None, None]:
    start = None
    for number, line in enumerate(lines):
        if re.match(r"^\s*\*\*Updated:?\*\*", line, re.IGNORECASE):
            start = number
            break
    if start is None:
        return None, None
    end = len(lines)
    for number in range(start + 1, len(lines)):
        if PLAIN_STORY.match(lines[number].strip()):
            end = number
            break
    return start, end


def checkpoint_value(lines: list[str], start: int, end: int, label: str) -> tuple[int | None, str]:
    pattern = re.compile(rf"^\s*\*\*{re.escape(label)}:?\*\*\s*:?\s*(.*)$", re.IGNORECASE)
    for number in range(start, end):
        match = pattern.match(lines[number])
        if match:
            return number + 1, match.group(1).strip()
    return None, ""


def story_status(rest: str) -> str | None:
    upper = rest.upper()
    if "BLOCKED" in upper:
        return "BLOCKED"
    if "INCOMPLETE" in upper:
        return "INCOMPLETE"
    if "IMPLEMENTED" in upper:
        return "Implemented"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the /dev-story Phase 7 reply.")
    parser.add_argument("--report", default="-", help="reply file or - for stdin")
    parser.add_argument("--story", help="story file: cross-check criteria, files and type")
    parser.add_argument("--tier", default="", choices=("", "full", "standard", "minimal"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    rows: list[dict] = []

    def add(status: str, check: str, message: str, line: int | None = None) -> None:
        rows.append({"status": status, "check": check, "message": message, "line": line})

    text = read(args.report)
    lines = text.splitlines()

    story_lines: list[str] | None = None
    if args.story:
        story_path = Path(args.story)
        if not story_path.is_file():
            add("error", "story", f"story not found: {args.story}")
        else:
            story_lines = story_path.read_text(encoding="utf-8", errors="replace").splitlines()
            add("ok", "story", f"read {args.story}")

    criteria = report_criteria(lines)
    if criteria is None:
        add("error", "acceptance-criteria", "no acceptance criteria list in the reply")
    else:
        first_line = criteria[0][0] if criteria else None
        marks_ok = True
        for line_no, item in criteria:
            match = CHECKBOX.match(item)
            if not match:
                add("error", "acceptance-criteria", f"criterion has no [x]/[ ] status: {item[:70]}", line_no)
                marks_ok = False
            elif match.group(1) == "?":
                add("error", "acceptance-criteria", f"invalid status [?]: {item[:70]}", line_no)
                marks_ok = False
            elif match.group(1) == " " and "deferred" not in match.group(2).lower():
                add(
                    "error",
                    "acceptance-criteria",
                    f"unchecked criterion is not DEFERRED: {item[:70]}",
                    line_no,
                )
                marks_ok = False
        if story_lines is not None:
            expected = story_criteria(story_lines)
            if expected is None:
                add("error", "acceptance-criteria", "story has no ## Acceptance Criteria section")
            elif len(expected) != len(criteria):
                add(
                    "error",
                    "acceptance-criteria",
                    f"reply lists {len(criteria)} criteria rows but the story has {len(expected)}",
                    first_line,
                )
            else:
                add(
                    "ok",
                    "acceptance-criteria",
                    f"{len(criteria)} criteria rows match the story's {len(expected)}",
                    first_line,
                )
        elif marks_ok:
            add("ok", "acceptance-criteria", f"{len(criteria)} criteria rows, marks valid", first_line)

    files = report_files(lines)
    if not files:
        add("error", "files", "no ## Files section or Files changed block, or it is empty")
    else:
        first_line = files[0][0]
        scoped = story_files(story_lines) if story_lines is not None else None
        scoped_set = {norm_path(item) for item in scoped or []}
        if story_lines is not None and scoped is None:
            add("error", "files", "story has no ## Files section")
        problems = 0
        for line_no, path in files:
            if not Path(path).exists():
                add("error", "files", f"listed file does not exist: {path}", line_no)
                problems += 1
            if story_lines is not None and scoped is not None:
                evidence = EVIDENCE_ROOT in path or "evidence" in lines[line_no - 1].lower()
                if path not in scoped_set and not evidence:
                    add(
                        "error",
                        "files",
                        f"{path} is not in the story's ## Files and is not an evidence file",
                        line_no,
                    )
                    problems += 1
        if problems == 0:
            add("ok", "files", f"{len(files)} file(s), all exist and are in scope", first_line)

    run_results = [
        (number + 1, match.group(1))
        for number, line in enumerate(lines)
        if (match := RUN_RESULT.match(line.strip()))
    ]
    if len(run_results) != 1:
        add(
            "error",
            "run-result",
            f"exactly one plain 'Run result:' line is required, found {len(run_results)}",
            run_results[0][0] if run_results else None,
        )
    type_value = story_type(story_lines).lower() if story_lines is not None else ""
    for line_no, value in run_results:
        match = RUN_RESULT_VALUE.match(value.strip())
        if not match:
            add(
                "error",
                "run-result",
                f"malformed (want OBSERVED|NOT VERIFIED|N/A \u2014 text): {value[:70]}",
                line_no,
            )
            continue
        kind, reason = match.group(1), match.group(2).strip()
        if kind == "N/A" and LOGIC_EXCUSE.search(reason):
            add(
                "error",
                "run-result",
                f"N/A cannot be justified by the story being Logic: {reason[:70]}",
                line_no,
            )
        elif type_value in SURFACE_TYPES and kind != "OBSERVED":
            add(
                "error",
                "run-result",
                f"a {story_type(story_lines)} story needs OBSERVED, not {kind}",
                line_no,
            )
        elif len(run_results) == 1:
            add("ok", "run-result", f"{kind} \u2014 {reason[:60]}", line_no)

    start, end = checkpoint_region(lines)
    if start is None:
        add("error", "checkpoint", "no checkpoint block (no **Updated:** line)")
    else:
        missing = 0
        for field in CHECKPOINT_FIELDS:
            line_no, value = checkpoint_value(lines, start, end, field)
            if line_no is None:
                add("error", "checkpoint", f"missing field: {field}", start + 1)
                missing += 1
            elif not value:
                add("error", "checkpoint", f"empty field: {field}", line_no)
                missing += 1
        if missing == 0:
            add("ok", "checkpoint", f"all {len(CHECKPOINT_FIELDS)} fields present", start + 1)

    story_lines_matched = [
        (number + 1, match.group(1).strip())
        for number, line in enumerate(lines)
        if (match := PLAIN_STORY.match(line.strip()))
    ]
    status = None
    if not story_lines_matched:
        add("error", "next-step", "no closing 'Story:' line")
    else:
        story_line_no, rest = story_lines_matched[-1]
        status = story_status(rest)
        if status is None:
            add(
                "error",
                "next-step",
                f"Story: line names no Implemented/INCOMPLETE/BLOCKED status: {rest[:60]}",
                story_line_no,
            )
    next_steps = [
        (number + 1, match.group(1).strip())
        for number, line in enumerate(lines)
        if (match := PLAIN_NEXT.match(line.strip()))
    ]
    if not next_steps:
        add("error", "next-step", "no plain 'Next step:' line in the closing block")
    else:
        line_no, value = next_steps[-1]
        if status == "INCOMPLETE":
            if "/dev-story" not in value:
                add("error", "next-step", "INCOMPLETE must route to /dev-story to resume", line_no)
            else:
                add("ok", "next-step", "INCOMPLETE routes to /dev-story", line_no)
        elif status == "BLOCKED":
            if not value or value.lower() in ("none", "n/a"):
                add("error", "next-step", "BLOCKED must name the unblocking action", line_no)
            elif "/story-done" in value:
                add("error", "next-step", "BLOCKED cannot route to /story-done", line_no)
            else:
                add("ok", "next-step", f"BLOCKED names the unblocking action: {value[:60]}", line_no)
        elif status == "Implemented" and args.tier == "minimal":
            if "/story-done" not in value:
                add("error", "next-step", "minimal tier must route to /story-done", line_no)
            elif "/code-review" in value:
                add("error", "next-step", "minimal tier must not route through /code-review", line_no)
            else:
                add("ok", "next-step", "minimal tier routes to /story-done", line_no)
        elif status == "Implemented" and args.tier in ("standard", "full"):
            if "/code-review" not in value or "/story-done" not in value:
                add(
                    "error",
                    "next-step",
                    f"{args.tier} tier must route to /code-review then /story-done",
                    line_no,
                )
            elif value.index("/code-review") > value.index("/story-done"):
                add("error", "next-step", "/code-review must come before /story-done", line_no)
            else:
                add("ok", "next-step", f"{args.tier} tier routes through /code-review", line_no)
        elif status == "Implemented":
            add("note", "next-step", "no --tier given: tier routing not checked", line_no)

    claims = [
        number + 1
        for number, line in enumerate(lines)
        if re.search(r"Implementation Complete", line, re.IGNORECASE)
    ]
    if claims and status in ("INCOMPLETE", "BLOCKED"):
        add(
            "error",
            "complete-claim",
            f"'Implementation Complete' printed for a {status} story",
            claims[0],
        )
    elif status in ("INCOMPLETE", "BLOCKED"):
        add("ok", "complete-claim", f"no Implementation Complete claim for a {status} story")
    elif claims and status == "Implemented":
        add("ok", "complete-claim", "Implementation Complete matches the Implemented status", claims[0])

    counts = {"ok": 0, "note": 0, "error": 0}
    rows.sort(
        key=lambda row: CHECK_ORDER.index(row["check"]) if row["check"] in CHECK_ORDER else len(CHECK_ORDER)
    )
    for row in rows:
        counts[row["status"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "report": args.report,
                    "story": args.story,
                    "tier": args.tier or None,
                    "rows": rows,
                    "counts": counts,
                },
                indent=2,
            )
        )
    else:
        print(f"dev-story-check: {args.report} · tier={args.tier or '?'}")
        for row in rows:
            location = f"L{row['line']}" if row.get("line") else "-"
            print(f"{row['status'].upper():6} {row['check']:20} {location:>6} {row['message']}")
        print(
            f"SUMMARY: {len(rows)} check(s) · {counts['error']} error · "
            f"{counts['note']} note · {counts['ok']} ok"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
