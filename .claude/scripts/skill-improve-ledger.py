#!/usr/bin/env python3
"""Resumable iteration ledger for /skill-improve.

/skill-improve runs test → fix → retest → keep or revert. Each pass is one
iteration, and a run that stops halfway (a pending decision, a re-test that
came back equal) can be resumed later. This script records that loop; it never
edits a skill file, it only writes the ledger.

Ledger: studio-tests/results/skill-improve-<skill>.json

    {
      "skill": "tech-debt",
      "mode": "static",
      "baseline": 3,
      "iterations": [
        {
          "n": 1,
          "date": "2026-12-14",
          "change": "Added a Next Steps section",
          "files": ["SKILL.md"],
          "score_before": 3,
          "score_after": 1,
          "decision": "kept",
          "reason": ""
        }
      ],
      "status": "in-progress"
    }

status: in-progress | done | abandoned. `start` sets in-progress and `record`
does not change it: done and abandoned are a workflow decision (edit the
status field when the loop ends) and `resume` stops on them.

Commands:
    start   --skill <id> --mode <mode> --score <n>
            Create the ledger. Refuses to overwrite an existing one.
    record  --skill <id> --change TEXT --files a,b --score-before <n>
            --score-after <n> [--decision kept|reverted|pending] [--reason TEXT]
            [--higher-is-better]
            Append one iteration. --decision defaults from the scores, lower is
            better: kept when score_after < score_before, reverted when
            higher, pending when equal. --higher-is-better flips that for a
            score where a higher number wins. --reason defaults to "".
    status  --skill <id> [--json]
            Counts, last score and any pending iteration.
    diff    --skill <id> [--json]
            Field-by-field difference between the last two iterations, plus a
            score gap when one iteration ended at a different score than the
            next one started from.
    resume  --skill <id>
            The next step from the pending iteration: its change, files and
            scores, and the record command to run after the re-test.

--root DIR is accepted by every command and defaults to ".".

Exit codes: 0 done, 1 no ledger / ledger exists / fewer than two iterations,
2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

SKILL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DECISIONS = ("kept", "reverted", "pending")
DIFF_FIELDS = ("date", "change", "files", "score_before", "score_after", "decision", "reason")


def ledger_path(root: Path, skill: str) -> Path:
    return root / "studio-tests/results" / f"skill-improve-{skill}.json"


def check_skill(skill: str) -> str:
    if not SKILL_ID.match(skill) or ".." in skill:
        raise SystemExit(f"skill-improve-ledger: '{skill}' is not a skill id")
    return skill


def score_value(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError("a score cannot be negative")
    return value


def parse_files(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def load(root: Path, skill: str) -> dict:
    path = ledger_path(root, check_skill(skill))
    if not path.is_file():
        raise SystemExit(f"skill-improve-ledger: no ledger for '{skill}' at {path} (run start first)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"skill-improve-ledger: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"skill-improve-ledger: {path} is not a JSON object")
    data.setdefault("iterations", [])
    return data


def save(root: Path, data: dict) -> Path:
    path = ledger_path(root, data["skill"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def default_decision(score_before: int, score_after: int, higher_is_better: bool = False) -> str:
    """Keep when the score improved, revert when it got worse, pending on equal.

    /skill-improve counts failures and warnings, so a lower score is the
    improvement (Phase 6); --higher-is-better flips that for a score where a
    higher number wins.
    """
    if score_after == score_before:
        return "pending"
    improved = score_after > score_before if higher_is_better else score_after < score_before
    return "kept" if improved else "reverted"


def start(root: Path, skill: str, mode: str, score: int) -> int:
    path = ledger_path(root, check_skill(skill))
    if path.exists():
        raise SystemExit(f"skill-improve-ledger: {path} already exists (use status or resume, or remove it)")
    data = {"skill": skill, "mode": mode, "baseline": score, "iterations": [], "status": "in-progress"}
    save(root, data)
    print(f"Started {path} ({skill}, mode {mode}, baseline {score})")
    return 0


def record(
    root: Path,
    skill: str,
    change: str,
    files: list[str],
    score_before: int,
    score_after: int,
    decision: str | None,
    reason: str,
    higher_is_better: bool = False,
) -> int:
    data = load(root, skill)
    if decision is None:
        decision = default_decision(score_before, score_after, higher_is_better)
    iteration = {
        "n": len(data["iterations"]) + 1,
        "date": date.today().isoformat(),
        "change": change,
        "files": files,
        "score_before": score_before,
        "score_after": score_after,
        "decision": decision,
        "reason": reason,
    }
    data["iterations"].append(iteration)
    save(root, data)
    print(
        f"Recorded iteration {iteration['n']} for {skill}: {decision} "
        f"({score_before} → {score_after})"
    )
    return 0


def pending_iteration(data: dict) -> dict | None:
    """The open iteration: the last one, when its decision is still pending.

    An older pending entry followed by a decided one is history, not an open
    item; resume would otherwise point at it forever.
    """
    iterations = data["iterations"]
    if iterations and iterations[-1].get("decision") == "pending":
        return iterations[-1]
    return None


def status(root: Path, skill: str, as_json: bool) -> int:
    data = load(root, skill)
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    iterations = data["iterations"]
    counts = {name: 0 for name in DECISIONS}
    for item in iterations:
        name = item.get("decision", "pending")
        counts[name] = counts.get(name, 0) + 1
    last = iterations[-1] if iterations else None
    score = last["score_after"] if last else data.get("baseline", "-")
    where = f"iteration {last['n']}" if last else "baseline"
    print(f"Skill:     {data['skill']}")
    print(f"Mode:      {data.get('mode', '-')}")
    print(f"Status:    {data.get('status', '-')}")
    print(f"Baseline:  {data.get('baseline', '-')}")
    print(f"Score:     {score} ({where})")
    print(
        f"Decisions: {counts['kept']} kept · {counts['reverted']} reverted · "
        f"{counts['pending']} pending"
    )
    pending = pending_iteration(data)
    if pending:
        print(f"Pending:   iteration {pending['n']} — {pending['change']}")
    return 0


def display(value: object) -> str:
    if isinstance(value, list):
        return ", ".join(str(part) for part in value) or "-"
    if value is None or value == "":
        return "-"
    return str(value)


def diff(root: Path, skill: str, as_json: bool) -> int:
    data = load(root, skill)
    iterations = data["iterations"]
    if len(iterations) < 2:
        raise SystemExit(
            f"skill-improve-ledger: '{skill}' has {len(iterations)} iteration(s); diff needs two"
        )
    before, after = iterations[-2], iterations[-1]
    changes = {
        field: {"before": before.get(field), "after": after.get(field)}
        for field in DIFF_FIELDS
        if before.get(field) != after.get(field)
    }
    gap = None
    if after.get("score_before") != before.get("score_after"):
        gap = {"before": before.get("score_after"), "after": after.get("score_before")}
    if as_json:
        print(
            json.dumps(
                {
                    "skill": data["skill"],
                    "from": before["n"],
                    "to": after["n"],
                    "changes": changes,
                    "score_gap": gap,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    print(f"Diff {data['skill']}: iteration {before['n']} → {after['n']}")
    if not changes:
        print("No field changed between the last two iterations.")
    for field, values in changes.items():
        print(f"- {field}: {display(values['before'])} → {display(values['after'])}")
    if gap:
        print(
            f"- score gap: iteration {before['n']} ended at {gap['before']} "
            f"but iteration {after['n']} started at {gap['after']}"
        )
    return 0


def resume(root: Path, skill: str) -> int:
    data = load(root, skill)
    iterations = data["iterations"]
    ledger_status = data.get("status", "in-progress")
    if ledger_status in ("done", "abandoned"):
        print(f"{data['skill']}: ledger is {ledger_status}; nothing to resume.")
        return 0
    pending = pending_iteration(data)
    if not pending:
        print(f"{data['skill']}: no pending iteration ({len(iterations)} recorded, status {ledger_status}).")
        if iterations:
            last = iterations[-1]
            print(
                f"Last: iteration {last['n']} {last['decision']} "
                f"({last['score_before']} → {last['score_after']})."
            )
        print("Next: record the next change, or set status done when the loop is finished.")
        return 0
    item = pending
    print(f"Resume {data['skill']}: iteration {item['n']} is pending ({item['date']}).")
    print(f"Change: {item['change']}")
    if item["files"]:
        print(f"Files:  {', '.join(item['files'])}")
    print(
        f"Score:  {item['score_before']} → {item['score_after']} "
        f"(default decision: {default_decision(item['score_before'], item['score_after'])})"
    )
    if item.get("reason"):
        print(f"Reason: {item['reason']}")
    files = ",".join(item["files"]) or "SKILL.md"
    print("Next: re-test the skill, then record the decision:")
    print(
        f"  python3 .claude/scripts/skill-improve-ledger.py record --skill {data['skill']} "
        f'--change "[what changed]" --files {files} --score-before {item["score_after"]} '
        "--score-after [new score] --decision kept|reverted"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumable iteration ledger for /skill-improve.")
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".", help="project root (default: .)")

    start_parser = sub.add_parser("start", parents=[common], help="begin a run")
    start_parser.add_argument("--skill", required=True)
    start_parser.add_argument("--mode", required=True)
    start_parser.add_argument("--score", required=True, type=score_value)

    record_parser = sub.add_parser("record", parents=[common], help="append an iteration")
    record_parser.add_argument("--skill", required=True)
    record_parser.add_argument("--change", required=True)
    record_parser.add_argument("--files", required=True)
    record_parser.add_argument("--score-before", required=True, type=score_value)
    record_parser.add_argument("--score-after", required=True, type=score_value)
    record_parser.add_argument("--decision", choices=DECISIONS)
    record_parser.add_argument("--reason", default="")
    record_parser.add_argument(
        "--higher-is-better",
        action="store_true",
        help="invert the default decision for a score where a higher number wins",
    )

    status_parser = sub.add_parser("status", parents=[common], help="show the ledger")
    status_parser.add_argument("--skill", required=True)
    status_parser.add_argument("--json", action="store_true")

    diff_parser = sub.add_parser("diff", parents=[common], help="what changed between the last two iterations")
    diff_parser.add_argument("--skill", required=True)
    diff_parser.add_argument("--json", action="store_true")

    resume_parser = sub.add_parser("resume", parents=[common], help="next step from the pending iteration")
    resume_parser.add_argument("--skill", required=True)

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "start":
        return start(root, args.skill, args.mode, args.score)
    if args.command == "record":
        return record(
            root,
            args.skill,
            args.change,
            parse_files(args.files),
            args.score_before,
            args.score_after,
            args.decision,
            args.reason,
            args.higher_is_better,
        )
    if args.command == "status":
        return status(root, args.skill, args.json)
    if args.command == "diff":
        return diff(root, args.skill, args.json)
    return resume(root, args.skill)


if __name__ == "__main__":
    sys.exit(main())
