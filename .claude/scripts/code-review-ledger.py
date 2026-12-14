#!/usr/bin/env python3
"""Code review ledger: record review blocks and track findings across reviews.

The lead-programmer's Code Review Output Contract returns one markdown block per
review. This ledger gives that block a durable, diffable record in
production/qa/reviews/code-review-ledger.json: `record` parses the block and
appends the review, `diff` classifies a scope's latest review against the
previous one, and `status` lists the findings still open.

Usage:
    python3 .claude/scripts/code-review-ledger.py record --scope "combat system" --report review.md
    python3 .claude/scripts/code-review-ledger.py diff
    python3 .claude/scripts/code-review-ledger.py diff --scope "combat system" --json
    python3 .claude/scripts/code-review-ledger.py status --scope "combat system"

Ledger schema:
{
  "reviews": [
    {"scope": "combat system", "date": "2026-12-14", "verdict": "REQUEST CHANGES",
     "findings": [
       {"id": "CR-2026-12-14-001", "file": "src/combat/attack.gd", "line": 42,
        "severity": "blocking", "category": "correctness",
        "finding": "Off-by-one in hitbox range", "fix": "Use an inclusive range",
        "status": "open", "first_seen": "2026-12-14", "reviews_open": 1}
     ]}
  ]
}

A finding's identity across reviews is file|normalized finding: whitespace and
case do not matter, and neither does moving it to another line. status is
open | fixed | waived; `record` writes open, while fixed and waived come from
editing the ledger. `diff` marks a finding new, recurring, reopened (it was
fixed) or resolved (absent from the latest review, or fixed), carries first_seen
and reviews_open, and treats a REQUEST CHANGES verdict with zero blocking rows
as a contract error.

Exit codes: 0 clean, 1 malformed review block or ledger.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

LEDGER_RELATIVE = Path("production/qa/reviews/code-review-ledger.json")
VERDICTS = ("APPROVE", "APPROVE WITH SUGGESTIONS", "REQUEST CHANGES", "NOT ASSESSED")
SEVERITIES = ("blocking", "major", "minor", "nit")
SEVERITY_ORDER = {name: index for index, name in enumerate(SEVERITIES)}
CATEGORIES = ("correctness", "readability", "performance", "testability", "standards", "security")
OPEN_STATUSES = {"open", "reopened"}
CLOSED_STATUSES = {"fixed", "waived", "resolved"}
TABLE_HEADER = ("#", "File:line", "Severity", "Category", "Finding", "Suggested fix")
FILE_LINE = re.compile(r"^(?P<file>.+):(?P<line>\d+)$")
SEPARATOR = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
TRANSITIONS = ("new", "recurring", "reopened", "resolved")


class ContractError(Exception):
    """A review block or ledger entry breaks the Code Review Output Contract."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def identity(finding: dict) -> str:
    """Stable identity of a finding across reviews: file|normalized finding."""
    return f"{finding.get('file', '')}|{normalize(finding.get('finding', ''))}"


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def format_counts(counts: dict) -> str:
    return (
        f"{counts['total']} (blocking {counts['blocking']}, major {counts['major']}, "
        f"minor {counts['minor']}, nit {counts['nit']})"
    )


def parse_table(lines: list[str], problems: list[str]) -> list[dict]:
    header_index = next(
        (index for index, line in enumerate(lines) if split_row(line) == list(TABLE_HEADER)),
        None,
    )
    if header_index is None:
        problems.append(
            "missing table header '| # | File:line | Severity | Category | Finding | Suggested fix |'"
        )
        return []
    separator = lines[header_index + 1] if header_index + 1 < len(lines) else ""
    if not SEPARATOR.match(separator.strip()):
        problems.append("missing table separator row after the header")

    findings: list[dict] = []
    seen: set[str] = set()
    for offset, line in enumerate(lines[header_index + 2 :], start=header_index + 3):
        if not line.strip().startswith("|"):
            break
        cells = split_row(line)
        if len(cells) != len(TABLE_HEADER):
            problems.append(
                f"table row at line {offset} has {len(cells)} column(s), "
                f"expected {len(TABLE_HEADER)}"
            )
            continue
        _, file_line, severity, category, finding, fix = cells
        location = FILE_LINE.match(file_line)
        if not location:
            problems.append(
                f"table row at line {offset}: File:line '{file_line}' is not '<path>:<line>'"
            )
            continue
        if severity not in SEVERITIES:
            problems.append(f"table row at line {offset}: unknown severity '{severity}'")
            continue
        if category not in CATEGORIES:
            problems.append(f"table row at line {offset}: unknown category '{category}'")
            continue
        if not finding:
            problems.append(f"table row at line {offset}: empty Finding")
            continue
        if not fix:
            problems.append(f"table row at line {offset}: empty Suggested fix")
            continue
        entry = {
            "file": location.group("file"),
            "line": int(location.group("line")),
            "severity": severity,
            "category": category,
            "finding": finding,
            "fix": fix,
        }
        key = identity(entry)
        if key in seen:
            problems.append(f"table row at line {offset}: duplicate finding '{finding}'")
            continue
        seen.add(key)
        findings.append(entry)
    return findings


