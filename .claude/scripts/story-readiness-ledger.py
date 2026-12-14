#!/usr/bin/env python3
"""Story readiness ledger: item history across readiness runs of one story.

/story-readiness is read-only except for this ledger and its receipt. The
report is prose; this ledger is its machine view: one entry per checklist item,
keyed by group|check, so a later run can say deterministically whether a gap is
new, recurring, reopened or resolved instead of trusting a hand-copied report.

Paths, one ledger per story:
    production/story-readiness/<story-stem>.json      ledger
    production/story-readiness/<story-stem>.receipt   reviewed-content receipt

Ledger schema (`first_seen`, `runs_open`, `transition` and `resolved_in` are
filled by `diff --write`):
{
  "story": "production/epics/core/combat/story-001-hitbox.md",
  "date": "2026-12-14",
  "verdict": "READY",
  "review_mode": "full",
  "workflow": "standard",
  "receipt_file": "production/story-readiness/story-001-hitbox.receipt",
  "items": [
    {"group": "Design Completeness", "check": "Requirement traced",
     "status": "pass", "evidence": "design/gdd/combat.md § Hitboxes",
     "fix": "", "first_seen": "2026-12-14", "runs_open": 0,
     "transition": "new"}
  ]
}

Item status: pass | fail | n/a | advisory. `pass` and `n/a` are closed;
`fail` and `advisory` stay open (an advisory gap never lowers READY, but it is
still a listed gap). Item identity is group|check, lowercased with runs of
whitespace collapsed, so re-wording the spacing does not create a new item.

Usage:
    python3 .claude/scripts/story-readiness-ledger.py diff production/story-readiness/story-001.json
    python3 .claude/scripts/story-readiness-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/story-readiness-ledger.py status
    python3 .claude/scripts/story-readiness-ledger.py status --story production/epics/core/story-001.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

PASS_STATUSES = {"pass", "n/a", "na"}
LEDGER_DIR = "production/story-readiness"


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def item_key(item: dict) -> str:
    return f"{normalize(item.get('group', ''))}|{normalize(item.get('check', ''))}"


def is_pass(status: object) -> bool:
    return str(status).lower() in PASS_STATUSES


def prepare(ledger: dict) -> dict:
    ledger.setdefault("story", "")
    ledger.setdefault("date", "")
    ledger.setdefault("verdict", "NOT ASSESSED")
    ledger.setdefault("review_mode", "")
    ledger.setdefault("workflow", "")
    ledger.setdefault("receipt_file", "")
    ledger.setdefault("items", [])
    for item in ledger["items"]:
        item.setdefault("group", "")
        item.setdefault("check", "")
        item.setdefault("status", "n/a")
        item.setdefault("evidence", "")
        item.setdefault("fix", "")
        item.setdefault("first_seen", ledger["date"])
        item.setdefault("runs_open", 0)
    return ledger


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"story-readiness-ledger: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"story-readiness-ledger: {path} is not a JSON object")
    return prepare(data)


def ledger_entries(directory: Path) -> list[tuple[Path, dict]]:
    entries: list[tuple[Path, dict]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"story-readiness-ledger: skipping unreadable {path}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"story-readiness-ledger: skipping non-object {path}", file=sys.stderr)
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


def summary_line(item: dict, was: str | None = None) -> str:
    label = str(item["transition"]).upper()
    name = f"{item.get('group', '')} · {item.get('check', '')}".strip(" ·")
    if item["transition"] == "resolved":
        detail = f"was {was}" if was else "resolved"
        if item.get("absent"):
            detail += ", absent this run"
        return f"{label} {name} ({detail})"
    return f"{label} {name} [{item.get('status', '')}] (open {item.get('runs_open', 0)} run(s))"


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    if previous_path is not None and not previous_path.is_file():
        raise SystemExit(f"story-readiness-ledger: previous ledger not found: {previous_path}")
    if previous_path is None:
        previous_path = latest(
            new_path.parent, story=new.get("story") or None, exclude=new_path.resolve()
        )
    previous = load(previous_path) if previous_path and previous_path.is_file() else None
    prev_map = {item_key(item): item for item in (previous or {}).get("items", [])}
    date = new.get("date", "")
    counts: dict[str, int] = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()

    for item in new["items"]:
        key = item_key(item)
        seen.add(key)
        prior = prev_map.get(key)
        status = str(item["status"]).lower()
        if prior is None:
            item["transition"] = "new"
            item["runs_open"] = 0 if is_pass(status) else 1
        else:
            item["first_seen"] = prior.get("first_seen", date)
            prior_status = str(prior.get("status", "")).lower()
            prior_runs = int(prior.get("runs_open", 0) or 0)
            if not is_pass(prior_status):
                prior_runs = max(prior_runs, 1)
            if is_pass(status):
                item["transition"] = "unchanged" if is_pass(prior_status) else "resolved"
                item["runs_open"] = 0
                if item["transition"] == "resolved":
                    item["resolved_in"] = date
            elif is_pass(prior_status):
                item["transition"] = "reopened"
                item["runs_open"] = prior_runs + 1
            else:
                item["transition"] = "recurring"
                item["runs_open"] = prior_runs + 1
        counts[item["transition"]] += 1
        if item["transition"] != "unchanged":
            summary.append(summary_line(item, was=str(prior.get("status", "")) if prior else None))

    for key, prior in prev_map.items():
        if key in seen or is_pass(prior.get("status", "")):
            continue
        entry = dict(prior)
        entry.update(
            status="n/a",
            transition="resolved",
            resolved_in=date,
            runs_open=0,
            absent=True,
        )
        new["items"].append(entry)
        counts["resolved"] += 1
        summary.append(summary_line(entry, was=str(prior.get("status", ""))))

    new["ledger"] = {
        "previous": norm_path(previous_path) if previous_path else None,
        "counts": {
            key: counts.get(key, 0)
            for key in ("new", "recurring", "reopened", "resolved", "unchanged")
        },
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "summary": summary}, indent=2))
    else:
        print(f"## Story readiness ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            " · ".join(
                f"{label} {counts.get(key, 0)}"
                for key, label in (
                    ("new", "NEW"),
                    ("recurring", "RECURRING"),
                    ("reopened", "REOPENED"),
                    ("resolved", "RESOLVED"),
                    ("unchanged", "UNCHANGED"),
                )
            )
        )
        for line in summary:
            print(f"- {line}")
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, story: str | None, as_json: bool) -> int:
    directory = root / LEDGER_DIR
    path = latest(directory, story=story)
    if path is None:
        scope = f" for {story}" if story else ""
        raise SystemExit(f"story-readiness-ledger: no ledger{scope} in {directory}")
    ledger = load(path)
    open_items = [
        item for item in ledger["items"] if not is_pass(item.get("status", ""))
    ]
    open_items.sort(
        key=lambda item: (
            -int(item.get("runs_open", 0) or 0),
            str(item.get("group", "")),
            str(item.get("check", "")),
        )
    )
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": norm_path(path),
                    "story": ledger.get("story"),
                    "verdict": ledger.get("verdict"),
                    "date": ledger.get("date"),
                    "open": open_items,
                },
                indent=2,
            )
        )
        return 0
    print(f"Ledger: {norm_path(path)}")
    print(f"Story: {ledger.get('story') or '-'}")
    print(f"Verdict: {ledger.get('verdict')} · {ledger.get('date')}")
    print(f"{len(open_items)} open item(s)")
    for item in open_items:
        print(
            f"- [{item.get('status', '')}] {item.get('group', '')} · "
            f"{item.get('check', '')} (open {item.get('runs_open', 0)} run(s))"
        )
        if item.get("fix"):
            print(f"  Fix: {item['fix']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Story readiness ledger operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify items against the previous run")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="open items of the latest ledger")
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
