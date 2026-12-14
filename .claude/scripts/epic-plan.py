#!/usr/bin/env python3
"""Plan one epic block per in-scope system for /create-epics.

Phase 3 of /create-epics assembles each epic by hand from sources that live in
different files: the system list and layers in design/gdd/systems-index.md, the
module boundary in docs/architecture/architecture.md, the requirements in
docs/architecture/tr-registry.yaml, and the ADR statuses and engine risk under
docs/architecture/adr-*.md. Read one at a time, a system is easy to lose or to
count wrong. This script joins them once and prints one draft block per epic in
the Phase 3 format:

    ## Epic: Combat System
    **Layer**: Core
    **GDD**: design/gdd/combat-system.md
    **Architecture Module**: Combat Module
    **Governing ADRs**: ADR-0003
    **Engine Risk**: HIGH
    **Requirements covered by Accepted ADRs**: 1 / 2
    **Untraced Requirements**: TR-combat-002 (ADR-0009 Proposed)
    **Suggested Epic Slug**: combat-system

Coverage follows the skill's rule: a requirement is covered only when an
Accepted ADR addresses it under `## GDD Requirements Addressed`. A requirement
whose only ADR is Proposed (or any other status) is untraced and carries why.
Governing ADRs are the Accepted ADRs that address one of the system's
requirements or name the system itself. Engine risk is the highest Knowledge
Risk among the governing ADRs, else the highest risk level stated in
docs/engine-reference/<engine>/VERSION.md, else NOT ASSESSED.

The scope is `all` (default), `layer:<Foundation|Core|Feature|Presentation|
Polish>` or a system name, matched by name, slug or GDD stem. An empty scope is
reported, never silently treated as all. Systems are ordered by layer
(Foundation, Core, Feature, Presentation, Polish), then by the index's design
order, then by name.

This planner only observes: it never writes an EPIC.md. `--out` writes the
rendered plan to a file, and refuses an EPIC.md path.

Usage:
    python3 .claude/scripts/epic-plan.py
    python3 .claude/scripts/epic-plan.py --scope layer:core
    python3 .claude/scripts/epic-plan.py --scope combat --json
    python3 .claude/scripts/epic-plan.py --out /tmp/opencode/epic-plan.md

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
ARCHITECTURE = "docs/architecture/architecture.md"
REGISTRY = "docs/architecture/tr-registry.yaml"
ADR_DIR = "docs/architecture"
ENGINE_REFERENCE = "docs/engine-reference"

LAYERS = ("Foundation", "Core", "Feature", "Presentation", "Polish")
LAYER_RANK = {layer.casefold(): rank for rank, layer in enumerate(LAYERS)}
RISK_RANK = {"NOT ASSESSED": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
STATUSES = ("Accepted", "Proposed", "Deprecated", "Superseded", "Rejected")
CATEGORY_LAYER = {
    "core": "Foundation",
    "gameplay": "Core",
    "progression": "Feature",
    "economy": "Feature",
    "persistence": "Core",
    "ui": "Presentation",
    "audio": "Presentation",
    "narrative": "Presentation",
    "meta": "Presentation",
}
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
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
TR_ID = re.compile(r"^TR-([a-z0-9-]+)-(\d{3})$")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
REGISTRY_ID = re.compile(r"^\s*-?\s*id:\s*[\"']?(TR-[A-Za-z0-9_-]+)")
REGISTRY_FIELD = re.compile(r"^\s*(system|gdd|requirement|status):\s*(.*)$")
GDD_MENTION = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9_-]*)\.md\b")
LIST_ITEM = re.compile(r"^\s*(?:\d+\.|[-*])\s+(.*)$")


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


def unquote(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def issue(check: str, message: str, system: str = "") -> dict:
    return {"check": check, "system": system, "message": message}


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


def tables(section_lines: list[tuple[int, str]]) -> list[tuple[int, list[str], list[tuple[int, list[str]]]]]:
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
    """The index key a Dependency Map item names, by exact or prefix match."""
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


def read_index(root: Path) -> tuple[Path | None, list[dict], list[dict]]:
    """The systems from systems-index.md, with layer, priority and order."""
    path = root / INDEX
    if not path.is_file():
        return None, [], [issue("no-systems-index", f"{INDEX} not found")]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    issues: list[dict] = []
    systems: list[dict] = []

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
    category_i = column(header, "category", 2)
    priority_i = column(header, "priority", 3)
    gdd_i = column(header, "design doc", 5)
    depends_i = column(header, "depends on", 6)

    for position, (_, values) in enumerate(rows):
        name = clean_cell(cell_at(values, name_i))
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        raw_number = clean_cell(cell_at(values, number_i))
        number = int(raw_number) if raw_number.isdigit() else position + 1
        systems.append(
            {
                "name": name,
                "key": name_key(name),
                "slug": slugify(name) or f"system-{number}",
                "category": clean_cell(cell_at(values, category_i)),
                "priority": clean_cell(cell_at(values, priority_i)),
                "gdd_cell": clean_cell(cell_at(values, gdd_i)),
                "dependencies": split_list(cell_at(values, depends_i)),
                "number": number,
                "position": position,
                "layer": "",
                "layer_source": "",
                "design_order": number,
            }
        )

    layers, design_order = read_order(lines, systems)
    for system in systems:
        key = system["key"]
        layer = layers.get(key, "")
        if layer:
            system["layer"] = layer
            system["layer_source"] = "systems-index"
        else:
            category = system["category"].casefold()
            if category in CATEGORY_LAYER:
                system["layer"] = CATEGORY_LAYER[category]
                system["layer_source"] = "category"
            else:
                system["layer"] = "Core"
                system["layer_source"] = "default"
                issues.append(
                    issue(
                        "layer-defaulted",
                        f"{system['name']} has no layer in {INDEX}: using Core",
                        system["name"],
                    )
                )
        system["design_order"] = design_order.get(key, system["design_order"])
        system["gdd"] = resolve_gdd(root, system)
        system["gdd_stem"] = Path(system["gdd"]).stem
        system["gdd_exists"] = (root / system["gdd"]).is_file()
        if not system["gdd_exists"]:
            issues.append(
                issue(
                    "gdd-missing",
                    f"{system['name']} names {system['gdd']}, which does not exist",
                    system["name"],
                )
            )
        if system["layer"].casefold() not in {layer.casefold() for layer in LAYERS[:4]}:
            issues.append(
                issue(
                    "layer-not-epic",
                    f"{system['name']} is in the {system['layer']} layer, which is not "
                    "an epic layer (Foundation/Core/Feature/Presentation): decide its "
                    "epic layer before writing EPIC.md",
                    system["name"],
                )
            )
    return path, systems, issues


def read_order(lines: list[str], systems: list[dict]) -> tuple[dict[str, str], dict[str, int]]:
    """System key -> layer and design order from the Dependency Map and design order."""
    keys = [system["key"] for system in systems]
    layers: dict[str, str] = {}
    design_order: dict[str, int] = {}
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
        if key and layer and key not in layers:
            layers[key] = layer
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
            if layer_i is not None and key not in layers:
                layer = canonical_layer(cell_at(values, layer_i))
                if layer:
                    layers[key] = layer
            if order_i is not None:
                raw = clean_cell(cell_at(values, order_i))
                if raw.isdigit():
                    design_order[key] = min(design_order.get(key, int(raw)), int(raw))
    return layers, design_order


def resolve_gdd(root: Path, system: dict) -> str:
    """The row's Design Doc, else the slug's GDD, else a same-named GDD file."""
    text = system["gdd_cell"]
    if text and text.casefold() not in EMPTY_CELLS:
        path = text.replace("\\", "/")
        while path.startswith("./"):
            path = path[2:]
        if "/" not in path:
            path = f"design/gdd/{path}"
        return path
    candidate = f"design/gdd/{system['slug']}.md"
    directory = root / "design/gdd"
    if (root / candidate).is_file() or not directory.is_dir():
        return candidate
    wanted = core_tokens(system["name"])
    for path in sorted(directory.glob("*.md")):
        if core_tokens(path.stem) == wanted:
            return relative(path, root)
    return candidate


def read_modules(root: Path) -> tuple[Path | None, list[str], list[list[str]], list[dict]]:
    """Module names and table rows from architecture.md's Module Ownership."""
    path = root / ARCHITECTURE
    if not path.is_file():
        return None, [], [], [issue("no-architecture", f"{ARCHITECTURE} not found")]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    modules: list[str] = []
    rows: list[list[str]] = []

    def add(name: str) -> None:
        text = clean_cell(name)
        if text and text.casefold() not in EMPTY_CELLS and text not in modules:
            modules.append(text)

    for _, line in section(lines, "Module Ownership"):
        heading = HEADING.match(line)
        if heading:
            if len(heading.group(1)) >= 3:
                title = heading.group(2).strip()
                bare = re.sub(r"\s+layer$", "", title, flags=re.IGNORECASE)
                if title and not canonical_layer(bare):
                    add(title)
            continue
    for _, _, table_rows in tables(section(lines, "Module Ownership")):
        for _, values in table_rows:
            if not values:
                continue
            add(values[0])
            rows.append(values)
    return path, modules, rows, []


