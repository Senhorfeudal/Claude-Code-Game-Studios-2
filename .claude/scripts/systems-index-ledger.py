#!/usr/bin/env python3
"""Systems index ledger for /map-systems: scan, compare and report.

/map-systems writes design/gdd/systems-index.md, a hand-authored table of every
system with its layer, priority, status, GDD file and dependencies. This script
keeps a machine view of that index, so a later run can tell a new system from a
renamed one, see a priority or dependency change, and catch the index drifting
from the GDDs on disk.

Ledger path:
    design/gdd/systems-index-ledger.json

Ledger schema (`first_seen`, `transition`, `previous_name` and `changes` are
filled by `diff --write`):
{
  "kind": "systems-index-ledger",
  "date": "2026-12-14",
  "source": "design/gdd/systems-index.md",
  "systems": [
    {"name": "Combat System", "gdd": "design/gdd/combat.md",
     "layer": "Core", "priority": "MVP", "status": "In Design",
     "dependencies": ["Health System", "Input System"],
     "first_seen": "2026-12-01", "transition": "renamed",
     "previous_name": "Combat", "changes": ["priority: MVP -> Alpha"]}
  ],
  "counts": {
    "total": 1,
    "by_layer": {"Core": 1},
    "by_priority": {"MVP": 1},
    "by_status": {"In Design": 1}
  },
  "issues": [
    {"check": "dangling-dependency", "system": "Combat System",
     "dependency": "Ghost System", "message": "..."}
  ],
  "ledger": {
    "previous": "design/gdd/systems-index-ledger.previous.json",
    "counts": {"added": 0, "removed": 0, "renamed": 1, "changed": 0,
               "unchanged": 0},
    "removed": [{"name": "Old System", "gdd": "design/gdd/old.md", "...": "..."}]
  }
}

Identity across runs is the normalized system name: case, surrounding
whitespace, markdown emphasis/backticks, placeholder brackets and a trailing
"(inferred)" marker are ignored. A name that disappears is matched to a new name
as RENAMED when the two share a GDD file or the same row position; otherwise it
is ADDED/REMOVED. A matched system is CHANGED when its layer, priority, status
or dependency set differs, and UNCHANGED otherwise.

`scan` reports and never edits the index: duplicate names, a dependency naming a
system that is not in the index (dangling), dependency cycles (the cycle members
are named), a GDD file in design/gdd/ with no index row, and an index row naming
a GDD file that does not exist. The index stays authoritative; `status` is the
same report read from the saved ledger.

Usage:
    python3 .claude/scripts/systems-index-ledger.py scan
    python3 .claude/scripts/systems-index-ledger.py scan --write
    python3 .claude/scripts/systems-index-ledger.py diff design/gdd/systems-index-ledger.json --write
    python3 .claude/scripts/systems-index-ledger.py diff NEW.json --previous OLD.json --json
    python3 .claude/scripts/systems-index-ledger.py status

`scan --write` keeps the previous ledger as
design/gdd/systems-index-ledger.previous.json, and `diff` uses it when
`--previous` is omitted, so the two commands can run back to back.

Exit codes: 0 always for scan/status/diff (issues are reported, not gated);
2 on a missing or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from pathlib import Path

LEDGER_NAME = "systems-index-ledger.json"
PREVIOUS_NAME = "systems-index-ledger.previous.json"
SOURCE = "design/gdd/systems-index.md"
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
LAYER_ORDER = ("Foundation", "Core", "Feature", "Presentation", "Polish")
PRIORITY_ORDER = ("MVP", "Vertical Slice", "Alpha", "Full Vision")
CHECK_ORDER = (
    "duplicate-name",
    "dependency-cycle",
    "dangling-dependency",
    "gdd-missing",
    "gdd-without-row",
)
TRANSITIONS = ("added", "removed", "renamed", "changed", "unchanged")
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clean_cell(value: object) -> str:
    text = normalize(value)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return text.replace("`", "").replace("**", "").strip()


def name_key(value: object) -> str:
    text = clean_cell(value).strip("[]")
    text = re.sub(r"\s*\((?:inferred|inferida)\)\s*$", "", text, flags=re.IGNORECASE)
    return normalize(text).casefold()


def norm_path(value: object) -> str:
    text = normalize(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def norm_gdd(value: object) -> str:
    text = clean_cell(value)
    if text.casefold() in EMPTY_CELLS:
        return ""
    text = norm_path(text)
    if "/" not in text:
        text = f"design/gdd/{text}"
    return text


def split_dependencies(value: object) -> list[str]:
    text = clean_cell(value)
    if text.casefold().startswith("depends on:"):
        text = text[len("depends on:"):].strip()
    dependencies: list[str] = []
    for part in re.split(r"[,;]", text):
        dependency = part.strip()
        if dependency.casefold() in EMPTY_CELLS:
            continue
        dependencies.append(dependency)
    return dependencies


def ordered_counts(values: Iterator[str] | list[str], preferred: tuple[str, ...]) -> dict[str, int]:
    counter: dict[str, int] = defaultdict(int)
    for value in values:
        counter[value] += 1
    order = [key for key in preferred if key in counter]
    order.extend(sorted(key for key in counter if key not in preferred))
    return {key: counter[key] for key in order}


def tally(systems: list[dict]) -> dict:
    return {
        "total": len(systems),
        "by_layer": ordered_counts(
            [system.get("layer") or "Unassigned" for system in systems], LAYER_ORDER
        ),
        "by_priority": ordered_counts(
            [system.get("priority") or "Unassigned" for system in systems], PRIORITY_ORDER
        ),
        "by_status": ordered_counts(
            [system.get("status") or "Unassigned" for system in systems], ()
        ),
    }


def parse_enumeration(lines: list[str]) -> list[dict] | None:
    """Rows of the first table whose header has a System Name column."""
    header: list[str] | None = None
    rows: list[dict] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if header is not None:
                break
            continue
        cells = [clean_cell(cell) for cell in stripped.strip("|").split("|")]
        if header is None:
            lowered = [cell.casefold() for cell in cells]
            if "system name" in lowered:
                header = lowered
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append(
            {column: (cells[index] if index < len(cells) else "")
             for index, column in enumerate(header)}
        )
    return rows if header is not None else None


def match_system(candidate: str, keys: list[str]) -> str | None:
    key = name_key(candidate)
    if key in keys:
        return key
    best: str | None = None
    for known in keys:
        if not key.startswith(known):
            continue
        if len(key) > len(known) and key[len(known)].isalnum():
            continue
        if best is None or len(known) > len(best):
            best = known
    return best


def parse_layers(lines: list[str], names: list[str]) -> dict[str, str]:
    """Map a normalized system name to the layer heading it is listed under."""
    keys = [name_key(name) for name in names]
    layers: dict[str, str] = {}
    inside = False
    layer = ""
    for line in lines:
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            if level <= 2:
                inside = title.casefold().startswith("dependency map")
                layer = ""
            elif inside and level == 3:
                found = re.match(r"^(.*?)\s+layer\b", title, re.IGNORECASE)
                layer = (found.group(1) if found else title).strip()
            elif inside:
                layer = ""
            continue
        if not inside or not layer:
            continue
        item = re.match(r"^\s*(?:\d+\.|[-*])\s+(.*)$", line)
        if not item:
            continue
        candidate = re.split(r"\s+[—–-]\s+", item.group(1), maxsplit=1)[0]
        key = match_system(candidate, keys)
        if key and key not in layers:
            layers[key] = layer
    return layers


def build_systems(rows: list[dict], layers: dict[str, str]) -> list[dict]:
    systems: list[dict] = []
    for row in rows:
        name = normalize(row.get("system name"))
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        systems.append(
            {
                "name": name,
                "gdd": norm_gdd(row.get("design doc")),
                "layer": layers.get(name_key(name), "Unassigned"),
                "priority": normalize(row.get("priority")),
                "status": normalize(row.get("status")),
                "dependencies": split_dependencies(row.get("depends on")),
            }
        )
    return systems


def strongly_connected(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """Kosaraju's algorithm, iterative, deterministic on sorted nodes."""
    order: list[str] = []
    visited: set[str] = set()
    for start in nodes:
        if start in visited:
            continue
        visited.add(start)
        stack: list[tuple[str, Iterator[str]]] = [
            (start, iter(sorted(edges.get(start, ()))))
        ]
        while stack:
            node, iterator = stack[-1]
            for neighbor in iterator:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append((neighbor, iter(sorted(edges.get(neighbor, ())))))
                    break
            else:
                order.append(node)
                stack.pop()
    reverse: dict[str, set[str]] = {node: set() for node in nodes}
    for node in nodes:
        for neighbor in edges.get(node, ()):
            reverse.setdefault(neighbor, set()).add(node)
    assigned: set[str] = set()
    components: list[list[str]] = []
    for start in reversed(order):
        if start in assigned:
            continue
        component: list[str] = []
        stack = [start]
        assigned.add(start)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in sorted(reverse.get(node, ())):
                if neighbor not in assigned:
                    assigned.add(neighbor)
                    stack.append(neighbor)
        components.append(sorted(component))
    return components


