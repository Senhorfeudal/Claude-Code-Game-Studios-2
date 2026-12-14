#!/usr/bin/env python3
"""Order the epics by their dependencies for /create-epics.

Phase 1 of /create-epics names the epics in scope and Phase 3 shows them one at
a time. Neither says which epic to write first. The links are spread across
different files: the systems index knows which system depends on which, ADRs
depend on other ADRs, and stories already written can depend on a story in
another epic folder. Read one file at a time those links are easy to miss, and
a cycle stays invisible until two epics each wait for the other.

This planner joins the three sources into one epic-level graph and prints:

    - the topological order, dependencies first;
    - the parallel waves (epics in one wave depend on no epic in their wave);
    - the critical path, the longest chain of epics;
    - every cycle with its members, and no order claimed past it.

An epic is `existing` when production/epics/<slug>/EPIC.md is on disk and
`planned` otherwise. A planned epic is still a node, so the order covers epics
not written yet. Epic identity follows the system: a system with no epic folder
gets its systems-index slug, and an existing folder is matched to a system by
its EPIC.md GDD, its epic name, or its folder slug. Folders that match no system
are kept as epics of their own.

Edges come from:
    - systems-index dependencies (the `Depends On` column and the Dependency
      Map's `depends on:` lists): epic B before epic A when A's system depends
      on B's system;
    - ADR `## ADR Dependencies` `Depends On` rows whose ADRs are governed by
      different epics: the depended-on epic before the dependent one;
    - story `## Dependencies` `Depends on:` paths that live in another epic
      folder: the target epic before the story's epic.

This planner only observes: it never writes an EPIC.md or reorders anything.
Ties are broken by layer, design order and slug, so the same tree prints the
same order.

Usage:
    python3 .claude/scripts/epic-order.py
    python3 .claude/scripts/epic-order.py --root . --json

Exit codes: 0 always (a missing input is reported, not gated).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

INDEX = "design/gdd/systems-index.md"
ADR_DIR = "docs/architecture"
EPICS = "production/epics"

LAYERS = ("Foundation", "Core", "Feature", "Presentation", "Polish")
LAYER_RANK = {layer.casefold(): rank for rank, layer in enumerate(LAYERS)}
STATUSES = ("Accepted", "Proposed", "Deprecated", "Superseded", "Rejected")
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
GENERIC_WORDS = {
    "component",
    "controller",
    "manager",
    "module",
    "service",
    "subsystem",
    "system",
    "systems",
}

HEADING = re.compile(r"^(#+)\s+(.*)$")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
TR_ID = re.compile(r"^TR-([a-z0-9-]+)-(\d{3})$")
GDD_MENTION = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9_-]*)\.md\b")
LIST_ITEM = re.compile(r"^\s*(?:\d+\.|[-*])\s+(.*)$")
DEPENDS_ON = re.compile(r"depends on\s*:\s*(.*)$", re.IGNORECASE)
STORY_DEPENDS = re.compile(
    r"^\s*[-*]?\s*(?:\*\*)?Depends on(?:\*\*)?\s*:\s*(.*)$", re.IGNORECASE
)
STORY_PATH = re.compile(r"production[/\\]epics[/\\]([^/\\\s`'\"]+)[/\\]")
MD_PATH = re.compile(r"[A-Za-z0-9_./\\-]+\.md")


def relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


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


def tokens(value: object) -> tuple[str, ...]:
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(value or ""))
    return tuple(re.findall(r"[a-z0-9]+", text.lower()))


def core_tokens(value: object) -> set[str]:
    return {token for token in tokens(value) if token not in GENERIC_WORDS}


def slugify(value: object) -> str:
    text = re.sub(r"[`*_]", "", normalize(value)).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def issue(check: str, message: str) -> dict:
    return {"check": check, "message": message}


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    """(line number, line) under the `## name` heading, up to the next heading."""
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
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
    """Every markdown table in the lines: (header line, header, data rows)."""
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


def column(header: list[str], name: str, fallback: int) -> int:
    lowered = [cell.casefold() for cell in header]
    return lowered.index(name) if name in lowered else fallback


def cell_at(values: list[str], index: int) -> str:
    return values[index] if 0 <= index < len(values) else ""


def match_system(candidate: str, keys: list[str]) -> str | None:
    """The index key a dependency names, by exact or prefix match."""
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


def canonical_layer(value: object) -> str:
    key = clean_cell(value).casefold()
    for layer in LAYERS:
        if layer.casefold() == key:
            return layer
    return ""


def split_list(value: object) -> list[str]:
    text = clean_cell(value)
    if text.casefold().startswith("depends on:"):
        text = text[len("depends on:"):].strip()
    return [
        part.strip()
        for part in re.split(r"[,;]", text)
        if part.strip() and part.strip().casefold() not in EMPTY_CELLS
    ]


def same_path(left: str, right: str) -> bool:
    def clean(value: str) -> str:
        text = value.replace("\\", "/").strip().casefold()
        while text.startswith("./"):
            text = text[2:]
        return text

    return bool(left and right and clean(left) == clean(right))


# --------------------------------------------------------------------------
# Systems index


def read_index(root: Path) -> tuple[Path | None, list[dict], list[dict]]:
    """The systems from systems-index.md, with gdd, layer, order and dependencies."""
    path = root / INDEX
    if not path.is_file():
        return None, [], [issue("no-systems-index", f"{INDEX} not found")]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    table = next(
        (
            entry
            for entry in tables(section(lines, "Systems Enumeration"))
            if any(cell.casefold() == "system name" for cell in entry[1])
        ),
        None,
    )
    if table is None:
        return path, [], [issue("no-systems-table", f"no Systems Enumeration table in {INDEX}")]

    _, header, rows = table
    name_i = column(header, "system name", 1)
    number_i = column(header, "#", 0)
    gdd_i = column(header, "design doc", 5)
    depends_i = column(header, "depends on", 6)

    systems: list[dict] = []
    for position, (_, values) in enumerate(rows):
        name = clean_cell(cell_at(values, name_i))
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        raw_number = clean_cell(cell_at(values, number_i))
        number = int(raw_number) if raw_number.isdigit() else position + 1
        slug = slugify(name) or f"system-{number}"
        gdd = resolve_gdd(root, clean_cell(cell_at(values, gdd_i)), slug)
        systems.append(
            {
                "name": name,
                "key": name_key(name),
                "slug": slug,
                "number": number,
                "gdd": gdd,
                "dependencies": split_list(cell_at(values, depends_i)),
                "layer": "",
                "design_order": number,
            }
        )

    read_dependency_map(lines, systems)
    read_order(lines, systems)
    return path, systems, []


def resolve_gdd(root: Path, cell: str, slug: str) -> str:
    if cell and cell.casefold() not in EMPTY_CELLS:
        path = cell.replace("\\", "/")
        while path.startswith("./"):
            path = path[2:]
        return path if "/" in path else f"design/gdd/{path}"
    candidate = f"design/gdd/{slug}.md"
    if (root / candidate).is_file():
        return candidate
    return candidate


def read_dependency_map(lines: list[str], systems: list[dict]) -> None:
    """Merge the Dependency Map's `depends on:` lists into each system."""
    keys = [system["key"] for system in systems]
    by_key = {system["key"]: system for system in systems}
    for _, line in section(lines, "Dependency Map"):
        item = LIST_ITEM.match(line)
        if not item:
            continue
        text = item.group(1)
        match = DEPENDS_ON.search(text)
        if not match:
            continue
        candidate = re.split(r"\s+[—–-]\s+", text[: match.start()], maxsplit=1)[0]
        key = match_system(candidate, keys)
        if not key:
            continue
        system = by_key[key]
        for dependency in split_list(match.group(1)):
            if dependency not in system["dependencies"]:
                system["dependencies"].append(dependency)


