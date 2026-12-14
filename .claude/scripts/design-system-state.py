#!/usr/bin/env python3
"""Authoring state for /design-system, one JSON file per GDD.

/design-system walks a GDD section by section, and a long walk only survives
compaction or a crash if what was already approved is recorded outside the
conversation. This script keeps that record. It never writes a GDD: it only
records the authoring state, next to the session checkpoint.

State file: production/session-state/design-system-<system>.json
(never under design/gdd/, which other skills glob as a GDD).

Schema:
    {
      "system": "combat",
      "gdd_path": "design/gdd/combat.md",
      "date": "2026-12-14",                  # last update
      "tier": "standard",
      "current_section": "Detailed Design",  # resume point, "" when complete
      "sections": [
        {
          "name": "Summary",
          "status": "pending",              # pending | drafted | approved
          "decisions": ["..."],
          "registry_entries": ["..."],
          "hash": ""                        # sha256 of the GDD when marked
        }
      ],
      "open_questions": ["..."],
      "history": [
        {
          "at": "2026-12-14T12:00:00",
          "action": "mark",
          "section": "Summary",
          "status": "approved",
          "snapshot": {"current_section": "...", "sections": {name: {...}}}
        }
      ]
    }

`history` keeps the state *before* each change, so `diff` can print what the
last mark changed. A section marked approved always carries a non-empty hash:
the GDD file is hashed at that moment, and `status` warns when the file no
longer matches the latest approval (the GDD changed afterwards, so that
section must be re-reviewed). Every earlier approval necessarily has an older
hash because later sections changed the file too, so the check anchors on the
latest approval instead of flagging all of them.

Sections default to the ones required at the resolved tier; pass `--sections`
with the exact list when the skill resolved a different set (optional GDD
sections, a conditional Formulas section).

Usage:
    python3 .claude/scripts/design-system-state.py init --system combat \\
        --gdd design/gdd/combat.md --tier standard
    python3 .claude/scripts/design-system-state.py mark --system combat \\
        --section Overview --status approved --decision "3-hit combo"
    python3 .claude/scripts/design-system-state.py status --system combat --json
    python3 .claude/scripts/design-system-state.py diff --system combat

Exit codes: 0 done, 1 state/GDD error, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

STATUSES = ("pending", "drafted", "approved")
TIERS = ("minimal", "standard", "full")
STATE_DIR = "production/session-state"
STATE_PREFIX = "design-system-"

# Summary is required at every tier and is not one of the eight template
# sections; Player Fantasy and Tuning Knobs are skipped at standard/minimal,
# and Formulas is conditional there (the skill passes --sections when needed).
COMMON_SECTIONS = [
    "Summary",
    "Overview",
    "Detailed Design",
    "Edge Cases",
    "Dependencies",
    "Acceptance Criteria",
]
TIER_SECTIONS = {
    "full": [
        "Summary",
        "Overview",
        "Player Fantasy",
        "Detailed Design",
        "Formulas",
        "Edge Cases",
        "Dependencies",
        "Tuning Knobs",
        "Acceptance Criteria",
    ],
    "standard": COMMON_SECTIONS,
    "minimal": COMMON_SECTIONS,
}


def slug(name: str) -> str:
    """Kebab-case id used in the state file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("design-system-state: the system name has no usable characters")
    return value


def state_path(root: Path, system: str) -> Path:
    return root / STATE_DIR / f"{STATE_PREFIX}{slug(system)}.json"


def store_gdd_path(root: Path, gdd: str) -> str:
    path = Path(gdd)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            return path.as_posix()
    return path.as_posix()


def gdd_file(root: Path, state: dict) -> Path:
    path = Path(state["gdd_path"])
    return path if path.is_absolute() else root / path


def gdd_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def short_hash(value: str) -> str:
    return value[:12] if value else "(none)"


def load(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"design-system-state: no state at {path} (run init first)")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"design-system-state: {path} is not a JSON object")
    data.setdefault("sections", [])
    data.setdefault("history", [])
    data.setdefault("open_questions", [])
    return data


def save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def new_section(name: str) -> dict:
    return {
        "name": name,
        "status": "pending",
        "decisions": [],
        "registry_entries": [],
        "hash": "",
    }


def find_section(state: dict, name: str) -> dict | None:
    for section in state["sections"]:
        if section["name"] == name:
            return section
    lowered = name.strip().lower()
    matches = [section for section in state["sections"] if section["name"].lower() == lowered]
    return matches[0] if len(matches) == 1 else None


def resume_point(state: dict) -> str:
    """First section that is not approved yet: a drafted section still needs its approval."""
    for section in state["sections"]:
        if section.get("status") != "approved":
            return section["name"]
    return ""


def snapshot(state: dict) -> dict:
    return {
        "current_section": state.get("current_section", ""),
        "sections": {
            section["name"]: {
                "status": section.get("status", "pending"),
                "hash": section.get("hash", ""),
                "decisions": list(section.get("decisions", [])),
                "registry_entries": list(section.get("registry_entries", [])),
            }
            for section in state["sections"]
        },
    }


