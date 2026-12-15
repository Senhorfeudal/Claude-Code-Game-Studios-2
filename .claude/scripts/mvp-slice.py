#!/usr/bin/env python3
"""Slice the systems index into Vertical slice / MVP / Full priority tiers.

/map-systems Phase 4 assigns priorities after the dependency map is approved.
Doing that by hand drifts: a system the core loop needs is left out of MVP, a
dependency is marked later than the system that needs it. This script reads
design/gdd/systems-index.md (systems, layers, priorities and dependencies) and
derives the three tiers from the core loop deterministically:

  - CORE: `--core "a,b"` names it, or it is inferred: the systems in the Core
    layer plus every system on a dependency path between two Core systems (a
    system reachable from a Core system that can also reach one). With no Core
    layer, MVP-priority systems seed it; with neither, the systems nothing
    depends on do.
  - MVP: the dependency closure of the core set -- every system the core loop
    needs, directly or transitively.
  - Vertical slice: the MVP closure minus its STUBS. A stub is a system outside
    the core set whose direct dependents are all outside the core set: it is
    only pulled in by deeper layers, so the smallest playable set can stand in
    for it. A stub is listed, never silently dropped, and every kept system
    that still depends on one is reported as a HOLE.
  - Full: every remaining system, grouped by layer.

Holes are checked against the tier and the tiers before it (Vertical slice,
then MVP, then Full), so a Full system depending on an MVP system is the
normal direction and not a hole, while a dependency missing from the index is.
Each tier also reports what it UNLOCKS: the systems outside it that directly
depend on one of its systems.

The index is authoritative: this script observes, it never edits it.

Usage:
    python3 .claude/scripts/mvp-slice.py --root .
    python3 .claude/scripts/mvp-slice.py --root . --core "Combat,Player Controller"
    python3 .claude/scripts/mvp-slice.py --root . --json
    python3 .claude/scripts/mvp-slice.py --root . --core "Combat" --json

Exit codes: 0 done (holes are warnings), 2 the index is missing or --core names
a system that is not in it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

INDEX = "design/gdd/systems-index.md"
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
LAYER_ORDER = ("Foundation", "Core", "Feature", "Presentation", "Polish", "Unassigned")
TIER_LABELS = (
    ("vertical-slice", "Vertical slice"),
    ("mvp", "MVP"),
    ("full", "Full"),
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


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                break
            if re.sub(r"\s+", " ", heading.group(2)).strip().casefold() == name.casefold():
                inside, level = True, len(heading.group(1))
                continue
        if inside:
            collected.append((number, line))
    return collected


def tables(
    section_lines: list[tuple[int, str]],
) -> list[tuple[int, list[str], list[tuple[int, list[str]]]]]:
    found: list[tuple[int, list[str], list[tuple[int, list[str]]]]] = []
    header: list[str] | None = None
    header_line = 0
    rows: list[tuple[int, list[str]]] = []
    for number, line in section_lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if header is not None:
                found.append((header_line, header, rows))
                header, rows = None, []
            continue
        cells = [clean_cell(cell) for cell in stripped.strip("|").split("|")]
        if header is None:
            header, header_line = cells, number
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append((number, cells))
    if header is not None:
        found.append((header_line, header, rows))
    return found


def match_system(candidate: str, keys: list[str]) -> str | None:
    """The index system a name means: exact key first, then longest prefix."""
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


def read_systems(lines: list[str]) -> list[dict]:
    systems: list[dict] = []
    found = tables(section(lines, "Systems Enumeration"))
    if not found:
        return systems
    _, header, rows = found[0]
    lowered = [cell.casefold() for cell in header]
    if "system name" not in lowered:
        return systems
    name_index = lowered.index("system name")
    priority_index = lowered.index("priority") if "priority" in lowered else None
    depends_index = lowered.index("depends on") if "depends on" in lowered else None
    for line, values in rows:
        name = normalize(values[name_index]) if name_index < len(values) else ""
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        priority = ""
        if priority_index is not None and priority_index < len(values):
            priority = normalize(values[priority_index])
        depends = ""
        if depends_index is not None and depends_index < len(values):
            depends = values[depends_index]
        systems.append(
            {
                "name": name,
                "key": name_key(name),
                "line": line,
                "priority": priority,
                "dependencies": split_dependencies(depends),
                "layer": "Unassigned",
            }
        )
    return systems


def read_layers(lines: list[str], systems: list[dict]) -> dict[str, str]:
    keys = [system["key"] for system in systems]
    layers: dict[str, str] = {}
    layer = ""
    for _, line in section(lines, "Dependency Map"):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            if level == 3:
                title = heading.group(2).strip()
                found = re.match(r"^(.*?)\s+layer\b", title, re.IGNORECASE)
                layer = (found.group(1) if found else title).strip()
            elif level < 3:
                layer = ""
            continue
        if not layer:
            continue
        item = re.match(r"^\s*(?:\d+\.|[-*])\s+(.*)$", line)
        if not item:
            continue
        candidate = re.split(r"\s+[—–-]\s+", item.group(1), maxsplit=1)[0]
        key = match_system(candidate, keys)
        if key and key not in layers:
            layers[key] = layer
    for _, header, rows in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "system" not in lowered or "layer" not in lowered:
            continue
        system_index = lowered.index("system")
        layer_index = lowered.index("layer")
        for _, values in rows:
            name = values[system_index] if system_index < len(values) else ""
            value = normalize(values[layer_index]) if layer_index < len(values) else ""
            key = match_system(name, keys)
            if key and key not in layers and value:
                layers[key] = value
    return layers


def build_graph(systems: list[dict]) -> tuple[dict[str, dict], dict[str, list[str]], dict[str, list[str]], dict[str, list[str]]]:
    by_key: dict[str, dict] = {}
    for system in systems:
        by_key.setdefault(system["key"], system)
    keys = list(by_key)
    edges: dict[str, list[str]] = {key: [] for key in keys}
    dependents: dict[str, list[str]] = {key: [] for key in keys}
    dangling: dict[str, list[str]] = {key: [] for key in keys}
    for system in systems:
        key = system["key"]
        for dependency in system["dependencies"]:
            target = match_system(dependency, keys)
            if target is None:
                if dependency not in dangling[key]:
                    dangling[key].append(dependency)
                continue
            if target in edges[key]:
                continue
            edges[key].append(target)
            dependents[target].append(key)
    return by_key, edges, dependents, dangling


def reachable(starts: set[str], graph: dict[str, list[str]]) -> set[str]:
    seen = set(starts)
    stack = sorted(starts)
    while stack:
        node = stack.pop()
        for neighbour in graph.get(node, ()):
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    return seen


def core_set(
    by_key: dict[str, dict],
    edges: dict[str, list[str]],
    dependents: dict[str, list[str]],
    requested: str | None,
    order: dict[str, int],
) -> tuple[list[str], str, str, list[str]]:
    """(core keys, source, reason, unknown requested names)."""
    keys = list(by_key)
    if requested:
        names = [part.strip() for part in requested.split(",") if part.strip()]
        unknown = [name for name in names if match_system(name, keys) is None]
        if unknown:
            return [], "explicit", "", unknown
        chosen = {match_system(name, keys) for name in names}
        return (
            sorted(chosen, key=order.__getitem__),
            "explicit",
            f"{len(chosen)} system(s) named by --core",
            [],
        )
    seeds = {key for key, system in by_key.items() if system["layer"].casefold() == "core"}
    reason = f"Core layer ({len(seeds)} system(s))"
    if not seeds:
        seeds = {key for key, system in by_key.items() if system["priority"].casefold() == "mvp"}
        reason = f"no Core layer; MVP priority ({len(seeds)} system(s))"
    if not seeds:
        seeds = {key for key in by_key if not dependents[key]}
        reason = f"no Core layer or MVP priority; top-level systems ({len(seeds)} system(s))"
    descendants = reachable(seeds, edges)
    ancestors = reachable(seeds, dependents)
    between = descendants & ancestors
    extra = len(between - seeds)
    return (
        sorted(between, key=order.__getitem__),
        "inferred",
        f"{reason} plus {extra} system(s) on a path between them",
        [],
    )


def stub_set(mvp: set[str], core: set[str], dependents: dict[str, list[str]]) -> set[str]:
    return {
        key
        for key in mvp
        if key not in core and not (set(dependents.get(key, ())) & core)
    }


def unlocks(keys: set[str], dependents: dict[str, list[str]], order: dict[str, int]) -> list[str]:
    found: set[str] = set()
    for key in keys:
        for dependent in dependents.get(key, ()):
            if dependent not in keys:
                found.add(dependent)
    return sorted(found, key=order.__getitem__)


def holes(
    keys: set[str],
    earlier: set[str],
    by_key: dict[str, dict],
    edges: dict[str, list[str]],
    dangling: dict[str, list[str]],
    order: dict[str, int],
) -> list[dict]:
    found: list[dict] = []
    for key in sorted(keys, key=order.__getitem__):
        for dependency in edges[key]:
            if dependency in keys or dependency in earlier:
                continue
            found.append(
                {
                    "system": by_key[key]["name"],
                    "dependency": by_key[dependency]["name"],
                    "in_index": True,
                }
            )
        for dependency in dangling[key]:
            found.append(
                {"system": by_key[key]["name"], "dependency": dependency, "in_index": False}
            )
    return found


def system_view(key: str, by_key: dict[str, dict]) -> dict:
    system = by_key[key]
    return {"name": system["name"], "layer": system["layer"], "priority": system["priority"]}


def tier(
    tier_id: str,
    label: str,
    keys: set[str],
    earlier: set[str],
    by_key: dict[str, dict],
    edges: dict[str, list[str]],
    dependents: dict[str, list[str]],
    dangling: dict[str, list[str]],
    order: dict[str, int],
    stubbed: set[str] | None = None,
) -> dict:
    ordered = sorted(keys, key=order.__getitem__)
    entry = {
        "id": tier_id,
        "label": label,
        "count": len(ordered),
        "systems": [system_view(key, by_key) for key in ordered],
        "unlocks": [by_key[key]["name"] for key in unlocks(keys, dependents, order)],
        "holes": holes(keys, earlier, by_key, edges, dangling, order),
    }
    if stubbed is not None:
        entry["stubbed"] = [
            by_key[key]["name"] for key in sorted(stubbed, key=order.__getitem__)
        ]
    return entry


def full_groups(
    keys: set[str], by_key: dict[str, dict], order: dict[str, int]
) -> list[dict]:
    grouped: dict[str, list[str]] = {}
    for key in keys:
        grouped.setdefault(by_key[key]["layer"], []).append(key)
    rank = {layer: position for position, layer in enumerate(LAYER_ORDER)}
    layers = sorted(grouped, key=lambda layer: (rank.get(layer, len(rank)), layer))
    return [
        {
            "layer": layer,
            "systems": [
                system_view(key, by_key)
                for key in sorted(grouped[layer], key=order.__getitem__)
            ],
        }
        for layer in layers
    ]


def render_markdown(report: dict) -> str:
    core = report["core"]
    lines = [f"## MVP slice: {report['index']}", ""]
    lines.append(f"CORE ({core['source']}): {', '.join(core['systems']) or 'none'}")
    lines.append(f"  {core['reason']}")
    lines.append("")
    for entry in report["tiers"]:
        lines.append(f"### {entry['label']} ({entry['count']} system(s))")
        if entry["id"] == "full":
            for group in entry["groups"]:
                lines.append(f"{group['layer']}:")
                for system in group["systems"]:
                    priority = system["priority"] or "no priority"
                    lines.append(f"- {system['name']} ({priority})")
                if not group["systems"]:
                    lines.append("- none")
        else:
            for system in entry["systems"]:
                priority = system["priority"] or "no priority"
                lines.append(f"- {system['name']} ({system['layer']}, {priority})")
            if not entry["systems"]:
                lines.append("- none")
        if entry.get("stubbed"):
            lines.append("STUBBED: " + ", ".join(entry["stubbed"]))
        lines.append("UNLOCKS: " + (", ".join(entry["unlocks"]) or "nothing"))
        for hole in entry["holes"]:
            missing = "" if hole["in_index"] else " (not in the index)"
            lines.append(
                f"HOLE: {hole['system']} depends on {hole['dependency']}{missing} "
                "(outside the tier)"
            )
        lines.append("")
    return "\n".join(lines).rstrip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Slice the systems index into Vertical slice / MVP / Full tiers."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument(
        "--core",
        help="comma-separated core-loop systems (default: inferred from the index)",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    path = root / INDEX
    if not path.is_file():
        print(f"mvp-slice: {INDEX} not found under {root}", file=sys.stderr)
        return 2

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    systems = read_systems(lines)
    layers = read_layers(lines, systems)
    for system in systems:
        system["layer"] = layers.get(system["key"], "Unassigned")
    by_key, edges, dependents, dangling = build_graph(systems)
    order = {key: position for position, key in enumerate(by_key)}

    core, source, reason, unknown = core_set(by_key, edges, dependents, args.core, order)
    if unknown:
        print(
            f"mvp-slice: --core names system(s) not in {INDEX}: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 2

    core_set_keys = set(core)
    mvp = reachable(core_set_keys, edges)
    stubbed = stub_set(mvp, core_set_keys, dependents)
    vertical = mvp - stubbed
    full = set(by_key) - mvp

    tiers = [
        tier(
            "vertical-slice",
            "Vertical slice",
            vertical,
            set(),
            by_key,
            edges,
            dependents,
            dangling,
            order,
            stubbed=stubbed,
        ),
        tier(
            "mvp",
            "MVP",
            mvp,
            vertical,
            by_key,
            edges,
            dependents,
            dangling,
            order,
        ),
        tier(
            "full",
            "Full",
            full,
            mvp,
            by_key,
            edges,
            dependents,
            dangling,
            order,
        ),
    ]
    tiers[2]["groups"] = full_groups(full, by_key, order)
    report = {
        "root": str(root),
        "index": INDEX,
        "core": {
            "source": source,
            "reason": reason,
            "systems": [by_key[key]["name"] for key in core],
        },
        "tiers": tiers,
        "summary": {
            "core": len(core),
            "vertical_slice": len(vertical),
            "mvp": len(mvp),
            "full": len(full),
            "holes": sum(len(entry["holes"]) for entry in tiers),
        },
    }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