def parse_block(text: str) -> dict:
    """Parse one Code Review Output Contract block, or raise ContractError."""
    problems: list[str] = []
    lines = text.splitlines()

    header = re.search(r"^##\s+Code Review:\s*(.+?)\s*$", text, re.MULTILINE)
    if not header:
        problems.append("missing '## Code Review: [scope]' header")
    scope = header.group(1).strip() if header else ""

    verdict_match = re.search(r"^Verdict:\s*(.+?)\s*$", text, re.MULTILINE)
    verdict = ""
    if not verdict_match:
        problems.append(
            "missing 'Verdict: APPROVE | APPROVE WITH SUGGESTIONS | REQUEST CHANGES | "
            "NOT ASSESSED' line"
        )
    else:
        verdict = re.sub(r"\s+", " ", verdict_match.group(1)).strip().upper()
        if verdict not in VERDICTS:
            problems.append(
                f"unknown verdict '{verdict_match.group(1).strip()}' "
                f"(allowed: {', '.join(VERDICTS)})"
            )

    counts_match = re.search(
        r"^Findings:\s*(\d+)\s*\(blocking (\d+), major (\d+), minor (\d+), nit (\d+)\)\s*$",
        text,
        re.MULTILINE,
    )
    declared = None
    if not counts_match:
        problems.append(
            "missing 'Findings: [N] (blocking [N], major [N], minor [N], nit [N])' line"
        )
    else:
        declared = {
            "total": int(counts_match.group(1)),
            **{
                name: int(counts_match.group(index))
                for index, name in enumerate(SEVERITIES, start=2)
            },
        }

    findings = parse_table(lines, problems)

    not_assessed = re.search(r"^Not assessed:\s*(.*)$", text, re.MULTILINE)
    if not not_assessed:
        problems.append("missing 'Not assessed:' line")

    if declared is not None:
        actual = {
            "total": len(findings),
            **{
                name: sum(1 for item in findings if item["severity"] == name)
                for name in SEVERITIES
            },
        }
        if declared != actual:
            problems.append(
                "Findings line disagrees with the table: declared "
                f"{format_counts(declared)}, rows {format_counts(actual)}"
            )

    blocking = sum(1 for item in findings if item["severity"] == "blocking")
    if verdict == "REQUEST CHANGES" and blocking == 0:
        problems.append("REQUEST CHANGES verdict with zero blocking rows")
    if verdict in VERDICTS and verdict != "REQUEST CHANGES" and blocking:
        problems.append(f"{blocking} blocking row(s) with verdict {verdict}; expected REQUEST CHANGES")

    if problems:
        raise ContractError(problems)
    return {
        "scope": scope,
        "verdict": verdict,
        "findings": findings,
        "not_assessed": not_assessed.group(1).strip(),
    }


def ledger_path(root: Path) -> Path:
    return root / LEDGER_RELATIVE


def load_ledger(root: Path, create: bool) -> dict:
    path = ledger_path(root)
    if not path.is_file():
        if create:
            return {"reviews": []}
        raise SystemExit(f"code-review-ledger: no {LEDGER_RELATIVE.as_posix()} under {root}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"code-review-ledger: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("reviews", []), list):
        raise SystemExit(f"code-review-ledger: {path} is not a ledger object with a reviews list")
    data.setdefault("reviews", [])
    return data


def write_ledger(root: Path, ledger: dict) -> Path:
    path = ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def scope_key(text: str) -> str:
    return normalize(text).casefold()