def read_order(lines: list[str], systems: list[dict]) -> None:
    """Layer from the Dependency Map headings and design order from the table."""
    keys = [system["key"] for system in systems]
    by_key = {system["key"]: system for system in systems}
    current = ""
    for _, line in section(lines, "Dependency Map"):
        heading = HEADING.match(line)
        if heading:
            if len(heading.group(1)) == 3:
                title = heading.group(2).strip()
                found = re.match(r"^(.*?)\s+layer\b", title, re.IGNORECASE)
                current = (found.group(1) if found else title).strip()
            elif len(heading.group(1)) < 3:
                current = ""
            continue
        if not current:
            continue
        item = LIST_ITEM.match(line)
        if not item:
            continue
        candidate = re.split(r"\s+[—–-]\s+", item.group(1), maxsplit=1)[0]
        key = match_system(candidate, keys)
        layer = canonical_layer(current)
        if key and layer and not by_key[key]["layer"]:
            by_key[key]["layer"] = layer

    for _, header, rows in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "system" not in lowered:
            continue
        system_i = lowered.index("system")
        layer_i = lowered.index("layer") if "layer" in lowered else None
        order_i = lowered.index("order") if "order" in lowered else None
        for _, values in rows:
            key = match_system(cell_at(values, system_i), keys)
            if not key:
                continue
            system = by_key[key]
            if layer_i is not None and not system["layer"]:
                layer = canonical_layer(cell_at(values, layer_i))
                if layer:
                    system["layer"] = layer
            if order_i is not None:
                raw = clean_cell(cell_at(values, order_i))
                if raw.isdigit():
                    system["design_order"] = min(system["design_order"], int(raw))