def parse_sections(value: str) -> list[str]:
    names: list[str] = []
    for raw in value.split(","):
        name = raw.strip()
        if name and name not in names:
            names.append(name)
    if not names:
        raise SystemExit("design-system-state: --sections listed no section name")
    return names


def latest_approved(state: dict) -> dict | None:
    """The approved section whose approval is the most recent, per history."""
    by_name = {section["name"]: section for section in state["sections"]}
    for entry in reversed(state.get("history", [])):
        if entry.get("action") == "mark" and entry.get("status") == "approved":
            section = by_name.get(entry.get("section", ""))
            if section is not None and section.get("status") == "approved":
                return section
    approved = [section for section in state["sections"] if section.get("status") == "approved"]
    return approved[-1] if approved else None


def state_summary(state: dict, root: Path) -> dict:
    counts = {status: 0 for status in STATUSES}
    for section in state["sections"]:
        status = section.get("status", "pending")
        counts[status] = counts.get(status, 0) + 1
    file = gdd_file(root, state)
    current_hash = gdd_hash(file) if file.is_file() else ""
    stale: list[dict] = []
    latest = latest_approved(state)
    if latest is not None and current_hash and latest.get("hash") and latest["hash"] != current_hash:
        stale.append(
            {
                "section": latest["name"],
                "approved_hash": latest["hash"],
                "current_hash": current_hash,
            }
        )
    return {
        "system": state["system"],
        "gdd_path": state["gdd_path"],
        "tier": state.get("tier", ""),
        "date": state.get("date", ""),
        "current_section": state.get("current_section", ""),
        "resume": resume_point(state),
        "counts": counts,
        "sections": [
            {
                "name": section["name"],
                "status": section.get("status", "pending"),
                "hash": section.get("hash", ""),
                "decisions": list(section.get("decisions", [])),
                "registry_entries": list(section.get("registry_entries", [])),
            }
            for section in state["sections"]
        ],
        "open_questions": list(state.get("open_questions", [])),
        "gdd_hash": current_hash,
        "stale_approvals": stale,
    }


def init(root: Path, system: str, gdd: str, tier: str, sections: str | None, force: bool) -> int:
    path = state_path(root, system)
    if path.is_file() and not force:
        raise SystemExit(
            f"design-system-state: {path} already exists (pass --force to reset it, "
            "or run status to resume)"
        )
    names = parse_sections(sections) if sections else list(TIER_SECTIONS[tier])
    state = {
        "system": slug(system),
        "gdd_path": store_gdd_path(root, gdd),
        "date": date.today().isoformat(),
        "tier": tier,
        "current_section": names[0],
        "sections": [new_section(name) for name in names],
        "open_questions": [],
        "history": [],
    }
    save(path, state)
    print(f"init: {path} ({tier}, {len(names)} section(s), resume {names[0]})")
    return 0


def mark(
    root: Path,
    system: str,
    section_name: str,
    status: str,
    decision: str | None,
    registry_entry: str | None,
    open_question: str | None,
) -> int:
    path = state_path(root, system)
    state = load(path)
    section = find_section(state, section_name)
    if section is None:
        known = ", ".join(item["name"] for item in state["sections"])
        raise SystemExit(
            f"design-system-state: unknown section {section_name!r}; known sections: {known}"
        )

    before = snapshot(state)
    old_status = section.get("status", "pending")
    old_hash = section.get("hash", "")
    changed = old_status != status
    section["status"] = status

    if decision:
        section.setdefault("decisions", []).append(decision)
        changed = True
    if registry_entry:
        section.setdefault("registry_entries", []).append(registry_entry)
        changed = True
    if open_question:
        state.setdefault("open_questions", []).append(open_question)
        changed = True

    file = gdd_file(root, state)
    if status == "approved":
        if not file.is_file():
            raise SystemExit(
                f"design-system-state: cannot approve {section['name']!r}: "
                f"GDD not found at {file}"
            )
        new_hash = gdd_hash(file)
        if not new_hash:
            raise SystemExit(
                f"design-system-state: cannot approve {section['name']!r}: "
                f"the hash of {file} is empty"
            )
    elif status == "drafted":
        new_hash = gdd_hash(file) if file.is_file() else ""
    else:  # pending: a reset carries no approval hash
        new_hash = ""
    section["hash"] = new_hash
    if new_hash != old_hash:
        changed = True

    if not changed:
        print(f"{section['name']}: unchanged ({status})")
        return 0

    state["date"] = date.today().isoformat()
    state["history"].append(
        {
            "at": datetime.now().isoformat(timespec="seconds"),
            "action": "mark",
            "section": section["name"],
            "status": status,
            "snapshot": before,
        }
    )
    state["current_section"] = resume_point(state)
    save(path, state)
    resume = state["current_section"] or "complete"
    print(f"{section['name']}: {old_status} → {status} (resume: {resume})")
    return 0