def match_module(system: dict, modules: list[str], rows: list[list[str]]) -> str:
    """The module whose name matches the system, or '' when none does."""
    wanted = core_tokens(system["name"]) | core_tokens(system["slug"])
    best = ""
    best_score: tuple[int, int] | None = None
    for module in modules:
        found = core_tokens(module)
        if not wanted or not found:
            continue
        if wanted == found:
            score = (3, len(found))
        elif wanted <= found or found <= wanted:
            score = (2, len(wanted & found))
        else:
            continue
        if best_score is None or score > best_score:
            best, best_score = module, score
    if best:
        return best
    for values in rows:
        module = clean_cell(values[0]) if values else ""
        if not module:
            continue
        owned = set(tokens(" ".join(values[1:])))
        if wanted and wanted <= owned:
            return module
    return ""


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / ADR_DIR
    if directory.is_dir():
        for path in sorted(directory.rglob("adr-*.md")):
            match = FILE_ID.search(path.name)
            if match:
                found.setdefault(f"ADR-{int(match.group(1)):04d}", path)
    return found


def adr_status(path: Path) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^\s*#+\s*Status\b\s*:?\s*(.*)$", line, re.IGNORECASE)
        if not match:
            match = re.match(r"^\s*(?:\*\*)?Status(?:\*\*)?\s*:\s*(.*)$", line, re.IGNORECASE)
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


