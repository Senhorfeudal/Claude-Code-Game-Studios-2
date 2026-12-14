#!/usr/bin/env python3
"""Concept record for /brainstorm, one JSON file per concept.

/brainstorm asks its questions across several exchanges, so a concept only
survives a pause, compaction or a later session if the answers are recorded
outside the conversation. This script keeps that record. It never writes a
brief: it only records what was decided, next to the session checkpoint.

Record file: production/session-state/brainstorm-<concept-slug>.json
(never under design/, which other skills glob as design documents).

Schema:
    {
      "concept": "pixel-heist",             # slug, same as the file name
      "kind": "game",                      # game | app/tool
      "date": "2026-12-14",                 # last update
      "answers": [
        {"key": "genre", "value": "roguelike", "source": "user"}
      ],                                   # source: user | inferred | default
      "phases_done": ["concept", "shape"],
      "brief_path": "design/game-brief.md",
      "scan_path": "design/external-scan.md",
      "status": "open",                    # open | brief-written | abandoned
      "history": [
        {
          "at": "2026-12-14T12:00:00",
          "action": "record",
          "snapshot": {"kind": "...", "answers": {...}, "phases_done": [...],
                       "brief_path": "...", "scan_path": "...", "status": "..."}
        }
      ]
    }

`history` keeps the state *before* each change, so `diff` can print what the
last record call changed: kind, answers (changed / added / removed), phases
added, brief/scan path and status.

Answers are `--answer key=value`, recorded with source `user` unless
`--source inferred|default` says otherwise (one call per source group). Keys are
short stable ids (`genre`, `platform`, `shape`, `primary-role`), so a later call
with the same key updates it instead of duplicating it; `--drop-answer KEY`
removes one. `--kind` is required when the record is created; on a later call it
updates the kind. An empty `--brief` or `--scan` value clears that path.

Usage:
    python3 .claude/scripts/brainstorm-ledger.py record --slug pixel-heist \\
        --kind game --answer genre=roguelike --phase concept
    python3 .claude/scripts/brainstorm-ledger.py record --slug pixel-heist \\
        --answer platform=mobile --source inferred
    python3 .claude/scripts/brainstorm-ledger.py record --slug pixel-heist \\
        --brief design/game-brief.md --scan design/external-scan.md \\
        --status brief-written
    python3 .claude/scripts/brainstorm-ledger.py show --slug pixel-heist --json
    python3 .claude/scripts/brainstorm-ledger.py diff --slug pixel-heist

Exit codes: 0 done, 1 record/slug error, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

KINDS = ("game", "app/tool")
SOURCES = ("user", "inferred", "default")
STATUSES = ("open", "brief-written", "abandoned")
STATE_DIR = "production/session-state"
STATE_PREFIX = "brainstorm-"


def slug(name: str) -> str:
    """Kebab-case id used in the record file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("brainstorm-ledger: the concept slug has no usable characters")
    return value


def record_path(root: Path, concept: str) -> Path:
    return root / STATE_DIR / f"{STATE_PREFIX}{slug(concept)}.json"


def store_path(root: Path, value: str) -> str:
    """Keep paths project-relative when they live under the project root."""
    path = Path(value)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            return path.as_posix()
    return path.as_posix()


def load(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"brainstorm-ledger: no record at {path} (run record first)")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"brainstorm-ledger: {path} is not a JSON object")
    data.setdefault("answers", [])
    data.setdefault("phases_done", [])
    data.setdefault("brief_path", "")
    data.setdefault("scan_path", "")
    data.setdefault("status", "open")
    data.setdefault("history", [])
    return data


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def snapshot(data: dict) -> dict:
    """Comparable state, kept in history before each change."""
    return {
        "kind": data.get("kind", ""),
        "status": data.get("status", "open"),
        "answers": {
            item["key"]: {
                "value": item.get("value", ""),
                "source": item.get("source", "user"),
            }
            for item in data.get("answers", [])
        },
        "phases_done": list(data.get("phases_done", [])),
        "brief_path": data.get("brief_path", ""),
        "scan_path": data.get("scan_path", ""),
    }


