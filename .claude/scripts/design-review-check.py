#!/usr/bin/env python3
"""Validate a /design-review report against its own contract.

The report is a sign-off consumed downstream, so its internal claims must
agree: an APPROVED verdict with blocking findings, a revision verdict with no
findings, a hardcoded "/8" at standard, a dependency graph line that lies
about a file, a receipt that was never stamped. This script checks those
mechanically and lints the reviewed GDD's acceptance criteria for phrases that
cannot be tested.

Usage:
    python3 .claude/scripts/design-review-check.py --report /tmp/opencode/dr.md --doc design/gdd/combat.md
    cat report.md | python3 .claude/scripts/design-review-check.py --doc design/gdd/combat.md --strict
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("APPROVED", "NEEDS REVISION", "MAJOR REVISION NEEDED", "NOT ASSESSED")
REVISION_VERDICTS = {"NEEDS REVISION", "MAJOR REVISION NEEDED"}
STANDARD_SECTIONS = ("Overview", "Detailed Rules", "Edge Cases", "Dependencies", "Acceptance Criteria")
FULL_EXTRA = ("Player Fantasy", "Formulas", "Tuning Knobs")
BANNED_AC = (
    "feels", "works correctly", "performs well", "as expected", "properly",
    "balanced", "fun", "good", "reasonable", "appropriate", "etc.",
)


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def headings(lines: list[str]) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for number, line in enumerate(lines, 1):
        match = re.match(r"^#{2,}\s+(.*)$", line)
        if match:
            found.setdefault(normalize_heading(match.group(1)), []).append(number)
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


def list_items(entries: list[tuple[int, str]] | None) -> list[tuple[int, str]]:
    if not entries:
        return []
    return [
        (number, text.strip())
        for number, text in entries
        if re.match(r"^\s*(?:\d+\.|[-*])\s+\S", text)
        and not re.match(r"^\s*[-*]\s*none\b", text, re.IGNORECASE)
    ]


def read(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a design-review report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--doc", help="the reviewed GDD")
    parser.add_argument("--workflow", default="", choices=("", "full", "standard", "minimal"))
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    problems: list[dict] = []

    def add(severity: str, check: str, message: str, file: str = "", line: int = 0) -> None:
        problems.append({"severity": severity, "check": check, "message": message, "file": file, "line": line})

    text = read(args.report)
    lines = text.splitlines()

    doc_path: Path | None = None
    if args.doc:
        candidate = Path(args.doc)
        if not candidate.is_file():
            candidate = Path(args.root) / args.doc
        doc_path = candidate if candidate.is_file() else None

    verdict_match = re.search(
        r"^#+\s*Verdict:\s*(" + "|".join(re.escape(v) for v in VERDICTS) + r")",
        text,
        re.MULTILINE | re.IGNORECASE,
    )
    verdict = verdict_match.group(1).upper() if verdict_match else None
    if not verdict:
        add("error", "verdict", "no 'Verdict: APPROVED|NEEDS REVISION|MAJOR REVISION NEEDED|NOT ASSESSED' line")

    blocking = list_items(section_text(lines, "Required Before Implementation"))
    recommended = list_items(section_text(lines, "Recommended Revisions"))
    if verdict == "APPROVED" and blocking:
        add("error", "verdict-findings", f"APPROVED with {len(blocking)} blocking finding(s)")
    if verdict in REVISION_VERDICTS and not blocking and not recommended:
        add("error", "verdict-findings", f"{verdict} with no findings listed")
    if verdict == "NOT ASSESSED":
        lowered = text.lower()
        if not any(word in lowered for word in ("unavailable", "missing", "not found", "does not exist", "não encontrad")):
            add("warning", "not-assessed", "NOT ASSESSED should name the unavailable input and the skill that produces it")

    completeness = re.search(r"Completeness:\s*(\d+)\s*/\s*(\d+)", text)
    doc_lines: list[str] = []
    if args.doc:
        if doc_path is None:
            add("error", "doc", f"reviewed document not found: {args.doc}")
        else:
            doc_lines = doc_path.read_text(encoding="utf-8", errors="replace").splitlines()

    numeric_rules = False
    if doc_lines:
        formulas = section_text(doc_lines, "Formulas") or []
        numeric_rules = any(re.search(r"[=+\-*/^]|\d", line) for _, line in formulas)
        present = headings(doc_lines)
        required = list(STANDARD_SECTIONS)
        if args.workflow == "full":
            required += list(FULL_EXTRA)
        elif args.workflow == "standard" and numeric_rules:
            required.append("Formulas")
        for name in required:
            key = normalize_heading(name)
            aliases = {key, normalize_heading("Detailed Design")} if key == "detailed rules" else {key}
            if not aliases & set(present):
                add("error", "required-section", f"required section missing at workflow {args.workflow or '?'}: {name}", args.doc)

    if completeness:
        declared_n = int(completeness.group(2))
        expected = {"full": 8, "standard": 5 + (1 if numeric_rules else 0), "minimal": 5}.get(args.workflow)
        if expected is not None and declared_n != expected:
            add(
                "error" if args.workflow != "minimal" else "warning",
                "completeness-denominator",
                f"report says /{declared_n} but workflow {args.workflow} requires {expected}"
                + (" (numeric rules present)" if numeric_rules and args.workflow == "standard" else ""),
            )

    for name, claim in re.findall(r"[✓✗]\s+([\w./-]+\.md)\s*[—-]\s*(exists|NOT FOUND)", text):
        base = doc_path.parent if doc_path else Path(args.root) / "design/gdd"
        target = base / name
        exists = target.is_file()
        if claim == "exists" and not exists:
            add("error", "dependency-graph", f"claims {name} exists, but it is not on disk", args.doc or "")
        if claim == "NOT FOUND" and exists:
            add("error", "dependency-graph", f"claims {name} is NOT FOUND, but it exists", args.doc or "")

    registry = Path(args.root) / "design/registry/entities.yaml"
    if registry.is_file() and re.search(r"No registry entries", text, re.IGNORECASE):
        if re.search(r"^\s*-\s+name:", registry.read_text(encoding="utf-8", errors="replace"), re.MULTILINE):
            add("warning", "registry", "report says there are no registry entries, but the registry has entries")

    if doc_lines:
        for number, line in section_text(doc_lines, "Acceptance Criteria") or []:
            lowered = line.lower()
            for phrase in BANNED_AC:
                if phrase in lowered and not re.search(r"\d", line):
                    add(
                        "warning", "acceptance-criteria",
                        f"'{phrase}' is not testable without a number: {line.strip()[:90]}",
                        args.doc, number,
                    )
                    break

    if doc_path:
        stem = doc_path.stem
        log = doc_path.parent / "reviews" / f"{stem}-review-log.md"
        if log.is_file():
            log_text = log.read_text(encoding="utf-8", errors="replace")
            entries = re.split(r"^## Review\b", log_text, flags=re.MULTILINE)
            last = entries[-1] if len(entries) > 1 else log_text
            if "Reviewed-Content-Hash:" not in last:
                add("error", "receipt", "latest review-log entry carries no Reviewed-Content-Hash receipt", str(log))

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(json.dumps({"verdict": verdict, "counts": counts, "problems": problems}, indent=2))
    else:
        print(
            f"design-review-check: verdict={verdict or '?'} "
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