def analyze(systems: list[dict], root: Path | None) -> list[dict]:
    issues: list[dict] = []
    keys = [name_key(system["name"]) for system in systems]
    display: dict[str, str] = {}
    for system, key in zip(systems, keys, strict=True):
        display.setdefault(key, system["name"])

    grouped: dict[str, list[int]] = defaultdict(list)
    for row, key in enumerate(keys, 1):
        grouped[key].append(row)
    for key, rows in grouped.items():
        if len(rows) > 1:
            issues.append(
                {
                    "check": "duplicate-name",
                    "name": display[key],
                    "rows": rows,
                    "message": f"{display[key]!r} appears in rows "
                               f"{', '.join(str(row) for row in rows)}",
                }
            )

    known = set(keys)
    for system in systems:
        for dependency in system["dependencies"]:
            if name_key(dependency) not in known:
                issues.append(
                    {
                        "check": "dangling-dependency",
                        "system": system["name"],
                        "dependency": dependency,
                        "message": f"{system['name']} depends on {dependency!r}, "
                                   "which is not in the index",
                    }
                )

    edges: dict[str, set[str]] = {key: set() for key in known}
    for system in systems:
        key = name_key(system["name"])
        for dependency in system["dependencies"]:
            dependency_key = name_key(dependency)
            if dependency_key in known:
                edges[key].add(dependency_key)
    for component in strongly_connected(sorted(known), edges):
        if len(component) == 1 and component[0] not in edges.get(component[0], set()):
            continue
        members = [display.get(key, key) for key in component]
        issues.append(
            {
                "check": "dependency-cycle",
                "members": members,
                "message": "dependency cycle among: " + ", ".join(members),
            }
        )

    if root is not None:
        referenced: set[str] = set()
        for system in systems:
            gdd = norm_path(system.get("gdd"))
            if not gdd:
                continue
            referenced.add(gdd)
            if not (root / gdd).is_file():
                issues.append(
                    {
                        "check": "gdd-missing",
                        "system": system["name"],
                        "gdd": gdd,
                        "message": f"{system['name']} names {gdd}, which does not exist",
                    }
                )
        if (root / "design/gdd").is_dir():
            for path in sorted((root / "design/gdd").glob("*.md")):
                if NON_SYSTEM_GDD.match(path.name):
                    continue
                relative = path.relative_to(root).as_posix()
                if relative not in referenced:
                    issues.append(
                        {
                            "check": "gdd-without-row",
                            "gdd": relative,
                            "message": f"{relative} has no row in the systems index",
                        }
                    )

    order = {check: index for index, check in enumerate(CHECK_ORDER)}
    issues.sort(key=lambda issue: (order.get(issue["check"], len(order)), issue["message"]))
    return issues