def parse_answer(raw: str) -> tuple[str, str]:
    if "=" not in raw:
        raise SystemExit(f"brainstorm-ledger: --answer {raw!r} is not key=value")
    key, value = raw.split("=", 1)
    key = key.strip()
    if not key:
        raise SystemExit("brainstorm-ledger: --answer has an empty key")
    return key, value.strip()


def find_answer(answers: list[dict], key: str) -> dict | None:
    for item in answers:
        if item["key"] == key:
            return item
    return None


def record(
    root: Path,
    concept: str,
    kind: str | None,
    answers: list[str],
    source: str,
    drops: list[str],
    phases: list[str],
    brief: str | None,
    scan: str | None,
    status: str | None,
) -> int:
    path = record_path(root, concept)
    if path.is_file():
        data = load(path)
    else:
        if kind is None:
            raise SystemExit("brainstorm-ledger: --kind is required to create a record")
        data = {
            "concept": slug(concept),
            "kind": "",
            "date": date.today().isoformat(),
            "answers": [],
            "phases_done": [],
            "brief_path": "",
            "scan_path": "",
            "status": "open",
            "history": [],
        }

    before = snapshot(data)
    changes: list[str] = []

    if kind is not None and kind != data.get("kind"):
        changes.append(f"kind: {data.get('kind') or '(none)'} → {kind}")
        data["kind"] = kind

    for raw in answers:
        key, value = parse_answer(raw)
        old = find_answer(data["answers"], key)
        if old is None:
            data["answers"].append({"key": key, "value": value, "source": source})
            changes.append(f"answer {key}: + {value} (source {source})")
        elif old.get("value") != value or old.get("source") != source:
            old_value, old_source = old.get("value", ""), old.get("source", "user")
            line = f"answer {key}: {old_value} → {value}"
            if old_source != source:
                line += f" (source {old_source} → {source})"
            changes.append(line)
            old["value"] = value
            old["source"] = source

    for key in drops:
        old = find_answer(data["answers"], key.strip())
        if old is not None:
            data["answers"].remove(old)
            changes.append(f"answer {key.strip()}: removed (was {old.get('value', '')})")

    for phase in phases:
        name = phase.strip()
        if name and name not in data["phases_done"]:
            data["phases_done"].append(name)
            changes.append(f"phase: + {name}")

    for field, value in (("brief_path", brief), ("scan_path", scan)):
        if value is None:
            continue
        stored = store_path(root, value) if value else ""
        if stored != data.get(field, ""):
            changes.append(
                f"{field}: {data.get(field) or '(none)'} → {stored or '(none)'}"
            )
            data[field] = stored

    if status is not None and status != data.get("status"):
        changes.append(f"status: {data.get('status')} → {status}")
        data["status"] = status

    if not changes:
        print(f"{data['concept']}: unchanged ({path})")
        return 0

    data["date"] = date.today().isoformat()
    data["history"].append(
        {
            "at": datetime.now().isoformat(timespec="seconds"),
            "action": "record",
            "snapshot": before,
        }
    )
    save(path, data)
    print(f"record: {path}")
    for change in changes:
        print(f"- {change}")
    return 0


def show(root: Path, concept: str, as_json: bool) -> int:
    path = record_path(root, concept)
    data = load(path)
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    print(f"Brainstorm record: {data['concept']}  ({path})")
    print(
        f"  Kind: {data.get('kind', '')} · Status: {data.get('status', '')} · "
        f"Updated: {data.get('date', '')}"
    )
    print("  Answers:")
    if not data["answers"]:
        print("    (none)")
    for item in data["answers"]:
        print(f"    [{item.get('source', 'user')}] {item['key']}: {item.get('value', '')}")
    print(f"  Phases: {', '.join(data['phases_done']) or '(none)'}")
    print(f"  Brief: {data.get('brief_path') or '(not written)'}")
    print(f"  Scan: {data.get('scan_path') or '(not written)'}")
    return 0


