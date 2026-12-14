#!/usr/bin/env python3
"""Validate a /story-readiness Phase 6 reply against its report contract.

The reply is what a developer acts on, so its claims must agree with each
other and with the disk: a READY verdict that still lists gaps, a NEEDS WORK
verdict with an empty Gaps section, a summary whose counts do not match the
per-story blocks that follow, a missing checklist group, a gap without a Fix.
This script checks those mechanically; it never re-runs the review.

The reply is drafted to /tmp/opencode/story-readiness-[scope].md and checked
before it is shown:

    python3 .claude/scripts/story-readiness-check.py --report /tmp/opencode/story-readiness-sprint.md --strict
    cat report.md | python3 .claude/scripts/story-readiness-check.py --json

Per one-story block:
- `File:` names a story that exists on disk, and `Verdict:` is one of READY,
  NEEDS WORK, BLOCKED or NOT ASSESSED.
- All six group names appear exactly: Design Completeness, Architecture
  Completeness, Scope Clarity, Open Questions, Asset References, Definition
  of Done.
- READY lists no Gaps item; NEEDS WORK and BLOCKED list at least one; NOT
  ASSESSED names what could not be read (a path or a reason after the verdict,
  or a Gaps/Blockers item).
- Every Gaps item carries a non-empty `Fix:` line.

Across the reply:
- A summary line (`Ready: N · Needs Work: N · Blocked: N · Not Assessed: N`)
  needs at least one block after it. Its NEEDS WORK, BLOCKED and NOT ASSESSED
  counts must equal the blocks of that verdict; READY stories are summarized
  but not repeated as blocks, so Ready only has to cover any READY block that
  does follow.
- `Review:`, `Next step:` and `Files changed:` exist.
- A sprint `WARNING: ... Must Have stories are not ready` names at least one
  story title.

Exit codes: 0 clean, 1 errors with --strict (warnings never fail).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("NEEDS WORK", "NOT ASSESSED", "BLOCKED", "READY")
GROUPS = (
    "Design Completeness",
    "Architecture Completeness",
    "Scope Clarity",
    "Open Questions",
    "Asset References",
    "Definition of Done",
)
CLOSING = ("Review", "Next step", "Files changed")
BLOCK_HEADING = re.compile(r"^## Story Readiness:\s*(.*)$")
SUMMARY = re.compile(
    r"^Ready:\s*(\d+)\s*·\s*Needs Work:\s*(\d+)\s*·\s*Blocked:\s*(\d+)"
    r"\s*·\s*Not Assessed:\s*(\d+)\s*$"
)


def read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise SystemExit(f"story-readiness-check: cannot read {path}: {error}") from error


def parse_blocks(lines: list[str]) -> list[dict]:
    blocks: list[dict] = []
    current: dict | None = None
    for number, line in enumerate(lines, 1):
        heading = BLOCK_HEADING.match(line)
        if heading:
            current = {"title": heading.group(1).strip(), "line": number, "lines": []}
            blocks.append(current)
            continue
        if re.match(r"^##\s", line):
            current = None
            continue
        if current is not None:
            current["lines"].append((number, line))
    return blocks


def field(block: dict, name: str) -> str | None:
    pattern = re.compile(rf"^{re.escape(name)}:\s*(.*)$")
    for _, line in block["lines"]:
        match = pattern.match(line)
        if match:
            return match.group(1).strip()
    return None


def find_section(block: dict, name: str) -> list[tuple[int, str]] | None:
    collected: list[tuple[int, str]] | None = None
    inside = False
    level = 0
    for number, line in block["lines"]:
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                inside = False
            normalized = re.sub(r"\s+", " ", heading.group(2)).strip().lower()
            if normalized == name.lower() or normalized.startswith(name.lower() + " "):
                collected = []
                inside, level = True, len(heading.group(1))
            continue
        if inside and collected is not None:
            collected.append((number, line))
    return collected


def section_items(block: dict, name: str, with_fix: bool = False) -> list[dict]:
    entries = find_section(block, name)
    if entries is None:
        return []
    items: list[dict] = []
    current: dict | None = None
    for number, line in entries:
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if bullet:
            text = bullet.group(1).strip()
            if re.fullmatch(r"none\.?", text, re.IGNORECASE):
                current = None
                continue
            current = {"line": number, "text": text, "fix": ""}
            items.append(current)
            continue
        if with_fix and current is not None:
            fix = re.match(r"^\s*Fix:\s*(.*)$", line)
            if fix:
                current["fix"] = fix.group(1).strip()
    return items


def parse_verdict(block: dict, add) -> str | None:
    value = field(block, "Verdict")
    if not value:
        add("error", "verdict", "no 'Verdict:' line", block["title"], block["line"])
        return None
    upper = value.upper()
    for candidate in VERDICTS:
        if upper.startswith(candidate):
            block["verdict_reason"] = upper[len(candidate):].lstrip(" :—-").strip()
            return candidate
    add(
        "error",
        "verdict",
        f"Verdict is not READY/NEEDS WORK/BLOCKED/NOT ASSESSED: {value}",
        block["title"],
        block["line"],
    )
    return None


def check_block(block: dict, add) -> str | None:
    title = block["title"] or "(untitled)"
    line = block["line"]
    file_value = field(block, "File")
    if not file_value:
        add("error", "file", "no 'File:' line", title, line)
    else:
        path = file_value.strip("`").strip()
        if not path or not Path(path).is_file():
            add("error", "file", f"story file not found: {path or '(empty)'}", title, line)
    verdict = parse_verdict(block, add)
    for group in GROUPS:
        if not any(re.match(rf"^{re.escape(group)}:", text) for _, text in block["lines"]):
            add("error", "group", f"group missing: {group}", title, line)
    if find_section(block, "Gaps") is None:
        add("warning", "gaps-section", "no '### Gaps' section", title, line)
    items = section_items(block, "Gaps", with_fix=True)
    if verdict == "READY" and items:
        add("error", "verdict-gaps", f"READY with {len(items)} Gaps item(s)", title, line)
    if verdict in ("NEEDS WORK", "BLOCKED") and not items:
        add("error", "verdict-gaps", f"{verdict} with no Gaps item", title, line)
    for item in items:
        if not item["fix"]:
            add(
                "error",
                "fix",
                f"Gaps item has no non-empty Fix: {item['text'][:80]}",
                title,
                item["line"],
            )
    if verdict == "NOT ASSESSED" and not block.get("verdict_reason"):
        if not items and not section_items(block, "Blockers"):
            add(
                "error",
                "not-assessed",
                "NOT ASSESSED must name what could not be read "
                "(a path or a reason after the colon)",
                title,
                line,
            )
    return verdict


def check_summary(lines: list[str], blocks: list[dict], add) -> None:
    summaries = [
        (number, tuple(int(value) for value in match.groups()))
        for number, line in enumerate(lines, 1)
        if (match := SUMMARY.match(line.strip()))
    ]
    if not summaries:
        return
    if len(summaries) > 1:
        add("error", "summary", f"{len(summaries)} summary lines; expected one")
    number, counts = summaries[0]
    following = [block for block in blocks if block["line"] > number]
    if not following:
        detail = " (0/0/0/0)" if counts == (0, 0, 0, 0) else ""
        add("error", "summary", f"summary line with no per-story blocks{detail}", line=number)
        return
    verdicts = [block["verdict"] for block in following if block.get("verdict")]
    for index, verdict in enumerate(("READY", "NEEDS WORK", "BLOCKED", "NOT ASSESSED")):
        actual = verdicts.count(verdict)
        if verdict == "READY":
            if counts[index] < actual:
                add(
                    "error",
                    "summary",
                    f"summary says READY {counts[index]}, but {actual} READY block(s) follow",
                    line=number,
                )
        elif counts[index] != actual:
            add(
                "error",
                "summary",
                f"summary says {verdict} {counts[index]}, but {actual} block(s) follow",
                line=number,
            )


def check_sprint_warning(lines: list[str], add) -> None:
    joined = " ".join(line.strip() for line in lines if line.strip())
    match = re.search(r"WARNING:.*?Must Have stories are not ready.*?(?:Fix them|$)", joined)
    if not match:
        return
    warning = match.group(0)
    number = next(
        (index for index, line in enumerate(lines, 1) if "WARNING:" in line),
        0,
    )
    parts = re.split(r"to implement:?", warning, maxsplit=1)
    segment = parts[1] if len(parts) > 1 else warning.split("ready", 1)[-1]
    segment = re.split(r"\.\s*Fix them", segment)[0]
    if not re.search(r"[A-Za-z0-9]", re.sub(r"\[[^\]]*\]", "", segment)):
        add("error", "sprint-warning", "Must Have warning names no story title", line=number)


def check_closing(lines: list[str], add) -> None:
    text = "\n".join(lines)
    for name in CLOSING:
        if not re.search(rf"^{re.escape(name)}:", text, re.MULTILINE):
            add("error", "closing", f"missing closing line '{name}:'")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a story-readiness Phase 6 report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    lines = read(args.report).splitlines()
    problems: list[dict] = []

    def add(
        severity: str,
        check: str,
        message: str,
        block: str = "",
        line: int = 0,
    ) -> None:
        problems.append(
            {
                "severity": severity,
                "check": check,
                "message": message,
                "block": block,
                "line": line,
            }
        )

    blocks = parse_blocks(lines)
    for block in blocks:
        block["verdict"] = check_block(block, add)
    check_summary(lines, blocks, add)
    check_sprint_warning(lines, add)
    check_closing(lines, add)

    counts = {"error": 0, "warning": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(json.dumps({"counts": counts, "problems": problems}, indent=2))
    else:
        if problems:
            print(
                f"story-readiness-check: {counts['error']} error, "
                f"{counts['warning']} warning"
            )
        else:
            print("story-readiness-check: OK (0 error, 0 warning)")
        for problem in problems:
            where = ""
            if problem.get("line"):
                where = f" [{problem.get('block') or 'report'}:{problem['line']}]"
            elif problem.get("block"):
                where = f" [{problem['block']}]"
            print(
                f"{problem['severity'].upper():8} {problem['check']}: "
                f"{problem['message']}{where}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
