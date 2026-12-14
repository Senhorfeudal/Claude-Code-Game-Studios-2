#!/usr/bin/env python3
"""Turn /skill-improve baseline findings into a prioritized improvement plan.

/skill-improve tests a skill, then fixes what failed. The order of the fixes is
usually the order the checks printed, which is not the order that improves the
score fastest. This planner reads a baseline result and prints a plan table
ordered by expected gain, then effort, with the first edit for each finding.
It observes: it reads findings and edits nothing.

Input (--findings FILE), one of:
    - the TSV rows of `bash .claude/scripts/skill-lint.sh <skill> --root .`;
    - the text of `/skill-test static|category|spec` (Check N, Metric X and
      [FAIL] lines, with their parenthetical detail and Gap: lines);
    - JSON: a list of findings, an object with "findings", an object with
      "checks" ({check id: status}), or a bare {check id: status} object.
      A finding is a string or an object with check/id, status/result,
      message/detail and files.
    - empty (or only PASS lines): the plan is empty.
Without --findings the planner runs the lint itself:
    bash .claude/scripts/skill-lint.sh <skill> --root .

Categories, first match wins (whole words, prefix allowed: "test" matches
"tests"), in this order:
    question-delivery  question, ask, approval, may i write, before writing,
                       ask_write, ask-before-write, widget, confirm,
                       user decision
    contract           verdict, contract, keyword, outcome, handoff, next step,
                       next-step, follow-up, follow up, gate, blocked, status
    language           language, matching, portuguese, english, prose,
                       translation, locale, rtl, wording
    evidence           evidence, test, verify, verification, measured, proof,
                       assertion, spec, source
    structure          frontmatter, phase, heading, section, argument-hint,
                       hint, h2, yaml, parse, unreadable, not_read
    portability        portability, runtime, platform, engine, claude code,
                       opencode, windows, linux, macos, compat, path separator
    other              no keyword matched

Effort (S/M/L): points = files the finding names + category weight, where the
weight is 1 for structure, contract and question-delivery and 0 for the rest.
S is 2 or less, M is 3, L is 4 or more. A finding that names no file counts as
one file (it still touches the skill).

Expected gain (high/medium/low): score = category base + 1 for a FAIL, where
the base is 3 for question-delivery, contract and structure, 2 for language and
evidence, 1 for portability and other. high is 4 or more, medium is 3, low is 2
or less.

Usage:
    python3 .claude/scripts/skill-improve-plan.py --skill tech-debt
    python3 .claude/scripts/skill-improve-plan.py --skill tech-debt --findings /tmp/opencode/lint.tsv
    python3 .claude/scripts/skill-improve-plan.py --skill tech-debt --findings result.json --json

Exit codes: 0 plan printed (even an empty one), 1 the lint or the findings
input cannot be read, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "question-delivery",
        (
            "question",
            "ask",
            "approval",
            "may i write",
            "before writing",
            "ask_write",
            "ask-before-write",
            "widget",
            "confirm",
            "user decision",
        ),
    ),
    (
        "contract",
        (
            "verdict",
            "contract",
            "keyword",
            "outcome",
            "handoff",
            "next step",
            "next-step",
            "follow-up",
            "follow up",
            "gate",
            "blocked",
            "status",
        ),
    ),
    (
        "language",
        (
            "language",
            "matching",
            "portuguese",
            "english",
            "prose",
            "translation",
            "locale",
            "rtl",
            "wording",
        ),
    ),
    (
        "evidence",
        (
            "evidence",
            "test",
            "verify",
            "verification",
            "measured",
            "proof",
            "assertion",
            "spec",
            "source",
        ),
    ),
    (
        "structure",
        (
            "frontmatter",
            "phase",
            "heading",
            "section",
            "argument-hint",
            "hint",
            "h2",
            "yaml",
            "parse",
            "unreadable",
            "not_read",
        ),
    ),
    (
        "portability",
        (
            "portability",
            "runtime",
            "platform",
            "engine",
            "claude code",
            "opencode",
            "windows",
            "linux",
            "macos",
            "compat",
            "path separator",
        ),
    ),
)

CATEGORY_EFFORT = {"structure": 1, "contract": 1, "question-delivery": 1}
CATEGORY_GAIN = {
    "question-delivery": 3,
    "contract": 3,
    "structure": 3,
    "language": 2,
    "evidence": 2,
    "portability": 1,
    "other": 1,
}
GAIN_RANK = {"high": 0, "medium": 1, "low": 2}
EFFORT_RANK = {"S": 0, "M": 1, "L": 2}

CHECK_LABELS = {
    "check1": "Check 1: required frontmatter fields",
    "check2": "Check 2: multiple phases",
    "check3": "Check 3: verdict keywords",
    "check4": "Check 4: ask-before-write language",
    "check5": "Check 5: next-step handoff",
    "check6": "Check 6: fork context complexity",
    "check7": "Check 7: argument hint",
}
CHECK_FIRST_EDIT = {
    "check1": "Add the missing frontmatter field(s) in SKILL.md.",
    "check2": "Split the body into numbered phases (## Phase N).",
    "check3": "Name the verdict keyword(s) the skill's outcome uses.",
    "check4": "Add 'May I write <path>?' before each write.",
    "check5": "End with a Next Steps section naming the follow-up skill.",
    "check6": "Drop `context: fork` or add the phases it needs.",
    "check7": "Make argument-hint match the documented modes.",
}
CATEGORY_FIRST_EDIT = {
    "question-delivery": "Move the question before the write and name the file.",
    "contract": "State the skill's outcome contract (verdict, handoff) explicitly.",
    "language": "Add or fix the Language Matching rule.",
    "evidence": "Record measured evidence (command and output) for the claim.",
    "structure": "Fix the skill's skeleton first (frontmatter, phases, sections).",
    "portability": "Add a portable fallback for the runtime-specific step.",
    "other": "Re-read the named section and tighten it.",
}

PATH_TOKEN = re.compile(r"[\w./-]+\.(?:md|py|sh|json|ya?ml)\b")
CHECK_LINE = re.compile(
    r"^\s*(Check\s+(\d+)\s*[^:]*?)\s*:\s*(PASS|FAIL|WARN|NOT ASSESSED)\b(.*)$",
    re.IGNORECASE,
)
METRIC_LINE = re.compile(
    r"^\s*(Metric\s+([A-Z]\d+)\s*[^:]*?)\s*:\s*(PASS|FAIL|WARN|NOT ASSESSED)\b(.*)$",
    re.IGNORECASE,
)
BRACKET_LINE = re.compile(r"^\s*\[(FAIL|PARTIAL|NOT ASSESSED|PASS)\]\s*(.+)$")
GAP_LINE = re.compile(r"^\s*Gap:\s*(.+)$", re.IGNORECASE)
CHECK_KEY = re.compile(r"^(check\d+|[A-Z]\d+)$")
STRING_CHECK = re.compile(r"\bcheck\s*(\d)\b", re.IGNORECASE)
STRING_STATUS = re.compile(r"\b(NOT ASSESSED|FAIL|WARN(?:ING)?|PARTIAL)\b")


def finding(check: str | None, status: str, message: str, files: int | None = None) -> dict:
    return {
        "check": check,
        "status": status,
        "message": re.sub(r"\s+", " ", message).strip(),
        "files": files,
    }


def normalize_status(value: str) -> str | None:
    status = re.sub(r"\s+", " ", value.strip().upper())
    if status in ("PASS", "COMPLIANT", "OK", "DONE"):
        return None
    if status in ("FAIL", "FAILED", "ERROR", "NON-COMPLIANT"):
        return "FAIL"
    if status in ("WARN", "WARNING", "WARNINGS", "PARTIAL", "CONCERNS"):
        return "WARN"
    if status in ("NOT ASSESSED", "NOT-ASSESSED", "UNKNOWN", "MANUAL"):
        return "NOT ASSESSED"
    return "WARN"


def int_or(value: object, fallback: int) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return fallback


def dedupe(findings: list[dict]) -> list[dict]:
    seen: set[tuple[str | None, str]] = set()
    unique: list[dict] = []
    for item in findings:
        key = (item["check"], item["message"].lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def lint_problem(check: str, fields: dict[str, str]) -> tuple[str | None, str | None]:
    """Read one lint row the way /skill-test reads it: a problem or nothing."""
    if check == "check1":
        problems = []
        frontmatter = fields.get("frontmatter", "ok")
        if frontmatter == "missing":
            problems.append("frontmatter block is missing")
        elif frontmatter == "unclosed":
            problems.append("frontmatter block is not closed")
        elif frontmatter.startswith("bad@"):
            problems.append(f"frontmatter does not parse (line {frontmatter.split('@', 1)[1]})")
        missing = fields.get("missing", "-")
        if missing != "-":
            problems.append(f"missing frontmatter field(s): {missing}")
        name = fields.get("name", "match")
        if name == "absent":
            problems.append("frontmatter has no name field")
        elif name.startswith("mismatch:"):
            problems.append(f"frontmatter name {name.split(':', 1)[1]} does not match the skill folder")
        if problems:
            return "Check 1: " + "; ".join(problems), "FAIL"
        return None, None
    if check == "check2":
        phases = int_or(fields.get("phases"), 0)
        h2 = int_or(fields.get("h2"), 0)
        if phases < 2 and h2 < 2:
            return (
                f"Check 2: {phases} phase heading(s) and {h2} distinct ## heading(s) found (2 required)",
                "FAIL",
            )
    elif check == "check3":
        if fields.get("verdicts", "-") == "-":
            words = fields.get("assessment_words", "-")
            if words != "-":
                return f"Check 3: no verdict keyword although the skill produces an assessment ({words})", "FAIL"
            return "Check 3: no verdict keyword", "WARN"
    elif check == "check4":
        counts = sum(
            int_or(fields.get(key), 0)
            for key in ("may_i_write", "before_writing", "approval", "ask_write_lines")
        )
        if counts == 0:
            tools = fields.get("write_tools", "-")
            if tools != "-":
                return f"Check 4: {tools} allowed but no ask-before-write language", "FAIL"
            return "Check 4: no ask-before-write language", "WARN"
    elif check == "check5":
        last = fields.get("next_phrases", "0/0").split("/")[-1]
        if int_or(last, 0) == 0:
            section = fields.get("last_section", "-")
            return f"Check 5: last section '{section}' has no next-step handoff", "WARN"
    elif check == "check6":
        if fields.get("context_fork") == "yes" and int_or(fields.get("phases"), 0) < 5:
            return (
                f"Check 6: context: fork set with only {fields.get('phases', '0')} phase(s) (5 expected)",
                "WARN",
            )
    elif check == "check7":
        hint = fields.get("hint", "absent")
        if hint in ("empty", "absent"):
            return f"Check 7: argument-hint is {hint}", "WARN"
    return None, None


def from_lint_row(parts: list[str]) -> list[dict]:
    kind = parts[0]
    if kind == "NOT_READ":
        name = parts[1] if len(parts) > 1 else "?"
        reason = parts[2] if len(parts) > 2 else "no SKILL.md"
        return [finding(None, "FAIL", f"NOT_READ {name}: {reason}")]
    match = re.fullmatch(r"check(\d)", kind)
    if not match:
        return []
    check = f"check{match.group(1)}"
    fields: dict[str, str] = {}
    for part in parts[2:]:
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key] = value
    message, status = lint_problem(check, fields)
    if message is None or status is None:
        return []
    return [finding(check, status, message)]


def detail_text(detail: str) -> str:
    return detail.strip().strip("()").strip()


def from_text(lines: list[str]) -> list[dict]:
    findings: list[dict] = []
    for line in lines:
        if "\t" in line:
            findings.extend(from_lint_row(line.split("\t")))
            continue
        match = CHECK_LINE.match(line)
        if match:
            label, number, status, detail = match.groups()
            status = normalize_status(status)
            if status is None:
                continue
            text = f"{label.strip()}: {detail_text(detail)}" if detail_text(detail) else f"{label.strip()} ({status})"
            findings.append(finding(f"check{number}", status, text))
            continue
        match = METRIC_LINE.match(line)
        if match:
            label, metric, status, detail = match.groups()
            status = normalize_status(status)
            if status is None:
                continue
            text = f"{label.strip()}: {detail_text(detail)}" if detail_text(detail) else f"{label.strip()} ({status})"
            findings.append(finding(metric, status, text))
            continue
        match = BRACKET_LINE.match(line)
        if match:
            status = normalize_status(match.group(1))
            if status is None:
                continue
            findings.append(finding(None, status, match.group(2).strip()))
            continue
        match = GAP_LINE.match(line)
        if match and findings:
            findings[-1]["message"] += f" Gap: {match.group(1).strip()}"
    return dedupe(findings)


def files_field(value: object) -> int | None:
    if isinstance(value, list):
        return max(1, len(value))
    if isinstance(value, int):
        return max(1, value)
    if isinstance(value, str) and value.strip():
        return 1
    return None


def from_json_item(item: object) -> list[dict]:
    if isinstance(item, str):
        text = item.strip()
        if not text:
            return []
        check_match = STRING_CHECK.search(text)
        status_match = STRING_STATUS.search(text)
        status = normalize_status(status_match.group(1)) if status_match else "WARN"
        if status is None:
            return []
        return [finding(f"check{check_match.group(1)}" if check_match else None, status, text)]
    if not isinstance(item, dict):
        raise SystemExit("skill-improve-plan: a JSON finding must be a string or an object")
    check = item.get("check") or item.get("id") or item.get("metric")
    raw_status = item.get("status") or item.get("result")
    message = item.get("message") or item.get("detail") or item.get("finding") or item.get("text")
    if raw_status is None:
        status_match = STRING_STATUS.search(str(message or ""))
        raw_status = status_match.group(1) if status_match else "WARN"
    status = normalize_status(str(raw_status))
    if status is None:
        return []
    if not message:
        message = f"{check or 'finding'}: {status}"
    return [finding(str(check) if check else None, status, str(message), files_field(item.get("files")))]


def from_checks_map(checks: dict) -> list[dict]:
    findings: list[dict] = []
    for key, value in checks.items():
        status = normalize_status(str(value))
        if status is None:
            continue
        label = CHECK_LABELS.get(str(key), str(key))
        findings.append(finding(str(key), status, f"{label} ({status})"))
    return findings


def from_json(data: object) -> list[dict]:
    if isinstance(data, (list, dict)) and not data:
        return []
    if isinstance(data, list):
        findings: list[dict] = []
        for item in data:
            findings.extend(from_json_item(item))
        return dedupe(findings)
    if isinstance(data, dict):
        if "findings" in data:
            return from_json(data["findings"])
        if isinstance(data.get("checks"), dict):
            return from_checks_map(data["checks"])
        if data and all(isinstance(value, str) and CHECK_KEY.match(str(key)) for key, value in data.items()):
            return from_checks_map(data)
    raise SystemExit(
        "skill-improve-plan: JSON findings must be a list, an object with 'findings' or 'checks', "
        "or a {check id: status} object"
    )


def read_findings(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise SystemExit(f"skill-improve-plan: cannot read findings {path}: {error}") from error
    stripped = text.strip()
    if not stripped:
        return []
    if stripped[0] in "[{":
        try:
            return from_json(json.loads(stripped))
        except json.JSONDecodeError:
            pass
    return from_text(text.splitlines())


def lint_findings(root: Path, skill: str) -> list[dict]:
    script = root / ".claude/scripts/skill-lint.sh"
    if not script.is_file():
        raise SystemExit(f"skill-improve-plan: no {script}")
    try:
        result = subprocess.run(
            ["bash", str(script), skill, "--root", str(root)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit(f"skill-improve-plan: skill-lint did not run: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise SystemExit(f"skill-improve-plan: skill-lint failed: {detail}")
    return from_text(result.stdout.splitlines())


def has_keyword(haystack: str, keyword: str) -> bool:
    return re.search(r"(?<![a-z0-9_])" + re.escape(keyword), haystack) is not None


def categorize(message: str) -> str:
    text = message.lower()
    for category, keywords in CATEGORY_KEYWORDS:
        if any(has_keyword(text, keyword) for keyword in keywords):
            return category
    return "other"


def files_named(message: str) -> int:
    return max(1, len({match.group(0) for match in PATH_TOKEN.finditer(message)}))


def effort_for(category: str, files: int) -> str:
    points = max(1, files) + CATEGORY_EFFORT.get(category, 0)
    if points <= 2:
        return "S"
    if points == 3:
        return "M"
    return "L"


def gain_for(category: str, status: str) -> str:
    score = CATEGORY_GAIN.get(category, 1) + (1 if status == "FAIL" else 0)
    if score >= 4:
        return "high"
    if score == 3:
        return "medium"
    return "low"


def first_edit(check: str | None, category: str) -> str:
    if check and check in CHECK_FIRST_EDIT:
        return CHECK_FIRST_EDIT[check]
    return CATEGORY_FIRST_EDIT[category]


def build_plan(findings: list[dict]) -> list[dict]:
    entries: list[dict] = []
    for index, item in enumerate(findings):
        category = categorize(item["message"])
        files = item.get("files") or files_named(item["message"])
        entries.append(
            {
                "finding": item["message"],
                "check": item.get("check"),
                "status": item["status"],
                "category": category,
                "files": files,
                "effort": effort_for(category, files),
                "expected_gain": gain_for(category, item["status"]),
                "first_edit": first_edit(item.get("check"), category),
                "_index": index,
            }
        )
    entries.sort(
        key=lambda entry: (
            GAIN_RANK[entry["expected_gain"]],
            EFFORT_RANK[entry["effort"]],
            entry["_index"],
        )
    )
    plan: list[dict] = []
    for rank, entry in enumerate(entries, 1):
        del entry["_index"]
        plan.append({"rank": rank, **entry})
    return plan


def render(plan: list[dict]) -> str:
    header = ["#", "Finding", "Category", "Effort", "Expected gain", "First edit"]
    rows = [
        [
            str(entry["rank"]),
            entry["finding"],
            entry["category"],
            entry["effort"],
            entry["expected_gain"],
            entry["first_edit"],
        ]
        for entry in plan
    ]
    rows = [[cell.replace("|", "\\|").replace("\n", " ") for cell in row] for row in rows]
    widths = [max(len(header[i]), *(len(row[i]) for row in rows)) for i in range(len(header))]
    lines = [
        "| " + " | ".join(header[i].ljust(widths[i]) for i in range(len(header))) + " |",
        "|" + "|".join("-" * (width + 2) for width in widths) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(header))) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Turn skill-test findings into a prioritized improvement plan."
    )
    parser.add_argument("--skill", required=True, help="skill id the plan is for")
    parser.add_argument("--findings", help="saved skill-test result (text or JSON); default: run the lint")
    parser.add_argument("--root", default=".", help="project root holding .claude/ (default: .)")
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if args.findings:
        source = args.findings
        findings = read_findings(Path(args.findings))
    else:
        source = "skill-lint"
        findings = lint_findings(root, args.skill)
    plan = build_plan(findings)

    if args.json:
        print(
            json.dumps(
                {"skill": args.skill, "source": source, "plan": plan},
                indent=2,
                ensure_ascii=False,
            )
        )
    elif not plan:
        print(f"No findings for {args.skill}: nothing to plan.")
    else:
        print(f"Improvement plan for {args.skill} ({len(plan)} finding(s), ordered by expected gain then effort)")
        print()
        print(render(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