def compute_changes(before: dict, after: dict) -> list[dict]:
    changes: list[dict] = []
    if before.get("kind") != after.get("kind"):
        changes.append(
            {"field": "kind", "before": before.get("kind", ""), "after": after.get("kind", "")}
        )

    old_answers = before.get("answers", {})
    new_answers = after.get("answers", {})
    for key, item in new_answers.items():
        if key not in old_answers:
            changes.append(
                {
                    "field": f"answer:{key}",
                    "before": None,
                    "after": item["value"],
                    "source": item["source"],
                }
            )
        elif old_answers[key] != item:
            changes.append(
                {
                    "field": f"answer:{key}",
                    "before": old_answers[key]["value"],
                    "after": item["value"],
                    "before_source": old_answers[key]["source"],
                    "source": item["source"],
                }
            )
    for key, item in old_answers.items():
        if key not in new_answers:
            changes.append(
                {
                    "field": f"answer:{key}",
                    "before": item["value"],
                    "after": None,
                    "before_source": item["source"],
                }
            )

    for phase in after.get("phases_done", []):
        if phase not in before.get("phases_done", []):
            changes.append({"field": "phase", "before": None, "after": phase})

    for field in ("brief_path", "scan_path"):
        if before.get(field, "") != after.get(field, ""):
            changes.append(
                {"field": field, "before": before.get(field, ""), "after": after.get(field, "")}
            )

    if before.get("status") != after.get("status"):
        changes.append(
            {
                "field": "status",
                "before": before.get("status", ""),
                "after": after.get("status", ""),
            }
        )
    return changes


def format_change(change: dict) -> str:
    field = change["field"]
    before, after = change.get("before"), change.get("after")
    if field.startswith("answer:"):
        key = field.split(":", 1)[1]
        if before is None:
            return f"answer {key}: + {after} (source {change.get('source')})"
        if after is None:
            return f"answer {key}: removed (was {before})"
        line = f"answer {key}: {before} → {after}"
        if change.get("before_source") != change.get("source"):
            line += f" (source {change.get('before_source')} → {change.get('source')})"
        return line
    if field == "phase":
        return f"phase: + {after}"
    return f"{field}: {before or '(none)'} → {after or '(none)'}"


def diff(root: Path, concept: str, as_json: bool) -> int:
    path = record_path(root, concept)
    data = load(path)
    history = data.get("history", [])
    if not history:
        if as_json:
            print(
                json.dumps(
                    {"concept": data["concept"], "record": str(path), "last": None, "changes": []},
                    indent=2,
                )
            )
        else:
            print(f"{data['concept']}: no previous snapshot (nothing recorded yet)")
        return 0

    entry = history[-1]
    changes = compute_changes(entry.get("snapshot") or {}, snapshot(data))
    last = {"at": entry.get("at", ""), "action": entry.get("action", "")}
    if as_json:
        print(
            json.dumps(
                {"concept": data["concept"], "record": str(path), "last": last, "changes": changes},
                indent=2,
            )
        )
        return 0

    print(f"## Brainstorm record diff: {data['concept']}")
    print(f"  last change: {last['action']} at {last['at']}")
    for change in changes:
        print(f"- {format_change(change)}")
    if not changes:
        print("- (no difference: the record already matches the last snapshot)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Concept record for /brainstorm.")
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="create or update the concept record")
    record_parser.add_argument("--slug", required=True)
    record_parser.add_argument("--kind", choices=KINDS)
    record_parser.add_argument(
        "--answer", action="append", default=[], metavar="KEY=VALUE"
    )
    record_parser.add_argument("--source", choices=SOURCES, default="user")
    record_parser.add_argument(
        "--drop-answer", action="append", default=[], metavar="KEY"
    )
    record_parser.add_argument("--phase", action="append", default=[])
    record_parser.add_argument("--brief")
    record_parser.add_argument("--scan")
    record_parser.add_argument("--status", choices=STATUSES)
    record_parser.add_argument("--root", default=".")

    show_parser = sub.add_parser("show", help="print the record")
    show_parser.add_argument("--slug", required=True)
    show_parser.add_argument("--json", action="store_true")
    show_parser.add_argument("--root", default=".")

    diff_parser = sub.add_parser("diff", help="what the last record call changed")
    diff_parser.add_argument("--slug", required=True)
    diff_parser.add_argument("--json", action="store_true")
    diff_parser.add_argument("--root", default=".")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "record":
        return record(
            root,
            args.slug,
            args.kind,
            args.answer,
            args.source,
            args.drop_answer,
            args.phase,
            args.brief,
            args.scan,
            args.status,
        )
    if args.command == "show":
        return show(root, args.slug, args.json)
    return diff(root, args.slug, args.json)


if __name__ == "__main__":
    sys.exit(main())