# --------------------------------------------------------------------------
# Existing epic folders, ADRs and stories


def read_epic_dirs(root: Path) -> list[dict]:
    """One record per production/epics/<slug>/ folder, EPIC.md or not."""
    records: list[dict] = []
    directory = root / EPICS
    if not directory.is_dir():
        return records
    for path in sorted(directory.iterdir()):
        if not path.is_dir():
            continue
        epic_file = path / "EPIC.md"
        record = {
            "slug": path.name,
            "name": "",
            "gdd": "",
            "layer": "",
            "governing_adrs": [],
            "trs": [],
            "epic_file": relative(epic_file, root) if epic_file.is_file() else None,
        }
        if epic_file.is_file():
            lines = epic_file.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in lines:
                match = re.match(r"^#\s+Epic:\s*(.+)$", line)
                if match and not record["name"]:
                    record["name"] = clean_cell(match.group(1))
                    continue
                match = re.match(
                    r"^\s*>?\s*\*\*(Layer|GDD)\*\*\s*:\s*(.*)$", line, re.IGNORECASE
                )
                if not match:
                    continue
                field = match.group(1).casefold()
                value = clean_cell(match.group(2))
                if field == "layer" and not record["layer"]:
                    record["layer"] = value
                elif field == "gdd" and not record["gdd"]:
                    record["gdd"] = value
            adr_text = "\n".join(line for _, line in section(lines, "Governing ADRs"))
            record["governing_adrs"] = sorted(
                {f"ADR-{int(match.group(1)):04d}" for match in ADR_ID.finditer(adr_text)}
            )
            record["trs"] = sorted(
                set(TR.findall("\n".join(line for _, line in section(lines, "GDD Requirements"))))
            )
        records.append(record)
    return records


def adr_status(path: Path) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^\s*#+\s*Status\b\s*:?\s*(.*)$", line, re.IGNORECASE)
        if not match:
            match = re.match(
                r"^\s*(?:\*\*)?Status(?:\*\*)?\s*:\s*(.*)$", line, re.IGNORECASE
            )
        if not match:
            continue
        value = match.group(1).strip().strip("*` ")
        if not value:
            for following in lines[index + 1:]:
                if following.strip():
                    value = following.strip().strip("*` ")
                    break
        for candidate in STATUSES:
            if candidate.lower() in value.lower():
                return candidate
        return value.split("|")[0].strip()
    return ""


def adr_depends_on(lines: list[str]) -> list[str]:
    found: set[str] = set()
    for _, line in section(lines, "ADR Dependencies"):
        if "depends on" not in line.casefold():
            continue
        for match in ADR_ID.finditer(line):
            found.add(f"ADR-{int(match.group(1)):04d}")
    return sorted(found)


