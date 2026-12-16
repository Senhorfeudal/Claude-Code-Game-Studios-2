#!/usr/bin/env python3
"""Prototype run ledger for /prototype, one JSON file per prototype.

/prototype asks its questions across several exchanges and ends on a verdict,
so a run only survives a pause, compaction or a later session if what was
asked, built and decided is recorded outside the conversation. This script
keeps that record; it never writes the brief, the report or the game.

Ledger file: production/prototypes/<prototype-slug>.json

Schema:
    {
      "slug": "pixel-heist",              # same as the file name
      "idea": "a heist roguelike",         # one line, in the person's words
      "date": "2026-12-14",                # last update
      "kind": "game",                     # game | app/tool
      "questions": [
        {"question": "What is the loop?", "answer": "steal, escape, upgrade"}
      ],
      "files": ["prototypes/pixel-heist/index.html"],
      "evidence": [
        {"path": "prototypes/pixel-heist/evidence/shot.png",
         "kind": "screenshot", "date": "2026-12-14"}
      ],                                  # kind: screenshot | build | run
      "verdict": "PROCEED",               # PROCEED | PIVOT | KILL | NOT ASSESSED
      "verdict_reason": "the loop is fun after one minute",
      "iterations": [
        {"at": "2026-12-14T12:00:00", "action": "record",
         "snapshot": {"questions": {}, "files": [], "evidence": [],
                      "verdict": "NOT ASSESSED", "verdict_reason": ""}}
      ]
    }

`iterations` keeps the state before each change, so `diff` can print what the
last record call changed: questions added or changed, files added or removed,
evidence added and the verdict move. The verdict order is
PROCEED > PIVOT > KILL, with NOT ASSESSED ranked last: a move up is improved,
a move down regressed.

`--answer` is `question=answer` (split at the first `=`), keyed by the question
text so a later call with the same question updates it instead of duplicating
it. `--file` adds a path and `--drop-file` removes one. `--evidence` adds a
path; its kind follows the suffix: image files are `screenshot`, `.log`/`.txt`
are `run`, anything else `build`. `--verdict` and `--reason` go together: a
verdict needs its reason. `--idea` is required to create a ledger; later calls
may update it. `--kind` defaults to game.

Usage:
    python3 .claude/scripts/prototype-ledger.py record --slug pixel-heist \\
        --idea "a heist roguelike" --answer "What genre?=roguelike"
    python3 .claude/scripts/prototype-ledger.py record --slug pixel-heist \\
        --file prototypes/pixel-heist/index.html \\
        --evidence prototypes/pixel-heist/evidence/shot.png
    python3 .claude/scripts/prototype-ledger.py record --slug pixel-heist \\
        --verdict PROCEED --reason "the loop is fun after one minute"
    python3 .claude/scripts/prototype-ledger.py show --slug pixel-heist --json
    python3 .claude/scripts/prototype-ledger.py diff --slug pixel-heist

Exit codes: 0 done, 1 ledger/slug error, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

LEDGER_DIR = "production/prototypes"
KINDS = ("game", "app/tool")
VERDICTS = ("PROCEED", "PIVOT", "KILL", "NOT ASSESSED")
VERDICT_RANK = {"NOT ASSESSED": 0, "KILL": 1, "PIVOT": 2, "PROCEED": 3}
SCREENSHOT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
RUN_SUFFIXES = {".log", ".txt"}


def slug(name: str) -> str:
    """Kebab-case id used in the ledger file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("prototype-ledger: the prototype slug has no usable characters")
    return value


def ledger_path(root: Path, name: str) -> Path:
    return root / LEDGER_DIR / f"{slug(name)}.json"