def prepare(ledger: dict) -> dict:
    ledger.setdefault("kind", "systems-index-ledger")
    ledger.setdefault("date", "")
    ledger.setdefault("source", SOURCE)
    ledger.setdefault("systems", [])
    for system in ledger["systems"]:
        system.setdefault("name", "")
        system.setdefault("gdd", "")
        system.setdefault("layer", "")
        system.setdefault("priority", "")
        system.setdefault("status", "")
        dependencies = system.setdefault("dependencies", [])
        if not isinstance(dependencies, list):
            system["dependencies"] = [normalize(dependencies)]
        system.setdefault("first_seen", ledger["date"])
    ledger.setdefault("counts", tally(ledger["systems"]))
    ledger.setdefault("issues", [])
    return ledger


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"systems-index-ledger: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"systems-index-ledger: {path} is not a JSON object")
    return prepare(data)


def write_ledger(path: Path, ledger: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def scan(root: Path, write: bool, as_json: bool) -> int:
    source = root / SOURCE
    if not source.is_file():
        raise SystemExit(
            f"systems-index-ledger: {source} not found; run /map-systems first"
        )
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    rows = parse_enumeration(lines)
    if rows is None:
        raise SystemExit(
            f"systems-index-ledger: no Systems Enumeration table in {source}"
        )
    layers = parse_layers(lines, [row.get("system name", "") for row in rows])
    systems = build_systems(rows, layers)
    issues = analyze(systems, root)
    ledger = {
        "kind": "systems-index-ledger",
        "date": date.today().isoformat(),
        "source": SOURCE,
        "systems": systems,
        "counts": tally(systems),
        "issues": issues,
    }
    path = root / "design/gdd" / LEDGER_NAME
    archived = False
    if write:
        if path.is_file():
            path.with_name(PREVIOUS_NAME).write_text(
                path.read_text(encoding="utf-8"), encoding="utf-8"
            )
            archived = True
        write_ledger(path, ledger)

    if as_json:
        print(json.dumps(ledger, indent=2, ensure_ascii=False))
    else:
        print(f"## Systems index ledger scan: {SOURCE}")
        print(
            f"{ledger['counts']['total']} system(s) · "
            + " · ".join(f"{key} {value}" for key, value in ledger["counts"]["by_priority"].items())
        )
        for issue in issues:
            print(f"ISSUE {issue['check']}: {issue['message']}")
        if write:
            suffix = f" (previous kept as {PREVIOUS_NAME})" if archived else ""
            print(f"Wrote {path.relative_to(root).as_posix()}{suffix}")
    return 0


def default_previous(new_path: Path) -> Path | None:
    for name in (PREVIOUS_NAME, LEDGER_NAME):
        candidate = new_path.with_name(name)
        if candidate.is_file() and candidate.resolve() != new_path.resolve():
            return candidate
    return None


def changes_between(prior: dict, system: dict) -> list[str]:
    changes: list[str] = []
    for field in ("layer", "priority", "status"):
        before = normalize(prior.get(field))
        after = normalize(system.get(field))
        if before.casefold() != after.casefold():
            changes.append(f"{field}: {before or '-'} -> {after or '-'}")
    before_deps = {name_key(dep): normalize(dep) for dep in prior.get("dependencies", [])}
    after_deps = {name_key(dep): normalize(dep) for dep in system.get("dependencies", [])}
    added = sorted(after_deps[key] for key in after_deps.keys() - before_deps.keys())
    removed = sorted(before_deps[key] for key in before_deps.keys() - after_deps.keys())
    if added:
        changes.append("dependencies added: " + ", ".join(added))
    if removed:
        changes.append("dependencies removed: " + ", ".join(removed))
    return changes


def root_for(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.parent.name == "gdd" and resolved.parent.parent.name == "design":
        return resolved.parent.parent.parent
    return Path(".")


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = load(new_path)
    if previous_path is not None and not previous_path.is_file():
        raise SystemExit(f"systems-index-ledger: previous ledger not found: {previous_path}")
    if previous_path is None:
        previous_path = default_previous(new_path)
    if previous_path is not None and previous_path.resolve() == new_path.resolve():
        raise SystemExit("systems-index-ledger: --previous must differ from the ledger being compared")
    previous = load(previous_path) if previous_path and previous_path.is_file() else None
    new_systems = new["systems"]
    prev_systems = (previous or {}).get("systems", [])
    date_seen = new.get("date") or date.today().isoformat()

    prev_by_key: dict[str, int] = {}
    for index, system in enumerate(prev_systems):
        prev_by_key.setdefault(name_key(system.get("name")), index)
    prev_keys = {name_key(system.get("name")) for system in prev_systems}
    new_keys = {name_key(system.get("name")) for system in new_systems}

    matched: set[int] = set()
    pending: list[int] = []
    transitions: dict[int, str] = {}
    details: dict[int, dict] = {}

    for index, system in enumerate(new_systems):
        prior_index = prev_by_key.get(name_key(system.get("name")))
        if prior_index is not None and prior_index not in matched:
            matched.add(prior_index)
            prior = prev_systems[prior_index]
            changes = changes_between(prior, system)
            transitions[index] = "changed" if changes else "unchanged"
            details[index] = {"changes": changes}
            system["first_seen"] = prior.get("first_seen") or date_seen
        else:
            pending.append(index)

    used = set(matched)
    for index in pending:
        system = new_systems[index]
        key = name_key(system.get("name"))
        gdd = norm_path(system.get("gdd"))
        candidate: int | None = None
        reason = ""
        if gdd:
            for prior_index, prior in enumerate(prev_systems):
                if prior_index in used:
                    continue
                if norm_path(prior.get("gdd")) == gdd and name_key(prior.get("name")) not in new_keys:
                    candidate, reason = prior_index, "same GDD"
                    break
        if candidate is None and index < len(prev_systems):
            prior_index = index
            prior = prev_systems[prior_index]
            if (
                prior_index not in used
                and name_key(prior.get("name")) not in new_keys
                and key not in prev_keys
            ):
                candidate, reason = prior_index, "same row"
        if candidate is None:
            transitions[index] = "added"
            details[index] = {}
            system["first_seen"] = system.get("first_seen") or date_seen
            continue
        used.add(candidate)
        prior = prev_systems[candidate]
        transitions[index] = "renamed"
        details[index] = {
            "previous_name": normalize(prior.get("name")),
            "reason": reason,
            "changes": changes_between(prior, system),
        }
        system["first_seen"] = prior.get("first_seen") or date_seen

    counts: dict[str, int] = defaultdict(int)
    summary: list[tuple[int, str]] = []
    removed: list[dict] = []
    for index, system in enumerate(new_systems):
        transition = transitions[index]
        detail = details[index]
        counts[transition] += 1
        system["transition"] = transition
        if transition == "renamed":
            system["previous_name"] = detail["previous_name"]
            if detail["changes"]:
                system["changes"] = detail["changes"]
            suffix = (
                ": " + "; ".join(detail["changes"]) if detail["changes"] else ""
            )
            summary.append(
                (
                    0,
                    (
                        f"RENAMED  {detail['previous_name']} -> {system['name']} "
                        f"({detail['reason']}, row {index + 1}){suffix}"
                    ),
                )
            )
        elif transition == "changed":
            system["changes"] = detail["changes"]
            summary.append((2, f"CHANGED  {system['name']}: " + "; ".join(detail["changes"])))
        elif transition == "added":
            summary.append((1, f"ADDED    {system['name']} ({system['gdd'] or 'no GDD'})"))

    for prior_index, prior in enumerate(prev_systems):
        if prior_index in used:
            continue
        counts["removed"] += 1
        entry = {
            field: prior.get(field, "")
            for field in ("name", "gdd", "layer", "priority", "status")
        }
        entry["dependencies"] = list(prior.get("dependencies", []))
        removed.append(entry)
        summary.append((0, f"REMOVED  {entry['name']} ({entry['gdd'] or 'no GDD'})"))

    issues = analyze(new_systems, root_for(new_path))
    new["issues"] = issues
    new["counts"] = tally(new_systems)
    new["ledger"] = {
        "previous": norm_path(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in TRANSITIONS},
        "removed": removed,
    }
    if write:
        write_ledger(new_path, new)

    ordered = [line for _, line in sorted(summary, key=lambda item: item[0])]
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": new["ledger"],
                    "counts": new["counts"],
                    "issues": issues,
                    "summary": ordered,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"## Systems index ledger diff vs "
            f"{previous_path.name if previous_path else 'none'}"
        )
        for issue in issues:
            print(f"ISSUE {issue['check']}: {issue['message']}")
        print(
            " · ".join(f"{key.upper()} {counts.get(key, 0)}" for key in TRANSITIONS)
        )
        for line in ordered:
            print(f"- {line}")
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, as_json: bool) -> int:
    path = root / "design/gdd" / LEDGER_NAME
    if not path.is_file():
        raise SystemExit(
            f"systems-index-ledger: no {SOURCE.rsplit('/', 1)[0]}/{LEDGER_NAME} found; "
            "run scan --write first"
        )
    ledger = load(path)
    systems = ledger["systems"]
    issues = analyze(systems, root)
    counts = tally(systems)
    if as_json:
        print(
            json.dumps(
                {
                    "ledger": path.relative_to(root).as_posix(),
                    "date": ledger.get("date", ""),
                    "counts": counts,
                    "systems": systems,
                    "issues": issues,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    print(
        f"Systems index ledger: {path.relative_to(root).as_posix()} "
        f"({ledger.get('date', '')})"
    )
    print(
        f"{counts['total']} system(s) · "
        + " · ".join(f"{key} {value}" for key, value in counts["by_status"].items())
    )
    for system in systems:
        print(
            f"- [{system.get('status') or '?'}] {system['name']} "
            f"({system.get('layer') or '?'}, {system.get('priority') or '?'}, "
            f"{system.get('gdd') or 'no GDD'})"
        )
    for issue in issues:
        print(f"ISSUE {issue['check']}: {issue['message']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Systems index ledger operations for /map-systems."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="build the ledger from design/gdd/systems-index.md")
    scan_parser.add_argument("--root", default=".")
    scan_parser.add_argument("--write", action="store_true")
    scan_parser.add_argument("--json", action="store_true")

    diff_parser = sub.add_parser("diff", help="classify systems against the previous ledger")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="status overview of the saved ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "scan":
        return scan(Path(args.root).resolve(), args.write, args.json)
    if args.command == "diff":
        return diff(
            Path(args.ledger),
            Path(args.previous) if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
