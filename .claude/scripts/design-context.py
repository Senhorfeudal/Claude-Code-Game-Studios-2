#!/usr/bin/env python3
"""Build the design-review context pack and recommend depth from a risk score.

Instead of re-reading sibling GDDs by hand, the reviewer gets one compact pack:
the target's declared dependencies (with existence), the registry entries it
owns or references, the values of related systems, what changed since the last
review, and a risk score that recommends `solo` / `lean` / `full` plus the
specialists that must be consulted.

Usage:
    python3 .claude/scripts/design-context.py design/gdd/combat.md
    python3 .claude/scripts/design-context.py design/gdd/combat.md --json
    python3 .claude/scripts/design-context.py design/gdd/combat.md --limit 8
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SPECIALIST_SIGNALS = {
    ("combat", "damage", "health", "attack", "dps", "hit"): ["game-designer", "systems-designer"],
    ("gold", "cost", "price", "economy", "drop", "reward", "loot"): ["economy-designer"],
    ("ui", "hud", "menu", "screen", "button"): ["ux-designer", "ui-programmer"],
    ("ai ", "enemy", "pathfind", "behaviour", "behavior", "target"): ["ai-programmer"],
    ("multiplayer", "network", "sync", "replication"): ["network-programmer"],
    ("audio", "sound", "music", "sfx"): ["audio-director"],
    ("performance", "fps", "draw call", "memory"): ["performance-analyst"],
}


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def section(lines: list[str], name: str, limit: int) -> list[str]:
    collected: list[str] = []
    inside = False
    level = 0
    for line in lines:
        match = re.match(r"^(#+)\s+(.*)$", line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            if normalize_heading(match.group(2)) == normalize_heading(name):
                inside, level = True, len(match.group(1))
                continue
        elif inside and line.strip():
            collected.append(line.strip())
        if inside and len(collected) >= limit:
            break
    return collected


def dependencies(lines: list[str]) -> list[str]:
    names: list[str] = []
    inside = False
    for line in lines:
        match = re.match(r"^(#+)\s+(.*)$", line)
        if match:
            inside = normalize_heading(match.group(2)) == "dependencies"
            continue
        if not inside or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or re.fullmatch(r"[-: ]+", cells[0]):
            continue
        if cells[0].lower() in ("system", "this document references"):
            continue
        for cell in cells[:1]:
            for name in re.findall(r"[A-Za-z0-9_-]+", cell):
                names.append(name)
    return names


def resolve(name: str, gdd_dir: Path) -> Path | None:
    key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    for path in sorted(gdd_dir.glob("*.md")):
        if path.stem.lower() == key or path.stem.lower().startswith(key):
            return path
    return None


def registry_entries(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    entries: list[dict] = []
    current: dict | None = None
    referenced = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.match(r"^\s*-\s+name:\s*", raw):
            if current:
                entries.append(current)
            current = {"name": raw.split(":", 1)[1].strip(), "referenced_by": []}
            referenced = False
            continue
        if current is None:
            continue
        match = re.match(r"^\s+([A-Za-z_]+):\s*(.*)$", raw)
        if match:
            key, value = match.group(1), match.group(2).strip()
            referenced = key == "referenced_by"
            if referenced and value:
                current["referenced_by"].extend(re.findall(r"[\w./-]+", value))
            elif not referenced:
                current[key] = value
            continue
        if referenced:
            found = re.search(r"([\w./-]+\.(?:md|yaml))", raw)
            if found:
                current["referenced_by"].append(found.group(1))
    if current:
        entries.append(current)
    return entries


def rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def last_review_date(log: Path) -> str | None:
    if not log.is_file():
        return None
    dates = re.findall(
        r"^## Review\s*[—-]\s*(\d{4}-\d{2}-\d{2})",
        log.read_text(encoding="utf-8", errors="replace"),
        re.MULTILINE,
    )
    return max(dates) if dates else None


def last_commit_date(root: Path, relative: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%cs", "--", relative],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Design-review context pack and risk score.")
    parser.add_argument("doc", help="the GDD under review")
    parser.add_argument("--root", default=".")
    parser.add_argument("--limit", type=int, default=6, help="lines per related section")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    doc = Path(args.doc)
    if not doc.is_file():
        doc = root / args.doc
    if not doc.is_file():
        raise SystemExit(f"design-context: document not found: {args.doc}")
    lines = doc.read_text(encoding="utf-8", errors="replace").splitlines()
    gdd_dir = doc.parent

    dependency_names = dependencies(lines)
    resolved: list[tuple[str, Path | None]] = [
        (name, resolve(name, gdd_dir)) for name in dependency_names
    ]
    resolved = [(name, path) for name, path in resolved if path is None or path != doc]

    registry_path = root / "design/registry/entities.yaml"
    entries = registry_entries(registry_path)
    doc_ref = doc.relative_to(root).as_posix() if doc.is_relative_to(root) else doc.name
    owned = [
        entry for entry in entries
        if doc_ref in entry.get("source", "") or Path(entry.get("source", "")).name == doc.name
    ]
    referencing = [
        entry for entry in entries
        if entry not in owned
        and any(doc_ref in item or Path(item).name == doc.name for item in entry.get("referenced_by", []))
    ]

    log = doc.parent / "reviews" / f"{doc.stem}-review-log.md"
    reviewed_at = last_review_date(log)
    changed: list[tuple[str, str]] = []
    if reviewed_at:
        for _, path in resolved:
            if path is None:
                continue
            stamp = last_commit_date(root, path.relative_to(root).as_posix())
            if stamp and stamp > reviewed_at:
                changed.append((path.name, stamp))
        stamp = last_commit_date(root, registry_path.relative_to(root).as_posix()) if registry_path.is_relative_to(root) else None
        if stamp and stamp > reviewed_at:
            changed.append((registry_path.name, stamp))

    formulas = [
        line for line in section(lines, "Formulas", 200)
        if re.search(r"[=+\-*/^]", line)
    ]
    lower_text = "\n".join(lines).lower()
    specialists: list[str] = ["qa-lead"]
    for signals, roles in SPECIALIST_SIGNALS.items():
        if any(signal in lower_text for signal in signals):
            specialists.extend(roles)
    specialists = list(dict.fromkeys(specialists))

    size_kb = doc.stat().st_size / 1024
    points = 0
    points += 2 if size_kb > 40 else 1 if size_kb > 15 else 0
    points += 2 if len(formulas) > 5 else 1 if formulas else 0
    points += 2 if len(resolved) > 3 else 1 if resolved else 0
    points += 1 if owned or referencing else 0
    points += 1 if len(specialists) > 3 else 0
    points = min(points, 8)
    mode = "solo" if points <= 2 else "lean" if points <= 5 else "full"

    related = []
    for _, path in resolved:
        if path is None:
            continue
        related_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        related.append(
            {
                "file": rel(path, root),
                "summary": section(related_lines, "Summary", args.limit),
                "formulas": section(related_lines, "Formulas", args.limit),
                "acceptance": section(related_lines, "Acceptance Criteria", args.limit),
            }
        )

    pack = {
        "doc": doc_ref,
        "risk": points,
        "max_risk": 8,
        "recommended_mode": mode,
        "specialists": specialists,
        "dependencies": [
            {"name": name, "path": rel(path, root) if path else None}
            for name, path in resolved
        ],
        "registry": {"owned": owned, "referencing": referencing},
        "last_review": reviewed_at,
        "changed_since_review": [{"file": name, "date": stamp} for name, stamp in changed],
        "related": related,
    }

    if args.json:
        print(json.dumps(pack, indent=2, ensure_ascii=False))
        return 0

    print(f"# Design context pack — {doc_ref}")
    print(f"RISK: {points}/8 → review mode: {mode}")
    print(f"SPECIALISTS (mandatory): {', '.join(specialists)}")
    print(f"DEPENDENCIES ({len(resolved)}):")
    for name, path in resolved:
        print(f"- {'✓' if path else '✗'} {rel(path, root) if path else name + '.md NOT FOUND'}")
    print(f"REGISTRY: {len(owned)} owned, {len(referencing)} referencing this system")
    if reviewed_at:
        print(f"LAST REVIEW: {reviewed_at}")
        if changed:
            print("CHANGED SINCE REVIEW: " + ", ".join(f"{name} ({stamp})" for name, stamp in changed))
        else:
            print("CHANGED SINCE REVIEW: none")
    else:
        print("LAST REVIEW: none")
    for item in pack["related"]:
        print(f"\n## {item['file']}")
        for label, key in (("Summary", "summary"), ("Formulas", "formulas"), ("Acceptance Criteria", "acceptance")):
            if item[key]:
                print(f"### {label}")
                for line in item[key]:
                    print(f"- {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
