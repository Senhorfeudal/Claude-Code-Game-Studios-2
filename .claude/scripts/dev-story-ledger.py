#!/usr/bin/env python3
"""Dev-story implementation ledger: story status history across /dev-story runs.

/dev-story implements one story and reports a closing block. This ledger is the
machine view of that report, kept per story at
production/dev-story/<story-stem>.json, so a story implemented again is
compared with its own past: a story that was Implemented and is now INCOMPLETE
or BLOCKED is reopened, one that was open and is now Implemented is resolved,
and one still open keeps counting the runs it stayed open.

Schema (one JSON object per story):
    story              story file path (the identity across runs)
    date               YYYY-MM-DD of this run
    tier               workflow tier: minimal | standard | full
    programmer_agent   agent that implemented the story
    engine_specialist  engine specialist that checked it, or ""
    status             Implemented | INCOMPLETE | BLOCKED
    files              [changed code and test files]
    test_evidence      test file path, or ""
    run_result         {kind: OBSERVED | NOT VERIFIED | N/A, text}
    same_seed          SAME | CHANGED, accepted | CHANGED, not accepted |
                       NOT ASSESSED | "" (not a grown game)
    own_calls          [{call, decision (kept|changed|pending), location}]
    blockers           [one line each]

diff enriches the ledger in place: the story status carries first_seen,
runs_open, transition and, when resolved, resolved_in. Implemented is the only
closed status: Implemented -> INCOMPLETE/BLOCKED is reopened, open ->
Implemented is resolved, open -> open is recurring. Files are diffed as
added/removed against the previous run. Own calls are new, kept, changed or
pending; a pending call is surfaced every run and its runs_open grows until it
is answered.

Usage:
    python3 .claude/scripts/dev-story-ledger.py diff production/dev-story/story-001.json
    python3 .claude/scripts/dev-story-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/dev-story-ledger.py status
    python3 .claude/scripts/dev-story-ledger.py status --story production/epics/core/story-001.md

Run diff before asking to write the ledger, and pass --write only after the
write approval: it rewrites the JSON with the enriched fields.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LEDGER_DIR = "production/dev-story"
IMPLEMENTED = "implemented"
STATUS_LABELS = {
    "implemented": "Implemented",
    "incomplete": "INCOMPLETE",
    "blocked": "BLOCKED",
}
STATUS_ORDER = {"blocked": 0, "incomplete": 1}
STATUS_KEYS = ("new", "recurring", "reopened", "resolved", "unchanged")
OWN_CALL_KEYS = ("new", "kept", "changed", "pending")
RUN_RESULT_KINDS = ("NOT VERIFIED", "OBSERVED", "N/A")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def is_implemented(status: object) -> bool:
    return normalize(status) == IMPLEMENTED


def status_label(value: object) -> str:
    text = str(value or "").strip()
    return STATUS_LABELS.get(text.lower(), text)


def own_call_key(call: dict) -> str:
    return normalize(call.get("call", ""))


def prepare_run_result(value: object) -> dict:
    if isinstance(value, dict):
        return {
            "kind": str(value.get("kind", "")).strip(),
            "text": str(value.get("text", "")).strip(),
        }
    text = str(value or "").strip()
    upper = text.upper()
    for kind in RUN_RESULT_KINDS:
        if upper.startswith(kind.upper()):
            return {"kind": kind, "text": text[len(kind):].lstrip(" —-:").strip()}
    return {"kind": "", "text": text}


def prepare(ledger: dict) -> dict:
    date = str(ledger.get("date", "") or "")
    ledger.setdefault("story", "")
    ledger.setdefault("date", "")
    ledger.setdefault("tier", "")
    ledger.setdefault("programmer_agent", "")
    ledger.setdefault("engine_specialist", "")
    ledger["status"] = status_label(ledger.get("status", ""))
    ledger.setdefault("files", [])
    ledger.setdefault("test_evidence", "")
    ledger["run_result"] = prepare_run_result(ledger.get("run_result"))
    ledger.setdefault("same_seed", "")
    if ledger["same_seed"] is None:
        ledger["same_seed"] = ""
    for call in ledger.setdefault("own_calls", []):
        call.setdefault("call", "")
        call.setdefault("decision", "pending")
        call.setdefault("location", "")
        call.setdefault("first_seen", date)
        call.setdefault("runs_open", 0)
    ledger.setdefault("blockers", [])
    ledger.setdefault("first_seen", date)
    ledger.setdefault("runs_open", 0)
    return ledger


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"dev-story-ledger: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"dev-story-ledger: {path} is not a JSON object")
    return prepare(data)


def ledger_entries(directory: Path) -> list[tuple[Path, dict]]:
    entries: list[tuple[Path, dict]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"dev-story-ledger: skipping unreadable {path}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"dev-story-ledger: skipping non-object {path}", file=sys.stderr)
            continue
        entries.append((path, prepare(data)))
    return entries


def matches_story(ledger: dict, story: str) -> bool:
    wanted = norm_path(story)
    recorded = norm_path(ledger.get("story", ""))
    if recorded == wanted:
        return True
    stem = Path(wanted).stem
    return bool(stem) and Path(recorded).stem == stem


def latest(directory: Path, story: str | None = None, exclude: Path | None = None) -> Path | None:
    """Newest ledger by date, then mtime, optionally for one story only."""
    entries = [
        (path, ledger)
        for path, ledger in ledger_entries(directory)
        if exclude is None or path.resolve() != exclude
    ]
    if story:
        entries = [(path, ledger) for path, ledger in entries if matches_story(ledger, story)]
    if not entries:
        return None
    best = max(
        entries,
        key=lambda entry: (
            str(entry[1].get("date", "")),
            entry[0].stat().st_mtime,
            entry[0].name,
        ),
    )
    return best[0]


def blocker_line(ledger: dict) -> str:
    blockers = [str(item).strip() for item in ledger.get("blockers", []) if str(item).strip()]
    return "; ".join(blockers) if blockers else "none recorded"


def unique(paths: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            result.append(path)
    return result


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    if previous_path is not None and not previous_path.is_file():
        raise SystemExit(f"dev-story-ledger: previous ledger not found: {previous_path}")
    if previous_path is None:
        previous_path = latest(
            new_path.parent, story=new.get("story") or None, exclude=new_path.resolve()
        )
    previous = load(previous_path) if previous_path and previous_path.is_file() else None
    date = new.get("date", "")
    counts: dict[str, defaultdict[str, int]] = {
        "status": defaultdict(int),
        "own_calls": defaultdict(int),
    }
    summary: list[str] = []

    status = normalize(new["status"])
    if previous is None:
        new["transition"] = "new"
        new["first_seen"] = new.get("first_seen") or date
        new["runs_open"] = 0 if status == IMPLEMENTED else 1
    else:
        new["first_seen"] = previous.get("first_seen") or date
        prior_status = normalize(previous.get("status", ""))
        prior_runs = int(previous.get("runs_open", 0) or 0)
        if prior_status != IMPLEMENTED:
            prior_runs = max(prior_runs, 1)
        if status == IMPLEMENTED:
            new["transition"] = "unchanged" if prior_status == IMPLEMENTED else "resolved"
            new["runs_open"] = 0
            if new["transition"] == "resolved":
                new["resolved_in"] = date
        elif prior_status == IMPLEMENTED:
            new["transition"] = "reopened"
            new["runs_open"] = prior_runs + 1
            new.pop("resolved_in", None)
        else:
            new["transition"] = "recurring"
            new["runs_open"] = prior_runs + 1
            new.pop("resolved_in", None)
    counts["status"][new["transition"]] += 1
    if new["transition"] != "unchanged":
        summary.append(
            f"{new['transition'].upper():9} [{new['status']}] {new.get('story', '')} "
            f"(open {new['runs_open']} run(s))"
            + ("" if is_implemented(new["status"]) else f" · Blocker: {blocker_line(new)}")
        )

    previous_files = [norm_path(item) for item in (previous or {}).get("files", [])]
    new_files = [norm_path(item) for item in new["files"]]
    previous_set, new_set = set(previous_files), set(new_files)
    added = unique([item for item in new_files if item not in previous_set])
    removed = unique([item for item in previous_files if item not in new_set])
    for item in added:
        summary.append(f"ADDED     file: {item}")
    for item in removed:
        summary.append(f"REMOVED   file: {item}")

    previous_calls = {own_call_key(item): item for item in (previous or {}).get("own_calls", [])}
    pending: list[str] = []
    for call in new["own_calls"]:
        prior = previous_calls.get(own_call_key(call))
        decision = normalize(call.get("decision", "pending"))
        if decision == "pending":
            call["transition"] = "pending"
            call["first_seen"] = (prior or {}).get("first_seen") or call.get("first_seen") or date
            prior_pending = normalize((prior or {}).get("decision", "")) == "pending"
            prior_runs = int((prior or {}).get("runs_open", 0) or 0)
            call["runs_open"] = (prior_runs if prior_pending else 0) + 1
            pending.append(call.get("call", ""))
            summary.append(
                f"PENDING   own call: {call.get('call', '')} at "
                f"{call.get('location') or '-'} (open {call['runs_open']} run(s))"
            )
        elif prior is None:
            call["transition"] = "new"
            call["first_seen"] = call.get("first_seen") or date
            call["runs_open"] = 0
            summary.append(
                f"NEW       own call: {call.get('call', '')} [{decision}] at "
                f"{call.get('location') or '-'}"
            )
        else:
            call["first_seen"] = prior.get("first_seen") or date
            call["runs_open"] = 0
            prior_decision = normalize(prior.get("decision", ""))
            call["transition"] = "changed" if decision != prior_decision else decision
            summary.append(
                f"{call['transition'].upper():9} own call: {call.get('call', '')} "
                f"[{decision}] at {call.get('location') or '-'}"
            )
        counts["own_calls"][call["transition"]] += 1

    new["ledger"] = {
        "previous": norm_path(previous_path) if previous_path else None,
        "counts": {
            "status": {key: counts["status"].get(key, 0) for key in STATUS_KEYS},
            "own_calls": {key: counts["own_calls"].get(key, 0) for key in OWN_CALL_KEYS},
        },
        "files": {"added": added, "removed": removed},
        "pending_own_calls": pending,
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "summary": summary}, indent=2))
        return 0

    print(f"## Dev-story ledger diff vs {previous_path.name if previous_path else 'none'}")
    print(f"STORY: {new.get('story') or '-'} · STATUS: {new.get('status') or '-'}")
    print(
        "STATUS: "
        + " · ".join(
            f"{key.upper()} {value}" for key, value in new["ledger"]["counts"]["status"].items()
        )
    )
    print(f"FILES: ADDED {len(added)} · REMOVED {len(removed)}")
    print(
        "OWN CALLS: "
        + " · ".join(
            f"{key.upper()} {value}" for key, value in new["ledger"]["counts"]["own_calls"].items()
        )
    )
    for line in summary:
        print(f"- {line}")
    if not summary:
        print("- no changes")
    if write:
        print(f"\nWrote {new_path}")
    return 0


def record(path: Path, ledger: dict) -> dict:
    return {
        "ledger": norm_path(path),
        "story": ledger.get("story", ""),
        "status": ledger.get("status", ""),
        "runs_open": int(ledger.get("runs_open", 0) or 0),
        "blockers": [str(item) for item in ledger.get("blockers", [])],
        "blocker_line": blocker_line(ledger),
        "run_result": ledger.get("run_result"),
        "same_seed": ledger.get("same_seed", ""),
    }


def status(root: Path, story: str | None, as_json: bool) -> int:
    directory = root / LEDGER_DIR
    entries = ledger_entries(directory)
    if story:
        selected = [(path, ledger) for path, ledger in entries if matches_story(ledger, story)]
        if not selected:
            raise SystemExit(f"dev-story-ledger: no ledger for {story} in {directory}")
        entries = [
            max(
                selected,
                key=lambda entry: (
                    str(entry[1].get("date", "")),
                    entry[0].stat().st_mtime,
                    entry[0].name,
                ),
            )
        ]
    rows = [record(path, ledger) for path, ledger in entries if not is_implemented(ledger.get("status"))]
    rows.sort(
        key=lambda row: (
            STATUS_ORDER.get(normalize(row["status"]), 9),
            -row["runs_open"],
            row["story"],
        )
    )
    if as_json:
        print(
            json.dumps(
                {
                    "ledger_dir": norm_path(directory),
                    "story": story or "",
                    "not_implemented": rows,
                },
                indent=2,
            )
        )
        return 0
    scope = f" for {story}" if story else ""
    print(f"Dev-story ledgers{scope}: {len(rows)} not Implemented")
    for row in rows:
        print(
            f"- [{row['status']}] {row['story'] or row['ledger']} "
            f"(open {row['runs_open']} run(s))"
        )
        print(f"  Blocker: {row['blocker_line']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dev-story implementation ledger operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify this run against the previous ledger")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="stories not Implemented")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--story")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger),
            Path(args.previous) if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root), args.story, args.json)


if __name__ == "__main__":
    sys.exit(main())
