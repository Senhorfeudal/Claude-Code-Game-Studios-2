#!/usr/bin/env python3
"""Next-step ledger: what /next-step already recommended, run by run.

/next-step is stateless between invocations, so a user who keeps getting the
same recommendation has no record of it. This script keeps one JSON ledger at
production/session-state/next-step-ledger.json and appends one run per
recommendation, so the next invocation can tell what was already suggested and
whether the user is stuck.

Schema (one JSON object):
    runs[]:
        date          YYYY-MM-DD of the run
        stage         project stage label at the time (e.g. Production)
        workflow      minimal | standard | full
        step          catalog step id the action belongs to (e.g. implement)
        action        the recommended action or command
        crew[]        agent ids chosen for the action, owner first
        blocked       yes | no
        gate_warning  the gate line shown to the user, or ""

Commands:
    record --json-file RUN.json [--root .]
        Append one run. RUN.json holds one run object; missing fields get their
        defaults, a missing date becomes today, and an unknown blocked value is
        rejected instead of guessed. --json-file resolves from the current
        directory; --root locates the ledger.
    diff [--root .] [--json]
        Compare the last two runs: stage, action, crew and blocked changes. A
        newly blocked run is reported first; other blocked transitions last.
    status [--root .] [--json]
        The latest stage and action, plus how many runs in a row recommended the
        same action (a signal the user is stuck).

Exit codes: 0 success. A missing or malformed ledger exits 1 with a message.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

LEDGER = Path("production/session-state/next-step-ledger.json")


def text(value: object) -> str:
    """Collapse whitespace; None and empty values become an empty string."""
    return re.sub(r"\s+", " ", "" if value is None else str(value)).strip()


def normalize_blocked(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    blocked = text(value).lower()
    if blocked in ("yes", "true", "blocked"):
        return "yes"
    if blocked in ("", "no", "false", "none", "unblocked"):
        return "no"
    raise SystemExit(f"next-step-ledger: blocked must be yes or no, got {value!r}")


def normalize_crew(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        raise SystemExit(
            f"next-step-ledger: crew must be a list, got {type(value).__name__}"
        )
    return [agent for item in value if (agent := text(item))]


def prepare_run(run: object) -> dict:
    if not isinstance(run, dict):
        raise SystemExit("next-step-ledger: a run must be a JSON object")
    return {
        "date": text(run.get("date")),
        "stage": text(run.get("stage")),
        "workflow": text(run.get("workflow")),
        "step": text(run.get("step")),
        "action": text(run.get("action")),
        "crew": normalize_crew(run.get("crew")),
        "blocked": normalize_blocked(run.get("blocked", "no")),
        "gate_warning": text(run.get("gate_warning")),
    }


def ledger_path(root: Path) -> Path:
    return root / LEDGER


def load_runs(path: Path, required: bool = True) -> list[dict]:
    if not path.is_file():
        if required:
            raise SystemExit(f"next-step-ledger: no {LEDGER} found")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"next-step-ledger: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("runs", []), list):
        raise SystemExit(f"next-step-ledger: {path} must hold a 'runs' list")
    return [prepare_run(run) for run in data.get("runs", [])]


def save_runs(path: Path, runs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"runs": runs}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def record(root: Path, json_file: Path) -> int:
    if not json_file.is_file():
        raise SystemExit(f"next-step-ledger: no run file at {json_file}")
    try:
        data = json.loads(json_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(
            f"next-step-ledger: {json_file} is not valid JSON: {error}"
        ) from error
    run = prepare_run(data)
    if not run["date"]:
        run["date"] = date.today().isoformat()
    path = ledger_path(root)
    runs = load_runs(path, required=False)
    runs.append(run)
    save_runs(path, runs)
    print(f"Recorded run {len(runs)}: {run['stage'] or '-'} · {run['action'] or '-'}")
    print(f"Ledger: {path}")
    return 0


def field_change(previous: dict, latest: dict, key: str) -> dict:
    before, after = previous.get(key, ""), latest.get(key, "")
    return {"from": before, "to": after, "changed": before != after}


def crew_change(previous: dict, latest: dict) -> dict:
    before, after = previous.get("crew", []), latest.get("crew", [])
    added = [agent for agent in after if agent not in before]
    removed = [agent for agent in before if agent not in after]
    owner = None
    if before and after and before[0] != after[0]:
        owner = {"from": before[0], "to": after[0]}
    return {
        "owner": owner,
        "added": added,
        "removed": removed,
        "changed": bool(owner or added or removed),
    }


def blocked_change(previous: dict, latest: dict) -> dict:
    before, after = previous.get("blocked", "no"), latest.get("blocked", "no")
    if before == after:
        transition = "still-blocked" if after == "yes" else "unchanged"
    elif after == "yes":
        transition = "newly-blocked"
    else:
        transition = "unblocked"
    return {"from": before, "to": after, "transition": transition}


def arrow(before: str, after: str) -> str:
    before, after = before or "-", after or "-"
    return f"{before} → {after}" if before != after else f"{before} (unchanged)"


def crew_text(change: dict) -> str:
    parts: list[str] = []
    if change["owner"]:
        parts.append(f"owner {change['owner']['from']} → {change['owner']['to']}")
    if change["added"]:
        parts.append("+" + ", +".join(change["added"]))
    if change["removed"]:
        parts.append("-" + ", -".join(change["removed"]))
    return "; ".join(parts) if parts else "unchanged"


def blocked_text(change: dict) -> str:
    transition = change["transition"]
    if transition == "newly-blocked":
        return f"Blocked: newly blocked ({change['from']} → {change['to']})"
    if transition == "unblocked":
        return f"Blocked: unblocked ({change['from']} → {change['to']})"
    if transition == "still-blocked":
        return "Blocked: still blocked"
    return "Blocked: no"


def diff(root: Path, as_json: bool) -> int:
    path = ledger_path(root)
    runs = load_runs(path)
    if len(runs) < 2:
        if as_json:
            print(
                json.dumps(
                    {"ledger": str(path), "runs": len(runs), "changes": None},
                    indent=2,
                )
            )
        else:
            print(f"Ledger: {path} ({len(runs)} run(s))")
            print("Nothing to diff yet: two runs are needed.")
        return 0
    previous, latest = runs[-2], runs[-1]
    changes = {
        "stage": field_change(previous, latest, "stage"),
        "action": field_change(previous, latest, "action"),
        "crew": crew_change(previous, latest),
        "blocked": blocked_change(previous, latest),
    }
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": str(path),
                    "runs": len(runs),
                    "previous": previous,
                    "latest": latest,
                    "changes": changes,
                },
                indent=2,
            )
        )
        return 0
    print(f"## Next-step diff vs {previous['date'] or 'previous run'}")
    blocked_line = blocked_text(changes["blocked"])
    if changes["blocked"]["transition"] == "newly-blocked":
        print(blocked_line)
    print(f"Stage:   {arrow(changes['stage']['from'], changes['stage']['to'])}")
    print(f"Action:  {arrow(changes['action']['from'], changes['action']['to'])}")
    print(f"Crew:    {crew_text(changes['crew'])}")
    if changes["blocked"]["transition"] != "newly-blocked":
        print(blocked_line)
    return 0


def same_action_streak(runs: list[dict]) -> int:
    action = runs[-1].get("action", "")
    if not action:
        return 0
    streak = 0
    for run in reversed(runs):
        if run.get("action", "") != action:
            break
        streak += 1
    return streak


def status(root: Path, as_json: bool) -> int:
    path = ledger_path(root)
    runs = load_runs(path)
    if not runs:
        raise SystemExit(f"next-step-ledger: no runs recorded in {path}")
    latest = runs[-1]
    streak = same_action_streak(runs)
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": str(path),
                    "runs": len(runs),
                    "latest": latest,
                    "same_action_streak": streak,
                },
                indent=2,
            )
        )
        return 0
    print(f"Ledger: {path} ({len(runs)} run(s))")
    print(
        f"Latest: {latest['date'] or '-'} · Stage: {latest['stage'] or '-'} · "
        f"Workflow: {latest['workflow'] or '-'}"
    )
    print(f"Action: {latest['action'] or '-'}")
    print(f"Blocked: {latest['blocked']}")
    if latest["gate_warning"]:
        print(f"Gate warning: {latest['gate_warning']}")
    if streak:
        print(f"Same action {streak} run(s) in a row.")
        if streak >= 2:
            print("The user may be stuck: ask what changed before recommending it again.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Next-step ledger operations for /next-step."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="append one run from a JSON file")
    record_parser.add_argument("--json-file", required=True, help="JSON file holding one run")
    record_parser.add_argument("--root", default=".", help="project root")

    diff_parser = sub.add_parser("diff", help="compare the last two runs")
    diff_parser.add_argument("--root", default=".", help="project root")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="latest run and the same-action streak")
    status_parser.add_argument("--root", default=".", help="project root")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "record":
        return record(root, Path(args.json_file).resolve())
    if args.command == "diff":
        return diff(root, args.json)
    return status(root, args.json)


if __name__ == "__main__":
    sys.exit(main())