def risk_of(value: str) -> str:
    text = re.sub(r"[*_`]", "", value).upper()
    for level in ("HIGH", "MEDIUM", "LOW"):
        if re.search(rf"\b{level}\b", text):
            return level
    return "NOT ASSESSED"


def table_value(section_lines: list[tuple[int, str]], name: str) -> str:
    """The value cell of the `| **name** | value |` row, or ''."""
    for _, _, rows in tables(section_lines):
        for _, values in rows:
            if len(values) >= 2 and values[0].casefold() == name.casefold() and values[1]:
                return values[1]
    return ""


def adr_risk(lines: list[str]) -> str:
    engine = section(lines, "Engine Compatibility")
    direct = table_value(engine, "Knowledge Risk")
    if direct:
        return risk_of(direct)
    for _, line in engine:
        match = re.match(r"^\s*(?:\*\*)?Knowledge Risk(?:\*\*)?\s*:\s*(.+)$", line, re.IGNORECASE)
        if match:
            return risk_of(match.group(1))
    for _, header, rows in tables(engine):
        lowered = [cell.casefold() for cell in header]
        if "knowledge risk" not in lowered:
            continue
        index = lowered.index("knowledge risk")
        for _, values in rows:
            if index < len(values):
                return risk_of(values[index])
    return "NOT ASSESSED"


def read_adrs(root: Path) -> list[dict]:
    records: list[dict] = []
    for adr, path in adr_files(root).items():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        addressed = section(lines, "GDD Requirements Addressed")
        trs = sorted(set(TR.findall("\n".join(line for _, line in addressed))))
        systems = {
            name_key(stem)
            for _, line in addressed
            for stem in GDD_MENTION.findall(line)
        }
        records.append(
            {
                "adr": adr,
                "file": relative(path, root),
                "status": adr_status(path) or "NO STATUS",
                "trs": set(trs),
                "systems": systems,
                "risk": adr_risk(lines),
            }
        )
    return records


