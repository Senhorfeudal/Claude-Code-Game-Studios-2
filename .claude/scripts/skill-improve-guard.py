#!/usr/bin/env python3
"""Guard one /skill-improve iteration before it is kept.

/skill-improve writes a fix and re-tests. Before the iteration is kept, this
checker verifies that the edit is one that can be kept at all, and recommends
KEEP, REVERT or PENDING from the score.

Checks:
    scope      every --files entry resolves inside .claude/skills/<skill>/
               (an edit outside is an ERROR)
    mode       --mode matches the mode recorded in the ledger by `start`
               (an iteration that changes mode is invalid, ERROR; NOT
               ASSESSED when there is no ledger to compare with)
    structure  `bash .claude/scripts/skill-lint.sh <skill> --root .` reports
               no structural FAIL (a Check 1, 2, 3-FAIL or 4-FAIL row, or a
               NOT_READ row); the failing rows are shown. A lint that cannot
               run is an ERROR: unverified is not a pass.
    score      lower is better, since /skill-improve counts failures and
               warnings: KEEP when current < baseline, REVERT when higher,
               PENDING when equal. Any ERROR forces REVERT.

--files entries are comma-separated. A bare name (SKILL.md, references/x.md)
is resolved against .claude/skills/<skill>/ when that file exists there;
otherwise it is resolved against --root. Absolute paths are used as given.

Usage:
    python3 .claude/scripts/skill-improve-guard.py --skill tech-debt --mode static \\
        --baseline-score 3 --current-score 1 --files SKILL.md
    python3 .claude/scripts/skill-improve-guard.py --skill tech-debt --mode static \\
        --baseline-score 3 --current-score 1 --files SKILL.md,references/phase-3.md --json --strict

Exit codes: 0 no error, or errors without --strict; 1 errors with --strict;
2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SKILL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
LEDGER_DIR = "studio-tests/results"


def int_or(value: object, fallback: int = 0) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return fallback


def score_value(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError("a score cannot be negative")
    return value


def issue(severity: str, check: str, message: str, rows: list[str] | None = None) -> dict:
    entry = {"severity": severity, "check": check, "message": message}
    if rows:
        entry["rows"] = rows
    return entry


def parse_files(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def resolve_edit(root: Path, skill_dir: Path, name: str) -> Path:
    candidate = Path(name)
    if candidate.is_absolute():
        return candidate.resolve()
    from_root = (root / candidate).resolve()
    from_skill = (skill_dir / candidate).resolve()
    if from_root.exists():
        return from_root
    if from_skill.exists():
        return from_skill
    return from_root


def check_scope(root: Path, skill: str, files: list[str]) -> list[dict]:
    skill_dir = (root / ".claude/skills" / skill).resolve()
    issues = []
    for name in files:
        resolved = resolve_edit(root, skill_dir, name)
        if not resolved.is_relative_to(skill_dir):
            issues.append(
                issue("ERROR", "scope", f"{name} resolves to {resolved}, outside {skill_dir}")
            )
    return issues


def ledger_mode(root: Path, skill: str) -> tuple[str | None, str | None]:
    path = root / LEDGER_DIR / f"skill-improve-{skill}.json"
    if not path.is_file():
        return None, f"no ledger at {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return None, f"cannot read {path}: {error}"
    if not isinstance(data, dict) or not data.get("mode"):
        return None, f"{path} records no mode"
    return str(data["mode"]), None


def check_mode(root: Path, skill: str, mode: str) -> tuple[list[dict], str]:
    recorded, reason = ledger_mode(root, skill)
    if recorded is None:
        return [issue("NOT ASSESSED", "mode", reason or "no baseline mode")], "NOT ASSESSED"
    if recorded != mode:
        return [issue("ERROR", "mode", f"mode changed: baseline {recorded}, current {mode}")], "FAIL"
    return [], "PASS"


def lint_fails(kind: str, fields: dict[str, str]) -> bool:
    if kind == "check1":
        return (
            fields.get("frontmatter", "ok") != "ok"
            or fields.get("missing", "-") != "-"
            or fields.get("name", "match") != "match"
        )
    if kind == "check2":
        return int_or(fields.get("phases")) < 2 and int_or(fields.get("h2")) < 2
    if kind == "check3":
        return fields.get("verdicts", "-") == "-" and fields.get("assessment_words", "-") != "-"
    if kind == "check4":
        counts = sum(
            int_or(fields.get(key))
            for key in ("may_i_write", "before_writing", "approval", "ask_write_lines")
        )
        return counts == 0 and fields.get("write_tools", "-") != "-"
    return False


def structural_rows(output: str) -> list[str]:
    rows = []
    for line in output.splitlines():
        parts = line.split("\t")
        kind = parts[0]
        if kind == "NOT_READ":
            rows.append(line)
            continue
        if not re.fullmatch(r"check\d", kind):
            continue
        fields: dict[str, str] = {}
        for part in parts[2:]:
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key] = value
        if lint_fails(kind, fields):
            rows.append(line)
    return rows


def check_structure(root: Path, skill: str) -> list[dict]:
    script = root / ".claude/scripts/skill-lint.sh"
    if not script.is_file():
        return [issue("ERROR", "structure", f"no {script}: the skill cannot be linted")]
    try:
        result = subprocess.run(
            ["bash", str(script), skill, "--root", str(root)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return [issue("ERROR", "structure", f"skill-lint did not run: {error}")]
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        return [issue("ERROR", "structure", f"skill-lint failed: {detail}")]
    rows = structural_rows(result.stdout)
    if rows:
        return [issue("ERROR", "structure", f"{len(rows)} structural FAIL row(s)", rows)]
    return []


def recommend(baseline: int, current: int, has_errors: bool) -> tuple[str, str]:
    if current < baseline:
        score_call = "KEEP"
    elif current > baseline:
        score_call = "REVERT"
    else:
        score_call = "PENDING"
    if has_errors:
        return "REVERT", score_call
    return score_call, score_call


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Guard one /skill-improve iteration before it is kept.")
    parser.add_argument("--skill", required=True)
    parser.add_argument("--mode", required=True, help="mode the current score was measured in")
    parser.add_argument("--baseline-score", required=True, type=score_value)
    parser.add_argument("--current-score", required=True, type=score_value)
    parser.add_argument("--files", required=True, help="comma-separated files edited in this iteration")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    skill = args.skill
    if not SKILL_ID.match(skill) or ".." in skill:
        raise SystemExit(f"skill-improve-guard: '{skill}' is not a skill id")
    root = Path(args.root).resolve()
    files = parse_files(args.files)
    if not files:
        raise SystemExit("skill-improve-guard: --files names no file")

    scope_issues = check_scope(root, skill, files)
    mode_issues, mode_result = check_mode(root, skill, args.mode)
    structure_issues = check_structure(root, skill)
    issues = scope_issues + mode_issues + structure_issues
    errors = [entry for entry in issues if entry["severity"] == "ERROR"]
    recommendation, score_recommendation = recommend(
        args.baseline_score, args.current_score, bool(errors)
    )
    checks = {
        "scope": "FAIL" if scope_issues else "PASS",
        "mode": mode_result,
        "structure": "FAIL" if structure_issues else "PASS",
    }
    delta = args.current_score - args.baseline_score

    if args.json:
        print(
            json.dumps(
                {
                    "skill": skill,
                    "mode": args.mode,
                    "baseline_score": args.baseline_score,
                    "current_score": args.current_score,
                    "delta": delta,
                    "files": files,
                    "checks": checks,
                    "issues": issues,
                    "recommendation": recommendation,
                    "score_recommendation": score_recommendation,
                    "errors": len(errors),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"skill-improve-guard: {skill} ({args.mode}) "
            f"{args.baseline_score} → {args.current_score} (delta {delta:+d})"
        )
        print(f"SCOPE      {checks['scope']}")
        print(f"MODE       {checks['mode']}")
        print(f"STRUCTURE  {checks['structure']}")
        for entry in issues:
            print(f"{entry['severity']:12} {entry['check']}: {entry['message']}")
            for row in entry.get("rows", []):
                print(f"  {row}")
        note = ""
        if errors and score_recommendation != recommendation:
            note = f"; {len(errors)} error(s) override the score"
        print(
            f"RECOMMEND  {recommendation}  "
            f"(score {args.baseline_score} → {args.current_score}, delta {delta:+d}{note})"
        )
    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
