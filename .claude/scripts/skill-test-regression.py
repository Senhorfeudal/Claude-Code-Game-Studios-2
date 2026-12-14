#!/usr/bin/env python3
"""Regression mode for /skill-test: diff a run against a stored baseline.

The deterministic inputs already exist: `skill-lint.sh` reports the facts the
static checks read, and spec/category/audit runs leave result files under
`studio-tests/results/`. This script re-runs the first and reads the latest of
the others, turns each into status rows, and compares those rows with the last
stored baseline so a regression is a list (NEW FAILURES, FIXED, UNCHANGED, score
delta), not a re-read of two reports.

Usage:
    python3 .claude/scripts/skill-test-regression.py --skill skill-test
    python3 .claude/scripts/skill-test-regression.py --skill gate-check --mode spec
    python3 .claude/scripts/skill-test-regression.py --skill gate-check --update-baseline
    python3 .claude/scripts/skill-test-regression.py --skill gate-check --json

Modes:
    static    runs `bash .claude/scripts/skill-lint.sh <skill> --root .` and
              derives one status per check from its TSV observations, using
              the thresholds /skill-test documents (`check1.fields` fails when a
              required field is missing, `check4.write_approval` fails with
              Write/Edit and no ask-before-write language, and so on). The
              linter itself emits observations, never verdicts; these rows
              exist only to diff runs.
    spec      reads the latest studio-tests/results/skill-test-spec-<skill>-*.md
    category  reads the latest studio-tests/results/skill-test-category-<skill>-*.md
    audit     reads the latest studio-tests/results/skill-test-audit-*.md

A stored result's `[PASS]`/`[FAIL]` rows, verdict table rows, `N/M` summary
headings, `Overall Verdict:` line and `Score:` line are parsed. Without a
`Score:` line the score is 100 × (PASS 1, WARN/PARTIAL ½, NOT ASSESSED and FAIL 0)
/ rows.

The baseline is JSON at `studio-tests/results/<skill>.json` unless --baseline
says otherwise. Only that file is ever written; the skill is never edited.

Exit codes: 0 no new failure (or nothing to compare), 1 new failures without
--update-baseline, 2 usage or input error.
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
SCORE_ROW = re.compile(r"\bscore\s*[:=]\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)


def abort(message: str) -> None:
    print(f"skill-test-regression: {message}", file=sys.stderr)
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


def score(items: dict[str, str]) -> float:
    if not items:
        return 0.0
    points = sum(STATUS_POINTS.get(status, 0.0) for status in items.values())
    return round(100.0 * points / len(items), 1)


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


def parse_result(text: str) -> tuple[dict[str, str], float | None]:
    """PASS/FAIL rows and a score out of a stored markdown result."""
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
    override = SCORE_ROW.search(text)
    return items, float(override.group(1)) if override else None


def latest_result(root: Path, skill: str, mode: str) -> Path | None:
    directory = root / "studio-tests/results"
    pattern = "skill-test-audit-*.md" if mode == "audit" else f"skill-test-{mode}-{skill}-*.md"
    candidates = sorted(directory.glob(pattern))
    return candidates[-1] if candidates else None


def result_pattern(skill: str, mode: str) -> str:
    if mode == "audit":
        return "studio-tests/results/skill-test-audit-*.md"
    return f"studio-tests/results/skill-test-{mode}-{skill}-*.md"


def collect(root: Path, skill: str, mode: str) -> dict | None:
    if mode == "static":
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
        if result.returncode != 0:
            abort(f"skill-lint failed: {result.stderr.strip() or f'exit {result.returncode}'}")
        return {
            "items": parse_lint(result.stdout),
            "score": None,
            "source": f"bash .claude/scripts/skill-lint.sh {skill} --root .",
        }
    path = latest_result(root, skill, mode)
    if path is None:
        return None
    items, override = parse_result(path.read_text(encoding="utf-8", errors="replace"))
    return {"items": items, "score": override, "source": f"studio-tests/results/{path.name}"}


def compare(before: dict[str, str], after: dict[str, str]) -> dict:
    new_failures: dict[str, dict] = {}
    fixed: dict[str, dict] = {}
    unchanged = 0
    for key in sorted(set(before) | set(after)):
        prior = before.get(key)
        current = after.get(key)
        was_failing = prior == "FAIL"
        is_failing = current == "FAIL"
        if is_failing and not was_failing:
            new_failures[key] = {"before": prior, "after": current}
        elif was_failing and not is_failing:
            fixed[key] = {"before": prior, "after": current}
        else:
            unchanged += 1
    return {"new_failures": new_failures, "fixed": fixed, "unchanged": unchanged}


def load_baseline(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        abort(f"baseline is not readable as JSON: {path} ({error})")
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        abort(f"baseline has no items map: {path}")
    return data


def write_baseline(path: Path, skill: str, mode: str, run: dict, current_score: float) -> None:
    payload = {
        "skill": skill,
        "mode": mode,
        "date": date.today().isoformat(),
        "source": run["source"],
        "score": current_score,
        "items": dict(sorted(run["items"].items())),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def header(skill: str, mode: str) -> str:
    return f"=== Skill Test Regression: /{skill} ({mode}) ==="


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regression mode for /skill-test.")
    parser.add_argument("--skill", required=True, help="skill id (folder name under .claude/skills/)")
    parser.add_argument(
        "--mode",
        choices=("static", "spec", "category", "audit"),
        default="static",
        help="which deterministic input to compare (default static)",
    )
    parser.add_argument("--baseline", help="baseline file (default studio-tests/results/<skill>.json)")
    parser.add_argument("--update-baseline", action="store_true", help="store this run as the new baseline")
    parser.add_argument("--json", action="store_true", help="print the comparison as JSON")
    parser.add_argument("--root", default=".", help="project root (default .)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if args.baseline:
        baseline_path = Path(args.baseline).resolve()
    else:
        baseline_path = root / "studio-tests/results" / f"{args.skill}.json"

    run = collect(root, args.skill, args.mode)
    if run is None:
        message = (
            f"no stored result for mode '{args.mode}' "
            f"({result_pattern(args.skill, args.mode)}): nothing to compare"
        )
        if args.json:
            print(
                json.dumps(
                    {
                        "skill": args.skill,
                        "mode": args.mode,
                        "baseline": str(baseline_path),
                        "status": "no-result",
                    },
                    indent=2,
                )
            )
        else:
            print(header(args.skill, args.mode))
            print(message)
        return 0

    current = run["items"]
    current_score = run["score"] if run["score"] is not None else score(current)
    baseline = load_baseline(baseline_path)

    if baseline is None:
        if args.update_baseline:
            write_baseline(baseline_path, args.skill, args.mode, run, current_score)
            status, message = "baseline-written", "first run: baseline written"
        else:
            status, message = "no-baseline", "no baseline: nothing to compare"
        if args.json:
            print(
                json.dumps(
                    {
                        "skill": args.skill,
                        "mode": args.mode,
                        "baseline": str(baseline_path),
                        "status": status,
                        "score": current_score,
                    },
                    indent=2,
                )
            )
        else:
            print(header(args.skill, args.mode))
            print(f"Baseline: {baseline_path} (none)")
            print(message)
        return 0

    before = baseline["items"]
    baseline_score = baseline.get("score")
    if not isinstance(baseline_score, (int, float)):
        baseline_score = score(before)
    baseline_score = round(float(baseline_score), 1)
    comparison = compare(before, current)
    delta = round(current_score - baseline_score, 1)

    if args.update_baseline:
        write_baseline(baseline_path, args.skill, args.mode, run, current_score)

    if args.json:
        print(
            json.dumps(
                {
                    "skill": args.skill,
                    "mode": args.mode,
                    "baseline": str(baseline_path),
                    "status": "baseline-updated" if args.update_baseline else "compared",
                    "new_failures": comparison["new_failures"],
                    "fixed": comparison["fixed"],
                    "unchanged": comparison["unchanged"],
                    "score": current_score,
                    "baseline_score": baseline_score,
                    "score_delta": delta,
                },
                indent=2,
            )
        )
    else:
        print(header(args.skill, args.mode))
        print(f"Baseline: {baseline_path} ({baseline.get('date', 'undated')})")
        if baseline.get("mode") and baseline["mode"] != args.mode:
            print(f"note: baseline was written for mode '{baseline['mode']}'")
        failures = sum(1 for status in current.values() if status == "FAIL")
        print(f"Current: {len(current)} items, {failures} failures")
        print()
        print(f"NEW FAILURES ({len(comparison['new_failures'])}):")
        for key, change in comparison["new_failures"].items():
            print(f"  {key}  {change['before'] or 'absent'} → {change['after']}")
        print(f"FIXED ({len(comparison['fixed'])}):")
        for key, change in comparison["fixed"].items():
            print(f"  {key}  {change['before']} → {change['after'] or 'removed'}")
        print(f"UNCHANGED: {comparison['unchanged']} items")
        print(f"SCORE: {baseline_score} → {current_score} ({delta:+.1f})")
        if args.update_baseline:
            print(f"baseline updated: {baseline_path}")

    if comparison["new_failures"] and not args.update_baseline:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
