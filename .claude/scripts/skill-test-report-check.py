#!/usr/bin/env python3
"""Check a /skill-test report against the shape the skill promises.

The skill writes reports by hand (static, spec, category, audit, regression)
and a batch report through skill-test-batch.py. This checker reads one of them
and reports what a reader would otherwise have to notice by eye:

    mode       the report names a mode, and it is one of the five
    scope      every skill in scope is assessed or named SKIPPED/MISSING with
               a reason (all-scope reports are compared with --root)
    vocabulary verdicts use only the skill's own words (PASS, FAIL, CONCERNS,
               NOT ASSESSED, COMPLIANT, WARNINGS, NON-COMPLIANT, MISSING,
               SKIPPED, WARN, PARTIAL)
    counts     the summary matches the rows (batch counts, static Summary,
               audit section totals, batch Skills count)
    rows       a PASS row has no failed check; a FAIL row names at least one
    worst      a batch's 10 worst entries exist in its rows

Usage:
    python3 .claude/scripts/skill-test-report-check.py --report report.md
    python3 .claude/scripts/skill-test-report-check.py --report - --root . --strict
    python3 .claude/scripts/skill-test-report-check.py --report batch.md --json

Report shapes read: `=== Skill Static Check: /name ===`,
`=== Skill Spec Test: /name ===`, `=== Skill Category Check: /name (cat) ===`,
`=== Skill Test Coverage Audit ===`,
`=== Skill Test Regression: /name (mode) ===` and the batch markdown
(`# Skill Test Batch: mode`, the skill table, `Counts:` and the worst table).
Errors carry the line they came from.

Exit codes: 0 no error (or errors without --strict), 1 errors with --strict,
2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

MODES = ("static", "spec", "category", "audit", "regression")
VERDICTS = (
    "NON-COMPLIANT",
    "NOT ASSESSED",
    "COMPLIANT",
    "WARNINGS",
    "CONCERNS",
    "PARTIAL",
    "MISSING",
    "SKIPPED",
    "PASS",
    "FAIL",
    "WARN",
)
FAILING = {"FAIL", "NON-COMPLIANT"}
PASSING = {"PASS", "COMPLIANT"}
FINAL_VERDICT = re.compile(r"^#*\s*(Overall Verdict|Verdict)\s*:\s*([A-Z][A-Z -]*?)\s*(?:\(|$)")
CHECK_LINE = re.compile(r"^(Check|Metric)\s+[^:]+:\s*([A-Z][A-Z -]*?)\s*(?:\(|$)")
TAG_LINE = re.compile(r"^\s*(?:[-*]\s*)?\[([A-Z][A-Z -]*?)\]\s*(.*)$")
CASE_VERDICT = re.compile(r"^Case Verdict\s*:\s*([A-Z][A-Z -]*?)\s*(?:\(|$)")
NAME = re.compile(r"^/?([a-z][a-z0-9-]*)$")
SKIP_LINE = re.compile(r"^(SKIPPED|MISSING)\s*[:|-]\s*([a-z0-9-]+)\s*(.*)$", re.IGNORECASE)
HEADER_SKILL = re.compile(
    r"^=+\s*(?:Skill|Agent)\s+[^:=]*?:\s*/?([a-z][a-z0-9-]*)"
)
RESULT_SKILL = re.compile(
    r"^#+\s*(?:Spec|Static|Category|Regression)\s+Test\s+Result\s*:\s*/?([a-z][a-z0-9-]*)"
)
NEW_FAILURES = re.compile(r"^NEW FAILURES\s*\((\d+)\)")


def verdict_of(cell: str) -> str | None:
    value = cell.strip().strip("*`").upper()
    for word in VERDICTS:
        if value == word or value.startswith(word + " ") or value.startswith(word + "("):
            return word
    return None


def skill_names(root: Path) -> list[str]:
    return sorted(path.parent.name for path in (root / ".claude/skills").glob("*/SKILL.md"))


def cells_of(line: str) -> list[str]:
    stripped = line.strip()
    if "|" not in stripped:
        return []
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def detect_mode(lines: list[str]) -> tuple[str | None, int | None]:
    for number, line in enumerate(lines, 1):
        match = re.search(r"\bMode\s*:\s*([A-Za-z]+)", line)
        if match:
            return match.group(1).lower(), number
    for number, line in enumerate(lines, 1):
        match = re.search(r"Skill Test Batch\s*:\s*([A-Za-z]+)", line)
        if match:
            return match.group(1).lower(), number
        if "Regression" in line:
            return "regression", number
        if "Coverage Audit" in line:
            return "audit", number
        if "Static Check" in line:
            return "static", number
        if "Spec Test" in line:
            return "spec", number
        if "Category Check" in line:
            return "category", number
    return None, None


def check(text: str, root: Path, source: str) -> dict:
    lines = text.splitlines()
    errors: list[dict] = []
    warnings: list[dict] = []

    def error(line: int, message: str) -> None:
        errors.append({"line": line, "message": message})

    def warn(line: int, message: str) -> None:
        warnings.append({"line": line, "message": message})

    mode, mode_line = detect_mode(lines)
    if mode is None:
        error(1, "mode is not named; expected static, spec, category, audit or regression")
        mode = ""
    elif mode not in MODES:
        error(mode_line or 1, f"unknown mode '{mode}'; expected one of {', '.join(MODES)}")

    is_batch = bool(re.search(r"Skill Test Batch", text)) or bool(
        re.search(r"^Counts:", text, re.MULTILINE)
    )
    all_scope = mode == "audit" or any(
        line.startswith("===") and re.search(r"\bAll\b", line) for line in lines
    )

    rows: list[dict] = []
    mentioned: dict[str, int] = {}
    skip_lines: list[dict] = []
    worst: list[dict] = []
    in_worst = False

    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("#") and "worst" in line.lower():
            in_worst = True
            continue
        if in_worst and line.lstrip().startswith("#"):
            in_worst = False
        skip = SKIP_LINE.match(line.strip())
        if skip:
            reason = skip.group(3).strip(" -:()")
            mentioned.setdefault(skip.group(2), number)
            skip_lines.append({"skill": skip.group(2), "reason": reason, "line": number})
            if not reason:
                error(number, f"{skip.group(1).upper()} '{skip.group(2)}' names no reason")
            continue
        header = HEADER_SKILL.match(line.strip()) or RESULT_SKILL.match(line.strip())
        if header:
            mentioned.setdefault(header.group(1), number)
        cells = cells_of(line)
        if len(cells) < 2:
            continue
        name_match = NAME.match(cells[0].strip("*` "))
        if not name_match:
            continue
        name = name_match.group(1)
        mentioned.setdefault(name, number)
        if in_worst:
            worst.append({"skill": name, "line": number})
            continue
        verdict = verdict_of(cells[1])
        if verdict is None:
            upper = cells[1].strip().strip("*`").upper()
            if mode != "audit" and re.match(r"^[A-Z][A-Z -]*$", upper) and upper not in (
                "VERDICT",
                "RESULT",
            ):
                error(number, f"unknown verdict '{cells[1]}' for row '{name}'")
            continue
        failed = int(cells[2]) if len(cells) >= 3 and cells[2].isdigit() else None
        rows.append(
            {
                "skill": name,
                "verdict": verdict,
                "failed": failed,
                "issues": cells[2] if len(cells) >= 3 else "",
                "line": number,
            }
        )

    failed_lines: list[dict] = []
    overall: dict | None = None
    regression: dict | None = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        match = CHECK_LINE.match(stripped)
        if match:
            status = verdict_of(match.group(2))
            if status is None:
                error(number, f"unknown check status '{match.group(2)}'")
            elif status in FAILING:
                failed_lines.append({"label": stripped, "line": number})
            continue
        match = CASE_VERDICT.match(stripped)
        if match:
            status = verdict_of(match.group(1))
            if status is None:
                error(number, f"unknown case verdict '{match.group(1)}'")
            elif status in FAILING:
                failed_lines.append({"label": stripped, "line": number})
            continue
        match = TAG_LINE.match(line)
        if match:
            status = verdict_of(match.group(1))
            if status is None:
                error(number, f"unknown assertion status '[{match.group(1)}]'")
            elif status in FAILING:
                failed_lines.append({"label": match.group(2) or stripped, "line": number})
            continue
        match = FINAL_VERDICT.match(stripped)
        if match:
            status = verdict_of(match.group(2))
            if status is None:
                error(number, f"unknown verdict '{match.group(2)}'")
            else:
                overall = {"verdict": status, "line": number}
        match = NEW_FAILURES.match(stripped)
        if match and regression is None:
            regression = {"count": int(match.group(1)), "line": number}

    single_name = None
    if not is_batch and mode != "audit":
        for line in lines:
            match = HEADER_SKILL.match(line.strip()) or RESULT_SKILL.match(line.strip())
            if match:
                single_name = match.group(1)
                break
        if single_name is None:
            error(1, "no skill row found; expected a header like '=== Skill Static Check: /name ==='")

    if mode == "regression":
        if regression is None:
            error(1, "regression report has no 'NEW FAILURES (N)' line")
        else:
            listed = []
            for number in range(regression["line"] + 1, len(lines) + 1):
                line = lines[number - 1]
                if line.strip() and not line.startswith((" ", "\t")):
                    break
                if line.strip():
                    listed.append({"label": line.strip(), "line": number})
            verdict = "FAIL" if regression["count"] else "PASS"
            if verdict == "PASS" and listed:
                error(listed[0]["line"], f"PASS row '{single_name}' contains a failed check: {listed[0]['label']}")
            if verdict == "FAIL" and not listed:
                error(regression["line"], f"FAIL row '{single_name}' names no failed check")
    elif single_name and overall:
        if overall["verdict"] in PASSING and failed_lines:
            first = failed_lines[0]
            error(first["line"], f"PASS row '{single_name}' contains a failed check: {first['label']}")
        if overall["verdict"] in FAILING and not failed_lines:
            error(overall["line"], f"FAIL row '{single_name}' names no failed check")
    elif single_name and mode in ("static", "spec", "category") and overall is None:
        error(1, "single-skill report has no overall 'Verdict:' line")

    for row in rows:
        if is_batch or row["failed"] is not None:
            if row["verdict"] in PASSING and (row["failed"] or 0) > 0:
                error(row["line"], f"PASS row '{row['skill']}' contains {row['failed']} failed check(s)")
            if row["verdict"] in FAILING and (row["failed"] or 0) == 0:
                error(row["line"], f"FAIL row '{row['skill']}' names no failed check")
        else:
            issues = row["issues"]
            if row["verdict"] in PASSING and "FAIL" in issues.upper():
                error(row["line"], f"PASS row '{row['skill']}' contains a failed check: {issues}")
            if row["verdict"] in FAILING and not issues.strip():
                error(row["line"], f"FAIL row '{row['skill']}' names no failed check")

    if is_batch:
        declared = None
        counts = None
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            match = re.match(r"^Skills:\s*(\d+)$", stripped)
            if match:
                declared = (int(match.group(1)), number)
            match = re.match(r"^Counts:\s*(\d+)\s*PASS,\s*(\d+)\s*FAIL,\s*(\d+)\s*MISSING", stripped)
            if match:
                counts = (tuple(int(group) for group in match.groups()), number)
            match = re.match(r"^(\d+) skills:\s*(\d+)\s*PASS,\s*(\d+)\s*FAIL,\s*(\d+)\s*MISSING", stripped)
            if match:
                values = tuple(int(group) for group in match.groups())
                declared = (values[0], number)
                counts = (values[1:], number)
        if counts is None:
            error(1, "batch report has no counts line (Counts: N PASS, N FAIL, N MISSING)")
        else:
            actual = (
                sum(1 for row in rows if row["verdict"] == "PASS"),
                sum(1 for row in rows if row["verdict"] == "FAIL"),
                sum(1 for row in rows if row["verdict"] == "MISSING"),
            )
            if counts[0] != actual:
                error(counts[1], f"counts say {counts[0]} but the rows are {actual}")
        if declared is not None and declared[0] != len(rows):
            error(declared[1], f"Skills: {declared[0]} declared but {len(rows)} row(s) listed")
        known = {row["skill"] for row in rows}
        for entry in worst:
            if entry["skill"] not in known:
                error(entry["line"], f"worst entry '{entry['skill']}' is not a row in the report")
        for row in rows:
            if row["verdict"] == "MISSING" and not any(skip["skill"] == row["skill"] for skip in skip_lines):
                warn(row["line"], f"MISSING row '{row['skill']}' records no reason")

    summary_line = None
    for number, line in enumerate(lines, 1):
        match = re.match(r"^Summary:\s*(.+)$", line.strip())
        if match:
            summary_line = (match.group(1), number)
    if summary_line and not is_batch:
        expected = {
            word.strip(): int(count)
            for count, word in re.findall(r"(\d+)\s+([A-Z][A-Z -]*?)(?=,|$)", summary_line[0])
        }
        actual = Counter(row["verdict"] for row in rows)
        for word, count in expected.items():
            if actual.get(word, 0) != count:
                error(summary_line[1], f"summary says {count} {word} but the rows have {actual.get(word, 0)}")

    if mode == "audit":
        section = None
        for number, line in enumerate(lines, 1):
            match = re.match(r"^(SKILLS|AGENTS)\s+\((\d+)\s+total\)", line.strip())
            if match:
                if section and section[2] != section[1]:
                    error(section[3], f"{section[0]} says {section[1]} total but {section[2]} row(s) are listed")
                section = [match.group(1), int(match.group(2)), 0, number]
                continue
            if section:
                cells = cells_of(line)
                if cells and NAME.match(cells[0].strip("*` ")):
                    section[2] += 1
        if section and section[2] != section[1]:
            error(section[3], f"{section[0]} says {section[1]} total but {section[2]} row(s) are listed")

    if all_scope:
        for name in skill_names(root):
            if name not in mentioned:
                error(1, f"skill '{name}' is neither assessed nor named SKIPPED/MISSING with a reason")

    return {
        "report": source,
        "mode": mode or None,
        "rows": [{"skill": row["skill"], "verdict": row["verdict"], "line": row["line"]} for row in rows],
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a /skill-test report.")
    parser.add_argument("--report", required=True, help="report file, or - for stdin")
    parser.add_argument("--root", default=".", help="project root, for all-scope reports (default .)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 when the report has errors")
    args = parser.parse_args(argv)

    if args.report == "-":
        text = sys.stdin.read()
        source = "stdin"
    else:
        path = Path(args.report)
        if not path.is_file():
            print(f"skill-test-report-check: no such report: {path}", file=sys.stderr)
            return 2
        text = path.read_text(encoding="utf-8", errors="replace")
        source = str(path)

    result = check(text, Path(args.root).resolve(), source)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"skill-test-report-check: {source}")
        print(f"mode: {result['mode'] or '(not named)'} · rows: {len(result['rows'])}")
        for problem in result["errors"]:
            print(f"ERROR   line {problem['line']}: {problem['message']}")
        for problem in result["warnings"]:
            print(f"WARNING line {problem['line']}: {problem['message']}")
        if not result["errors"] and not result["warnings"]:
            print("OK: no problems")
        else:
            print(f"{len(result['errors'])} error(s), {len(result['warnings'])} warning(s)")

    if args.strict and result["errors"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