def grouped(ledger: dict, scope: str | None) -> list[tuple[str, list[dict]]]:
    """Reviews grouped by scope, in first-seen order, or only the named scope."""
    order: list[str] = []
    groups: dict[str, list[dict]] = defaultdict(list)
    for review in ledger["reviews"]:
        key = scope_key(review.get("scope", ""))
        if key not in groups:
            order.append(key)
        groups[key].append(review)
    keys = [scope_key(scope)] if scope else order
    result = []
    for key in keys:
        if key not in groups:
            raise SystemExit(f"code-review-ledger: no review for scope '{scope}'")
        result.append((str(groups[key][-1].get("scope", key)), groups[key]))
    return result


def classify(previous: dict | None, findings: list[dict], reviewed_on: str) -> dict:
    """Enrich findings with status/first_seen/reviews_open; return the transitions."""
    prior_map = {identity(item): item for item in (previous or {}).get("findings", [])}
    counts: dict[str, int] = defaultdict(int)

    for finding in findings:
        prior = prior_map.get(identity(finding))
        if prior is None:
            finding["transition"] = "new"
            finding["status"] = "open"
            finding["first_seen"] = reviewed_on
            finding["reviews_open"] = 1
        else:
            finding["first_seen"] = prior.get("first_seen", reviewed_on)
            finding["reviews_open"] = int(prior.get("reviews_open", 1)) + 1
            prior_status = str(prior.get("status", "open"))
            if prior_status == "fixed":
                finding["transition"] = "reopened"
                finding["status"] = "open"
            elif prior_status == "waived":
                finding["transition"] = "recurring"
                finding["status"] = "waived"
            else:
                finding["transition"] = "recurring"
                finding["status"] = "open"
        counts[finding["transition"]] += 1

    current = {identity(item): item for item in findings}
    resolved: list[dict] = []
    for key, prior in prior_map.items():
        entry = current.get(key)
        if entry is not None and str(entry.get("status", "open")) != "fixed":
            continue
        if str(prior.get("status", "open")) in CLOSED_STATUSES:
            continue
        resolved_entry = dict(prior)
        resolved_entry.update(transition="resolved", status="fixed")
        resolved.append(resolved_entry)
        counts["resolved"] += 1

    return {
        "counts": {key: counts.get(key, 0) for key in TRANSITIONS},
        "resolved": resolved,
    }


def contract_problems(review: dict) -> list[str]:
    """Verdict rules that must hold for a stored review too, not only at record."""
    problems: list[str] = []
    verdict = str(review.get("verdict", "")).upper()
    blocking = sum(
        1 for item in review.get("findings", []) if item.get("severity") == "blocking"
    )
    scope = review.get("scope", "")
    if verdict == "REQUEST CHANGES" and blocking == 0:
        problems.append(f"REQUEST CHANGES verdict with zero blocking rows in '{scope}'")
    if verdict in VERDICTS and verdict != "REQUEST CHANGES" and blocking:
        problems.append(
            f"{blocking} blocking row(s) with verdict {verdict} in '{scope}'; "
            "expected REQUEST CHANGES"
        )
    return problems


def sort_findings(findings: list[dict]) -> list[dict]:
    return sorted(
        findings,
        key=lambda item: (
            SEVERITY_ORDER.get(str(item.get("severity", "")), len(SEVERITIES)),
            -int(item.get("reviews_open", 1)),
            str(item.get("file", "")),
            int(item.get("line", 0)),
        ),
    )


def row(finding: dict) -> str:
    """One finding line: severity first."""
    transition = finding.get("transition")
    reviews = finding.get("reviews_open", 1)
    status = finding.get("status", "open")
    if transition == "resolved":
        detail = f"resolved after {reviews} review(s)"
    elif transition:
        detail = f"{transition}, open {reviews} review(s)"
    elif status == "open":
        detail = f"open {reviews} review(s)"
    else:
        detail = f"{status}, open {reviews} review(s)"
    return (
        f"{finding.get('severity', '?'):8} {finding.get('file', '')}:{finding.get('line', 0)} "
        f"[{finding.get('category', '')}] {finding.get('finding', '')} ({detail})"
    )


