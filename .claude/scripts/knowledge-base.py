#!/usr/bin/env python3
"""Shared learning base: one versioned entry per reusable insight.

The spy researches; this base is what every skill and agent reuses afterwards.
An entry keeps its id across revisions, so a skill that consumed version 1 can
be told that version 2 exists (a stale consumer). Entries are improved,
modified and reviewed - never deleted: `deprecate` keeps the history.

Usage:
    python3 .claude/scripts/knowledge-base.py ingest --scan design/external-scan.json
    python3 .claude/scripts/knowledge-base.py add --topic pacing --insight "Runs of 8-12 minutes" --source S1 --confidence High
    python3 .claude/scripts/knowledge-base.py revise --id KB-001 --insight "Runs of 6-10 minutes" --reason "newer source"
    python3 .claude/scripts/knowledge-base.py brief --for design-system --topic combat
    python3 .claude/scripts/knowledge-base.py use --id KB-001 --skill design-system --artifact design/gdd/combat.md
    python3 .claude/scripts/knowledge-base.py consumers --stale
    python3 .claude/scripts/knowledge-base.py diff

Base: design/knowledge-base.json. It is a reference, not evidence: an entry
keeps its sources, and a consumer re-checks them before citing them as fact.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

BASE = Path("design/knowledge-base.json")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def load(root: Path) -> dict:
    path = root / BASE
    if not path.is_file():
        return {"updated": "", "entries": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"knowledge-base: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"knowledge-base: {path} is not a JSON object")
    data.setdefault("entries", [])
    return data


def save(root: Path, data: dict) -> Path:
    path = root / BASE
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated"] = date.today().isoformat()
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def next_id(entries: list[dict]) -> str:
    numbers = [int(match.group(1)) for entry in entries if (match := re.fullmatch(r"KB-(\d+)", str(entry.get("id", ""))))]
    return f"KB-{(max(numbers) + 1) if numbers else 1:03d}"


def find(data: dict, entry_id: str) -> dict:
    entry = next((item for item in data["entries"] if item.get("id") == entry_id), None)
    if entry is None:
        raise SystemExit(f"knowledge-base: no entry {entry_id}")
    return entry


def ingest(root: Path, scan_arg: str) -> int:
    scan_path = Path(scan_arg)
    if not scan_path.is_absolute():
        scan_path = root / scan_arg
    try:
        scan = json.loads(scan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"knowledge-base: cannot read scan {scan_path}: {error}") from error
    data = load(root)
    known = {normalize(entry.get("insight", "")) for entry in data["entries"]}
    added = 0
    today = date.today().isoformat()
    for proposal in scan.get("proposals") or []:
        if not isinstance(proposal, dict):
            continue
        insight = str(proposal.get("proposal", "")).strip()
        if not insight or normalize(insight) in known:
            continue
        known.add(normalize(insight))
        data["entries"].append(
            {
                "id": next_id(data["entries"]),
                "topic": str(scan.get("sector", "")).strip(),
                "insight": insight,
                "detail": "",
                "sources": [str(item) for item in proposal.get("evidence") or []],
                "scan": scan_arg,
                "confidence": str(proposal.get("confidence", "Low")),
                "status": "active",
                "version": 1,
                "created": today,
                "revised": today,
                "history": [],
                "consumers": [],
            }
        )
        added += 1
    path = save(root, data)
    print(f"ingest: {path}: {added} new entries ({len(data['entries'])} total)")
    return 0


def add(root: Path, args: argparse.Namespace) -> int:
    data = load(root)
    today = date.today().isoformat()
    entry = {
        "id": next_id(data["entries"]),
        "topic": args.topic,
        "insight": args.insight,
        "detail": args.detail or "",
        "sources": args.source or [],
        "scan": args.scan or "",
        "confidence": args.confidence,
        "status": "active",
        "version": 1,
        "created": today,
        "revised": today,
        "history": [],
        "consumers": [],
    }
    data["entries"].append(entry)
    save(root, data)
    print(f"{entry['id']}: added ({entry['topic']})")
    return 0


def revise(root: Path, entry_id: str, insight: str, reason: str, as_deprecate: bool) -> int:
    data = load(root)
    entry = find(data, entry_id)
    today = date.today().isoformat()
    entry.setdefault("history", []).append(
        {
            "date": today,
            "version": entry.get("version", 1),
            "insight": entry.get("insight", ""),
            "reason": reason or ("deprecated" if as_deprecate else "revised"),
        }
    )
    if insight:
        entry["insight"] = insight
    entry["version"] = int(entry.get("version", 1)) + 1
    entry["status"] = "deprecated" if as_deprecate else "revised"
    entry["revised"] = today
    save(root, data)
    stale = [
        consumer for consumer in entry.get("consumers", [])
        if int(consumer.get("version", 0)) < entry["version"]
    ]
    print(f"{entry_id}: v{entry['version']} {entry['status']} - {len(stale)} stale consumer(s)")
    return 0


def listing(root: Path, args: argparse.Namespace) -> int:
    data = load(root)
    entries = [
        entry for entry in data["entries"]
        if (not args.topic or normalize(args.topic) in normalize(entry.get("topic", "")) + " " + normalize(entry.get("insight", "")))
        and (not args.status or entry.get("status") == args.status)
    ]
    if args.json:
        print(json.dumps(entries, indent=2, ensure_ascii=False))
        return 0
    for entry in entries:
        print(
            f"{entry['id']} v{entry.get('version', 1)} [{entry.get('confidence')}] "
            f"{entry.get('status')}: {entry.get('topic')} - {entry.get('insight')}"
        )
    if not entries:
        print("(no entries)")
    return 0


def brief(root: Path, skill: str, topic: str, limit: int) -> int:
    data = load(root)
    entries = [
        entry for entry in data["entries"]
        if entry.get("status") in ("active", "revised")
        and (not topic or normalize(topic) in normalize(entry.get("topic", "")) + " " + normalize(entry.get("insight", "")))
    ]
    entries.sort(key=lambda entry: (entry.get("status") == "revised", entry.get("confidence") != "High"))
    entries = entries[:limit]
    print(f"## Knowledge base brief for {skill} ({len(entries)} entr{'y' if len(entries) == 1 else 'ies'})")
    for entry in entries:
        mark = f", revised v{entry.get('version')}" if entry.get("status") == "revised" else ""
        print(f"- {entry['id']} [{entry.get('confidence')}{mark}] {entry.get('topic')}: {entry.get('insight')}")
    if not entries:
        print("(no matching learning yet - run /spy first, then ingest its scan)")
    print("Cite the KB id when you use one; record it with `use`; re-check its sources before treating it as fact.")
    return 0


def use(root: Path, entry_id: str, skill: str, artifact: str) -> int:
    data = load(root)
    entry = find(data, entry_id)
    today = date.today().isoformat()
    consumers = entry.setdefault("consumers", [])
    existing = next(
        (item for item in consumers if item.get("skill") == skill and item.get("artifact") == artifact),
        None,
    )
    if existing is not None:
        existing.update({"date": today, "version": entry.get("version", 1)})
    else:
        consumers.append(
            {"skill": skill, "artifact": artifact, "date": today, "version": entry.get("version", 1)}
        )
    save(root, data)
    print(f"{entry_id}: used by {skill} ({artifact or 'no artifact'}) at v{entry.get('version', 1)}")
    return 0


def consumers(root: Path, args: argparse.Namespace) -> int:
    data = load(root)
    rows = []
    for entry in data["entries"]:
        if args.id and entry.get("id") != args.id:
            continue
        for consumer in entry.get("consumers", []):
            stale = int(consumer.get("version", 0)) < int(entry.get("version", 1))
            if args.stale and not stale:
                continue
            rows.append(
                {
                    "entry": entry["id"],
                    "version": entry.get("version", 1),
                    "skill": consumer.get("skill"),
                    "artifact": consumer.get("artifact"),
                    "used_version": consumer.get("version"),
                    "stale": stale,
                }
            )
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        flag = "STALE" if row["stale"] else "ok"
        print(
            f"{row['entry']} v{row['version']} <- {row['skill']} "
            f"({row['artifact'] or 'no artifact'}) at v{row['used_version']}: {flag}"
        )
    if not rows:
        print("(no consumers recorded)")
    return 0


def diff(root: Path) -> int:
    path = root / BASE
    previous_path = root / "design/knowledge-base.previous.json"
    if not path.is_file():
        print("knowledge-base: no base yet")
        return 0
    data = load(root)
    previous = {"entries": []}
    if previous_path.is_file():
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
    before = {entry.get("id"): entry for entry in previous.get("entries", [])}
    after = {entry.get("id"): entry for entry in data["entries"]}
    added = sorted(set(after) - set(before))
    revised = [
        entry_id for entry_id in sorted(set(after) & set(before))
        if int(after[entry_id].get("version", 1)) != int(before[entry_id].get("version", 1))
        or after[entry_id].get("status") != before[entry_id].get("status")
    ]
    print(f"ADDED: {', '.join(added) or 'none'}")
    print(f"REVISED: {', '.join(revised) or 'none'}")
    path.with_name("knowledge-base.previous.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared learning base for skills and agents.")
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".")

    ingest_parser = sub.add_parser("ingest", parents=[common], help="turn a spy scan's proposals into entries")
    ingest_parser.add_argument("--scan", required=True)

    add_parser = sub.add_parser("add", parents=[common], help="add one entry")
    add_parser.add_argument("--topic", required=True)
    add_parser.add_argument("--insight", required=True)
    add_parser.add_argument("--detail", default="")
    add_parser.add_argument("--source", action="append", default=[])
    add_parser.add_argument("--scan", default="")
    add_parser.add_argument("--confidence", default="Medium", choices=("High", "Medium", "Low"))

    revise_parser = sub.add_parser("revise", parents=[common], help="improve or modify an entry")
    revise_parser.add_argument("--id", required=True)
    revise_parser.add_argument("--insight", default="")
    revise_parser.add_argument("--reason", default="")

    deprecate_parser = sub.add_parser("deprecate", parents=[common], help="keep the entry but stop using it")
    deprecate_parser.add_argument("--id", required=True)
    deprecate_parser.add_argument("--reason", required=True)

    list_parser = sub.add_parser("list", parents=[common], help="list entries")
    list_parser.add_argument("--topic", default="")
    list_parser.add_argument("--status", default="")
    list_parser.add_argument("--json", action="store_true")

    brief_parser = sub.add_parser("brief", parents=[common], help="compact block for a skill")
    brief_parser.add_argument("--for", dest="skill", required=True)
    brief_parser.add_argument("--topic", default="")
    brief_parser.add_argument("--limit", type=int, default=12)

    use_parser = sub.add_parser("use", parents=[common], help="record that a skill consumed an entry")
    use_parser.add_argument("--id", required=True)
    use_parser.add_argument("--skill", required=True)
    use_parser.add_argument("--artifact", default="")

    consumers_parser = sub.add_parser("consumers", parents=[common], help="who used what, and who is stale")
    consumers_parser.add_argument("--id", default="")
    consumers_parser.add_argument("--stale", action="store_true")
    consumers_parser.add_argument("--json", action="store_true")

    sub.add_parser("diff", parents=[common], help="added/revised since the previous snapshot")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "ingest":
        return ingest(root, args.scan)
    if args.command == "add":
        return add(root, args)
    if args.command == "revise":
        return revise(root, args.id, args.insight, args.reason, as_deprecate=False)
    if args.command == "deprecate":
        return revise(root, args.id, "", args.reason, as_deprecate=True)
    if args.command == "list":
        return listing(root, args)
    if args.command == "brief":
        return brief(root, args.skill, args.topic, args.limit)
    if args.command == "use":
        return use(root, args.id, args.skill, args.artifact)
    if args.command == "consumers":
        return consumers(root, args)
    return diff(root)


if __name__ == "__main__":
    import sys

    sys.exit(main())
