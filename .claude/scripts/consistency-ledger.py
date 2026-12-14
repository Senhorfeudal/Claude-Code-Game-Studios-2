#!/usr/bin/env python3
"""Consistency ledger for /consistency-check.

Cross-GDD conflicts recur: a value fixed in one run comes back after a GDD is
rewritten, and a conflict that looks new may already be weeks old. This script
keeps that history. It classifies every conflict of a run against the stored
ledger (new / recurring / reopened / resolved) and carries `first_seen` and
`runs_open`, so `/consistency-check` can report a reopened blocking conflict
first instead of treating it as fresh.

Ledger: design/registry/consistency-ledger.json

Schema:
    {
      "date": "2026-12-14",
      "conflicts": [
        {
          "entity": "goblin",
          "kind": "value-mismatch",   # value-mismatch | missing-owner | duplicate |
                                     # stale-reference | other
          "gdds": ["design/gdd/combat.md", "design/gdd/economy.md"],
          "values": {"registry": 40, "combat.md": 55},
          "severity": "blocking",    # blocking | warning
          "status": "open",          # open | resolved | waived
          "resolution": "",
          "first_seen": "2026-12-01",
          "runs_open": 2
        }
      ]
    }

Identity is `entity|kind|sorted gdds`: the same entity flagged for the same
kind in the same GDDs is one conflict across runs, whatever its values say.
diff adds `transition` to each row:
- new        not in the previous ledger
- recurring  open in the previous ledger and still open
- reopened   resolved or waived in the previous ledger and open again
- resolved   open before and now resolved, waived or absent
- unchanged  already closed and still closed

Usage:
    python3 .claude/scripts/consistency-ledger.py diff design/registry/consistency-ledger.next.json
    python3 .claude/scripts/consistency-ledger.py diff run.json --previous old.json --json
    python3 .claude/scripts/consistency-ledger.py diff run.json --write
    python3 .claude/scripts/consistency-ledger.py status
    python3 .claude/scripts/consistency-ledger.py status --root . --json

Without --previous, NEW.json is compared against
design/registry/consistency-ledger.json (in NEW.json's directory when it lives
under design/registry, else in the current directory). --write enriches
NEW.json and stores the enriched ledger at design/registry/consistency-ledger.json.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

LEDGER = Path("design/registry/consistency-ledger.json")
KINDS = ("value-mismatch", "missing-owner", "duplicate", "stale-reference", "other")
SEVERITIES = ("blocking", "warning")
STATUSES = ("open", "resolved", "waived")
CLOSED = {"resolved", "waived"}
KIND_ALIASES = {
    "mismatch": "value-mismatch",
    "value": "value-mismatch",
    "missing": "missing-owner",
    "no-owner": "missing-owner",
    "dup": "duplicate",
    "stale": "stale-reference",
}
TRANSITION_ORDER = {"reopened": 0, "new": 1, "recurring": 2, "resolved": 3, "unchanged": 4}
TRANSITIONS = ("new", "recurring", "reopened", "resolved", "unchanged")


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_choice(value: object, allowed: tuple[str, ...], default: str) -> str:
    text = re.sub(r"[^a-z]+", "-", str(value or "").strip().lower()).strip("-")
    text = KIND_ALIASES.get(text, text)
    return text if text in allowed else default


def prepare(data: dict) -> dict:
    data["date"] = normalize(data.get("date"))
    for row in data["conflicts"]:
        row["entity"] = normalize(row.get("entity"))
        row["kind"] = normalize_choice(row.get("kind"), KINDS, "other")
        gdds = row.get("gdds", [])
        if isinstance(gdds, str):
            gdds = [gdds]
        row["gdds"] = sorted({normalize(gdd) for gdd in gdds if normalize(gdd)})
        values = row.get("values")
        row["values"] = values if isinstance(values, dict) else {}
        row["severity"] = normalize_choice(row.get("severity"), SEVERITIES, "warning")
        row["status"] = normalize_choice(row.get("status"), STATUSES, "open")
        row["resolution"] = normalize(row.get("resolution"))
        row["first_seen"] = normalize(row.get("first_seen")) or data["date"]
        try:
            row["runs_open"] = max(int(row.get("runs_open", 0)), 0)
        except (TypeError, ValueError):
            row["runs_open"] = 0
    return data


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"consistency-ledger: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"consistency-ledger: {path} is not a JSON object")
    conflicts = data.setdefault("conflicts", [])
    if not isinstance(conflicts, list):
        raise SystemExit(f"consistency-ledger: {path} conflicts must be a list")
    return prepare(data)


def row_key(row: dict) -> str:
    return "|".join([normalize(row.get("entity")).lower(), row["kind"], ",".join(row["gdds"])])


def is_open(row: dict) -> bool:
    return row.get("status") not in CLOSED


def ledger_for(new_path: Path) -> Path:
    """The stored ledger: beside NEW.json under design/registry, else in cwd."""
    parent = new_path.resolve().parent
    if parent.name == "registry" and parent.parent.name == "design":
        return parent / LEDGER.name
    return Path.cwd() / LEDGER


def severity_label(row: dict) -> str:
    return row["severity"].upper() if is_open(row) else row["status"].upper()


def summary_line(row: dict) -> str:
    gdds = ", ".join(row["gdds"]) or "no GDD"
    return (
        f"{severity_label(row):8} {row['transition'].upper():9} {row['entity']} "
        f"[{row['kind']}] {gdds} (open {row['runs_open']} run(s), "
        f"first seen {row['first_seen'] or '?'})"
    )


def display_key(row: dict) -> tuple:
    if is_open(row) and row["severity"] == "blocking":
        bucket = 0
    elif is_open(row):
        bucket = 1
    else:
        bucket = 2
    return (
        bucket,
        TRANSITION_ORDER.get(row["transition"], len(TRANSITION_ORDER)),
        row["entity"],
        row["kind"],
        ",".join(row["gdds"]),
    )


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    ledger = ledger_for(new_path)
    if previous_path is None and ledger.is_file() and ledger.resolve() != new_path.resolve():
        previous_path = ledger
    previous = load(previous_path) if previous_path and previous_path.is_file() else None
    prior_date = (previous or {}).get("date", "")
    prev_map = {row_key(row): row for row in (previous or {}).get("conflicts", [])}
    date = new.get("date", "")
    counts: dict[str, int] = defaultdict(int)
    lines: list[dict] = []
    seen: set[str] = set()

    for row in new["conflicts"]:
        key = row_key(row)
        seen.add(key)
        earlier = prev_map.get(key)
        open_now = is_open(row)
        if earlier is None:
            row["transition"] = "new"
            row["first_seen"] = row["first_seen"] or date
            row["runs_open"] = 1 if open_now else 0
        else:
            earlier_open = is_open(earlier)
            earlier_runs = int(earlier.get("runs_open") or 0)
            row["first_seen"] = earlier.get("first_seen") or prior_date or date
            if open_now and earlier_open:
                row["transition"] = "recurring"
                row["runs_open"] = max(earlier_runs, 1) + 1
            elif open_now:
                row["transition"] = "reopened"
                row["runs_open"] = 1
            else:
                row["transition"] = "resolved" if earlier_open else "unchanged"
                row["runs_open"] = 0
        counts[row["transition"]] += 1
        if row["transition"] != "unchanged":
            lines.append(row)

    for key, earlier in prev_map.items():
        if key in seen or not is_open(earlier):
            continue
        row = {field: value for field, value in earlier.items() if field != "transition"}
        row.update(
            status="resolved",
            transition="resolved",
            resolution=row.get("resolution") or f"not reported in the {date or 'latest'} run",
            runs_open=0,
        )
        new["conflicts"].append(row)
        counts["resolved"] += 1
        lines.append(row)

    counts_view = {key: counts.get(key, 0) for key in TRANSITIONS}
    blocking = sum(1 for row in new["conflicts"] if is_open(row) and row["severity"] == "blocking")
    warning = sum(1 for row in new["conflicts"] if is_open(row) and row["severity"] == "warning")
    ordered = sorted(lines, key=display_key)

    if write:
        payload = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
        targets = [new_path] if new_path.resolve() == ledger.resolve() else [new_path, ledger]
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload, encoding="utf-8")

    if as_json:
        print(
            json.dumps(
                {
                    "date": date,
                    "previous": str(previous_path) if previous_path else None,
                    "counts": counts_view,
                    "open": {"blocking": blocking, "warning": warning},
                    "summary": [summary_line(row) for row in ordered],
                    "conflicts": new["conflicts"],
                },
                indent=2,
            )
        )
    else:
        label = previous_path.name if previous_path else "none"
        print(f"## Consistency ledger diff vs {label}")
        print(f"Date: {date or '?'}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · "
            "RESOLVED {resolved} · UNCHANGED {unchanged}".format(**counts_view)
        )
        print(f"OPEN {blocking + warning} · BLOCKING {blocking} · WARNING {warning}")
        for row in ordered:
            print(f"- {summary_line(row)}")
        if write:
            for target in targets:
                verb = "Wrote" if target == ledger else "Enriched"
                print(f"{verb} {target}")
    return 0


def age_days(first_seen: str, reference: str) -> int | None:
    try:
        start = date.fromisoformat(first_seen)
        end = date.fromisoformat(reference)
    except ValueError:
        return None
    return max((end - start).days, 0)


def status(root: Path, as_json: bool) -> int:
    path = root / LEDGER
    if not path.is_file():
        raise SystemExit(f"consistency-ledger: no {LEDGER.as_posix()} found under {root}")
    ledger = load(path)
    reference = ledger.get("date") or date.today().isoformat()
    open_rows = [row for row in ledger["conflicts"] if is_open(row)]
    open_rows.sort(
        key=lambda row: (
            0 if row["severity"] == "blocking" else 1,
            -int(row["runs_open"]),
            row["entity"],
            row["kind"],
        )
    )
    for row in open_rows:
        row["age_days"] = age_days(row["first_seen"], reference)
    blocking = sum(1 for row in open_rows if row["severity"] == "blocking")
    warning = len(open_rows) - blocking

    if as_json:
        print(
            json.dumps(
                {"ledger": str(path), "date": reference, "open": open_rows,
                 "blocking": blocking, "warning": warning},
                indent=2,
            )
        )
    else:
        print(
            f"Ledger: {path}  ({len(open_rows)} open: {blocking} blocking, "
            f"{warning} warning)"
        )
        for row in open_rows:
            age = f", age {row['age_days']} day(s)" if row["age_days"] is not None else ""
            gdds = ", ".join(row["gdds"]) or "no GDD"
            print(
                f"- {severity_label(row)} {row['entity']} [{row['kind']}] {gdds} "
                f"({row['runs_open']} run(s) open, first seen {row['first_seen'] or '?'}{age})"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Consistency ledger for /consistency-check.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify a run against the stored ledger")
    diff_parser.add_argument("run")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="open conflicts of the stored ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.run).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
