#!/usr/bin/env python3
"""Validate a /vertical-slice Phase 6 report against its report contract.

The report is what the creative director reviews in Phase 7 and what
/gate-check reads later, so its claims must agree with each other: a PROCEED
with no playtest, a KILL with no reason, a scope item with no status, a
validation question that is stated but never answered, a "works" claim with
nothing played. This script checks those mechanically; it never re-runs the
slice.

Draft the report to /tmp/opencode/vertical-slice-[name].md and check it before
Phase 7:

    python3 .claude/scripts/vertical-slice-check.py --report /tmp/opencode/vertical-slice-combat.md --strict
    cat report.md | python3 .claude/scripts/vertical-slice-check.py --json

The contract (headings are case-insensitive; aliases accepted):
- Purpose: a `Purpose`, `Executive Summary`, `Summary` or `Overview` section,
  or a `# Vertical Slice Report` title.
- The validation question is stated (`Question: ...?` or a `Validation Question`
  section holding a `?` line) and answered with `Answer: yes|no` followed by
  evidence (the reason after the answer).
- Scope: a `Scope`, `Scope Built`, `Slice Scope` ... section whose list items
  each carry a status: `built` (`[x]`, done), `not built` (`[ ]`, pending) or
  `cut` with a reason. Items under a `Shortcuts`, `What was cut` or `Art` label
  are not scope items. A following `Status: ...` line applies to the item above.
- Build record: `What Was Built`, `Systems Included`, `Velocity Log` ...
- Playtest debrief: `Playtest Debrief`, `Playtest Results`, `Observations`,
  `Core Loop Validation` ...
- Findings: `Findings`, `Metrics`, `Technical Findings`, `Feel Assessment` ...
- Verdict line: `Verdict: PROCEED|PIVOT|KILL|NOT ASSESSED` or
  `## Recommendation: ...`.

Verdict rules:
- PROCEED needs a playtest line in the debrief carrying an ISO date and
  findings text, and the question answered yes.
- PIVOT needs the pivot section to say what changes.
- KILL needs a kill reason.
- NOT ASSESSED needs the missing input named (not played, missing, unavailable,
  could not ...).
- With no dated playtest, any "works", "validated" or "proven" claim is an
  error: nothing was played, so nothing can be said to work.

Exit codes: 0 clean, 1 errors with --strict (warnings never fail).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("PROCEED", "PIVOT", "KILL", "NOT ASSESSED")
SECTION_ALIASES = {
    "purpose": ("purpose", "executive summary", "summary", "overview"),
    "scope": ("scope", "scope built", "slice scope", "systems in scope", "target scope"),
    "what-was-built": (
        "what was built",
        "systems included",
        "build velocity log",
        "velocity log",
        "implementation",
        "built",
    ),
    "playtest-debrief": (
        "playtest debrief",
        "playtest results",
        "playtests",
        "observations",
        "debrief",
        "core loop validation",
    ),
    "findings": (
        "findings",
        "metrics",
        "technical findings",
        "feel assessment",
        "lessons learned",
    ),
}
SKIP_LABELS = ("cut", "shortcut", "art", "audio", "quality", "omitted")
WORKS_CLAIM = re.compile(r"\b(works|working|validated|proven|feels good)\b", re.IGNORECASE)
NOT_A_CLAIM = re.compile(
    r"\b(not|never|no longer|doesn't|does not|cannot|can't|untested|unverified)\b",
    re.IGNORECASE,
)
AUTOMATED = re.compile(r"\b(tests?|automated|unit|suite|build)\b", re.IGNORECASE)
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
ANSWER = re.compile(r"^\s*(?:[-*]\s*)?Answer:\s*(yes|no)\b(.*)$", re.IGNORECASE | re.MULTILINE)
QUESTION = re.compile(r"^\s*(?:[-*]\s*)?(?:Validation )?Question:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
VERDICT_LINE = re.compile(
    r"^(?:[-*]\s*)?(?:#+\s*)?(?:Recommendation|Verdict)\s*:?\s*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)
MISSING_INPUT = (
    "not played",
    "no playtest",
    "nobody",
    "missing",
    "unavailable",
    "could not",
    "cannot",
    "not assessed because",
    "reason:",
)


def read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise SystemExit(f"vertical-slice-check: cannot read {path}: {error}") from error


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def headings(lines: list[str]) -> set[str]:
    found: set[str] = set()
    for line in lines:
        match = re.match(r"^#+\s+(.*)$", line)
        if match:
            found.add(normalize_heading(match.group(1)))
    return found


def section_text(lines: list[str], name: str) -> list[tuple[int, str]] | None:
    start = None
    level = 0
    for number, line in enumerate(lines, 1):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match:
            continue
        if start is None and normalize_heading(match.group(2)) == normalize_heading(name):
            start, level = number, len(match.group(1))
            continue
        if start is not None and len(match.group(1)) <= level:
            return [(n, text) for n, text in enumerate(lines[start:number - 1], start + 1)]
    if start is not None:
        return [(n, text) for n, text in enumerate(lines[start:], start + 1)]
    return None


def section_containing(
    lines: list[str], needle: str, exclude: tuple[str, ...] = ()
) -> list[tuple[int, str]] | None:
    start = None
    level = 0
    for number, line in enumerate(lines, 1):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match:
            continue
        heading = normalize_heading(match.group(2))
        if start is None and needle in heading and not any(word in heading for word in exclude):
            start, level = number, len(match.group(1))
            continue
        if start is not None and len(match.group(1)) <= level:
            return [(n, text) for n, text in enumerate(lines[start:number - 1], start + 1)]
    if start is not None:
        return [(n, text) for n, text in enumerate(lines[start:], start + 1)]
    return None


def first_section(lines: list[str], key: str) -> list[tuple[int, str]] | None:
    for alias in SECTION_ALIASES[key]:
        entries = section_text(lines, alias)
        if entries is not None:
            return entries
    return None


def substantive(entries: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Content lines that are not placeholders, table rules or bare labels."""
    found: list[tuple[int, str]] = []
    for number, text in entries:
        stripped = text.strip()
        if not stripped:
            continue
        if stripped.startswith("|") and re.fullmatch(r"\|[\s:|-]+\|?", stripped):
            continue
        label = re.match(r"^\s*(?:[-*]\s*)?\*\*(.+?)\*\*\s*:?\s*(.*)$", stripped)
        if label:
            if label.group(1).strip().lower() in ("next step", "next steps"):
                continue
            rest = label.group(2)
        else:
            rest = re.sub(r"^\s*(?:[-*]|\d+\.)\s*", "", stripped)
        rest = re.sub(r"\[[^\]]*\]", "", rest)
        if len(re.sub(r"\W", "", rest)) >= 6:
            found.append((number, rest.strip()))
    return found


