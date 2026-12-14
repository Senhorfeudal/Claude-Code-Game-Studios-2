#!/usr/bin/env python3
"""Validate a /propagate-design-change impact report against its contract.

The Phase 6 report is the input of the technical review, so its claims must
agree with each other and with the files on disk: the declared ADR count, one
classification per ADR, a heading count that matches the blocks, an action for
every ADR that needs one, quotes for every Still Valid ADR, ADR files that
exist, and a verdict line that does not contradict the report.

Expected report shape (the group headings and the ADR blocks are h3):

    ## Design Change Impact Report
    GDD: design/gdd/combat-system.md
    Date: 2026-12-14
    Changes detected: 2 sections changed
    ADRs referencing this GDD: 2

    ### Not Affected
    ### ADR-0001: Hitbox model
    Status: Still Valid
    What the ADR assumed about this GDD:
      "one hitbox per attack"
    What the GDD now says:
      "one hitbox per attack"
    Assessment:
      the decision still holds
    Recommended action:
      Keep as-is

    ### Needs Review (1)
    ### ADR-0002: Damage formula
    Status: Needs Review
    ...
    Recommended action:
      Review and update

    ### Likely Superseded (0)

    Verdict: COMPLETE

Usage:
    python3 .claude/scripts/propagate-check.py --report /tmp/opencode/propagate-combat.md --doc design/gdd/combat.md
    cat report.md | python3 .claude/scripts/propagate-check.py --doc design/gdd/combat.md --strict --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

STATUSES = ("Still Valid", "Needs Review", "Likely Superseded")
STATUS_BY_KEY = {status.lower(): status for status in STATUSES}
GROUPED_STATUSES = ("Needs Review", "Likely Superseded")
ADR_HEADING = re.compile(r"^###\s+(ADR[-_ ]?\d{3,4})\b\s*:?\s*(.*)$", re.IGNORECASE)
GROUP_HEADING = re.compile(
    r"^###\s+(Not Affected|Needs Review|Likely Superseded)\s*(?:\((\d+)\))?\s*$",
    re.IGNORECASE,
)
FIELD = re.compile(r"^([A-Z][A-Za-z ]+):\s*(.*)$")
ANY_HEADING = re.compile(r"^#+\s+")
M_LINE = re.compile(r"ADRs referencing this GDD:\s*(\d+)", re.IGNORECASE)
VERDICT = re.compile(r"^#*\s*Verdict:\s*(COMPLETE|BLOCKED)\b(.*)$", re.IGNORECASE)
NOT_ASSESSED = re.compile(r"TD-CHANGE-IMPACT:\s*NOT ASSESSED\b(.*)", re.IGNORECASE)
ADR_FILE = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
QUOTED = re.compile(r'"[^"]+"')


def normalize_adr(value: str) -> str:
    match = re.search(r"(\d{3,4})", value)
    return f"ADR-{int(match.group(1)):04d}" if match else value.strip().upper()


def normalize_status(value: str) -> str | None:
    text = re.sub(r"[^a-z ]+", " ", value.lower())
    return STATUS_BY_KEY.get(re.sub(r"\s+", " ", text).strip())


def read(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8", errors="replace")


def parse_blocks(lines: list[str]) -> tuple[list[dict], list[dict]]:
    blocks: list[dict] = []
    groups: list[dict] = []
    group: dict | None = None
    current: dict | None = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        group_match = GROUP_HEADING.match(stripped)
        if group_match:
            group = {
                "kind": group_match.group(1),
                "count": int(group_match.group(2)) if group_match.group(2) is not None else None,
                "line": number,
            }
            groups.append(group)
            current = None
            continue
        adr_match = ADR_HEADING.match(stripped)
        if adr_match:
            current = {
                "adr": normalize_adr(adr_match.group(1)),
                "title": adr_match.group(2).strip(),
                "line": number,
                "group": group["kind"] if group else "",
                "lines": [],
            }
            blocks.append(current)
            continue
        if current is None:
            continue
        if ANY_HEADING.match(stripped):
            current = None
        else:
            current["lines"].append((number, line))
    return blocks, groups


def block_fields(block: dict) -> dict[str, tuple[str, int]]:
    found: dict[str, tuple[str, int]] = {}
    lines = block["lines"]
    index = 0
    while index < len(lines):
        number, text = lines[index]
        match = FIELD.match(text.strip())
        if not match:
            index += 1
            continue
        name = match.group(1).strip().lower()
        value = [match.group(2).strip()]
        cursor = index + 1
        while cursor < len(lines):
            following = lines[cursor][1].strip()
            if FIELD.match(following) or ANY_HEADING.match(following):
                break
            if following:
                value.append(following)
            cursor += 1
        found.setdefault(name, (" ".join(part for part in value if part), number))
        index = cursor
    return found


def adr_ids(directory: Path) -> set[str]:
    found: set[str] = set()
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = ADR_FILE.search(path.name)
            if match:
                found.add(normalize_adr(match.group(1)))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a propagate-design-change impact report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--doc", required=True, help="the changed GDD")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root)
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, file: str = "", line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "file": file, "line": line}
        )

    report_name = "stdin" if args.report == "-" else args.report
    text = read(args.report)
    lines = text.splitlines()

    candidate = Path(args.doc)
    if not candidate.is_file():
        candidate = root / args.doc
    if not candidate.is_file():
        add("error", "doc", f"changed GDD not found: {args.doc}", args.doc)

    blocks, groups = parse_blocks(lines)
    seen: dict[str, int] = {}
    by_status: dict[str, list[dict]] = defaultdict(list)
    for block in blocks:
        fields = block_fields(block)
        block["fields"] = fields
        raw_status, status_line = fields.get("status", ("", 0))
        block["status"] = normalize_status(raw_status)
        if block["adr"] in seen:
            add(
                "error", "duplicate-adr",
                f"{block['adr']} appears again (first at line {seen[block['adr']]})",
                report_name, block["line"],
            )
        else:
            seen[block["adr"]] = block["line"]
        if block["status"] is None:
            add(
                "error", "status",
                f"{block['adr']} has no 'Status: Still Valid | Needs Review | Likely Superseded'",
                report_name, status_line or block["line"],
            )
        else:
            by_status[block["status"]].append(block)
        expected = normalize_status(block["group"]) if block["group"] else None
        if expected and block["status"] and block["status"] != expected:
            add(
                "error", "group",
                f"{block['adr']} is under '{block['group']}' but its Status is {block['status']}",
                report_name, block["line"],
            )

    m_match = None
    for number, line in enumerate(lines, 1):
        match = M_LINE.search(line)
        if match:
            m_match = (number, int(match.group(1)))
            break
    if m_match is None:
        add("error", "m-line", "no 'ADRs referencing this GDD: [M]' line", report_name)
    else:
        m_line, declared = m_match
        following = [block for block in blocks if block["line"] > m_line]
        if declared != len(following):
            add(
                "error", "m-count",
                f"declares {declared} referencing ADR(s) but {len(following)} '### ADR-NNNN:' block(s) follow",
                report_name, m_line,
            )

    for kind in GROUPED_STATUSES:
        matching = [group for group in groups if group["kind"].lower() == kind.lower()]
        count = len(by_status.get(kind, []))
        if not matching:
            if count:
                add(
                    "error", "group-count",
                    f"{count} {kind} block(s) but no '### {kind} ([n])' heading",
                    report_name,
                )
            continue
        group = matching[0]
        if group["count"] is None:
            add("error", "group-count", f"'### {kind}' heading has no ([n]) count", report_name, group["line"])
        elif group["count"] != count:
            add(
                "error", "group-count",
                f"'### {kind} ({group['count']})' but {count} block(s) classified {kind}",
                report_name, group["line"],
            )

    for block in blocks:
        action, action_line = block["fields"].get("recommended action", ("", 0))
        if block["status"] in GROUPED_STATUSES and not action:
            add(
                "error", "recommended-action",
                f"{block['adr']} is {block['status']} without a non-empty 'Recommended action:'",
                report_name, action_line or block["line"],
            )
        if block["status"] == "Still Valid":
            for label in ("what the adr assumed about this gdd", "what the gdd now says"):
                value, field_line = block["fields"].get(label, ("", 0))
                if not QUOTED.search(value):
                    add(
                        "error", "quote",
                        f"{block['adr']} is Still Valid without a quoted '{label}:' line",
                        report_name, field_line or block["line"],
                    )

    existing = adr_ids(root / "docs/architecture")
    for block in blocks:
        if block["adr"] not in existing:
            add(
                "error", "adr-file",
                f"{block['adr']} has no file in docs/architecture/",
                report_name, block["line"],
            )

    verdict_match = None
    for number, line in enumerate(lines, 1):
        match = VERDICT.match(line.strip())
        if match:
            verdict_match = (number, match.group(1).upper(), match.group(2).strip())
    if verdict_match:
        number, verdict, rest = verdict_match
        reason = rest.strip(" :-—–")
        if verdict == "BLOCKED" and not reason:
            add("error", "verdict", "Verdict: BLOCKED without a reason", report_name, number)
        if verdict == "COMPLETE":
            for block in blocks:
                action = block["fields"].get("recommended action", ("", 0))[0]
                if block["status"] == "Likely Superseded" and not action:
                    add(
                        "error", "verdict",
                        f"Verdict: COMPLETE with unresolved {block['adr']} (Likely Superseded, no action)",
                        report_name, number,
                    )

    for number, line in enumerate(lines, 1):
        match = NOT_ASSESSED.search(line)
        if match and not match.group(1).strip(" :-—–"):
            add(
                "error", "not-assessed",
                "TD-CHANGE-IMPACT: NOT ASSESSED names no missing input",
                report_name, number,
            )

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {"gdd": args.doc, "blocks": len(blocks), "counts": counts, "problems": problems},
                indent=2,
            )
        )
    else:
        print(
            f"propagate-check: {len(blocks)} ADR block(s) "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = problem["file"]
            if where and problem["line"]:
                where = f"{where}:{problem['line']}"
            print(
                f"{problem['severity'].upper():8} {problem['check']} "
                f"{where + ': ' if where else ''}{problem['message']}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
