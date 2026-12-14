#!/usr/bin/env python3
"""Validate an /architecture-review report against its own matrix.

The report is a quality gate, so its numbers and verdicts must agree: a PASS
with gaps or with coverage resting on Proposed ADRs, a Traceability Summary
whose counts do not add up, an ADR id that does not exist, a matrix row with a
GDD that is not on disk. This script checks those mechanically and lists every
referenced ADR's Status.

Usage:
    python3 .claude/scripts/arch-review-check.py --report /tmp/opencode/ar.md
    cat report.md | python3 .claude/scripts/arch-review-check.py --root . --final --strict
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("PASS", "NOT ASSESSED", "CONCERNS", "FAIL")
COVERED_MARKS = {"✅", "🟡", "⚠️", "❌", "❓"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return found
    for path in directory.rglob("*.md"):
        match = re.search(r"ADR[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
        if match:
            found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""
    value = match.group(1).strip().strip("`")
    for candidate in ("Accepted", "Proposed", "Deprecated", "Superseded"):
        if candidate.lower() in value.lower():
            return candidate
    return value.split("|")[0].strip() or ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate an architecture-review report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--root", default=".")
    parser.add_argument("--final", action="store_true", help="the report is written: receipt required")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    text = (
        sys.stdin.read()
        if args.report == "-"
        else Path(args.report).read_text(encoding="utf-8", errors="replace")
    )
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, file: str = "", line: int = 0) -> None:
        problems.append({"severity": severity, "check": check, "message": message, "file": file, "line": line})

    verdict_match = re.search(
        r"^#+\s*Verdict:\s*(" + "|".join(re.escape(v) for v in VERDICTS) + r")",
        text,
        re.MULTILINE | re.IGNORECASE,
    )
    verdict = verdict_match.group(1).upper() if verdict_match else None
    if not verdict:
        add("error", "verdict", "no 'Verdict: PASS|NOT ASSESSED|CONCERNS|FAIL' line")

    summary = {}
    for key in ("Total requirements", "Covered", "Partial", "Gaps"):
        match = re.search(rf"{key}:\s*(\d+)", text, re.IGNORECASE)
        if match:
            summary[key] = int(match.group(1))
    if "Total requirements" in summary:
        counted = summary.get("Covered", 0) + summary.get("Partial", 0) + summary.get("Gaps", 0)
        if counted > summary["Total requirements"]:
            add("error", "summary-counts", f"coverage counts ({counted}) exceed the total ({summary['Total requirements']})")
        elif counted < summary["Total requirements"]:
            add("warning", "summary-counts", f"{summary['Total requirements'] - counted} requirement(s) have no status in the summary")
    gaps = summary.get("Gaps", 0)
    partial = summary.get("Partial", 0)
    if verdict == "PASS" and (gaps or partial):
        add("error", "verdict-coverage", f"PASS with {gaps} gap(s) and {partial} partial coverage")

    architecture = root / "docs/architecture/architecture.md"
    if verdict == "PASS" and not architecture.is_file():
        add("error", "architecture-doc", "PASS without docs/architecture/architecture.md (Phase 6 cannot have run)")
    if verdict == "NOT ASSESSED":
        lowered = text.lower()
        if not any(word in lowered for word in ("not assessed", "could not", "missing", "unavailable", "no adr")):
            add("warning", "not-assessed", "NOT ASSESSED should name what could not be reviewed")

    files = adr_files(root)
    all_refs = set(re.findall(r"ADR-\d{3,4}", text))
    matrix_refs: set[str] = set()
    for line in text.splitlines():
        if line.strip().startswith("| TR-"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 5:
                matrix_refs.update(re.findall(r"ADR-\d{3,4}", cells[4]))
    statuses = {}
    for adr in sorted(all_refs):
        path = files.get(adr)
        if not path:
            if adr in matrix_refs:
                add("error", "adr-exists", f"{adr} is referenced in the matrix but no ADR file exists")
            continue
        value = adr_status(path)
        statuses[adr] = value or "NO STATUS"
        if not value:
            add("error", "adr-status", f"{adr} has no ## Status section", path.name)
        elif verdict == "PASS" and value != "Accepted" and adr in matrix_refs:
            add("error", "adr-status", f"PASS with {adr} in status {value}", path.name)
        elif value != "Accepted" and adr in matrix_refs:
            add("warning", "adr-status", f"{adr} is {value}: coverage caps the verdict at CONCERNS", path.name)

    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip().startswith("| TR-"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 6:
            add("warning", "matrix-row", "matrix row has fewer than 6 columns", line=number)
            continue
        tr, gdd, _system, _requirement, coverage, status = cells[:6]
        if not (root / "design/gdd" / gdd).is_file():
            add("error", "matrix-gdd", f"{tr} names a GDD that is not on disk: {gdd}", line=number)
        adrs = re.findall(r"ADR-\d{3,4}", coverage)
        if status.startswith("✅") and not adrs:
            add("error", "matrix-status", f"{tr} is ✅ with no ADR", line=number)
        for adr in adrs:
            if adr not in files:
                add("error", "matrix-adr", f"{tr} references a missing {adr}", line=number)
                continue
            value = statuses.get(adr) or adr_status(files[adr])
            if value != "Accepted" and status.startswith("✅"):
                add("error", "matrix-status", f"{tr} is ✅ but {adr} is {value or 'without status'}", line=number)

    if args.final and not re.search(r"^Reviewed-Content-Hash:", text, re.MULTILINE):
        add("error", "receipt", "final report has no Reviewed-Content-Hash receipt")

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1
    if args.json:
        print(json.dumps({"verdict": verdict, "adr_status": statuses, "counts": counts, "problems": problems}, indent=2))
    else:
        print(
            f"arch-review-check: verdict={verdict or '?'} "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        if statuses:
            print("ADR status: " + ", ".join(f"{key}={value}" for key, value in sorted(statuses.items())))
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
