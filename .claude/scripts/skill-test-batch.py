#!/usr/bin/env python3
"""Consolidated batch report for /skill-test.

Runs one deterministic input per skill and writes the per-skill rows, counts
and the 10 worst skills (most failed checks) to
`studio-tests/results/skill-test-batch-YYYY-MM-DD.md` and `.json`.

Usage:
    python3 .claude/scripts/skill-test-batch.py --mode static --all
    python3 .claude/scripts/skill-test-batch.py --skills gate-check design-review
    python3 .claude/scripts/skill-test-batch.py --mode spec --all --compare
    python3 .claude/scripts/skill-test-batch.py --mode static --all --json

Modes:
    static    runs `bash .claude/scripts/skill-lint.sh <skill> --root .` per
              skill and derives one status per check from the TSV observations,
              with the thresholds /skill-test documents (the linter emits
              observations, never verdicts).
    spec, category, audit
              reads the latest
              `studio-tests/results/skill-test-<mode>-<skill>-*.md` per skill.
              No stored result is reported MISSING, never skipped. Audit has a
              single project-wide report in this repo, not a per-skill file, so
              audit rows stay MISSING until one is written.

--compare loads the newest existing batch JSON in --out before writing this
run and prints regressions first, then improvements.

Exit codes: 0 clean, 1 regressions with --compare, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

CHECKS = tuple(f"check{index}" for index in range(1, 8))
STATUS_POINTS = {"PASS": 1.0, "WARN": 0.5, "UNKNOWN": 0.0, "FAIL": 0.0}
PASS_WORDS = {"PASS", "COMPLIANT", "OK"}
WARN_WORDS = {"PARTIAL", "WARN", "WARNINGS", "CONCERNS"}
UNKNOWN_WORDS = {"NOT ASSESSED"}
FAIL_WORDS = {"FAIL", "NON-COMPLIANT"}
STATUS_PATTERN = (
    "PASS|FAIL|PARTIAL|WARN|WARNINGS|NOT ASSESSED|COMPLIANT|NON-COMPLIANT|CONCERNS"
)
TAG_ROW = re.compile(
    rf"^\s*(?:[-*]\s*)?\[({STATUS_PATTERN})\]\s*(.+?)\s*$", re.IGNORECASE
)
TABLE_ROW = re.compile(
    rf"^\s*\|\s*(.+?)\s*\|\s*({STATUS_PATTERN})\b[^|]*\|", re.IGNORECASE
)
SUMMARY_ROW = re.compile(
    rf"^#+\s*(.+?):\s*\d+\s*/\s*\d+\s+({STATUS_PATTERN})\b", re.IGNORECASE
)
VERDICT_ROW = re.compile(
    rf"^#+\s*(Overall Verdict|Verdict):\s*({STATUS_PATTERN})\b", re.IGNORECASE
)


def abort(message: str) -> None:
    print(f"skill-test-batch: {message}", file=sys.stderr)
    raise SystemExit(2)


def number(value: str | None) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def normalize(word: str) -> str:
    value = re.sub(r"\s+", " ", word).strip().upper()
    if value in FAIL_WORDS:
        return "FAIL"
    if value in UNKNOWN_WORDS:
        return "UNKNOWN"
    if value in WARN_WORDS:
        return "WARN"
    if value in PASS_WORDS:
        return "PASS"
    return "UNKNOWN"


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def skill_names(root: Path) -> list[str]:
    return sorted(path.parent.name for path in (root / ".claude/skills").glob("*/SKILL.md"))


def lint_check(check: str, fields: dict[str, str]) -> dict[str, str]:
    """One status per check, from the linter's fields and /skill-test's thresholds."""
    if check == "check1":
        return {
            "check1.frontmatter": "PASS" if fields.get("frontmatter") == "ok" else "FAIL",
            "check1.fields": "PASS" if fields.get("missing", "-") == "-" else "FAIL",
            "check1.name": "PASS" if fields.get("name") == "match" else "FAIL",
        }
    if check == "check2":
        return {"check2.phases": "PASS" if number(fields.get("phases")) >= 2 else "FAIL"}
    if check == "check3":
        if fields.get("verdicts", "-") != "-":
            return {"check3.verdicts": "PASS"}
        assessment = fields.get("assessment_words", "-") != "-"
        return {"check3.verdicts": "FAIL" if assessment else "WARN"}
    if check == "check4":
        asks = sum(
            number(fields.get(key))
            for key in ("may_i_write", "before_writing", "approval", "ask_write_lines")
        )
        writes = fields.get("write_tools", "-") != "-"
        if writes and asks == 0:
            status = "FAIL"
        elif asks == 0:
            status = "WARN"
        else:
            status = "PASS"
        return {"check4.write_approval": status}
    if check == "check5":
        total = sum(number(part) for part in fields.get("next_phrases", "0/0").split("/"))
        return {"check5.handoff": "PASS" if total > 0 else "WARN"}
    if check == "check6":
        forked = fields.get("context_fork") == "yes"
        return {"check6.fork_phases": "WARN" if forked and number(fields.get("phases")) < 5 else "PASS"}
    return {"check7.argument_hint": "WARN" if fields.get("hint") in ("empty", "absent") else "PASS"}


def parse_lint(text: str) -> dict[str, str]:
    items: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if not parts:
            continue
        if parts[0] == "NOT_READ":
            items["skill.read"] = "FAIL"
            continue
        if parts[0] not in CHECKS:
            continue
        fields = {}
        for part in parts[2:]:
            key, _, value = part.partition("=")
            fields[key] = value
        items.update(lint_check(parts[0], fields))
    return items


def parse_result(text: str) -> dict[str, str]:
    items: dict[str, str] = {}
    for line in text.splitlines():
        match = TAG_ROW.match(line)
        if match:
            items[clean(match.group(2))] = normalize(match.group(1))
            continue
        match = TABLE_ROW.match(line)
        if match and clean(match.group(1)).lower() not in ("case", "name", "row"):
            items[clean(match.group(1))] = normalize(match.group(2))
            continue
        match = SUMMARY_ROW.match(line)
        if match:
            items[clean(match.group(1))] = normalize(match.group(2))
            continue
        match = VERDICT_ROW.match(line)
        if match:
            items[clean(match.group(1))] = normalize(match.group(2))
    return items


def latest_result(root: Path, skill: str, mode: str) -> Path | None:
    pattern = f"skill-test-{mode}-{skill}-*.md"
    candidates = sorted((root / "studio-tests/results").glob(pattern))
    return candidates[-1] if candidates else None


def lint_skill(root: Path, skill: str) -> dict:
    script = root / ".claude/scripts/skill-lint.sh"
    if not script.is_file():
        abort(f"no {script}")
    result = subprocess.run(
        ["bash", str(script), skill, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    source = f"bash .claude/scripts/skill-lint.sh {skill} --root ."
    if result.returncode != 0:
        error = result.stderr.strip() or f"exit {result.returncode}"
        return {"items": {"skill.lint": "FAIL"}, "source": source, "error": error, "missing": False}
    return {"items": parse_lint(result.stdout), "source": source, "error": None, "missing": False}


def stored_skill(root: Path, skill: str, mode: str) -> dict:
    path = latest_result(root, skill, mode)
    if path is None:
        return {
            "items": {},
            "source": f"studio-tests/results/skill-test-{mode}-{skill}-*.md",
            "error": None,
            "missing": True,
        }
    return {
        "items": parse_result(path.read_text(encoding="utf-8", errors="replace")),
        "source": f"studio-tests/results/{path.name}",
        "error": None,
        "missing": False,
    }


def build_row(root: Path, skill: str, mode: str) -> dict:
    run = lint_skill(root, skill) if mode == "static" else stored_skill(root, skill, mode)
    items = run["items"]
    failed_checks = sorted(key for key, status in items.items() if status == "FAIL")
    if run["missing"]:
        result = "MISSING"
    elif failed_checks or run["error"]:
        result = "FAIL"
    else:
        result = "PASS"
    return {
        "skill": skill,
        "result": result,
        "failed": len(failed_checks),
        "warned": sum(1 for status in items.values() if status in ("WARN", "UNKNOWN")),
        "failed_checks": failed_checks,
        "checks": items,
        "source": run["source"],
        "error": run["error"],
    }


def build_report(root: Path, mode: str, skills: list[str]) -> dict:
    rows = [build_row(root, skill, mode) for skill in skills]
    counts = {
        "total": len(rows),
        "pass": sum(1 for row in rows if row["result"] == "PASS"),
        "fail": sum(1 for row in rows if row["result"] == "FAIL"),
        "missing": sum(1 for row in rows if row["result"] == "MISSING"),
    }
    worst = sorted(
        (row for row in rows if row["failed"]),
        key=lambda row: (-row["failed"], row["skill"]),
    )[:10]
    return {
        "mode": mode,
        "date": date.today().isoformat(),
        "skills": rows,
        "counts": counts,
        "worst": [
            {"skill": row["skill"], "failed": row["failed"], "failed_checks": row["failed_checks"]}
            for row in worst
        ],
    }


def markdown(report: dict) -> str:
    lines = [
        f"# Skill Test Batch: {report['mode']}",
        "",
        f"Date: {report['date']}",
        f"Mode: {report['mode']}",
        f"Skills: {report['counts']['total']}",
        "",
        "| Skill | Result | Failed | Warnings |",
        "|---|---|---|---|",
    ]
    for row in report["skills"]:
        lines.append(f"| {row['skill']} | {row['result']} | {row['failed']} | {row['warned']} |")
    counts = report["counts"]
    lines += [
        "",
        f"Counts: {counts['pass']} PASS, {counts['fail']} FAIL, {counts['missing']} MISSING",
        "",
        "## 10 worst (most failed checks)",
        "",
    ]
    if report["worst"]:
        lines += ["| Skill | Failed checks |", "|---|---|"]
        for row in report["worst"]:
            lines.append(f"| {row['skill']} | {', '.join(row['failed_checks'])} ({row['failed']}) |")
    else:
        lines.append("(none)")
    errors = [row for row in report["skills"] if row.get("error")]
    if errors:
        lines += ["", "## Errors", ""]
        for row in errors:
            lines.append(f"- {row['skill']}: {row['error']}")
    return "\n".join(lines) + "\n"


def previous_report(out: Path) -> Path | None:
    candidates = sorted(out.glob("skill-test-batch-*.json"))
    return candidates[-1] if candidates else None


def compare(previous: dict, report: dict) -> dict:
    prior = {row["skill"]: row for row in previous.get("skills", [])}
    current = {row["skill"]: row for row in report["skills"]}
    regressions: list[dict] = []
    improvements: list[dict] = []
    for skill in sorted(set(prior) | set(current)):
        before = prior.get(skill)
        after = current.get(skill)
        if after is None:
            continue
        if before is None:
            if after["failed"]:
                regressions.append(
                    {"skill": skill, "check": "(new skill)", "before": None, "after": f"{after['failed']} failed"}
                )
            continue
        checks_before = before.get("checks", {})
        checks_after = after.get("checks", {})
        new = [key for key in checks_after if checks_after[key] == "FAIL" and checks_before.get(key) != "FAIL"]
        fixed = [key for key in checks_before if checks_before[key] == "FAIL" and checks_after.get(key) != "FAIL"]
        for key in new:
            regressions.append(
                {"skill": skill, "check": key, "before": checks_before.get(key), "after": "FAIL"}
            )
        for key in fixed:
            improvements.append(
                {"skill": skill, "check": key, "before": "FAIL", "after": checks_after.get(key)}
            )
        if after["result"] == "MISSING" and before["result"] != "MISSING":
            regressions.append(
                {"skill": skill, "check": "(result)", "before": before["result"], "after": "MISSING"}
            )
        elif before["result"] == "MISSING" and after["result"] != "MISSING":
            improvements.append(
                {"skill": skill, "check": "(result)", "before": "MISSING", "after": after["result"]}
            )
        if after["failed"] > before["failed"] and not new:
            regressions.append(
                {"skill": skill, "check": "(failed count)", "before": str(before["failed"]), "after": str(after["failed"])}
            )
        elif after["failed"] < before["failed"] and not fixed:
            improvements.append(
                {"skill": skill, "check": "(failed count)", "before": str(before["failed"]), "after": str(after["failed"])}
            )
    return {
        "previous": previous.get("date"),
        "regressions": regressions,
        "improvements": improvements,
        "failed_before": sum(row.get("failed", 0) for row in prior.values()),
        "failed_after": sum(row.get("failed", 0) for row in current.values()),
    }


def print_comparison(comparison: dict, name: str) -> None:
    print()
    print(f"=== Batch comparison vs {name} ===")
    print(f"REGRESSIONS ({len(comparison['regressions'])}):")
    for change in comparison["regressions"]:
        print(f"  {change['skill']}  {change['check']}  {change['before'] or 'absent'} → {change['after']}")
    print(f"IMPROVEMENTS ({len(comparison['improvements'])}):")
    for change in comparison["improvements"]:
        print(f"  {change['skill']}  {change['check']}  {change['before']} → {change['after']}")
    delta = comparison["failed_after"] - comparison["failed_before"]
    print(f"FAILED CHECKS: {comparison['failed_before']} → {comparison['failed_after']} ({delta:+d})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Consolidated batch report for /skill-test.")
    parser.add_argument(
        "--mode",
        choices=("static", "spec", "category", "audit"),
        default="static",
        help="which deterministic input to run per skill (default static)",
    )
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--skills", nargs="+", metavar="ID", help="skill ids (folder names under .claude/skills/)")
    scope.add_argument("--all", action="store_true", help="every skill in .claude/skills/")
    parser.add_argument("--out", default="studio-tests/results", help="report directory (default studio-tests/results)")
    parser.add_argument("--compare", action="store_true", help="diff against the previous batch report")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--root", default=".", help="project root (default .)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out

    if args.all:
        skills = skill_names(root)
        if not skills:
            abort(f"no skills under {root / '.claude/skills'}")
    else:
        skills = list(dict.fromkeys(args.skills))
        missing = [skill for skill in skills if not (root / ".claude/skills" / skill / "SKILL.md").is_file()]
        if missing:
            abort(f"no skill folder for: {', '.join(missing)}")

    previous_path = previous_report(out) if args.compare else None
    previous = None
    if previous_path is not None:
        try:
            previous = json.loads(previous_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            abort(f"previous batch report is not readable as JSON: {previous_path} ({error})")
        if not isinstance(previous, dict) or not isinstance(previous.get("skills"), list):
            abort(f"previous batch report has no skills list: {previous_path}")

    report = build_report(root, args.mode, skills)

    out.mkdir(parents=True, exist_ok=True)
    stem = f"skill-test-batch-{report['date']}"
    md_path = out / f"{stem}.md"
    json_path = out / f"{stem}.json"
    md_path.write_text(markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    comparison = compare(previous, report) if previous is not None else None
    if args.json:
        data = dict(report)
        if comparison is not None:
            data["comparison"] = comparison
        print(json.dumps(data, indent=2))
    else:
        counts = report["counts"]
        print(f"=== Skill Test Batch: {args.mode} ===")
        print(
            f"{counts['total']} skills: {counts['pass']} PASS, "
            f"{counts['fail']} FAIL, {counts['missing']} MISSING"
        )
        if report["worst"]:
            worst = report["worst"][0]
            print(f"worst: {worst['skill']} ({worst['failed']} failed)")
        print(f"Wrote {md_path}")
        print(f"Wrote {json_path}")
        if args.compare:
            if comparison is None:
                print("no previous batch report: nothing to compare")
            else:
                print_comparison(comparison, previous_path.name if previous_path else "previous")

    if comparison is not None and comparison["regressions"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
