#!/usr/bin/env python3
"""Check a stage record or stage report against its contract.

/project-stage-detect writes production/session-state/project-stage.json and a
markdown report. A record can be well-formed and still lie: a next stage that
skips one, a confidence that its own rows do not support, a contradiction that
names no conflicting artifact, a configured stage that silently disagrees with
project.yaml. This checker reads the record (or the report) and rows the
problems with file:line so the skill fixes them before presenting anything.

Record checks:
    stage        one of the 7 stages; next_stage is the one after it (empty at
                 Release)
    evidence     every row names an artifact and an exists value; exists: null
                 (NOT ASSESSED) needs a reason field, or names the code root
    confidence   high only with >= 3 supporting rows and no contradiction;
                 medium with a contradiction or fewer rows; low with almost none
    contradiction each names both artifacts and why they conflict
    configured   project.yaml's project.stage agrees with the record, or the
                 divergence is named (configured.agrees: false + source)

Report checks (--report):
    a stage line naming a stage; a Completeness Overview with the five
    categories, numeric percentages and counts that reconcile where the two
    numbers form a ratio; no stage claim without an evidence line.

Rows are ERROR or WARNING. --strict exits 1 when there is an ERROR.

Usage:
    python3 .claude/scripts/stage-report-check.py --root .
    python3 .claude/scripts/stage-report-check.py --record production/session-state/project-stage.json --strict
    python3 .claude/scripts/stage-report-check.py --report production/project-stage-report.md --json

Exit codes: 0 done (errors without --strict), 1 with --strict and errors
(argparse uses 2 for a usage error).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STAGES = (
    "Concept",
    "Systems Design",
    "Technical Setup",
    "Pre-Production",
    "Production",
    "Polish",
    "Release",
)
CONFIDENCES = ("high", "medium", "low")
CATEGORIES = ("Design", "Code", "Architecture", "Production", "Tests")
DEFAULT_RECORD = "production/session-state/project-stage.json"
PLACEHOLDER = re.compile(r"\[[^\]]*\]")


def finding(line: int | None, level: str, check: str, message: str, path: Path | str = "") -> dict:
    return {"file": str(path), "line": line, "level": level, "check": check, "message": message}


def line_of(text: str, needle: str) -> int | None:
    """The 1-based line holding a needle, for file:line rows."""
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return None


def yaml_scalar(text: str, dotted: str) -> str:
    """The scalar at a dotted key path in a simple YAML document, or "".

    A small indentation walk: PyYAML is not a framework dependency and
    project.yaml only holds plain nested mappings.
    """
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        content = line.strip()
        if not content or content.startswith("#") or ":" not in content:
            continue
        if content.startswith("- "):
            content = content[2:].strip()
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = content.partition(":")
        key = key.strip().strip("\"'")
        value = value.strip()
        if value and value[0] in "\"'":
            quote = value[0]
            end = value.find(quote, 1)
            value = value[1:end] if end > 0 else value[1:]
        else:
            value = value.split(" #", 1)[0].strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if ".".join(item[1] for item in stack) == dotted and value:
            return value
    return ""


def load_json(path: Path) -> tuple[dict, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SystemExit(f"stage-report-check: cannot read {path}: {error.strerror}") from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise SystemExit(f"stage-report-check: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"stage-report-check: {path} is not a JSON object")
    return data, text


def check_stage(data: dict, text: str, path: Path) -> list[dict]:
    findings = []
    stage = data.get("stage")
    line = line_of(text, '"stage":')
    if stage not in STAGES:
        findings.append(
            finding(line, "error", "stage", f"stage {stage!r} is not one of the 7 stages: " + ", ".join(STAGES), path)
        )
        return findings
    index = STAGES.index(stage)
    next_stage = data.get("next_stage")
    next_line = line_of(text, '"next_stage":')
    if stage == "Release":
        if next_stage not in (None, ""):
            findings.append(
                finding(next_line, "error", "next-stage", f"Release is the last stage but next_stage is {next_stage!r}", path)
            )
    elif next_stage != STAGES[index + 1]:
        findings.append(
            finding(
                next_line,
                "error",
                "next-stage",
                f"stage {stage} must be followed by {STAGES[index + 1]!r}, not {next_stage!r}",
                path,
            )
        )
    return findings


def check_evidence(data: dict, text: str, path: Path) -> tuple[list[dict], int]:
    findings = []
    rows = data.get("evidence")
    line = line_of(text, '"evidence":')
    if not isinstance(rows, list) or not rows:
        findings.append(finding(line, "error", "evidence", "evidence must be a non-empty list", path))
        return findings, 0

    stage = data.get("stage")
    position = STAGES.index(stage) if stage in STAGES else None
    supporting = 0
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            findings.append(finding(None, "error", "evidence", f"evidence row {number} is not an object", path))
            continue
        artifact = row.get("artifact")
        row_line = line_of(text, f'"artifact": "{artifact}"') if artifact else None
        if not isinstance(artifact, str) or not artifact.strip():
            findings.append(finding(row_line, "error", "evidence", f"evidence row {number} names no artifact", path))
        if "exists" not in row:
            findings.append(finding(row_line, "error", "evidence", f"evidence row {number} has no exists value", path))
            continue
        exists = row["exists"]
        if not (isinstance(exists, bool) or exists is None):
            findings.append(
                finding(row_line, "error", "evidence", f"evidence row {number} exists must be true, false or null", path)
            )
            continue
        if exists is None:
            reason = row.get("reason") or row.get("detail") or row.get("note")
            if not reason and "code root" not in str(artifact).lower():
                findings.append(
                    finding(
                        row_line,
                        "error",
                        "evidence",
                        f"evidence row {number} is NOT ASSESSED (exists: null) without a reason",
                        path,
                    )
                )
        supports = row.get("supports_stage")
        if supports not in STAGES:
            findings.append(
                finding(row_line, "error", "evidence", f"evidence row {number} supports_stage {supports!r} is not a stage", path)
            )
        elif exists is True and position is not None and STAGES.index(supports) <= position:
            supporting += 1
    return findings, supporting


def check_confidence(data: dict, text: str, path: Path, supporting: int, contradictions: int) -> list[dict]:
    confidence = data.get("confidence")
    line = line_of(text, '"confidence":')
    if confidence not in CONFIDENCES:
        return [
            finding(line, "error", "confidence", f"confidence {confidence!r} is not one of high/medium/low", path)
        ]
    if confidence == "high" and (supporting < 3 or contradictions):
        return [
            finding(
                line,
                "warning",
                "confidence",
                f"high is not coherent: {supporting} supporting row(s) (need 3) and {contradictions} contradiction(s)",
                path,
            )
        ]
    if confidence == "medium" and not contradictions and supporting >= 3:
        return [
            finding(
                line,
                "warning",
                "confidence",
                f"medium is pessimistic: {supporting} supporting row(s) and no contradiction; high fits",
                path,
            )
        ]
    if confidence == "low" and supporting > 1:
        return [
            finding(
                line,
                "warning",
                "confidence",
                f"low is not coherent: {supporting} supporting row(s); low describes almost none",
                path,
            )
        ]
    return []


def check_contradictions(data: dict, text: str, path: Path) -> list[dict]:
    findings = []
    items = data.get("contradictions", [])
    line = line_of(text, '"contradictions":')
    if not isinstance(items, list):
        return [finding(line, "error", "contradiction", "contradictions must be a list", path)]
    for number, item in enumerate(items, 1):
        if isinstance(item, str):
            findings.append(
                finding(
                    None,
                    "warning",
                    "contradiction",
                    f"contradiction {number} is unstructured prose; name both artifacts and the conflict in fields",
                    path,
                )
            )
            continue
        if not isinstance(item, dict):
            findings.append(finding(None, "error", "contradiction", f"contradiction {number} is not an object", path))
            continue
        artifact = item.get("artifact")
        other = (
            item.get("missing")
            or item.get("with")
            or item.get("earlier")
            or item.get("other")
            or item.get("conflicts_with")
        )
        reason = (
            item.get("message")
            or item.get("reason")
            or item.get("why")
            or (item.get("stage") and item.get("missing_stage"))
        )
        if not artifact or not other or not reason:
            item_line = line_of(text, f'"artifact": "{artifact}"') if artifact else line
            findings.append(
                finding(
                    item_line,
                    "error",
                    "contradiction",
                    f"contradiction {number} does not name both artifacts and why they conflict",
                    path,
                )
            )
    return findings


def check_configured(data: dict, text: str, root: Path, path: Path) -> list[dict]:
    findings = []
    project = root / "project.yaml"
    configured = ""
    if project.is_file():
        configured = yaml_scalar(project.read_text(encoding="utf-8", errors="replace"), "project.stage")
    recorded = data.get("configured")
    recorded_stage = recorded.get("stage") if isinstance(recorded, dict) else None
    source = recorded.get("source") if isinstance(recorded, dict) else None
    stage = data.get("stage")
    line = line_of(text, '"configured":') or line_of(text, '"stage":')

    if configured and configured not in STAGES:
        findings.append(
            finding(line, "warning", "configured", f"project.yaml project.stage {configured!r} is not a stage", path)
        )
        configured = ""
    if recorded is not None and not isinstance(recorded, dict):
        findings.append(finding(line, "error", "configured", "configured must be an object or null", path))
    elif isinstance(recorded, dict) and recorded_stage and configured and recorded_stage != configured:
        findings.append(
            finding(
                line,
                "warning",
                "configured",
                f"record names configured stage {recorded_stage!r} but project.yaml says {configured!r}",
                path,
            )
        )
    if configured and configured != stage:
        named = isinstance(recorded, dict) and recorded.get("agrees") is False and bool(source)
        if not named:
            findings.append(
                finding(
                    line,
                    "error",
                    "configured",
                    f"project.yaml says {configured!r} but the record says {stage!r}; "
                    "name the divergence (configured.agrees: false + source)",
                    path,
                )
            )
    return findings


def check_record(path: Path, root: Path) -> list[dict]:
    data, text = load_json(path)
    findings = check_stage(data, text, path)
    evidence_findings, supporting = check_evidence(data, text, path)
    findings.extend(evidence_findings)
    contradictions = data.get("contradictions", [])
    count = len(contradictions) if isinstance(contradictions, list) else 0
    findings.extend(check_confidence(data, text, path, supporting, count))
    findings.extend(check_contradictions(data, text, path))
    findings.extend(check_configured(data, text, root, path))
    return findings


def check_completeness(lines: list[str], path: Path) -> list[dict]:
    findings = []
    start = next(
        (number for number, line in enumerate(lines, 1) if re.match(r"^##\s+Completeness Overview\s*$", line)),
        None,
    )
    if start is None:
        return [finding(None, "error", "completeness", "no '## Completeness Overview' section", path)]
    end = next(
        (number for number in range(start + 1, len(lines) + 1) if lines[number - 1].startswith("## ")),
        len(lines) + 1,
    )
    section = lines[start - 1:end - 1]
    for category in CATEGORIES:
        row = next(
            (
                (offset, line)
                for offset, line in enumerate(section)
                if re.match(rf"^-\s*{category}\s*:", line)
            ),
            None,
        )
        if row is None:
            findings.append(finding(start, "error", "completeness", f"Completeness Overview has no {category} row", path))
            continue
        offset, line = row
        number = start + offset
        match = re.match(rf"^-\s*{category}\s*:\s*(\d+)%\s*\((.*)\)\s*$", line)
        if not match:
            findings.append(
                finding(number, "error", "completeness", f"{category} row has no '<percent>% (<counts>)' value", path)
            )
            continue
        percent = int(match.group(1))
        details = match.group(2)
        if percent > 100:
            findings.append(finding(number, "error", "completeness", f"{category} is {percent}% (over 100)", path))
        if PLACEHOLDER.search(details):
            findings.append(finding(number, "error", "completeness", f"{category} row still has a placeholder", path))
            continue
        numbers = [int(value) for value in re.findall(r"\d+", details)]
        if not numbers:
            findings.append(finding(number, "warning", "completeness", f"{category} row lists no count", path))
            continue
        if category in ("Design", "Architecture") and len(numbers) >= 2:
            done, gaps = numbers[0], numbers[1]
            if done + gaps == 0:
                continue
            expected = round(100 * done / (done + gaps))
            if abs(expected - percent) > 5:
                findings.append(
                    finding(
                        number,
                        "warning",
                        "completeness",
                        f"{category} numbers do not add up: {done} of {done + gaps} is {expected}%, the row says {percent}%",
                        path,
                    )
                )
            if percent == 100 and gaps:
                findings.append(
                    finding(number, "error", "completeness", f"{category} is 100% with {gaps} gap(s) listed", path)
                )
    return findings


def check_report(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SystemExit(f"stage-report-check: cannot read {path}: {error.strerror}") from error
    lines = text.splitlines()
    findings: list[dict] = []

    stage_line = None
    stage_value = ""
    for number, line in enumerate(lines, 1):
        match = re.match(r"^\s*(?:[-*]\s*)?\*{0,2}Stage\*{0,2}\s*:\s*(.+?)\s*$", line)
        if match:
            stage_line, stage_value = number, match.group(1).strip()
            break
    if stage_line is None:
        findings.append(finding(None, "error", "stage", "no 'Stage: <name>' line", path))
    elif PLACEHOLDER.search(stage_value):
        findings.append(finding(stage_line, "error", "stage", "the stage line is still a placeholder", path))
    elif not any(stage in stage_value for stage in STAGES):
        findings.append(
            finding(stage_line, "error", "stage", f"stage line {stage_value!r} names no stage of the 7", path)
        )

    findings.extend(check_completeness(lines, path))

    if stage_line is not None:
        evidence = [
            number
            for number, line in enumerate(lines, 1)
            if re.search(r"`[^`]*[/.][^`]*`", line) or re.match(r"^\s*(Evidence|Indicators)\s*:", line, re.IGNORECASE)
        ]
        if not evidence:
            findings.append(
                finding(stage_line, "error", "stage-evidence", "a stage claim with no evidence line (artifact path or 'Evidence:')", path)
            )
    return findings


def render(target: Path, findings: list[dict]) -> str:
    lines = [f"stage-report-check: {target}"]
    for item in findings:
        location = f"{item['file']}:{item['line']}" if item["line"] else f"{item['file']}:-"
        lines.append(f"{item['level'].upper():7} {location}  {item['check']}: {item['message']}")
    errors = sum(1 for item in findings if item["level"] == "error")
    warnings = sum(1 for item in findings if item["level"] == "warning")
    if findings:
        lines.append(f"{errors} error(s), {warnings} warning(s)")
    else:
        lines.append("OK: the record matches its contract")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a stage record or stage report.")
    parser.add_argument("--record", help=f"stage record JSON (default {DEFAULT_RECORD})")
    parser.add_argument("--report", help="markdown stage report instead of the record")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--json", action="store_true", help="print findings as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    if args.record and args.report:
        raise SystemExit("stage-report-check: --record and --report are exclusive")
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"stage-report-check: cannot read root {root}")

    target = Path(args.report or args.record or DEFAULT_RECORD)
    if not target.is_absolute():
        target = root / target
    mode = "report" if args.report else "record"
    findings = check_report(target) if mode == "report" else check_record(target, root)

    if args.json:
        errors = sum(1 for item in findings if item["level"] == "error")
        warnings = sum(1 for item in findings if item["level"] == "warning")
        print(
            json.dumps(
                {
                    "target": str(target),
                    "mode": mode,
                    "findings": findings,
                    "summary": {"errors": errors, "warnings": warnings},
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(render(target, findings))
    errors = sum(1 for item in findings if item["level"] == "error")
    return 1 if args.strict and errors else 0


if __name__ == "__main__":
    sys.exit(main())