def scope_items(lines: list[str]) -> list[tuple[int, str]]:
    entries = first_section(lines, "scope")
    if entries is None:
        return []
    items: list[list] = []
    label = ""
    for number, text in entries:
        stripped = text.strip()
        bold = re.match(r"^\*\*(.+?)\*\*", stripped)
        if bold:
            label = bold.group(1).lower()
            continue
        if re.match(r"^\s*(?:\d+\.|[-*])\s+\S", text):
            if any(word in label for word in SKIP_LABELS):
                continue
            items.append([number, stripped])
            continue
        status = re.match(r"^\s*Status:\s*(.+)$", stripped, re.IGNORECASE)
        if status and items:
            items[-1][1] += f" Status: {status.group(1)}"
    return [(number, text) for number, text in items]


def item_status(text: str) -> tuple[str, str]:
    lowered = text.lower()
    cut = re.search(r"\bcut\b", lowered)
    if cut:
        return "cut", text[cut.end():].strip(" .:-–—")
    if re.search(r"\bnot built\b|\bunbuilt\b|\bpending\b|\bmissing\b|\[ \]|⬜", lowered):
        return "not-built", ""
    if re.search(r"\bbuilt\b|\bimplemented\b|\bdone\b|\bcomplete[d]?\b|\[x\]|✅", lowered):
        return "built", ""
    return "", ""


def debrief_lines(lines: list[str]) -> list[tuple[int, str]]:
    entries = first_section(lines, "playtest-debrief")
    if entries is not None:
        return entries
    return list(enumerate(lines, 1))


def playtests(lines: list[str]) -> list[dict]:
    found: list[dict] = []
    for number, line in debrief_lines(lines):
        match = DATE.search(line)
        if not match:
            continue
        rest = line[:match.start()] + " " + line[match.end():]
        if line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rest = " ".join(
                cell
                for cell in cells
                if not DATE.search(cell)
                and cell.lower()
                not in ("date", "day", "session", "tester", "findings", "observation", "evidence", "")
                and not re.fullmatch(r":?-{2,}:?", cell)
            )
        rest = re.sub(r"[\s|*_`\-–—:;,.()\[\]]+", " ", rest).strip()
        if len(re.sub(r"\W", "", rest)) >= 8:
            found.append({"line": number, "date": match.group(1), "findings": rest})
    return found


