#!/usr/bin/env python3
"""Review ledger for artifacts created from a spy scan.

Every artifact created from the scan - an applied proposal, a brief, a GDD
section, code - goes back to the spy, which compares it with what it researched
and returns a verdict, a reason and a question with Correct / Keep / Cancel.
This script records that loop and refuses to let it end in the dark: a
NOT APPROVED artifact with no outcome is open, and a corrective loop longer than
2 rounds is reported as such.

Usage:
    python3 .claude/scripts/spy-review.py record --scan design/external-scan.json \\
        --artifact design/game-brief.md --verdict NOT-APPROVED \\
        --reason "contradicts S2: the scan found the cap is 30" \\
        --findings "Features line 4 still says 20" --outcome corrected --round 1
    python3 .claude/scripts/spy-review.py status --scan design/external-scan.json
    python3 .claude/scripts/spy-review.py loop-check --scan design/external-scan.json --strict

The ledger lives in the scan JSON under `reviews`; the artifact is never edited.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

VERDICTS = ("APPROVED", "NOT APPROVED", "NOT ASSESSED")
OUTCOMES = ("approved", "corrected", "kept", "cancelled", "open")
MAX_ROUNDS = 2


def normalize(verdict: str) -> str:
    value = verdict.strip().upper().replace("_", " ").replace("-", " ")
    if value in ("NOT APPROVED", "REJECTED"):
        return "NOT APPROVED"
    if value in ("APPROVED", "APPROVE", "OK"):
        return "APPROVED"
    if value in ("NOT ASSESSED", "UNASSESSED"):
        return "NOT ASSESSED"
    raise SystemExit(f"spy-review: unknown verdict {verdict!r}; use APPROVED, NOT-APPROVED or NOT-ASSESSED")


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SystemExit(f"spy-review: cannot read scan {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SystemExit(f"spy-review: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"spy-review: {path} is not a JSON object")
    data.setdefault("reviews", [])
    return data


def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find(data: dict, artifact: str) -> dict | None:
    return next(
        (entry for entry in data["reviews"] if entry.get("artifact") == artifact),
        None,
    )


def record(args: argparse.Namespace) -> int:
    path = Path(args.scan)
    data = load(path)
    verdict = normalize(args.verdict)
    outcome = (args.outcome or "").strip().lower()
    if verdict == "APPROVED":
        if outcome not in ("", "approved"):
            raise SystemExit("spy-review: an APPROVED review has the outcome 'approved'")
        outcome = "approved"
    elif outcome in ("approved",):
        raise SystemExit("spy-review: 'approved' needs an APPROVED verdict")
    if not outcome:
        outcome = "open"
    if outcome not in OUTCOMES:
        raise SystemExit(f"spy-review: unknown outcome {outcome!r}; use one of {', '.join(OUTCOMES)}")
    if verdict == "NOT ASSESSED" and not args.reason:
        raise SystemExit("spy-review: NOT ASSESSED needs a reason naming what could not be read")

    entry = find(data, args.artifact)
    today = args.date or date.today().isoformat()
    history = {
        "date": today,
        "verdict": verdict,
        "reason": args.reason or "",
        "outcome": outcome,
        "round": args.round,
        "proposal": args.proposal,
    }
    if entry is None:
        entry = {"artifact": args.artifact, "first_seen": today, "history": []}
        data["reviews"].append(entry)
    entry.update(
        {
            "date": today,
            "verdict": verdict,
            "reason": args.reason or entry.get("reason", ""),
            "findings": list(args.findings or entry.get("findings", [])),
            "outcome": outcome,
            "round": args.round,
            "proposal": args.proposal or entry.get("proposal", ""),
            "rounds_open": args.round if outcome == "open" else 0,
        }
    )
    entry.setdefault("history", []).append(history)
    save(path, data)
    print(f"{args.artifact}: {verdict} -> {outcome} (round {args.round})")
    if outcome == "open":
        print("Open: send it back to the spy, then record corrected / kept / cancelled.")
    return 0


def status(args: argparse.Namespace) -> int:
    data = load(Path(args.scan))
    rows = data["reviews"]
    open_rows = [row for row in rows if row.get("outcome") == "open"]
    if args.json:
        print(json.dumps({"reviews": rows, "open": open_rows}, indent=2))
        return 0
    print("| Artifact | Verdict | Outcome | Round | Reason |")
    print("|---|---|---|---|---|")
    for row in rows:
        print(
            f"| {row.get('artifact')} | {row.get('verdict')} | {row.get('outcome')} | "
            f"{row.get('round', 1)} | {str(row.get('reason', ''))[:80]} |"
        )
    if not rows:
        print("(no reviews yet)")
    print(f"{len(open_rows)} open review(s)")
    return 0


def loop_check(args: argparse.Namespace) -> int:
    data = load(Path(args.scan))
    problems: list[str] = []
    for row in data["reviews"]:
        artifact = row.get("artifact", "?")
        if row.get("outcome") == "open":
            problems.append(f"{artifact}: NOT APPROVED with no outcome (corrected / kept / cancelled)")
        if int(row.get("round", 1)) > MAX_ROUNDS and row.get("outcome") == "open":
            problems.append(f"{artifact}: round {row.get('round')} exceeds {MAX_ROUNDS} - report it, do not loop")
        if row.get("verdict") == "APPROVED" and row.get("outcome") != "approved":
            problems.append(f"{artifact}: APPROVED but outcome is {row.get('outcome')}")
        if row.get("verdict") == "NOT ASSESSED" and not row.get("reason"):
            problems.append(f"{artifact}: NOT ASSESSED without a reason")
    if problems:
        print(f"LOOP: {len(problems)} problem(s)")
        for problem in problems:
            print(f"- {problem}")
        return 1 if args.strict else 0
    print(f"LOOP: closed ({len(data['reviews'])} review(s), every artifact has an outcome)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review loop ledger for artifacts created from a spy scan.")
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="record one review verdict")
    record_parser.add_argument("--scan", required=True)
    record_parser.add_argument("--artifact", required=True)
    record_parser.add_argument("--verdict", required=True)
    record_parser.add_argument("--reason", default="")
    record_parser.add_argument("--findings", action="append", default=[])
    record_parser.add_argument("--outcome", default="")
    record_parser.add_argument("--round", type=int, default=1)
    record_parser.add_argument("--proposal", default="", help="the proposal the artifact came from")
    record_parser.add_argument("--date", default="")

    status_parser = sub.add_parser("status", help="list reviews and open ones")
    status_parser.add_argument("--scan", required=True)
    status_parser.add_argument("--json", action="store_true")

    loop_parser = sub.add_parser("loop-check", help="refuse an unresolved review loop")
    loop_parser.add_argument("--scan", required=True)
    loop_parser.add_argument("--strict", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "record":
        return record(args)
    if args.command == "status":
        return status(args)
    return loop_check(args)


if __name__ == "__main__":
    sys.exit(main())