def print_status(data: dict) -> None:
    counts = data["counts"]
    print(f"design-system-state: {data['system']}")
    print(f"  GDD: {data['gdd_path']}")
    print(f"  Tier: {data['tier'] or '(not recorded)'} · Updated: {data['date']}")
    print(f"  Resume: {data['resume'] or 'complete'}")
    print("  Sections:")
    for section in data["sections"]:
        print(f"    [{section['status']:<8}] {section['name']}")
    print(
        f"  {counts['approved']} approved · {counts['drafted']} drafted · "
        f"{counts['pending']} pending"
    )
    for question in data["open_questions"]:
        print(f"  OPEN QUESTION: {question}")
    for stale in data["stale_approvals"]:
        print(
            f"  STALE: {stale['section']} was approved at GDD hash "
            f"{short_hash(stale['approved_hash'])} but the file is now "
            f"{short_hash(stale['current_hash'])} → re-review it."
        )


def status(root: Path, system: str | None, as_json: bool) -> int:
    if system:
        data = state_summary(load(state_path(root, system)), root)
        if as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print_status(data)
        return 0

    files = sorted((root / STATE_DIR).glob(f"{STATE_PREFIX}*.json"))
    if not files:
        raise SystemExit(f"design-system-state: no {STATE_PREFIX}*.json under {root / STATE_DIR}")
    rows = [state_summary(load(path), root) for path in files]
    if as_json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    for row in rows:
        counts = row["counts"]
        total = len(row["sections"])
        print(
            f"{row['system']}: {counts['approved']}/{total} approved · "
            f"{counts['drafted']} drafted · resume {row['resume'] or 'complete'}"
        )
    return 0


def diff(root: Path, system: str, as_json: bool) -> int:
    state = load(state_path(root, system))
    history = state.get("history", [])
    if not history:
        print(f"{state['system']}: no previous snapshot (nothing marked yet)")
        return 0
    entry = history[-1]
    before = entry.get("snapshot") or {}
    before_sections = before.get("sections", {})
    changes: list[str] = []

    for section in state["sections"]:
        name = section["name"]
        old = before_sections.get(name, {})
        old_status = old.get("status", "(new)")
        if old_status != section.get("status"):
            changes.append(f"{name}: {old_status} → {section.get('status')}")
        old_hash = old.get("hash", "")
        if old_hash != section.get("hash", ""):
            changes.append(
                f"{name} hash: {short_hash(old_hash)} → {short_hash(section.get('hash', ''))}"
            )
        old_decisions = old.get("decisions", [])
        for decision in section.get("decisions", [])[len(old_decisions):]:
            changes.append(f"{name} decision: + {decision}")
        old_registry = old.get("registry_entries", [])
        for registry_entry in section.get("registry_entries", [])[len(old_registry):]:
            changes.append(f"{name} registry entry: + {registry_entry}")

    old_current = before.get("current_section", "")
    current = state.get("current_section", "")
    if old_current != current:
        changes.append(
            f"current_section: {old_current or '(none)'} → {current or '(complete)'}"
        )

    last = {
        "at": entry.get("at", ""),
        "action": entry.get("action", ""),
        "section": entry.get("section"),
        "status": entry.get("status"),
    }
    if as_json:
        print(json.dumps({"system": state["system"], "last": last, "changes": changes}, indent=2))
        return 0
    print(f"design-system-state diff: {state['system']}")
    section = f" {last['section']}" if last["section"] else ""
    status = f" → {last['status']}" if last["status"] else ""
    print(f"  last change: {last['action']}{section}{status} at {last['at']}")
    for change in changes:
        print(f"- {change}")
    if not changes:
        print("- (no difference: the file already matches the last snapshot)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Authoring state for /design-system.")
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="create the state file for one system")
    init_parser.add_argument("--system", required=True)
    init_parser.add_argument("--gdd", required=True)
    init_parser.add_argument("--tier", default="standard", choices=TIERS)
    init_parser.add_argument(
        "--sections",
        help="comma-separated section names (default: the sections required at the tier)",
    )
    init_parser.add_argument("--force", action="store_true", help="reset an existing state file")
    init_parser.add_argument("--root", default=".")

    mark_parser = sub.add_parser("mark", help="record a status, decision or registry entry")
    mark_parser.add_argument("--system", required=True)
    mark_parser.add_argument("--section", required=True)
    mark_parser.add_argument("--status", required=True, choices=STATUSES)
    mark_parser.add_argument("--decision")
    mark_parser.add_argument("--registry-entry")
    mark_parser.add_argument("--open-question")
    mark_parser.add_argument("--root", default=".")

    status_parser = sub.add_parser("status", help="sections, counts and the resume point")
    status_parser.add_argument("--system")
    status_parser.add_argument("--json", action="store_true")
    status_parser.add_argument("--root", default=".")

    diff_parser = sub.add_parser("diff", help="what changed since the last mark")
    diff_parser.add_argument("--system", required=True)
    diff_parser.add_argument("--json", action="store_true")
    diff_parser.add_argument("--root", default=".")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "init":
        return init(root, args.system, args.gdd, args.tier, args.sections, args.force)
    if args.command == "mark":
        return mark(
            root,
            args.system,
            args.section,
            args.status,
            args.decision,
            args.registry_entry,
            args.open_question,
        )
    if args.command == "status":
        return status(root, args.system, args.json)
    return diff(root, args.system, args.json)


if __name__ == "__main__":
    sys.exit(main())