def record(root: Path, scope: str, report: Path) -> int:
    text = report.read_text(encoding="utf-8", errors="replace")
    try:
        block = parse_block(text)
    except ContractError as error:
        print(f"code-review-ledger: malformed review block in {report}:", file=sys.stderr)
        for problem in error.problems:
            print(f"- {problem}", file=sys.stderr)
        return 1

    ledger = load_ledger(root, create=True)
    reviewed_on = date.today().isoformat()
    prior = next(
        (
            review
            for review in reversed(ledger["reviews"])
            if scope_key(review.get("scope", "")) == scope_key(scope)
        ),
        None,
    )
    findings = [dict(item) for item in block["findings"]]
    counter = sum(len(review.get("findings", [])) for review in ledger["reviews"]) + 1
    for finding in findings:
        finding["id"] = f"CR-{reviewed_on}-{counter:03d}"
        counter += 1
    result = classify(prior, findings, reviewed_on)

    ledger["reviews"].append(
        {
            "scope": scope,
            "date": reviewed_on,
            "verdict": block["verdict"],
            "findings": findings,
        }
    )
    path = write_ledger(root, ledger)

    print(f"Recorded review of '{scope}' ({block['verdict']}) in {path}")
    for finding in sort_findings(findings):
        print(f"- {row(finding)}")
    if result["resolved"]:
        print("Resolved since the previous review:")
        for finding in sort_findings(result["resolved"]):
            print(f"- {row(finding)}")
    return 0


def diff(root: Path, scope: str | None, as_json: bool) -> int:
    ledger = load_ledger(root, create=False)
    reports = []
    problems = 0
    for name, reviews in grouped(ledger, scope):
        latest = reviews[-1]
        previous = reviews[-2] if len(reviews) > 1 else None
        findings = [dict(item) for item in latest.get("findings", [])]
        result = classify(previous, findings, str(latest.get("date", "")))
        contract = contract_problems(latest)
        problems += len(contract)
        reports.append(
            {
                "scope": name,
                "previous": previous.get("date") if previous else None,
                "verdict": latest.get("verdict", ""),
                "counts": result["counts"],
                "findings": findings,
                "resolved": result["resolved"],
                "problems": contract,
            }
        )

    if as_json:
        print(json.dumps(reports, indent=2, ensure_ascii=False))
    else:
        for report in reports:
            print(
                f"## Code review ledger diff: {report['scope']} "
                f"(vs {report['previous'] or 'none'})"
            )
            print(
                "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · "
                "RESOLVED {resolved}".format(**report["counts"])
            )
            for finding in sort_findings(report["findings"]):
                print(f"- {row(finding)}")
            for finding in sort_findings(report["resolved"]):
                print(f"- {row(finding)}")
            for problem in report["problems"]:
                print(f"CONTRACT ERROR: {problem}")
    return 1 if problems else 0


def status(root: Path, scope: str | None, as_json: bool) -> int:
    ledger = load_ledger(root, create=False)
    path = ledger_path(root)
    open_findings: list[dict] = []
    for name, reviews in grouped(ledger, scope):
        for finding in reviews[-1].get("findings", []):
            if str(finding.get("status", "open")) in OPEN_STATUSES:
                entry = dict(finding)
                entry["scope"] = name
                open_findings.append(entry)

    ordered = sort_findings(open_findings)
    if as_json:
        print(json.dumps({"ledger": str(path), "open": ordered}, indent=2, ensure_ascii=False))
    else:
        print(f"Ledger: {path}  ({len(ordered)} open)")
        for name, _ in grouped(ledger, scope):
            scoped = [item for item in ordered if item["scope"] == name]
            if not scoped:
                continue
            print(f"## {name}")
            for finding in scoped:
                print(f"- {row(finding)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Code review ledger operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="record a Code Review Output Contract block")
    record_parser.add_argument("--scope", required=True, help="review scope, e.g. 'combat system'")
    record_parser.add_argument("--report", required=True, help="markdown file holding the block")
    record_parser.add_argument("--root", default=".")

    diff_parser = sub.add_parser("diff", help="classify the latest review against the previous one")
    diff_parser.add_argument("--scope")
    diff_parser.add_argument("--root", default=".")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="list open findings")
    status_parser.add_argument("--scope")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "record":
        return record(root, args.scope, Path(args.report))
    if args.command == "diff":
        return diff(root, args.scope, args.json)
    return status(root, args.scope, args.json)


if __name__ == "__main__":
    sys.exit(main())