def find_verdict(text: str) -> tuple[str | None, str, int]:
    for match in VERDICT_LINE.finditer(text):
        value = match.group(1).strip()
        line = text[:match.start()].count("\n") + 1
        normalized = re.sub(r"[\s_-]+", " ", value.upper()).strip()
        for verdict in VERDICTS:
            if normalized.startswith(verdict):
                return verdict, value, line
        if value:
            return None, value, line
    return None, "", 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a vertical-slice Phase 6 report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    text = read(args.report)
    lines = text.splitlines()
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "line": line}
        )

    present = headings(lines)
    if not any(alias in present for alias in SECTION_ALIASES["purpose"]):
        if not re.search(r"^#\s+Vertical Slice Report", text, re.MULTILINE | re.IGNORECASE):
            add("error", "required-section", "missing purpose section (Purpose, Executive Summary, Summary or Overview)")
    for key in ("scope", "what-was-built", "playtest-debrief", "findings"):
        if not any(alias in present for alias in SECTION_ALIASES[key]):
            add("error", "required-section", f"missing {key} section")

    question = None
    match = QUESTION.search(text)
    if match and "?" in match.group(1):
        question = match.group(1)
    else:
        section = section_text(lines, "Validation Question")
        if section:
            for _, line in section:
                if "?" in line:
                    question = line.strip()
                    break
    if not question:
        add("error", "question-stated", "the validation question is not stated (add 'Question: ...?' or a Validation Question section)")

    answer = None
    answer_evidence = ""
    answer_line = 0
    match = ANSWER.search(text)
    if match:
        answer = match.group(1).lower()
        answer_line = text[:match.start()].count("\n") + 1
        answer_evidence = match.group(2).strip(" .:-–—")
        if len(re.sub(r"\W", "", answer_evidence)) < 6:
            add("error", "question-answer", f"answer '{answer}' has no evidence (write 'Answer: {answer} — why')", answer_line)
    else:
        add("error", "question-answer", "the validation question is not answered (add 'Answer: yes|no — evidence')")

    items = scope_items(lines)
    for number, item in items:
        status, reason = item_status(item)
        if status == "cut" and len(re.sub(r"\W", "", reason)) < 3:
            add("error", "scope-item", f"scope item cut without a reason: {item[:90]}", number)
        elif not status:
            add("error", "scope-item", f"scope item has no status (built / not built / cut with reason): {item[:90]}", number)

    verdict, declared, verdict_line = find_verdict(text)
    if verdict is None:
        if declared:
            add("error", "verdict", f"verdict '{declared[:80]}' is not one of: {', '.join(VERDICTS)}", verdict_line)
        else:
            add("error", "verdict", "no verdict line ('Verdict: ...' or '## Recommendation: ...')")

    played = playtests(lines)
    if verdict == "PROCEED":
        if not played:
            add("error", "verdict-playtest", "PROCEED without a playtest carrying a date and findings", verdict_line)
        if answer == "no":
            add("error", "verdict-answer", "PROCEED with the validation question answered no", answer_line)
        elif answer is None:
            add("error", "verdict-answer", "PROCEED with the validation question unanswered", verdict_line)
    elif verdict == "PIVOT":
        section = section_containing(lines, "pivot", exclude=("recommendation", "verdict"))
        if not (section and substantive(section)) and not re.search(r"what changes", text, re.IGNORECASE):
            add("error", "verdict-pivot", "PIVOT without what changes (say what the next slice must prove differently)", verdict_line)
    elif verdict == "KILL":
        section = section_containing(lines, "kill", exclude=("recommendation", "verdict"))
        reason = re.search(r"^\s*(?:[-*]\s*)?(?:\*\*)?Kill reason(?:\*\*)?:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
        if not (section and substantive(section)) and not (reason and len(re.sub(r"\W", "", reason.group(1))) >= 6):
            add("error", "verdict-kill", "KILL without a reason (why the core fantasy never appeared)", verdict_line)
    elif verdict == "NOT ASSESSED":
        lowered = text.lower()
        if not any(marker in lowered for marker in MISSING_INPUT):
            add("error", "verdict-not-assessed", "NOT ASSESSED must name the missing input (not played, missing, unavailable, could not ...)", verdict_line)

    if not played:
        for number, line in enumerate(lines, 1):
            if line.strip().startswith("#"):
                continue
            match = WORKS_CLAIM.search(line)
            if not match:
                continue
            if NOT_A_CLAIM.search(line) or AUTOMATED.search(line) or "cut" in line.lower():
                continue
            add("error", "works-without-playtest", f"claims '{match.group(0)}' with no playtest evidence", number)

    counts = {"error": 0, "warning": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(json.dumps({"verdict": verdict, "counts": counts, "problems": problems}, indent=2))
    else:
        print(
            f"vertical-slice-check: verdict={verdict or '?'} "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = f"line {problem['line']}: " if problem["line"] else ""
            print(
                f"{problem['severity'].upper():8} {problem['check']}: "
                f"{where}{problem['message']}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
