#!/usr/bin/env python3
"""Change impact ledger for /propagate-design-change.

When a GDD changes, the ADRs written against it may go stale. Each propagation
run records the GDD, the date and every affected ADR with its classification.
This script keeps that history honest: it classifies each ADR against the
previous scan of the same GDD (new / recurring / reopened / resolved, with
aging) and lists what is still unresolved.

Ledger: docs/architecture/change-impact-ledger.json

Schema:
    {
      "scans": [
        {
          "gdd": "design/gdd/combat-system.md",
          "date": "2026-12-14",
          "adrs": [
            {
              "adr": "ADR-0003",
              "title": "Hitbox model",
              "status": "needs-review",      # still-valid | needs-review | likely-superseded
              "action": "update",           # keep | update | supersede | skip
              "resolved": "no",             # yes | no
              "first_seen": "2026-12-01",
              "scans_open": 2
            }
          ]
        }
      ]
    }

Identity is `gdd|adr`: only scans of the same GDD are compared. An ADR is open
while its status is needs-review or likely-superseded and resolved is not yes.
diff adds `transition`, `first_seen`, `scans_open` (and `resolved_in` for rows
resolved by absence); status reads them back.

Usage:
    python3 .claude/scripts/change-impact-ledger.py diff NEW.json
    python3 .claude/scripts/change-impact-ledger.py diff NEW.json --previous docs/architecture/change-impact-ledger.json
    python3 .claude/scripts/change-impact-ledger.py diff NEW.json --write
    python3 .claude/scripts/change-impact-ledger.py status
    python3 .claude/scripts/change-impact-ledger.py status --root . --json

NEW.json is either one scan ({"gdd", "date", "adrs"}) or the ledger itself
({"scans": [...]}). With the ledger, its last scan is the new one and the
earlier scans are the history. `--write` stores the enriched scan: back into
the ledger for a ledger input, merged into docs/architecture/change-impact-ledger.json
for a single scan.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LEDGER = Path("docs/architecture/change-impact-ledger.json")
OPEN_STATUSES = {"needs-review", "likely-superseded"}
STATUS_ALIASES = {
    "valid": "still-valid",
    "review": "needs-review",
    "superseded": "likely-superseded",
}
ACTION_BY_STATUS = {
    "still-valid": "keep",
    "needs-review": "update",
    "likely-superseded": "supersede",
}
TRANSITION_ORDER = {
    "reopened": 0,
    "new": 1,
    "recurring": 2,
    "resolved": 3,
    "unchanged": 4,
}


def normalize_status(value: object) -> str:
    text = re.sub(r"[^a-z]+", "-", str(value).strip().lower()).strip("-")
    text = STATUS_ALIASES.get(text, text)
    return text if text in OPEN_STATUSES | {"still-valid"} else "needs-review"


def normalize_resolved(value: object) -> str:
    return "yes" if str(value).strip().lower() in {"yes", "true", "y", "1"} else "no"


def normalize_action(value: object, status: str) -> str:
    text = str(value or "").strip().lower()
    if text in {"keep", "update", "supersede", "skip"}:
        return text
    return ACTION_BY_STATUS.get(status, "update")


def prepare(scan: dict) -> dict:
    scan["gdd"] = str(scan.get("gdd", "")).strip()
    scan["date"] = str(scan.get("date", "")).strip()
    scan.setdefault("adrs", [])
    for row in scan["adrs"]:
        row["adr"] = str(row.get("adr", "")).strip()
        row["title"] = str(row.get("title", "")).strip()
        row["status"] = normalize_status(row.get("status", ""))
        row["resolved"] = normalize_resolved(row.get("resolved", "no"))
        row["action"] = normalize_action(row.get("action"), row["status"])
    return scan


def load(path: Path) -> tuple[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"change-impact-ledger: {path} is not a JSON object")
    if isinstance(data.get("scans"), list):
        return "ledger", data
    return "scan", data


def row_key(gdd: str, row: dict) -> str:
    return f"{gdd}|{str(row.get('adr', '')).strip().upper()}"


def is_open(row: dict) -> bool:
    return str(row.get("status", "")) in OPEN_STATUSES and row.get("resolved") != "yes"


def history(previous: Path | None, ledger_input: dict | None) -> list[dict]:
    if previous is not None:
        kind, data = load(previous)
        scans = data["scans"] if kind == "ledger" else [data]
    elif ledger_input is not None:
        scans = ledger_input["scans"][:-1]
    elif LEDGER.is_file():
        kind, data = load(LEDGER)
        scans = data["scans"] if kind == "ledger" else [data]
    else:
        scans = []
    return [prepare(scan) for scan in scans]


def prior_map(scans: list[dict], gdd: str) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for scan in scans:
        if scan["gdd"] != gdd:
            continue
        for row in scan["adrs"]:
            found[row_key(gdd, row)] = {**row, "_scan_date": scan["date"]}
    return found


def summary_line(row: dict) -> str:
    title = f" {row['title']}" if row.get("title") else ""
    return (
        f"{row['transition'].upper():9} {row['adr']} [{row['status']}]{title} "
        f"(open {row['scans_open']} scan(s))"
    )


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    kind, data = load(new_path)
    if kind == "ledger":
        if not data["scans"]:
            raise SystemExit(f"change-impact-ledger: {new_path} has no scans")
        new_scan = prepare(data["scans"][-1])
        target = new_path
    else:
        new_scan = prepare(data)
        target = LEDGER
    prior = prior_map(history(previous_path, data if kind == "ledger" else None), new_scan["gdd"])
    date = new_scan["date"]
    counts: dict[str, int] = defaultdict(int)
    lines: list[tuple[int, str]] = []
    seen: set[str] = set()

    for row in new_scan["adrs"]:
        key = row_key(new_scan["gdd"], row)
        seen.add(key)
        earlier = prior.get(key)
        open_now = is_open(row)
        if earlier is None:
            row["transition"] = "new"
            row["first_seen"] = str(row.get("first_seen") or date)
            row["scans_open"] = 1 if open_now else 0
        else:
            earlier_open = is_open(earlier)
            earlier_scans = int(earlier.get("scans_open") or 0)
            row["first_seen"] = str(earlier.get("first_seen") or earlier.get("_scan_date") or date)
            if open_now:
                if earlier_open:
                    row["transition"] = "recurring"
                    row["scans_open"] = max(earlier_scans, 1) + 1
                else:
                    row["transition"] = "reopened"
                    row["scans_open"] = 1
            else:
                row["transition"] = "resolved" if earlier_open else "unchanged"
                row["scans_open"] = 0
        counts[row["transition"]] += 1
        if row["transition"] != "unchanged":
            lines.append((TRANSITION_ORDER[row["transition"]], summary_line(row)))

    for key, earlier in prior.items():
        if key in seen or not is_open(earlier):
            continue
        row = {field: value for field, value in earlier.items() if not field.startswith("_")}
        row.update(transition="resolved", resolved="yes", resolved_in=date, scans_open=0)
        new_scan["adrs"].append(row)
        counts["resolved"] += 1
        lines.append((TRANSITION_ORDER["resolved"], summary_line(row)))

    counts_view = {
        key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved", "unchanged")
    }
    lines.sort(key=lambda item: (item[0], item[1]))
    if write:
        if kind == "ledger":
            target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            stored = {"scans": []}
            if target.is_file():
                stored_kind, stored_data = load(target)
                stored = stored_data if stored_kind == "ledger" else {"scans": [stored_data]}
            stored["scans"] = [
                scan
                for scan in stored["scans"]
                if (scan.get("gdd"), scan.get("date")) != (new_scan["gdd"], date)
            ]
            stored["scans"].append(new_scan)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(stored, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"counts": counts_view, "summary": [line for _, line in lines], "scan": new_scan}, indent=2))
    else:
        label = previous_path.name if previous_path else ("earlier scans" if kind == "ledger" else "none")
        print(f"## Change impact ledger diff vs {label}")
        print(f"GDD: {new_scan['gdd']} · scan date {date}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **counts_view
            )
        )
        for _, line in lines:
            print(f"- {line}")
        if write:
            print(f"Wrote {target}")
    return 0


def status(root: Path, as_json: bool) -> int:
    path = root / LEDGER
    if not path.is_file():
        raise SystemExit(f"change-impact-ledger: no {LEDGER.as_posix()} found")
    kind, data = load(path)
    scans = data["scans"] if kind == "ledger" else [data]
    latest: dict[str, dict] = {}
    for scan in scans:
        scan = prepare(scan)
        for row in scan["adrs"]:
            key = row_key(scan["gdd"], row)
            if is_open(row):
                latest[key] = {"gdd": scan["gdd"], "scan_date": scan["date"], **row}
            else:
                latest.pop(key, None)
    open_rows = sorted(
        latest.values(),
        key=lambda row: (-int(row.get("scans_open") or 0), row["gdd"], row["adr"]),
    )
    if as_json:
        print(json.dumps({"ledger": str(path), "open": open_rows}, indent=2))
    else:
        print(f"Ledger: {path}  ({len(open_rows)} unresolved)")
        for row in open_rows:
            title = f" {row['title']}" if row.get("title") else ""
            print(
                f"- {row['adr']} [{row['status']}]{title} ({row['gdd']}, "
                f"open {row.get('scans_open', 0)} scan(s), first seen {row.get('first_seen', '?')})"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Change impact ledger for /propagate-design-change.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify a scan against the previous scan of the same GDD")
    diff_parser.add_argument("scan")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="unresolved ADRs across the ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.scan).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