def display(root: Path, path: Path) -> str:
    """Project-relative path for output, absolute only when outside the root."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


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
        raise SystemExit(f"prototype-ledger: no ledger at {path} (run record first)")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"prototype-ledger: {path} is not a JSON object")
    for key in ("questions", "files", "evidence", "iterations"):
        data.setdefault(key, [])
    data.setdefault("verdict", "NOT ASSESSED")
    data.setdefault("verdict_reason", "")
    return data


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def snapshot(data: dict) -> dict:
    """Comparable state, kept in iterations before each change."""
    return {
        "questions": {
            item["question"]: item.get("answer", "") for item in data.get("questions", [])
        },
        "files": list(data.get("files", [])),
        "evidence": [item.get("path", "") for item in data.get("evidence", [])],
        "verdict": data.get("verdict", "NOT ASSESSED"),
        "verdict_reason": data.get("verdict_reason", ""),
    }


def parse_pair(raw: str, flag: str) -> tuple[str, str]:
    if "=" not in raw:
        raise SystemExit(f"prototype-ledger: {flag} {raw!r} is not question=answer")
    question, answer = raw.split("=", 1)
    question = question.strip()
    if not question:
        raise SystemExit(f"prototype-ledger: {flag} has an empty question")
    return question, answer.strip()


def find_question(questions: list[dict], question: str) -> dict | None:
    for item in questions:
        if item["question"] == question:
            return item
    return None


def infer_evidence_kind(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in SCREENSHOT_SUFFIXES:
        return "screenshot"
    if suffix in RUN_SUFFIXES:
        return "run"
    return "build"


def record(
    root: Path,
    name: str,
    idea: str | None,
    kind: str | None,
    answers: list[str],
    files: list[str],
    drop_files: list[str],
    evidence: list[str],
    verdict: str | None,
    reason: str | None,
) -> int:
    if verdict is not None and not reason:
        raise SystemExit("prototype-ledger: --verdict needs --reason TEXT")
    if reason is not None and verdict is None:
        raise SystemExit("prototype-ledger: --reason only applies with --verdict")

    path = ledger_path(root, name)
    if path.is_file():
        data = load(path)
    else:
        if not idea:
            raise SystemExit("prototype-ledger: --idea is required to create a ledger")
        data = {
            "slug": slug(name),
            "idea": "",
            "date": date.today().isoformat(),
            "kind": "game",
            "questions": [],
            "files": [],
            "evidence": [],
            "verdict": "NOT ASSESSED",
            "verdict_reason": "",
            "iterations": [],
        }

    before = snapshot(data)
    changes: list[str] = []
    today = date.today().isoformat()

    if idea is not None and idea != data.get("idea"):
        changes.append(f"idea: {data.get('idea') or '(none)'} → {idea}")
        data["idea"] = idea

    if kind is not None and kind != data.get("kind"):
        changes.append(f"kind: {data.get('kind') or '(none)'} → {kind}")
        data["kind"] = kind

    for raw in answers:
        question, answer = parse_pair(raw, "--answer")
        existing = find_question(data["questions"], question)
        if existing is None:
            data["questions"].append({"question": question, "answer": answer})
            changes.append(f'question: + "{question}" = {answer}')
        elif existing.get("answer") != answer:
            changes.append(
                f'question changed: "{question}": {existing.get("answer")} → {answer}'
            )
            existing["answer"] = answer

    for value in files:
        stored = store_path(root, value)
        if stored not in data["files"]:
            data["files"].append(stored)
            changes.append(f"file: + {stored}")

    for value in drop_files:
        stored = store_path(root, value)
        if stored in data["files"]:
            data["files"].remove(stored)
            changes.append(f"file: - {stored}")

    for value in evidence:
        stored = store_path(root, value)
        if not any(item.get("path") == stored for item in data["evidence"]):
            kind_name = infer_evidence_kind(stored)
            data["evidence"].append({"path": stored, "kind": kind_name, "date": today})
            changes.append(f"evidence: + {stored} ({kind_name})")

    if verdict is not None:
        old_verdict = data.get("verdict", "NOT ASSESSED")
        old_reason = data.get("verdict_reason", "")
        if old_verdict != verdict:
            changes.append(f"verdict: {old_verdict} → {verdict}")
        if old_reason != reason:
            changes.append(f"verdict reason: {old_reason or '(none)'} → {reason}")
        data["verdict"] = verdict
        data["verdict_reason"] = reason

    if not changes:
        print(f"{data['slug']}: unchanged ({display(root, path)})")
        return 0

    data["date"] = today
    data["iterations"].append(
        {
            "at": datetime.now().isoformat(timespec="seconds"),
            "action": "record",
            "snapshot": before,
        }
    )
    save(path, data)
    print(f"record: {display(root, path)}")
    for change in changes:
        print(f"- {change}")
    return 0


def show(root: Path, name: str, as_json: bool) -> int:
    path = ledger_path(root, name)
    data = load(path)
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    print(f"Prototype ledger: {data['slug']}  ({display(root, path)})")
    print(f"  Idea: {data.get('idea') or '(not written)'}")
    print(
        f"  Kind: {data.get('kind', '')} · Verdict: {data.get('verdict', 'NOT ASSESSED')} · "
        f"Updated: {data.get('date', '')}"
    )
    if data.get("verdict_reason"):
        print(f"  Why: {data['verdict_reason']}")
    print("  Questions:")
    if not data["questions"]:
        print("    (none)")
    for item in data["questions"]:
        print(f"    - {item['question']} → {item.get('answer', '')}")
    print("  Files:")
    if not data["files"]:
        print("    (none)")
    for value in data["files"]:
        print(f"    - {value}")
    print("  Evidence:")
    if not data["evidence"]:
        print("    (none)")
    for item in data["evidence"]:
        print(f"    - {item['path']} ({item.get('kind', '')}, {item.get('date', '')})")
    print(f"  Iterations: {len(data['iterations'])} recorded")
    return 0


def verdict_direction(before: str, after: str) -> str:
    if not before or not after:
        return "changed"
    old_rank = VERDICT_RANK.get(before.upper(), -1)
    new_rank = VERDICT_RANK.get(after.upper(), -1)
    if new_rank > old_rank:
        return "improved"
    if new_rank < old_rank:
        return "regressed"
    return "unchanged"


def compute_changes(before: dict, after: dict) -> list[dict]:
    changes: list[dict] = []

    old_questions = before.get("questions", {})
    for question, answer in after.get("questions", {}).items():
        if question not in old_questions:
            changes.append(
                {"field": "question", "question": question, "before": None, "after": answer}
            )
        elif old_questions[question] != answer:
            changes.append(
                {
                    "field": "question",
                    "question": question,
                    "before": old_questions[question],
                    "after": answer,
                }
            )

    old_files = before.get("files", [])
    new_files = after.get("files", [])
    for value in new_files:
        if value not in old_files:
            changes.append({"field": "file", "before": None, "after": value})
    for value in old_files:
        if value not in new_files:
            changes.append({"field": "file", "before": value, "after": None})

    old_evidence = before.get("evidence", [])
    for value in after.get("evidence", []):
        if value not in old_evidence:
            changes.append({"field": "evidence", "before": None, "after": value})

    old_verdict = before.get("verdict", "")
    new_verdict = after.get("verdict", "")
    if old_verdict != new_verdict:
        changes.append(
            {
                "field": "verdict",
                "before": old_verdict,
                "after": new_verdict,
                "direction": verdict_direction(old_verdict, new_verdict),
            }
        )

    old_reason = before.get("verdict_reason", "")
    new_reason = after.get("verdict_reason", "")
    if old_reason != new_reason:
        changes.append({"field": "verdict_reason", "before": old_reason, "after": new_reason})
    return changes


def format_change(change: dict) -> str:
    field = change["field"]
    before, after = change.get("before"), change.get("after")
    if field == "question":
        question = change["question"]
        if before is None:
            return f'question added: "{question}" → {after}'
        return f'question changed: "{question}": {before} → {after}'
    if field == "file":
        if before is None:
            return f"file added: `{after}`"
        return f"file removed: `{before}`"
    if field == "evidence":
        return f"evidence added: `{after}`"
    if field == "verdict":
        direction = change.get("direction", "")
        suffix = f" ({direction})" if direction and direction != "unchanged" else ""
        return f"verdict: {before or '(none)'} → {after or '(none)'}{suffix}"
    return f"verdict reason: {before or '(none)'} → {after or '(none)'}"


def diff(root: Path, name: str, as_json: bool) -> int:
    path = ledger_path(root, name)
    data = load(path)
    iterations = data.get("iterations", [])
    if not iterations:
        if as_json:
            print(
                json.dumps(
                    {"slug": data["slug"], "ledger": display(root, path), "last": None, "changes": []},
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"## Prototype ledger diff: {data['slug']}")
            print("- no previous snapshot (nothing recorded yet)")
        return 0

    entry = iterations[-1]
    changes = compute_changes(entry.get("snapshot") or {}, snapshot(data))
    last = {"at": entry.get("at", ""), "action": entry.get("action", "")}
    if as_json:
        print(
            json.dumps(
                {
                    "slug": data["slug"],
                    "ledger": display(root, path),
                    "last": last,
                    "changes": changes,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"## Prototype ledger diff: {data['slug']}")
    print(f"  last change: {last['action']} at {last['at']}")
    for change in changes:
        print(f"- {format_change(change)}")
    if not changes:
        print("- (no difference: the ledger already matches the last snapshot)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prototype run ledger for /prototype.")
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="create or update a prototype ledger")
    record_parser.add_argument("--slug", required=True)
    record_parser.add_argument("--idea")
    record_parser.add_argument("--kind", choices=KINDS)
    record_parser.add_argument(
        "--answer", action="append", default=[], metavar="QUESTION=ANSWER"
    )
    record_parser.add_argument("--file", action="append", default=[], metavar="PATH")
    record_parser.add_argument("--drop-file", action="append", default=[], metavar="PATH")
    record_parser.add_argument("--evidence", action="append", default=[], metavar="PATH")
    record_parser.add_argument("--verdict", type=str.upper, choices=VERDICTS)
    record_parser.add_argument("--reason")
    record_parser.add_argument("--root", default=".")

    show_parser = sub.add_parser("show", help="print the ledger")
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
            args.idea,
            args.kind,
            args.answer,
            args.file,
            args.drop_file,
            args.evidence,
            args.verdict,
            args.reason,
        )
    if args.command == "show":
        return show(root, args.slug, args.json)
    return diff(root, args.slug, args.json)


if __name__ == "__main__":
    sys.exit(main())