def read_engine_name(root: Path) -> str:
    for filename in ("project.yaml", "project.local.yaml"):
        path = root / filename
        if not path.is_file():
            continue
        in_engine = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^engine:\s*", line):
                inline = re.search(r"name\s*:\s*['\"]?([^,'\"}]+)", line)
                if inline:
                    return inline.group(1).strip()
                in_engine = True
                continue
            if in_engine:
                if re.match(r"^\S", line):
                    break
                match = re.match(r"^\s+name:\s*(.+?)\s*$", line)
                if match:
                    return match.group(1).strip().strip("'\"")
    return ""


def engine_key(name: str) -> str:
    lowered = name.lower()
    for key in ("godot", "unity", "unreal", "web"):
        if key in lowered:
            return key
    return ""


def version_risk(lines: list[str]) -> str:
    """The highest Risk Level stated in VERSION.md, else NOT ASSESSED."""
    best = "NOT ASSESSED"
    for _, header, rows in tables(list(enumerate(lines, 1))):
        lowered = [cell.casefold() for cell in header]
        risk_i = next((index for index, cell in enumerate(lowered) if cell.startswith("risk")), None)
        if risk_i is None:
            continue
        for _, values in rows:
            if risk_i < len(values):
                level = risk_of(values[risk_i])
                if RISK_RANK[level] > RISK_RANK[best]:
                    best = level
    return best


def engine_info(root: Path) -> tuple[dict, list[dict]]:
    name = read_engine_name(root)
    key = engine_key(name)
    path = root / ENGINE_REFERENCE / key / "VERSION.md" if key else None
    info = {"name": name, "version": "", "risk": "NOT ASSESSED", "version_file": None}
    issues: list[dict] = []
    if not name:
        issues.append(issue("no-engine", "no engine pinned in project.yaml: risk levels not assessed"))
    if path is not None and path.is_file():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        info["version"] = table_value(list(enumerate(lines, 1)), "Engine Version")
        info["risk"] = version_risk(lines)
        info["version_file"] = relative(path, root)
    else:
        expected = f"{ENGINE_REFERENCE}/{key}/VERSION.md" if key else f"{ENGINE_REFERENCE}/<engine>/VERSION.md"
        issues.append(issue("no-version-reference", f"no {expected}: engine risk not assessed"))
    return info, issues


def read_registry(root: Path) -> tuple[Path | None, list[dict], list[dict]]:
    path = root / REGISTRY
    if not path.is_file():
        return None, [], [issue("no-registry", f"{REGISTRY} not found: requirement coverage not assessed")]
    entries: list[dict] = []
    current: dict | None = None
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
    ):
        if line.lstrip().startswith("#"):
            continue
        match = REGISTRY_ID.match(line)
        if match:
            current = {
                "tr": match.group(1),
                "system": "",
                "gdd": "",
                "requirement": "",
                "status": "active",
                "line": number,
            }
            entries.append(current)
            continue
        if current is None:
            continue
        match = REGISTRY_FIELD.match(line)
        if match:
            current[match.group(1)] = unquote(match.group(2))
    active = [entry for entry in entries if entry["status"].strip().casefold() in ("", "active")]
    return path, active, []


def system_for_entry(entry: dict, systems: list[dict]) -> dict | None:
    """The index system a registry entry belongs to.

    Tried in order: the `system` field, the GDD file stem (the index's system
    key), then the TR prefix alias.
    """
    names = [entry["system"], Path(entry["gdd"]).stem if entry["gdd"] else ""]
    match = TR_ID.match(entry["tr"])
    if match:
        names.append(match.group(1))
    for name in names:
        wanted = core_tokens(name)
        if not wanted:
            continue
        best: dict | None = None
        best_score: tuple[int, int] | None = None
        for system in systems:
            found = core_tokens(system["name"]) | core_tokens(system["slug"])
            if not found:
                continue
            if wanted == found:
                score = (3, len(found))
            elif wanted <= found:
                score = (2, len(wanted))
            elif found <= wanted:
                score = (1, len(found))
            else:
                continue
            if best_score is None or score > best_score:
                best, best_score = system, score
        if best is not None:
            return best
    return None


