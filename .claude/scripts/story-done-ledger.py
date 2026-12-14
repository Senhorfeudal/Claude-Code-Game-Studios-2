#!/usr/bin/env python3
"""Story completion ledger: criterion history across /story-done runs.

/story-done closes one story and reports a verdict. This ledger is the machine
view of that report, kept per story at production/story-done/<story-stem>.json,
so a reopened story is compared against its own past: a criterion that failed
before and passes now is resolved, one that passed and fails again is reopened,
and an own call the person never answered stays visible as pending instead of
quietly disappearing.

Schema (one JSON object per story):
    story           story file path
    date            YYYY-MM-DD of this run
    verdict         COMPLETE | COMPLETE WITH NOTES | NOT ASSESSED | BLOCKED
    review_mode     full | lean | solo
    workflow_tier   minimal | standard | full
    reviewed_by     lead-programmer | /code-review (...) | self, no independent review
    criteria        [{id, text, status (pass|fail|deferred|untested), covered_by}]
    deviations      [{severity (blocking|advisory|out-of-scope), description, reference}]
    own_calls       [{call, decision (kept|changed|pending), location}]
    receipt_file    readiness receipt read in Phase 2, or ""

diff enriches the items in place with first_seen, runs_open, transition and, for
items no longer listed, resolved_in. Identities across runs: a criterion's id
(its text when there is no id), a deviation's description, an own call's call
text. pass is the only closed criterion status: fail/untested/deferred -> pass is
resolved, pass -> any open status is reopened, open -> open is recurring.
Pending own calls are listed as pending every run, and one that was pending in
the previous ledger and is no longer listed is flagged unanswered rather than
dropped.

Usage:
    python3 .claude/scripts/story-done-ledger.py diff production/story-done/story-001.json
    python3 .claude/scripts/story-done-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/story-done-ledger.py status
    python3 .claude/scripts/story-done-ledger.py status --story production/epics/core/story-001.md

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

LEDGER_DIR = "production/story-done"
CRITERION_CLOSED = {"pass"}
CRITERION_ORDER = {"fail": 0, "untested": 1, "deferred": 2}
SEVERITY_ORDER = {"blocking": 0, "advisory": 1, "out-of-scope": 2}
COUNT_KEYS = {
    "criteria": ("new", "recurring", "reopened", "resolved"),
    "deviations": ("new", "recurring", "resolved"),
    "own_calls": ("pending", "reopened", "recurring", "answered", "unanswered"),
}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def criterion_key(criterion: dict) -> str:
    """Identity across runs: the id when the story gives one, else the text."""
    return normalize(criterion.get("id", "")) or normalize(criterion.get("text", ""))


def deviation_key(deviation: dict) -> str:
    return normalize(deviation.get("description", ""))


def own_call_key(call: dict) -> str:
    return normalize(call.get("call", ""))


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"story-done-ledger: {path} is not a JSON object")
    return data


def prepare(ledger: dict) -> dict:
    date = ledger.get("date", "")
    ledger.setdefault("story", "")
    ledger.setdefault("verdict", "")
    ledger.setdefault("review_mode", "")
    ledger.setdefault("workflow_tier", "")
    ledger.setdefault("reviewed_by", "")
    ledger.setdefault("receipt_file", "")
    for criterion in ledger.setdefault("criteria", []):
        criterion.setdefault("text", "")
        criterion.setdefault("status", "untested")
        criterion.setdefault("covered_by", "")
        criterion.setdefault("first_seen", date)
        criterion.setdefault("runs_open", 0)
    for deviation in ledger.setdefault("deviations", []):
        deviation.setdefault("severity", "advisory")
        deviation.setdefault("description", "")
        deviation.setdefault("reference", "")
        deviation.setdefault("first_seen", date)
        deviation.setdefault("runs_open", 0)
    for call in ledger.setdefault("own_calls", []):
        call.setdefault("call", "")
        call.setdefault("decision", "pending")
        call.setdefault("location", "")
        call.setdefault("first_seen", date)
        call.setdefault("runs_open", 0)
    return ledger


def latest(root: Path, exclude: Path | None = None) -> Path | None:
    candidates = sorted(
        (
            path
            for path in (root / LEDGER_DIR).glob("*.json")
            if exclude is None or path.resolve() != exclude
        ),
        key=lambda path: (path.stat().st_mtime, path.name),
    )
    return candidates[-1] if candidates else None


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        try:
            root = new_path.resolve().parents[2]
        except IndexError:
            root = Path(".")
        previous_path = latest(root, exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    date = new.get("date", "")
    counts: dict[str, defaultdict[str, int]] = {
        "criteria": defaultdict(int),
        "deviations": defaultdict(int),
        "own_calls": defaultdict(int),
    }
    summary: list[str] = []

    prev_criteria = {criterion_key(item): item for item in (previous or {}).get("criteria", [])}
    seen: set[str] = set()
    for index, criterion in enumerate(new["criteria"], 1):
        key = criterion_key(criterion)
        seen.add(key)
        prior = prev_criteria.get(key)
        status = normalize(criterion.get("status", "untested"))
        label = criterion.get("id") or f"AC-{index}"
        if prior is None:
            criterion["transition"] = "new"
            criterion["first_seen"] = criterion.get("first_seen") or date
            criterion["runs_open"] = 0 if status in CRITERION_CLOSED else 1
        else:
            criterion["first_seen"] = prior.get("first_seen") or date
            prior_status = normalize(prior.get("status", "untested"))
            prior_runs = int(prior.get("runs_open", 0))
            if prior_status not in CRITERION_CLOSED:
                prior_runs = max(prior_runs, 1)
            if status in CRITERION_CLOSED:
                criterion["transition"] = (
                    "resolved" if prior_status not in CRITERION_CLOSED else "unchanged"
                )
                criterion["runs_open"] = 0
            elif prior_status in CRITERION_CLOSED:
                criterion["transition"] = "reopened"
                criterion["runs_open"] = prior_runs + 1
            else:
                criterion["transition"] = "recurring"
                criterion["runs_open"] = prior_runs + 1
        counts["criteria"][criterion["transition"]] += 1
        if criterion["transition"] != "unchanged":
            summary.append(
                f"{criterion['transition'].upper():9} {label} [{status}] "
                f"{criterion.get('text', '')[:70]} (open {criterion['runs_open']} run(s))"
            )

    for key, prior in prev_criteria.items():
        if key in seen or normalize(prior.get("status", "")) in CRITERION_CLOSED:
            continue
        entry = dict(prior)
        entry.update(status="pass", transition="resolved", resolved_in=date, runs_open=0)
        new["criteria"].append(entry)
        counts["criteria"]["resolved"] += 1
        summary.append(
            f"RESOLVED  {entry.get('id') or entry.get('text', '')} (no longer listed)"
        )

    prev_deviations = {deviation_key(item): item for item in (previous or {}).get("deviations", [])}
    seen.clear()
    for deviation in new["deviations"]:
        key = deviation_key(deviation)
        seen.add(key)
        prior = prev_deviations.get(key)
        if prior is None:
            deviation["transition"] = "new"
            deviation["first_seen"] = deviation.get("first_seen") or date
            deviation["runs_open"] = 1
        else:
            deviation["first_seen"] = prior.get("first_seen") or date
            deviation["runs_open"] = max(int(prior.get("runs_open", 0)), 1) + 1
            deviation["transition"] = "recurring"
        counts["deviations"][deviation["transition"]] += 1
        summary.append(
            f"{deviation['transition'].upper():9} [{deviation.get('severity', 'advisory')}] "
            f"{deviation.get('description', '')[:70]} (open {deviation['runs_open']} run(s))"
        )

    for key, prior in prev_deviations.items():
        if key in seen or prior.get("resolved_in"):
            continue
        entry = dict(prior)
        entry.update(transition="resolved", resolved_in=date, runs_open=0)
        new["deviations"].append(entry)
        counts["deviations"]["resolved"] += 1
        summary.append(
            f"RESOLVED  [{entry.get('severity', 'advisory')}] "
            f"{entry.get('description', '')[:70]}"
        )

    prev_calls = {own_call_key(item): item for item in (previous or {}).get("own_calls", [])}
    seen.clear()
    pending: list[str] = []
    for call in new["own_calls"]:
        key = own_call_key(call)
        seen.add(key)
        prior = prev_calls.get(key)
        decision = normalize(call.get("decision", "pending"))
        if prior is None:
            call["transition"] = "new"
            call["first_seen"] = call.get("first_seen") or date
            call["runs_open"] = 1 if decision == "pending" else 0
        else:
            call["first_seen"] = prior.get("first_seen") or date
            prior_decision = normalize(prior.get("decision", "pending"))
            prior_runs = int(prior.get("runs_open", 0))
            if decision == "pending":
                call["runs_open"] = max(prior_runs, 0) + 1
                call["transition"] = (
                    "recurring" if prior_decision == "pending" else "reopened"
                )
            else:
                call["runs_open"] = 0
                call["transition"] = (
                    "answered" if prior_decision == "pending" else "unchanged"
                )
        counts["own_calls"][call["transition"]] += 1
        if decision == "pending":
            pending.append(call.get("call", ""))
            summary.append(
                f"PENDING   own call: {call.get('call', '')[:70]} "
                f"at {call.get('location') or '-'} (open {call['runs_open']} run(s))"
            )
        elif call["transition"] != "unchanged":
            summary.append(
                f"{call['transition'].upper():9} own call: {call.get('call', '')[:70]}"
            )

    for key, prior in prev_calls.items():
        if key in seen or normalize(prior.get("decision", "")) != "pending":
            continue
        entry = dict(prior)
        entry["transition"] = "unanswered"
        entry["runs_open"] = max(int(entry.get("runs_open", 0)), 1)
        new["own_calls"].append(entry)
        pending.append(entry.get("call", ""))
        counts["own_calls"]["unanswered"] += 1
        summary.append(
            f"UNANSWERED own call: {entry.get('call', '')[:70]} (still pending)"
        )

    counts["own_calls"]["pending"] = len(pending) - counts["own_calls"]["unanswered"]
    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {
            group: {key: counts[group].get(key, 0) for key in COUNT_KEYS[group]}
            for group in COUNT_KEYS
        },
        "pending_own_calls": pending,
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "summary": summary}, indent=2))
        return 0

    print(f"## Story ledger diff vs {previous_path.name if previous_path else 'none'}")
    print(f"STORY: {new.get('story') or '-'} · VERDICT: {new.get('verdict') or '-'}")
    for group, label in (
        ("criteria", "CRITERIA"),
        ("deviations", "DEVIATIONS"),
        ("own_calls", "OWN CALLS"),
    ):
        values = new["ledger"]["counts"][group]
        print(f"{label}: " + " · ".join(f"{key.upper()} {value}" for key, value in values.items()))
    for line in summary:
        print(f"- {line}")
    if not summary:
        print("- no changes")
    if write:
        print(f"\nWrote {new_path}")
    return 0


def resolve_ledger(root: Path, story: str | None) -> Path:
    directory = root / LEDGER_DIR
    if story:
        path = Path(story)
        if path.suffix == ".json":
            return path if path.is_absolute() else root / path
        return directory / f"{path.stem}.json"
    candidates = sorted(
        directory.glob("*.json"),
        key=lambda path: (path.stat().st_mtime, path.name),
    )
    if not candidates:
        raise SystemExit(f"story-done-ledger: no {LEDGER_DIR}/*.json found")
    return candidates[-1]


def status(root: Path, story: str | None, as_json: bool) -> int:
    path = resolve_ledger(root, story)
    if not path.is_file():
        raise SystemExit(f"story-done-ledger: no ledger at {path}")
    ledger = prepare(load(path))
    open_criteria = [
        item
        for item in ledger["criteria"]
        if normalize(item.get("status", "")) not in CRITERION_CLOSED and not item.get("resolved_in")
    ]
    open_criteria.sort(
        key=lambda item: (
            CRITERION_ORDER.get(normalize(item.get("status", "")), 9),
            -int(item.get("runs_open", 0)),
            str(item.get("id", "")),
        )
    )
    open_deviations = [
        item for item in ledger["deviations"] if not item.get("resolved_in")
    ]
    open_deviations.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(normalize(item.get("severity", "")), 9),
            -int(item.get("runs_open", 0)),
        )
    )
    open_calls = [
        item
        for item in ledger["own_calls"]
        if normalize(item.get("decision", "")) == "pending" and not item.get("resolved_in")
    ]
    open_calls.sort(key=lambda item: -int(item.get("runs_open", 0)))

    if as_json:
        print(
            json.dumps(
                {
                    "ledger": str(path),
                    "story": ledger.get("story", ""),
                    "verdict": ledger.get("verdict", ""),
                    "open": {
                        "criteria": open_criteria,
                        "deviations": open_deviations,
                        "own_calls": open_calls,
                    },
                },
                indent=2,
            )
        )
        return 0

    total = len(open_criteria) + len(open_deviations) + len(open_calls)
    print(f"Ledger: {path}  ({ledger.get('verdict') or 'no verdict'}, {total} open)")
    for item in open_criteria:
        print(
            f"- Criterion {item.get('id') or '?'} [{item.get('status')}] "
            f"{item.get('text', '')[:80]} (open {item.get('runs_open', 0)} run(s), "
            f"covered by {item.get('covered_by') or '-'})"
        )
    for item in open_deviations:
        print(
            f"- Deviation [{item.get('severity')}] {item.get('description', '')[:80]} "
            f"(open {item.get('runs_open', 0)} run(s), ref {item.get('reference') or '-'})"
        )
    for item in open_calls:
        print(
            f"- Own call [pending] {item.get('call', '')[:80]} at "
            f"{item.get('location') or '-'} (open {item.get('runs_open', 0)} run(s))"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Story completion ledger operations for /story-done."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify items against the previous ledger")
    diff_parser.add_argument("ledger", help="new ledger JSON")
    diff_parser.add_argument("--previous", help="previous ledger (default: latest)")
    diff_parser.add_argument("--write", action="store_true", help="rewrite the enriched JSON")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="open items of the latest ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--story", help="story file or ledger JSON")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root).resolve(), args.story, args.json)


if __name__ == "__main__":
    sys.exit(main())
