#!/usr/bin/env python3
"""Observe the systems index as a dependency graph: order, waves, critical path.

/map-systems builds a dependency map and a design order. This script reads the
written design/gdd/systems-index.md and reports the same graph deterministically,
so the recommendation put to the user does not depend on hand-sorting:

  - the TOPOLOGICAL ORDER: dependencies before dependents, ties broken by the
    index's own row order. When a cycle exists the order is marked incomplete,
    the cycle members are named, and the unresolved systems are listed instead
    of claiming an order past the cycle;
  - the PARALLEL WAVES: each wave holds systems whose dependencies are already
    in earlier waves, so one wave can be designed in parallel;
  - the CRITICAL PATH: the longest dependency chain and its length (the number
    of systems on it), among the systems that could be ordered;
  - the SUGGESTED DESIGN ORDER: Foundation before Core before Feature before
    Presentation before Polish, topological order inside a layer, the index's
    design order as the final tie-break. Unassigned systems sort last.

Layers come from the Dependency Map headings, falling back to the Layer column
of the Recommended Design Order table. Systems not listed anywhere are
"Unassigned". Dependencies that name no system are reported, not ordered.

The index is authoritative: this script observes, it never edits it. When the
index is missing it says so and exits 0.

Usage:
    python3 .claude/scripts/systems-order.py
    python3 .claude/scripts/systems-order.py --root . --json

Exit codes: 0 always (a missing index is reported, not gated).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

INDEX = "design/gdd/systems-index.md"
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
LAYER_RANK = {
    "foundation": 0,
    "core": 1,
    "feature": 2,
    "presentation": 3,
    "polish": 4,
}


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


def tables(section_lines: list[tuple[int, str]]) -> list[tuple[int, list[str], list[tuple[int, list[str]]]]]:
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


def read_systems(lines: list[str]) -> tuple[list[dict], list[dict]]:
    issues: list[dict] = []
    systems: list[dict] = []
    found = tables(section(lines, "Systems Enumeration"))
    if not found:
        issues.append(
            {"check": "enumeration-table", "line": 1,
             "message": "no Systems Enumeration table found"}
        )
        return systems, issues
    _, header, cells = found[0]
    lowered = [cell.casefold() for cell in header]
    if "system name" not in lowered:
        issues.append(
            {"check": "enumeration-columns", "line": found[0][0],
             "message": "Systems Enumeration has no 'System Name' column"}
        )
        return systems, issues
    name_index = lowered.index("system name")
    depends_index = lowered.index("depends on") if "depends on" in lowered else None
    for line, values in cells:
        name = normalize(values[name_index]) if name_index < len(values) else ""
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        depends = ""
        if depends_index is not None and depends_index < len(values):
            depends = values[depends_index]
        systems.append(
            {
                "name": name,
                "line": line,
                "layer": "Unassigned",
                "dependencies": split_dependencies(depends),
            }
        )
    return systems, issues


def read_layers(lines: list[str], systems: list[dict]) -> dict[str, str]:
    keys = [name_key(system["name"]) for system in systems]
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
    for _, header, cells in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "system" not in lowered or "layer" not in lowered:
            continue
        system_index = lowered.index("system")
        layer_index = lowered.index("layer")
        for _, values in cells:
            name = values[system_index] if system_index < len(values) else ""
            value = normalize(values[layer_index]) if layer_index < len(values) else ""
            key = match_system(name, keys)
            if key and key not in layers and value:
                layers[key] = value
    return layers


def duplicate_issues(systems: list[dict]) -> list[dict]:
    issues: list[dict] = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for system in systems:
        grouped[name_key(system["name"])].append(system)
    for entries in grouped.values():
        if len(entries) < 2:
            continue
        lines = ", ".join(str(entry["line"]) for entry in entries)
        issues.append(
            {
                "check": "duplicate-name",
                "line": entries[1]["line"],
                "message": f"{entries[0]['name']!r} appears {len(entries)} times (lines {lines})",
            }
        )
    return issues


def build_graph(
    systems: list[dict],
) -> tuple[dict[str, str], dict[str, int], dict[str, list[str]], dict[str, list[str]], list[dict]]:
    display: dict[str, str] = {}
    index_of: dict[str, int] = {}
    line_of: dict[str, int] = {}
    for position, system in enumerate(systems):
        key = name_key(system["name"])
        display.setdefault(key, system["name"])
        index_of.setdefault(key, position)
        line_of.setdefault(key, system["line"])
    edges: dict[str, list[str]] = {key: [] for key in index_of}
    dependents: dict[str, list[str]] = {key: [] for key in index_of}
    dangling: list[dict] = []
    for system in systems:
        key = name_key(system["name"])
        for dependency in system["dependencies"]:
            dependency_key = name_key(dependency)
            if dependency_key not in index_of:
                dangling.append(
                    {"system": system["name"], "dependency": dependency, "line": system["line"]}
                )
                continue
            if dependency_key in edges[key]:
                continue
            edges[key].append(dependency_key)
            dependents[dependency_key].append(key)
    for key in edges:
        edges[key].sort(key=index_of.__getitem__)
        dependents[key].sort(key=index_of.__getitem__)
    return display, index_of, edges, dependents, dangling


def topological(
    keys: list[str],
    edges: dict[str, list[str]],
    dependents: dict[str, list[str]],
    index_of: dict[str, int],
) -> list[str]:
    indegree = {key: len(edges[key]) for key in keys}
    ready = sorted((key for key in keys if indegree[key] == 0), key=index_of.__getitem__)
    order: list[str] = []
    while ready:
        key = ready.pop(0)
        order.append(key)
        for dependent in dependents[key]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                ready.append(dependent)
                ready.sort(key=index_of.__getitem__)
    return order


def wave_groups(order: list[str], edges: dict[str, list[str]]) -> list[list[str]]:
    level: dict[str, int] = {}
    for key in order:
        level[key] = 1 + max((level[dep] for dep in edges[key] if dep in level), default=-1)
    grouped: dict[int, list[str]] = defaultdict(list)
    for key in order:
        grouped[level[key]].append(key)
    return [grouped[number] for number in sorted(grouped)]


def longest_chain(
    order: list[str], edges: dict[str, list[str]], index_of: dict[str, int]
) -> tuple[list[str], int]:
    length: dict[str, int] = {}
    previous: dict[str, str | None] = {}
    for key in order:
        best: tuple[int, int] | None = None
        best_dependency: str | None = None
        for dependency in edges[key]:
            if dependency not in length:
                continue
            score = (length[dependency], -index_of[dependency])
            if best is None or score > best:
                best, best_dependency = score, dependency
        if best is None:
            length[key], previous[key] = 1, None
        else:
            length[key], previous[key] = best[0] + 1, best_dependency
    if not length:
        return [], 0
    end = max(length, key=lambda key: (length[key], -index_of[key]))
    path: list[str] = []
    node: str | None = end
    while node is not None:
        path.append(node)
        node = previous[node]
    path.reverse()
    return path, length[end]


def suggested_order(systems: list[dict], order: list[str]) -> list[dict]:
    position = {key: index for index, key in enumerate(order)}
    entries: list[tuple[tuple[int, int, int], dict]] = []
    for index, system in enumerate(systems):
        rank = LAYER_RANK.get(system["layer"].casefold(), 5)
        key = name_key(system["name"])
        entries.append(((rank, position.get(key, len(position)), index), system))
    entries.sort(key=lambda entry: entry[0])
    return [system for _, system in entries]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Observe the systems index as a dependency graph."
    )
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    path = root / INDEX
    if not path.is_file():
        if args.json:
            print(json.dumps({"index": INDEX, "missing": True}, indent=2))
        else:
            print(f"systems-order: {INDEX} not found (nothing to observe)")
        return 0

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    systems, issues = read_systems(lines)
    layers = read_layers(lines, systems)
    for system in systems:
        system["layer"] = layers.get(name_key(system["name"]), "Unassigned")
    issues += duplicate_issues(systems)

    display, index_of, edges, dependents, dangling = build_graph(systems)
    for entry in dangling:
        issues.append(
            {
                "check": "dangling-dependency",
                "line": entry["line"],
                "message": f"{entry['system']} depends on {entry['dependency']!r}, "
                           "which is not in the index",
            }
        )
    keys = list(index_of)
    order = topological(keys, edges, dependents, index_of)
    complete = len(order) == len(keys)
    ordered = set(order)
    unordered = [key for key in keys if key not in ordered]
    cycles = [
        component
        for component in strongly_connected(
            sorted(keys), {key: set(values) for key, values in edges.items()}
        )
        if len(component) > 1 or component[0] in edges.get(component[0], [])
    ]
    for component in cycles:
        members = [display[key] for key in component]
        line = min(systems[index_of[key]]["line"] for key in component)
        issues.append(
            {
                "check": "dependency-cycle",
                "line": line,
                "message": "dependency cycle among: " + ", ".join(members),
            }
        )

    waves = wave_groups(order, edges)
    chain, chain_length = longest_chain(order, edges, index_of)
    suggested = suggested_order(systems, order)
    cycle_names = [[display[key] for key in component] for component in cycles]

    if args.json:
        print(
            json.dumps(
                {
                    "index": INDEX,
                    "systems": systems,
                    "topological_order": [display[key] for key in order],
                    "topological_complete": complete,
                    "cycles": cycle_names,
                    "unordered": [display[key] for key in unordered],
                    "waves": [[display[key] for key in wave] for wave in waves],
                    "critical_path": {
                        "path": [display[key] for key in chain],
                        "length": chain_length,
                        "complete": complete,
                    },
                    "suggested_design_order": [
                        {"name": system["name"], "layer": system["layer"]}
                        for system in suggested
                    ],
                    "dangling": dangling,
                    "issues": issues,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"## Systems design order: {INDEX}")
    print(
        f"{len(systems)} system(s) · "
        f"{sum(len(values) for values in edges.values())} dependency edge(s)"
    )
    print()
    print("TOPOLOGICAL ORDER" + ("" if complete else " (INCOMPLETE)"))
    for position, key in enumerate(order, 1):
        print(f"{position}. {display[key]}")
    if not complete:
        for component in cycles:
            print("CYCLE: " + ", ".join(display[key] for key in component))
        print("UNRESOLVED (not ordered): " + ", ".join(display[key] for key in unordered))
    print()
    print("PARALLEL WAVES")
    for number, wave in enumerate(waves, 1):
        print(f"wave {number}: " + ", ".join(display[key] for key in wave))
    print()
    if chain:
        suffix = "" if complete else " (incomplete — cycle present)"
        print(f"CRITICAL PATH (length {chain_length}){suffix}: "
              + " -> ".join(display[key] for key in chain))
    else:
        print("CRITICAL PATH: none")
    print()
    print("SUGGESTED DESIGN ORDER")
    for position, system in enumerate(suggested, 1):
        print(f"{position}. {system['name']} ({system['layer']})")
    for entry in issues:
        print(f"ISSUE {entry['check']}: {entry['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
