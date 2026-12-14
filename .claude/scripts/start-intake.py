#!/usr/bin/env python3
"""Intake record for /start: what the project is, and what was only assumed.

/start shows a card of stage, rigor and goal before it writes anything. A
person can only correct a guess they can see, and a later skill can only trust
a value it knows the origin of, so this script writes those values down next
to the session checkpoint. It never edits project.yaml: the helpers do that,
and this only records what they were told.

Record file: production/session-state/intake.json

Schema:
    {
      "date": "2026-12-14",            # last update
      "project_kind": "game",         # game | app/tool | unknown
      "engine": "web",
      "platform": "browser",
      "workflow": "prototype",
      "stage": "Concept",
      "path": "minimal",              # minimal, or the ladder at standard/full
      "answers": [
        {
          "key": "rigor",
          "value": "minimal",
          "provenance": "inferred",   # user | inferred | default
          "question": "How much process do you want?"
        }
      ],
      "files_written": ["project.yaml", "production/stage.txt"],
      "history": [
        {"at": "2026-12-14T12:00:00", "snapshot": {...record before that merge...}}
      ]
    }

Provenance says where a value came from:
    user      the person answered or picked it
    inferred  read from their words, the project files or project.yaml
    default   a fallback, or a value kept because it was already set

`record` merges one run into the record. An answer never replaces a stronger
one (user > inferred > default), so a later inferred value cannot overwrite
what the person actually said; with equal provenance the newer value wins.
Every run after the first keeps the record before it in `history`, so `diff`
shows what the previous run changed. `show` prints the current record without
the history.

Usage:
    python3 .claude/scripts/start-intake.py record --json-file /tmp/opencode/start-intake-run.json
    python3 .claude/scripts/start-intake.py show
    python3 .claude/scripts/start-intake.py show --json
    python3 .claude/scripts/start-intake.py diff
    python3 .claude/scripts/start-intake.py diff --json

Exit codes: 0 done, 1 no record or invalid input (argparse uses 2 for usage).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

RECORD = "production/session-state/intake.json"
FIELDS = ("project_kind", "engine", "platform", "workflow", "stage", "path")
PROVENANCES = ("user", "inferred", "default")
PROVENANCE_RANK = {"user": 3, "inferred": 2, "default": 1}
DEFAULT_PROVENANCE = "inferred"
PROJECT_KINDS = ("game", "app/tool", "unknown")


def record_path(root: Path) -> Path:
    return root / RECORD


def display(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def empty_record() -> dict:
    record = {"date": "", "answers": [], "files_written": [], "history": []}
    for field in FIELDS:
        record[field] = ""
    record["project_kind"] = "unknown"
    return record


def load(root: Path) -> dict:
    path = record_path(root)
    if not path.is_file():
        raise SystemExit(f"start-intake: no record at {path} (run record first)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"start-intake: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"start-intake: {path} is not a JSON object")
    for field in FIELDS:
        data.setdefault(field, "")
    if not data.get("project_kind"):
        data["project_kind"] = "unknown"
    data.setdefault("answers", [])
    data.setdefault("files_written", [])
    data.setdefault("history", [])
    return data


def snapshot(record: dict) -> dict:
    data = {"date": record.get("date", "")}
    for field in FIELDS:
        data[field] = record.get(field, "")
    data["answers"] = [dict(answer) for answer in record.get("answers", [])]
    data["files_written"] = list(record.get("files_written", []))
    return data


def current_view(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "history"}


def validate(incoming: dict) -> None:
    if not isinstance(incoming, dict):
        raise SystemExit("start-intake: --json-file must hold a JSON object")
    kind = incoming.get("project_kind")
    if kind not in (None, "") and kind not in PROJECT_KINDS:
        raise SystemExit(
            "start-intake: project_kind must be one of " + ", ".join(PROJECT_KINDS)
        )
    answers = incoming.get("answers")
    if answers is not None and not isinstance(answers, list):
        raise SystemExit("start-intake: answers must be a list")
    for index, answer in enumerate(answers or [], 1):
        if not isinstance(answer, dict) or not str(answer.get("key", "")).strip():
            raise SystemExit(f"start-intake: answer {index} needs a key")
        provenance = answer.get("provenance", DEFAULT_PROVENANCE)
        if provenance not in PROVENANCES:
            raise SystemExit(
                f"start-intake: answer {index} ({answer.get('key')}) has provenance "
                f"{provenance!r}; use one of " + ", ".join(PROVENANCES)
            )
    files = incoming.get("files_written")
    if files is not None and not isinstance(files, list):
        raise SystemExit("start-intake: files_written must be a list")


def merge(record: dict, incoming: dict) -> None:
    for field in FIELDS:
        value = incoming.get(field)
        if value not in (None, ""):
            record[field] = str(value)
    record["date"] = str(incoming.get("date") or date.today().isoformat())

    existing = {answer["key"]: answer for answer in record["answers"]}
    for answer in incoming.get("answers") or []:
        key = str(answer["key"]).strip()
        entry = {
            "key": key,
            "value": answer.get("value", ""),
            "provenance": answer.get("provenance", DEFAULT_PROVENANCE),
            "question": str(answer.get("question", "")),
        }
        old = existing.get(key)
        if old is None:
            record["answers"].append(entry)
            existing[key] = entry
        elif PROVENANCE_RANK[entry["provenance"]] >= PROVENANCE_RANK[
            old.get("provenance", DEFAULT_PROVENANCE)
        ]:
            if not entry["question"]:
                entry["question"] = old.get("question", "")
            old.update(entry)
        # else: the stronger earlier answer stays, whatever this run inferred.

    for written in incoming.get("files_written") or []:
        written = str(written)
        if written not in record["files_written"]:
            record["files_written"].append(written)


def record(root: Path, json_file: Path) -> int:
    try:
        incoming = json.loads(json_file.read_text(encoding="utf-8"))
    except OSError as error:
        raise SystemExit(f"start-intake: cannot read {json_file}: {error.strerror}") from error
    except json.JSONDecodeError as error:
        raise SystemExit(f"start-intake: {json_file} is not valid JSON: {error}") from error
    validate(incoming)

    path = record_path(root)
    exists = path.is_file()
    current = load(root) if exists else empty_record()
    before = snapshot(current)
    merge(current, incoming)
    if exists:
        current["history"].append(
            {"at": datetime.now().isoformat(timespec="seconds"), "snapshot": before}
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    counts = {provenance: 0 for provenance in PROVENANCES}
    for answer in current["answers"]:
        provenance = answer.get("provenance", DEFAULT_PROVENANCE)
        counts[provenance] = counts.get(provenance, 0) + 1
    print(
        f"recorded: {len(current['answers'])} answer(s) "
        f"({counts['user']} user, {counts['inferred']} inferred, {counts['default']} default), "
        f"{len(current['files_written'])} file(s) written → {display(path, root)}"
    )
    return 0


def show(root: Path, as_json: bool) -> int:
    data = load(root)
    if as_json:
        print(json.dumps(current_view(data), indent=2, ensure_ascii=False))
        return 0
    print(
        f"Start intake: {display(record_path(root), root)} "
        f"({data.get('date') or 'no date'})"
    )
    summary = [f"Project kind: {data.get('project_kind') or 'unknown'}"]
    for field in ("engine", "platform", "workflow", "stage", "path"):
        if data.get(field):
            summary.append(f"{field.capitalize()}: {data[field]}")
    print("  " + " · ".join(summary))
    if data["answers"]:
        print("  Answers:")
        for answer in data["answers"]:
            provenance = answer.get("provenance", DEFAULT_PROVENANCE)
            line = f"    [{provenance:<8}] {answer['key']} = {answer.get('value', '')}"
            if answer.get("question"):
                line += f"  (asked: {answer['question']})"
            print(line)
    else:
        print("  Answers: (none yet)")
    if data["files_written"]:
        print("  Files written:")
        for written in data["files_written"]:
            print(f"    - {written}")
    else:
        print("  Files written: (none)")
    return 0


def changes(before: dict, after: dict) -> list[str]:
    lines: list[str] = []
    for field in FIELDS:
        old, new = before.get(field, ""), after.get(field, "")
        if old != new:
            lines.append(f"{field}: {old or '(none)'} → {new or '(none)'}")

    old_answers = {answer["key"]: answer for answer in before.get("answers", [])}
    new_answers = {answer["key"]: answer for answer in after.get("answers", [])}
    for key, old in old_answers.items():
        new = new_answers.get(key)
        if new is None:
            lines.append(f"answer {key}: removed (was {old.get('value', '')})")
            continue
        if old.get("value") != new.get("value"):
            lines.append(f"answer {key}: {old.get('value', '')} → {new.get('value', '')}")
        if old.get("provenance") != new.get("provenance"):
            lines.append(
                f"answer {key} provenance: {old.get('provenance')} → {new.get('provenance')}"
            )
    for key, new in new_answers.items():
        if key not in old_answers:
            lines.append(
                f"answer {key}: + {new.get('value', '')} "
                f"({new.get('provenance', DEFAULT_PROVENANCE)})"
            )

    old_files = before.get("files_written", [])
    new_files = after.get("files_written", [])
    for written in new_files:
        if written not in old_files:
            lines.append(f"files_written: + {written}")
    for written in old_files:
        if written not in new_files:
            lines.append(f"files_written: - {written}")
    return lines


def diff(root: Path, as_json: bool) -> int:
    data = load(root)
    history = data["history"]
    record_name = display(record_path(root), root)
    if not history:
        if as_json:
            print(json.dumps({"record": record_name, "since": None, "changes": []}, indent=2))
        else:
            print("start-intake diff: no previous record")
        return 0
    entry = history[-1]
    lines = changes(entry.get("snapshot") or {}, snapshot(data))
    if as_json:
        print(
            json.dumps(
                {"record": record_name, "since": entry.get("at", ""), "changes": lines},
                indent=2,
            )
        )
        return 0
    print(f"start-intake diff: {record_name}")
    print(f"  since {entry.get('at', '?')}")
    for line in lines:
        print(f"- {line}")
    if not lines:
        print("- (no difference: the record already matches the last snapshot)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Intake record for /start.")
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="merge one run into the record")
    record_parser.add_argument("--json-file", required=True)
    record_parser.add_argument("--root", default=".")

    show_parser = sub.add_parser("show", help="the current assumptions and their provenance")
    show_parser.add_argument("--json", action="store_true")
    show_parser.add_argument("--root", default=".")

    diff_parser = sub.add_parser("diff", help="what changed since the previous record")
    diff_parser.add_argument("--json", action="store_true")
    diff_parser.add_argument("--root", default=".")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "record":
        return record(root, Path(args.json_file))
    if args.command == "show":
        return show(root, args.json)
    return diff(root, args.json)


if __name__ == "__main__":
    sys.exit(main())