def tr_key(tr: str) -> tuple[str, int]:
    match = TR_ID.match(tr)
    return (match.group(1), int(match.group(2))) if match else (tr, 0)


def matches_system(alias: str, system: dict) -> bool:
    known = {name_key(system["name"]), system["slug"], name_key(system["gdd_stem"])}
    if name_key(alias) in known:
        return True
    wanted = core_tokens(system["name"]) | core_tokens(system["slug"])
    found = core_tokens(alias)
    return bool(wanted and found and (wanted <= found or found <= wanted))


def build_epic(
    system: dict,
    requirements: list[dict],
    adrs: list[dict],
    modules: list[str],
    module_rows: list[list[str]],
    engine: dict,
    registry_present: bool,
) -> dict:
    governing: list[dict] = []
    tr_ids = {entry["tr"] for entry in requirements}
    for adr in adrs:
        if adr["status"] != "Accepted":
            continue
        if adr["trs"] & tr_ids or any(matches_system(alias, system) for alias in adr["systems"]):
            governing.append(adr)
    governing.sort(key=lambda adr: adr["adr"])

    covered = 0
    untraced: list[dict] = []
    for entry in requirements:
        citing = [adr for adr in adrs if entry["tr"] in adr["trs"]]
        accepted = [adr for adr in citing if adr["status"] == "Accepted"]
        if accepted:
            covered += 1
            continue
        why = ", ".join(f"{adr['adr']} {adr['status']}" for adr in citing) or "no ADR"
        untraced.append(
            {
                "tr": entry["tr"],
                "requirement": entry["requirement"],
                "adrs": [{"adr": adr["adr"], "status": adr["status"]} for adr in citing],
                "why": why,
            }
        )

    adr_risks = [adr["risk"] for adr in governing]
    highest = max(adr_risks, key=lambda level: RISK_RANK[level]) if adr_risks else "NOT ASSESSED"
    if RISK_RANK[highest] > RISK_RANK["NOT ASSESSED"]:
        risk, risk_source = highest, "governing ADRs"
    elif engine["risk"] != "NOT ASSESSED":
        risk, risk_source = engine["risk"], "VERSION.md"
    else:
        risk, risk_source = "NOT ASSESSED", "none"

    module = match_module(system, modules, module_rows)
    return {
        "system": system["name"],
        "slug": system["slug"],
        "layer": system["layer"],
        "layer_source": system["layer_source"],
        "priority": system["priority"],
        "dependencies": system["dependencies"],
        "design_order": system["design_order"],
        "gdd": system["gdd"],
        "gdd_exists": system["gdd_exists"],
        "module": module or None,
        "governing_adrs": [
            {"adr": adr["adr"], "risk": adr["risk"]} for adr in governing
        ],
        "engine_risk": risk,
        "engine_risk_source": risk_source,
        "requirements": {
            "assessed": registry_present,
            "covered": covered,
            "total": len(requirements),
        },
        "untraced": untraced,
    }


def resolve_scope(scope: str, systems: list[dict]) -> tuple[list[dict], str]:
    """The systems in scope, and why when none are."""
    value = normalize(scope) or "all"
    if value.casefold() == "all":
        return systems, ""
    if value.casefold().startswith("layer:"):
        raw = value.split(":", 1)[1].strip()
        layer = canonical_layer(raw)
        if not layer:
            return [], f"no systems in scope: unknown layer {raw!r} (expected one of {', '.join(LAYERS)})"
        selected = [system for system in systems if system["layer"].casefold() == layer.casefold()]
        if not selected:
            return [], f"no systems in scope for layer {layer}"
        return selected, ""
    wanted = name_key(value)
    exact = [
        system
        for system in systems
        if wanted
        in {
            name_key(system["name"]),
            system["slug"],
            name_key(system["gdd_stem"]),
        }
    ]
    if exact:
        return exact, ""
    query = core_tokens(value)
    partial = [
        system
        for system in systems
        if query
        and query <= (core_tokens(system["name"]) | core_tokens(system["slug"]))
    ]
    if partial:
        return partial, ""
    return [], f"no systems in scope for {value!r}"


