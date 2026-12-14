#!/usr/bin/env python3
"""Vertical slice ledger for /vertical-slice.

A vertical slice can be run many times on the same concept: a first slice, then
a re-run after a PIVOT, then another after the GDDs and architecture changed.
Each run records the validation question, what was in scope, what got built,
the playtests and the verdict. This script compares the new run with the
previous run of the same slice, so a verdict change, a dropped scope item, a
newly built item or a fresh playtest is never lost between runs, and an item
that stays unbuilt keeps its age.

Ledger: production/vertical-slices/<slice-name>.json

Schema:
    {
      "slice": "combat-loop",
      "runs": [
        {
          "slice": "combat-loop",
          "date": "2026-12-14",
          "validation_question": "Does a player experience the core fantasy ...?",
          "scope_items": ["combat", "enemy ai", "hud"],
          "built_items": ["combat", "hud"],
          "playtests": [
            {
              "date": "2026-12-13",
              "findings": "tester found the dodge on their own, died to the boss",
              "evidence": "prototypes/combat-loop-vertical-slice/REPORT.md"
            }
          ],
          "verdict": "PROCEED",        # PROCEED | PIVOT | KILL | NOT ASSESSED
          "mode": "full",             # review mode of the run: full | lean | solo
          "unbuilt_items": [          # added by diff --write
            {"item": "enemy ai", "first_seen": "2026-12-01", "runs_open": 2}
          ]
        }
      ]
    }

A file may also be a single run object (the fields above without "runs").
diff treats it as the new run; --write merges it into the slice ledger at
production/vertical-slices/<slice-name>.json. When the input is the ledger
itself, its last run is the new one and the earlier runs are the history.

Identity is `slice`: only runs of the same slice are compared. Scope and built
items are matched by normalized name (case and whitespace insensitive). An item
is unbuilt while it is in scope_items and not in built_items; runs_open counts
the runs in which it stayed unbuilt and first_seen is the date of the first of
those runs. Playtests are matched by (date, findings).

Verdict severity, best first: PROCEED, NOT ASSESSED, PIVOT, KILL. A change to a
worse verdict is a regression and is printed first.

Usage:
    python3 .claude/scripts/vertical-slice-ledger.py diff NEW.json
    python3 .claude/scripts/vertical-slice-ledger.py diff NEW.json --previous production/vertical-slices/combat-loop.json
    python3 .claude/scripts/vertical-slice-ledger.py diff NEW.json --write
    python3 .claude/scripts/vertical-slice-ledger.py diff NEW.json --json
    python3 .claude/scripts/vertical-slice-ledger.py status
    python3 .claude/scripts/vertical-slice-ledger.py status --root . --json
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LEDGER_DIR = Path("production/vertical-slices")
VERDICTS = ("PROCEED", "NOT ASSESSED", "PIVOT", "KILL")
VERDICT_RANK = {"PROCEED": 0, "NOT ASSESSED": 1, "PIVOT": 2, "KILL": 3}
VERDICT_ALIASES = {
    "PROCEED": "PROCEED",
    "PROCEEDED": "PROCEED",
    "PIVOT": "PIVOT",
    "PIVOTED": "PIVOT",
    "KILL": "KILL",
    "KILLED": "KILL",
    "NOT ASSESSED": "NOT ASSESSED",
    "NOTASSESSED": "NOT ASSESSED",
    "UNASSESSED": "NOT ASSESSED",
}
TRANSITION_ORDER = {
    "verdict": 0,
    "scope-removed": 1,
    "no-longer-built": 2,
    "scope-added": 3,
    "built": 4,
    "playtest": 5,
}
COUNT_KEYS = (
    "verdict_changed",
    "scope_added",
    "scope_removed",
    "built",
    "no_longer_built",
    "playtest_added",
)


def slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return text or "slice"


def item_name(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("item") or value.get("name") or "").strip()
    return str(value).strip()


def item_key(value: object) -> str:
    return re.sub(r"\s+", " ", item_name(value)).strip().lower()


def unique_names(values: object) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for value in values if isinstance(values, list) else []:
        name = item_name(value)
        key = item_key(name)
        if name and key not in seen:
            seen.add(key)
            found.append(name)
    return found


def normalize_verdict(value: object) -> str:
    text = re.sub(r"[\s_-]+", " ", str(value or "").strip().upper()).strip()
    if not text:
        return "NOT ASSESSED"
    if text in VERDICT_ALIASES:
        return VERDICT_ALIASES[text]
    raise SystemExit(
        f"vertical-slice-ledger: unknown verdict {value!r} "
        f"(expected one of {', '.join(VERDICTS)})"
    )


def normalize_playtest(value: object) -> dict:
    if isinstance(value, dict):
        return {
            "date": str(value.get("date", "")).strip(),
            "findings": str(value.get("findings", "")).strip(),
            "evidence": str(value.get("evidence", "")).strip(),
        }
    return {"date": "", "findings": str(value).strip(), "evidence": ""}


def playtest_key(playtest: dict) -> tuple[str, str]:
    findings = re.sub(r"\s+", " ", str(playtest.get("findings", ""))).strip().lower()
    return str(playtest.get("date", "")).strip(), findings


def prepare(run: dict) -> dict:
    run = copy.deepcopy(run)
    run["slice"] = str(run.get("slice", "")).strip()
    run["date"] = str(run.get("date", "")).strip()
    run["validation_question"] = str(run.get("validation_question", "")).strip()
    run["scope_items"] = unique_names(run.get("scope_items", []))
    run["built_items"] = unique_names(run.get("built_items", []))
    run["playtests"] = [normalize_playtest(value) for value in run.get("playtests") or []]
    run["verdict"] = normalize_verdict(run.get("verdict"))
    run["mode"] = str(run.get("mode", "")).strip().lower()
    run.setdefault("unbuilt_items", [])
    return run


def load(path: Path) -> tuple[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"vertical-slice-ledger: {path} is not a JSON object")
    if isinstance(data.get("runs"), list):
        return "ledger", data
    return "run", data


def unbuilt_state(run: dict) -> dict[str, dict]:
    """Unbuilt items of a run, with the age carried by a previous diff."""
    built = {item_key(name) for name in run["built_items"]}
    stored = {
        item_key(row): row
        for row in run.get("unbuilt_items") or []
        if isinstance(row, dict) and item_key(row)
    }
    state: dict[str, dict] = {}
    for name in run["scope_items"]:
        key = item_key(name)
        if key in built:
            continue
        row = stored.get(key, {})
        state[key] = {
            "item": name,
            "first_seen": str(row.get("first_seen") or run["date"]).strip(),
            "runs_open": max(int(row.get("runs_open") or 1), 1),
        }
    return state


def history(previous_path: Path | None, fallback: list[dict]) -> list[dict]:
    if previous_path is not None:
        if not previous_path.is_file():
            raise SystemExit(f"vertical-slice-ledger: no previous run at {previous_path}")
        kind, data = load(previous_path)
        runs = data["runs"] if kind == "ledger" else [data]
    else:
        runs = fallback
    return [prepare(run) for run in runs]


def carry_state(history_runs: list[dict], new_run: dict) -> list[dict]:
    """Age of each unbuilt item, walking back over consecutive unbuilt runs.

    An enriched run already carries the age of the runs before it, so the walk
    stops there; unenriched history is counted run by run.
    """
    built = {item_key(name) for name in new_run["built_items"]}
    rows: list[dict] = []
    for name in new_run["scope_items"]:
        key = item_key(name)
        if key in built:
            continue
        runs_open = 1
        first_seen = new_run["date"]
        for run in reversed(history_runs):
            in_scope = key in {item_key(item) for item in run["scope_items"]}
            was_built = key in {item_key(item) for item in run["built_items"]}
            if not in_scope or was_built:
                break
            stored = {
                item_key(row): row
                for row in run.get("unbuilt_items") or []
                if isinstance(row, dict)
            }
            row = stored.get(key)
            if row:
                runs_open = max(int(row.get("runs_open") or 1), 1) + 1
                first_seen = str(row.get("first_seen") or run["date"]).strip() or first_seen
                break
            runs_open += 1
            first_seen = run["date"] or first_seen
        rows.append({"item": name, "first_seen": first_seen, "runs_open": runs_open})
    return rows


def ledger_root(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.parent.name == LEDGER_DIR.name and resolved.parent.parent.name == "production":
        return resolved.parents[2]
    return Path.cwd()


def classify(previous: dict | None, new_run: dict) -> tuple[list[str], dict[str, int]]:
    counts: dict[str, int] = defaultdict(int)
    lines: list[tuple[int, str]] = []

    if previous is None:
        lines.append((0, "FIRST RUN: no previous run of this slice"))
        return [line for _, line in sorted(lines)], {key: 0 for key in COUNT_KEYS}

    old_verdict = previous["verdict"]
    new_verdict = new_run["verdict"]
    if old_verdict != new_verdict:
        counts["verdict_changed"] += 1
        regressed = VERDICT_RANK[new_verdict] > VERDICT_RANK[old_verdict]
        marker = " (regressed)" if regressed else ""
        lines.append((TRANSITION_ORDER["verdict"], f"VERDICT CHANGED: {old_verdict} → {new_verdict}{marker}"))

    prior_scope = {item_key(name): name for name in previous["scope_items"]}
    new_scope = {item_key(name): name for name in new_run["scope_items"]}
    prior_built = {item_key(name) for name in previous["built_items"]}
    new_built = {item_key(name) for name in new_run["built_items"]}

    for key, name in prior_scope.items():
        if key not in new_scope:
            counts["scope_removed"] += 1
            lines.append((TRANSITION_ORDER["scope-removed"], f"SCOPE REMOVED: {name}"))

    for key, name in new_scope.items():
        if key not in prior_scope:
            counts["scope_added"] += 1
            state = "built" if key in new_built else "unbuilt"
            lines.append((TRANSITION_ORDER["scope-added"], f"SCOPE ADDED: {name} ({state})"))
            continue
        was_built = key in prior_built
        is_built = key in new_built
        if is_built and not was_built:
            counts["built"] += 1
            lines.append((TRANSITION_ORDER["built"], f"BUILT: {name}"))
        elif was_built and not is_built:
            counts["no_longer_built"] += 1
            lines.append((TRANSITION_ORDER["no-longer-built"], f"NO LONGER BUILT: {name}"))

    prior_playtests = {playtest_key(playtest) for playtest in previous["playtests"]}
    for playtest in new_run["playtests"]:
        if playtest_key(playtest) in prior_playtests:
            continue
        counts["playtest_added"] += 1
        date = playtest["date"] or "no date"
        findings = playtest["findings"]
        label = f"PLAYTEST ADDED: {date}"
        if findings:
            label += f" — {findings}"
        lines.append((TRANSITION_ORDER["playtest"], label))

    lines.sort(key=lambda line: (line[0], line[1]))
    return [line for _, line in lines], {key: counts.get(key, 0) for key in COUNT_KEYS}


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    kind, data = load(new_path)
    if kind == "ledger":
        if not data["runs"]:
            raise SystemExit(f"vertical-slice-ledger: {new_path} has no runs")
        new_run = prepare(data["runs"][-1])
        history_runs = history(previous_path, data["runs"][:-1])
        target = new_path
    else:
        new_run = prepare(data)
        root = ledger_root(new_path)
        target = root / LEDGER_DIR / f"{slug(new_run['slice'])}.json"
        stored: list[dict] = []
        if target.is_file():
            stored_kind, stored_data = load(target)
            stored = stored_data["runs"] if stored_kind == "ledger" else [stored_data]
        if stored and (
            str(stored[-1].get("slice", "")).strip(),
            str(stored[-1].get("date", "")).strip(),
        ) == (new_run["slice"], new_run["date"]):
            stored = stored[:-1]
        history_runs = history(previous_path, stored)

    previous = history_runs[-1] if history_runs else None
    summary, counts = classify(previous, new_run)
    new_run["unbuilt_items"] = carry_state(history_runs, new_run)

    if write:
        if kind == "ledger":
            data["runs"][-1] = new_run
        else:
            runs = list(stored)
            runs.append(new_run)
            data = {"slice": new_run["slice"], "runs": runs}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"counts": counts, "summary": summary, "run": new_run}, indent=2, ensure_ascii=False))
        return 0

    label = previous["date"] if previous and previous["date"] else "none"
    print(f"## Vertical slice ledger diff vs {label} ({new_run['slice']})")
    for line in summary:
        print(f"- {line}")
    for row in new_run["unbuilt_items"]:
        print(
            f"OPEN {row['item']} ({row['runs_open']} run(s), first seen {row['first_seen'] or '?'})"
        )
    if write:
        print(f"Wrote {target}")
    return 0


def status(root: Path, as_json: bool) -> int:
    directory = root / LEDGER_DIR
    latest: dict[str, dict] = {}
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        try:
            kind, data = load(path)
        except (json.JSONDecodeError, OSError):
            continue
        runs = data["runs"] if kind == "ledger" else [data]
        for index, raw in enumerate(runs):
            run = prepare(raw)
            if not run["slice"]:
                continue
            key = run["slice"].strip().lower()
            current = latest.get(key)
            if current is None or (run["date"], index) >= (current["date"], current["index"]):
                latest[key] = {
                    "slice": run["slice"],
                    "date": run["date"],
                    "verdict": run["verdict"],
                    "mode": run["mode"],
                    "file": str(path),
                    "playtests": len(run["playtests"]),
                    "unbuilt": list(unbuilt_state(run).values()),
                    "index": index,
                }
    rows = sorted(latest.values(), key=lambda row: row["slice"].lower())
    for row in rows:
        row.pop("index", None)
    if as_json:
        print(json.dumps({"root": str(root), "slices": rows}, indent=2, ensure_ascii=False))
        return 0
    print(f"Vertical slices: {len(rows)}")
    for row in rows:
        unbuilt = ", ".join(
            f"{item['item']} (open {item['runs_open']})" for item in row["unbuilt"]
        ) or "none"
        mode = f", {row['mode']}" if row["mode"] else ""
        print(
            f"- {row['slice']}: {row['verdict']} ({row['date'] or 'no date'}{mode}) · "
            f"playtests {row['playtests']} · unbuilt: {unbuilt}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vertical slice ledger for /vertical-slice.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify a run against the previous run of the same slice")
    diff_parser.add_argument("run")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="latest run of every slice")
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