def read_adrs(root: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    directory = root / ADR_DIR
    if not directory.is_dir():
        return records
    for path in sorted(directory.rglob("adr-*.md")):
        match = FILE_ID.search(path.name)
        if not match:
            continue
        adr = f"ADR-{int(match.group(1)):04d}"
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        addressed = "\n".join(line for _, line in section(lines, "GDD Requirements Addressed"))
        records.setdefault(
            adr,
            {
                "adr": adr,
                "file": relative(path, root),
                "status": adr_status(path),
                "trs": set(TR.findall(addressed)),
                "systems": {name_key(stem) for stem in GDD_MENTION.findall(addressed)},
                "depends_on": adr_depends_on(lines),
            },
        )
    return records


def read_stories(root: Path) -> list[dict]:
    """Every story file, with the epic folder it lives in and its Depends on paths."""
    stories: list[dict] = []
    directory = root / EPICS
    if not directory.is_dir():
        return stories
    for path in sorted(directory.glob("*/story-*.md")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        dependencies: list[str] = []
        inside = False
        for line in lines:
            heading = HEADING.match(line)
            if heading:
                inside = normalize(heading.group(2)).casefold() == "dependencies"
                continue
            if not inside:
                continue
            match = STORY_DEPENDS.match(line)
            if match:
                dependencies.extend(MD_PATH.findall(match.group(1)))
        stories.append(
            {
                "path": relative(path, root),
                "epic": path.parent.name,
                "depends_on": dependencies,
            }
        )
    return stories


def story_target_epic(target: str) -> str:
    text = target.replace("\\", "/").strip("`'\" ")
    match = STORY_PATH.search(text)
    if match:
        return match.group(1)
    parts = [part for part in text.split("/") if part]
    if len(parts) >= 2 and parts[-1].startswith("story-"):
        return parts[-2]
    return ""


# --------------------------------------------------------------------------
# Graph


def tr_system(tr: str, systems: list[dict]) -> dict | None:
    """The system a TR id belongs to, by its prefix."""
    match = TR_ID.match(tr)
    if not match:
        return None
    wanted = {part for part in match.group(1).split("-") if part}
    best: dict | None = None
    best_score = 0
    for system in systems:
        found = set(re.findall(r"[a-z0-9]+", system["slug"])) | set(tokens(system["name"]))
        if wanted and wanted <= found and len(found) > best_score:
            best, best_score = system, len(found)
    return best


def build(root: Path) -> dict:
    index_path, systems, issues = read_index(root)
    epic_dirs = read_epic_dirs(root)
    adrs = read_adrs(root)
    stories = read_stories(root)

    epics: dict[str, dict] = {}
    for record in epic_dirs:
        epics[record["slug"]] = {
            "slug": record["slug"],
            "name": record["name"] or record["slug"].replace("-", " ").title(),
            "status": "existing" if record["epic_file"] else "planned",
            "layer": record["layer"],
            "gdd": record["gdd"],
            "epic_file": record["epic_file"],
            "governing_adrs": record["governing_adrs"],
            "trs": record["trs"],
            "design_order": 10**6,
        }

    epic_systems: dict[str, set[str]] = defaultdict(set)
    system_epic: dict[str, str] = {}
    for system in systems:
        matched = next(
            (
                epic
                for epic in epics.values()
                if same_path(epic["gdd"], system["gdd"])
                or name_key(epic["name"]) == name_key(system["name"])
                or epic["slug"] == system["slug"]
            ),
            None,
        )
        if matched is None:
            matched = epics.setdefault(
                system["slug"],
                {
                    "slug": system["slug"],
                    "name": system["name"],
                    "status": "planned",
                    "layer": system["layer"],
                    "gdd": system["gdd"],
                    "epic_file": None,
                    "governing_adrs": [],
                    "trs": [],
                    "design_order": system["design_order"],
                },
            )
        matched["name"] = matched["name"] or system["name"]
        matched["gdd"] = matched["gdd"] or system["gdd"]
        matched["layer"] = matched["layer"] or system["layer"]
        matched["design_order"] = min(matched["design_order"], system["design_order"])
        epic_systems[matched["slug"]].add(system["key"])
        system_epic[system["key"]] = matched["slug"]

    def node_key(epic: dict) -> tuple[int, int, str]:
        rank = LAYER_RANK.get(epic["layer"].casefold(), len(LAYERS))
        return (rank, epic["design_order"], epic["slug"])

    ordered_epics = sorted(epics.values(), key=node_key)
    keys = {epic["slug"]: node_key(epic) for epic in ordered_epics}

    edges: dict[tuple[str, str], dict] = {}

    def add_edge(source_epic: str, target_epic: str, source: str, detail: str) -> None:
        if not source_epic or not target_epic or source_epic == target_epic:
            return
        if source_epic not in epics or target_epic not in epics:
            return
        entry = edges.setdefault(
            (source_epic, target_epic),
            {"from": source_epic, "to": target_epic, "reasons": []},
        )
        reason = {"source": source, "detail": detail}
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)

    system_keys = [system["key"] for system in systems]
    for system in systems:
        target = system_epic.get(system["key"])
        for dependency in system["dependencies"]:
            key = match_system(dependency, system_keys)
            if key is None:
                issues.append(
                    issue(
                        "unknown-system-dependency",
                        f"{system['name']} depends on {dependency!r}, "
                        f"which matches no row in {INDEX}",
                    )
                )
                continue
            add_edge(
                system_epic[key],
                target,
                "systems-index",
                f"{system['name']} depends on {dependency}",
            )

    adr_epics: dict[str, set[str]] = defaultdict(set)
    for epic in ordered_epics:
        for adr in epic["governing_adrs"]:
            adr_epics[adr].add(epic["slug"])
        epic_trs = set(epic["trs"])
        for adr_id, adr in adrs.items():
            if adr["trs"] & epic_trs:
                adr_epics[adr_id].add(epic["slug"])
            for alias in adr["systems"]:
                for key in epic_systems.get(epic["slug"], ()):
                    system = next((item for item in systems if item["key"] == key), None)
                    if system is not None and matches_alias(alias, system):
                        adr_epics[adr_id].add(epic["slug"])
            for tr in adr["trs"]:
                system = tr_system(tr, systems)
                if system is not None and system["key"] in epic_systems.get(epic["slug"], ()):
                    adr_epics[adr_id].add(epic["slug"])

    for adr_id, adr in adrs.items():
        for dependency in adr["depends_on"]:
            from_epics = adr_epics.get(adr_id, set())
            needed_epics = adr_epics.get(dependency, set())
            if not from_epics or not needed_epics:
                continue
            for dependent in sorted(from_epics):
                for needed in sorted(needed_epics):
                    add_edge(
                        needed,
                        dependent,
                        "adr",
                        f"{adr_id} depends on {dependency}",
                    )

    for story in stories:
        source_epic = story["epic"]
        if source_epic not in epics:
            continue
        for target in story["depends_on"]:
            target_epic = story_target_epic(target)
            if not target_epic or target_epic == source_epic:
                continue
            if target_epic not in epics:
                issues.append(
                    issue(
                        "story-dependency-unknown-epic",
                        f"{story['path']} depends on {target}, "
                        f"but {target_epic!r} is not an epic folder or system",
                    )
                )
                continue
            add_edge(
                target_epic,
                source_epic,
                "story",
                f"{story['path']} depends on {target}",
            )

    for epic in ordered_epics:
        epic["systems"] = sorted(
            system["name"]
            for system in systems
            if system["key"] in epic_systems.get(epic["slug"], ())
        )
        epic.pop("governing_adrs", None)
        epic.pop("trs", None)

    edge_list = [
        {
            "from": entry["from"],
            "to": entry["to"],
            "reasons": entry["reasons"],
        }
        for entry in sorted(
            edges.values(), key=lambda item: (keys[item["from"]], keys[item["to"]])
        )
    ]

    order, waves, critical, cycles, blocked = analyze(
        [epic["slug"] for epic in ordered_epics],
        [(entry["from"], entry["to"]) for entry in edge_list],
        keys,
    )

    message = None
    if not ordered_epics:
        message = (
            f"no epics: {INDEX} not found and no folders in {EPICS}"
            if index_path is None
            else f"no epics: no systems in {INDEX} and no folders in {EPICS}"
        )

    return {
        "systems_index": relative(index_path, root) if index_path else None,
        "count": len(ordered_epics),
        "epics": ordered_epics,
        "edges": edge_list,
        "order": order,
        "waves": waves,
        "critical_path": critical,
        "cycles": cycles,
        "blocked": blocked,
        "issues": issues,
        "message": message,
    }


def matches_alias(alias: str, system: dict) -> bool:
    known = {name_key(system["name"]), system["slug"], name_key(Path(system["gdd"]).stem)}
    if name_key(alias) in known:
        return True
    wanted = core_tokens(system["name"]) | core_tokens(system["slug"])
    found = core_tokens(alias)
    return bool(wanted and found and (wanted <= found or found <= wanted))


def analyze(
    nodes: list[str], edges: list[tuple[str, str]], keys: dict[str, tuple[int, int, str]]
) -> tuple[list[str], list[list[str]], dict, list[dict], list[str]]:
    successors: dict[str, set[str]] = defaultdict(set)
    predecessors: dict[str, set[str]] = defaultdict(set)
    for source, target in edges:
        successors[source].add(target)
        predecessors[target].add(source)

    indegree = {node: len(predecessors.get(node, ())) for node in nodes}
    ready = sorted((node for node in nodes if indegree[node] == 0), key=keys.get)
    order: list[str] = []
    waves: list[list[str]] = []
    while ready:
        waves.append(list(ready))
        order.extend(ready)
        following: list[str] = []
        for node in ready:
            for successor in sorted(successors.get(node, ()), key=keys.get):
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    following.append(successor)
        ready = sorted(following, key=keys.get)

    placed = set(order)
    remaining = [node for node in nodes if node not in placed]
    cycles: list[dict] = []
    for component in strongly_connected(remaining, successors):
        if len(component) < 2:
            continue
        members = sorted(component, key=keys.get)
        cycles.append(
            {
                "members": members,
                "path": cycle_path(members, successors, keys),
            }
        )
    cyclic = {member for cycle in cycles for member in cycle["members"]}
    blocked = sorted((node for node in remaining if node not in cyclic), key=keys.get)

    return order, waves, critical_path(order, predecessors, keys), cycles, blocked


def strongly_connected(nodes: list[str], successors: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's strongly connected components over the given nodes."""
    index_counter = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    result: list[list[str]] = []
    members = set(nodes)

    def visit(node: str) -> None:
        nonlocal index_counter
        indices[node] = low[node] = index_counter
        index_counter += 1
        stack.append(node)
        on_stack.add(node)
        for successor in sorted(set(successors.get(node, ())) & members):
            if successor not in indices:
                visit(successor)
                low[node] = min(low[node], low[successor])
            elif successor in on_stack:
                low[node] = min(low[node], indices[successor])
        if low[node] == indices[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            result.append(component)

    for node in nodes:
        if node not in indices:
            visit(node)
    return result


def cycle_path(
    members: list[str], successors: dict[str, set[str]], keys: dict[str, tuple[int, int, str]]
) -> list[str]:
    """One concrete cycle through the component's first member."""
    inside = set(members)
    start = members[0]
    parent: dict[str, str] = {}
    queue = [start]
    visited = {start}
    while queue:
        node = queue.pop(0)
        for successor in sorted(set(successors.get(node, ())) & inside, key=keys.get):
            if successor == start:
                path = [node]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                path.reverse()
                return path + [start]
            if successor not in visited:
                visited.add(successor)
                parent[successor] = node
                queue.append(successor)
    return [start]


def critical_path(
    order: list[str],
    predecessors: dict[str, set[str]],
    keys: dict[str, tuple[int, int, str]],
) -> dict:
    """The longest chain, dependencies first, by number of epics."""
    if not order:
        return {"length": 0, "epics": []}
    distance: dict[str, int] = {}
    previous: dict[str, str | None] = {}
    for node in order:
        best = 0
        best_previous: str | None = None
        for predecessor in predecessors.get(node, ()):
            if predecessor not in distance:
                continue
            if distance[predecessor] > best or (
                distance[predecessor] == best
                and best_previous is not None
                and keys[predecessor] < keys[best_previous]
            ):
                best = distance[predecessor]
                best_previous = predecessor
        distance[node] = best + 1
        previous[node] = best_previous
    end = order[0]
    for node in order:
        if distance[node] > distance[end]:
            end = node
    path: list[str] = []
    current: str | None = end
    while current is not None:
        path.append(current)
        current = previous[current]
    path.reverse()
    return {"length": len(path), "epics": path}


# --------------------------------------------------------------------------
# Output


def render(data: dict) -> str:
    if not data["epics"]:
        return data["message"] or "No epics."
    by_slug = {epic["slug"]: epic for epic in data["epics"]}
    existing = sum(1 for epic in data["epics"] if epic["status"] == "existing")
    planned = len(data["epics"]) - existing
    lines = [
        f"Epic order: {len(data['epics'])} epics ({existing} existing, {planned} planned)",
        "",
        "Topological order (dependencies first):",
    ]
    if data["order"]:
        for number, slug in enumerate(data["order"], 1):
            epic = by_slug[slug]
            lines.append(f"{number:>2}. {slug} ({epic['name']}) [{epic['status']}]")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Parallel waves:")
    if data["waves"]:
        for number, wave in enumerate(data["waves"], 1):
            lines.append(f"Wave {number}: {', '.join(wave)}")
    else:
        lines.append("  (none)")
    lines.append("")
    critical = data["critical_path"]
    if critical["epics"]:
        lines.append(
            f"Critical path ({critical['length']} epics): "
            + " -> ".join(critical["epics"])
        )
    else:
        lines.append("Critical path: (none)")
    for cycle in data["cycles"]:
        lines.append("")
        lines.append(f"Cycle: {' -> '.join(cycle['path'])}")
        lines.append(f"  members: {', '.join(cycle['members'])}")
    if data["cycles"]:
        lines.append("  No order is claimed past this cycle.")
        if data["blocked"]:
            lines.append(f"  Blocked by it: {', '.join(data['blocked'])}")
    if data["issues"]:
        lines.append("")
        for entry in data["issues"]:
            lines.append(f"Note: {entry['check']}: {entry['message']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Order epics by their dependencies.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = build(Path(args.root).resolve())
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