def build(root: Path, scope: str) -> dict:
    index_path, systems, issues = read_index(root)
    architecture_path, modules, module_rows, architecture_issues = read_modules(root)
    issues += architecture_issues
    registry_path, entries, registry_issues = read_registry(root)
    issues += registry_issues
    engine, engine_issues = engine_info(root)
    issues += engine_issues
    adrs = read_adrs(root)

    by_system: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        system = system_for_entry(entry, systems)
        if system is None:
            issues.append(
                issue(
                    "registry-system-unknown",
                    f"{entry['tr']} names system {entry['system']!r}, "
                    f"which matches no row in {INDEX}",
                )
            )
            continue
        by_system[system["key"]].append(entry)

    selected, scope_message = resolve_scope(scope, systems)
    epics = [
        build_epic(
            system,
            sorted(by_system.get(system["key"], []), key=lambda entry: tr_key(entry["tr"])),
            adrs,
            modules,
            module_rows,
            engine,
            registry_path is not None,
        )
        for system in selected
    ]
    epics.sort(
        key=lambda epic: (
            LAYER_RANK[epic["layer"].casefold()],
            epic["design_order"],
            name_key(epic["system"]),
        )
    )

    message = None
    if not epics:
        if not systems:
            message = f"no systems: {INDEX} not found" if index_path is None else f"no systems in {INDEX}"
        elif scope_message:
            message = scope_message
        else:
            message = f"no systems in scope for --scope {scope!r}"

    return {
        "scope": scope,
        "systems_index": relative(index_path, root) if index_path else None,
        "architecture": relative(architecture_path, root) if architecture_path else None,
        "registry": relative(registry_path, root) if registry_path else None,
        "engine": engine,
        "count": len(epics),
        "epics": epics,
        "issues": issues,
        "message": message,
    }


def render_epic(epic: dict) -> str:
    gdd = epic["gdd"] + ("" if epic["gdd_exists"] else " (not found)")
    module = epic["module"] or f"not mapped in {ARCHITECTURE}"
    adrs = ", ".join(adr["adr"] for adr in epic["governing_adrs"]) or "none"
    requirements = epic["requirements"]
    if requirements["assessed"]:
        coverage = f"{requirements['covered']} / {requirements['total']}"
    else:
        coverage = "not assessed (no TR registry)"
    untraced = ", ".join(f"{entry['tr']} ({entry['why']})" for entry in epic["untraced"]) or "None"
    return "\n".join(
        [
            f"## Epic: {epic['system']}",
            f"**Layer**: {epic['layer']}",
            f"**GDD**: {gdd}",
            f"**Architecture Module**: {module}",
            f"**Governing ADRs**: {adrs}",
            f"**Engine Risk**: {epic['engine_risk']}",
            f"**Requirements covered by Accepted ADRs**: {coverage}",
            f"**Untraced Requirements**: {untraced}",
            f"**Suggested Epic Slug**: {epic['slug']}",
        ]
    )


def render_text(data: dict) -> str:
    if not data["epics"]:
        return data["message"] or "No systems in scope."
    text = "\n\n".join(render_epic(epic) for epic in data["epics"])
    if data["issues"]:
        notes = "\n".join(f"Note: {entry['check']}: {entry['message']}" for entry in data["issues"])
        text = f"{text}\n\n{notes}"
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan epic blocks for /create-epics.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--scope", default="all", help="all | layer:<name> | <system>")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the rendered plan to this file too")
    args = parser.parse_args(argv)

    if args.out and Path(args.out).name.lower() == "epic.md":
        raise SystemExit("epic-plan: --out never writes an EPIC.md; pass a plan path")

    data = build(Path(args.root).resolve(), args.scope)
    text = json.dumps(data, indent=2, ensure_ascii=False) if args.json else render_text(data)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
