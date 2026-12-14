#!/usr/bin/env python3
"""Deterministic scenario seeds for /review-all-gdds Phase 4.

Phase 4 walks the multi-system moments a per-GDD read cannot show. This script
proposes the starting list from what the GDDs already share, so the walkthrough
starts from evidence instead of a hunch: dependency edges, registry entries
referenced by two or more GDDs, tuning knobs defined in two or more GDDs, and
TR ids cited by two or more GDDs. Each seed quotes the GDD line that connects
the systems and never adds a claim the documents do not contain.

Usage:
    python3 .claude/scripts/scenario-seeds.py
    python3 .claude/scripts/scenario-seeds.py --json
    python3 .claude/scripts/scenario-seeds.py --out /tmp/opencode/scenario-seeds.md

Reads design/gdd/*.md (system GDDs) and design/registry/entities.yaml when
populated. Prints at most five seeds, ranked by number of systems, then shared
signals. With no multi-system signal: "no multi-system signals found".
Exit code is 0: observations, not a verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# Governance and registry docs that live in design/gdd/ but are not system GDDs.
# Kept in sync with gdd-structure-check.sh, review-scope.sh and cross-check.py.
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
MAX_SEEDS = 5
RULE_SECTIONS = {
    "detailed design",
    "core rules",
    "states and transitions",
    "interactions with other systems",
    "formulas",
    "edge cases",
    "acceptance criteria",
}
# The failure modes 4b asks about, in the order the reference lists them.
FAILURE_MODES = (
    "race",
    "feedback loop",
    "broken state transition",
    "contradictory messaging",
    "compounding difficulty",
    "reward conflict",
    "undefined behavior",
)
REGISTRY_LABELS = {
    "entities": "entity",
    "items": "item",
    "formulas": "formula",
    "constants": "constant",
}


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def sections(lines: list[str]) -> dict[str, list[tuple[int, str]]]:
    """Map normalized h2+ heading to [(line number, raw text)] including the heading."""
    found: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    for number, text in enumerate(lines, 1):
        match = re.match(r"^#{2,}\s+(.*)$", text)
        if match:
            current = normalize_heading(match.group(1))
            found.setdefault(current, [])
            found[current].append((number, text))
        elif current is not None:
            found[current].append((number, text))
    return found


def section_map(lines: list[str]) -> dict[int, str | None]:
    """Map each line number to the normalized heading it sits under."""
    mapping: dict[int, str | None] = {}
    current: str | None = None
    for number, text in enumerate(lines, 1):
        match = re.match(r"^#{2,}\s+(.*)$", text)
        if match:
            current = normalize_heading(match.group(1))
        mapping[number] = current
    return mapping


def table_rows(section: list[tuple[int, str]]) -> list[tuple[int, dict[str, str]]]:
    """Parse the first markdown table in a section into (line, header->cell) rows."""
    header: list[str] | None = None
    rows: list[tuple[int, dict[str, str]]] = []
    for number, text in section:
        stripped = text.strip()
        if not stripped.startswith("|"):
            if header is not None and rows:
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
            continue
        if header is None:
            header = [normalize_heading(cell) for cell in cells]
            continue
        rows.append((number, dict(zip(header, cells, strict=False))))
    return rows


def cell(row: dict[str, str], *names: str) -> str:
    for name in names:
        for key, value in row.items():
            if name in key:
                return value
    return ""


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def excerpt(text: str, width: int = 140) -> str:
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


class Gdd:
    def __init__(self, path: Path, root: Path) -> None:
        self.path = path
        self.relative = path.relative_to(root).as_posix()
        self.lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        self.sections = sections(self.lines)
        self.section_of = section_map(self.lines)
        self.title = self._title()

    def _title(self) -> str:
        for line in self.lines:
            match = re.match(r"^#\s+(.+)$", line)
            if match:
                return match.group(1).strip()
        return self.path.stem.replace("-", " ").title()


def load_gdds(root: Path) -> dict[str, Gdd]:
    gdds: dict[str, Gdd] = {}
    directory = root / "design/gdd"
    if not directory.is_dir():
        return gdds
    for path in sorted(directory.glob("*.md")):
        if NON_SYSTEM_GDD.match(path.name):
            continue
        gdd = Gdd(path, root)
        gdds[gdd.relative] = gdd
    return gdds


def resolve_system(name: str, gdds: dict[str, Gdd]) -> str | None:
    cleaned = re.sub(r"\.md$", "", name.strip().strip("[]`").strip(), flags=re.I)
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")
    if not cleaned:
        return None
    stems = {Path(relative).stem.lower(): relative for relative in gdds}
    if cleaned in stems:
        return stems[cleaned]
    for stem in sorted(stems):
        if stem.startswith(cleaned) or cleaned.startswith(stem):
            return stems[stem]
    return None


def dependency_signals(gdds: dict[str, Gdd]) -> list[dict]:
    signals: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(dependent: str, dependency: str, source: Gdd, number: int) -> None:
        key = (dependent, dependency)
        if dependent == dependency or key in seen:
            return
        seen.add(key)
        signals.append(
            {
                "kind": "dependency",
                "name": f"{dependent} depends on {dependency}",
                "systems": [dependent, dependency],
                "cites": [
                    {
                        "file": source.relative,
                        "line": number,
                        "text": source.lines[number - 1].strip(),
                    }
                ],
            }
        )

    for relative in sorted(gdds):
        gdd = gdds[relative]
        section = gdd.sections.get("dependencies", [])
        rows = table_rows(section)
        for number, row in rows:
            system = cell(row, "system", "gdd", "dependency")
            if not system:
                continue
            target = resolve_system(system, gdds)
            if not target:
                continue
            direction = cell(row, "direction").lower()
            if "depends on this" in direction:
                add(target, relative, gdd, number)
            elif "depends on" in direction:
                add(relative, target, gdd, number)
        if not rows:
            for number, line in section:
                for match in re.finditer(r"([A-Za-z0-9_-]+)\.md", line):
                    target = resolve_system(match.group(1), gdds)
                    if target:
                        add(relative, target, gdd, number)
    return signals


def knob_signals(gdds: dict[str, Gdd]) -> list[dict]:
    owners: dict[str, list[dict]] = defaultdict(list)
    for relative in sorted(gdds):
        gdd = gdds[relative]
        for number, row in table_rows(gdd.sections.get("tuning knobs", [])):
            parameter = cell(row, "parameter", "knob", "name").strip("` ")
            if not parameter:
                continue
            key = re.sub(r"[^a-z0-9]+", "_", parameter.lower()).strip("_")
            owners[key].append(
                {"file": relative, "line": number, "text": gdd.lines[number - 1].strip()}
            )
    signals: list[dict] = []
    for key in sorted(owners):
        places = owners[key]
        files = sorted({place["file"] for place in places})
        if len(files) < 2:
            continue
        signals.append(
            {
                "kind": "knob",
                "name": key,
                "systems": files,
                "cites": [
                    {"file": place["file"], "line": place["line"], "text": place["text"]}
                    for place in places
                ],
            }
        )
    return signals


def tr_signals(gdds: dict[str, Gdd]) -> list[dict]:
    owners: dict[str, list[dict]] = defaultdict(list)
    for relative in sorted(gdds):
        gdd = gdds[relative]
        seen: set[str] = set()
        for number, line in enumerate(gdd.lines, 1):
            for tr in TR.findall(line):
                if tr in seen:
                    continue
                seen.add(tr)
                owners[tr].append({"file": relative, "line": number, "text": line.strip()})
    signals: list[dict] = []
    for tr in sorted(owners):
        places = owners[tr]
        files = sorted({place["file"] for place in places})
        if len(files) < 2:
            continue
        signals.append({"kind": "tr", "name": tr, "systems": files, "cites": places})
    return signals


def parse_registry(path: Path) -> list[dict]:
    """Read the registry's documented layout (registry.sh) without a YAML library."""
    entries: list[dict] = []
    section = ""
    entry: dict | None = None
    in_references = False
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        section_match = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if section_match and not line.startswith((" ", "\t")):
            section = section_match.group(1)
            entry = None
            in_references = False
            continue
        entry_match = re.match(r"^\s*-\s+name:\s*(.+)$", line)
        if entry_match:
            entry = {
                "section": section,
                "name": unquote(entry_match.group(1)),
                "line": number,
                "text": stripped,
                "source": "",
                "referenced_by": [],
            }
            entries.append(entry)
            in_references = False
            continue
        if entry is None:
            continue
        field_match = re.match(r"^\s+([A-Za-z_]+):\s*(.*)$", line)
        if field_match:
            key = field_match.group(1)
            value = field_match.group(2).strip()
            in_references = False
            if key == "source":
                entry["source"] = unquote(value)
            elif key == "referenced_by":
                if value.startswith("[") and value.endswith("]"):
                    for item in value[1:-1].split(","):
                        cleaned = unquote(item)
                        if cleaned:
                            entry["referenced_by"].append(cleaned)
                elif value:
                    entry["referenced_by"].append(unquote(value))
                else:
                    in_references = True
            continue
        if in_references:
            item_match = re.match(r"^\s*-\s*(.+)$", line)
            if item_match:
                cleaned = unquote(item_match.group(1))
                if cleaned:
                    entry["referenced_by"].append(cleaned)
    return entries


def first_mention(gdd: Gdd, name: str) -> tuple[int, str] | None:
    variants = [name, name.replace("_", " ")]
    for number, line in enumerate(gdd.lines, 1):
        lowered = line.lower()
        if any(variant and variant.lower() in lowered for variant in variants):
            return number, line.strip()
    return None


def registry_signals(root: Path, gdds: dict[str, Gdd]) -> list[dict]:
    path = root / "design/registry/entities.yaml"
    if not path.is_file():
        return []
    by_name = {Path(relative).name: relative for relative in gdds}
    signals: list[dict] = []
    for entry in parse_registry(path):
        members: set[str] = set()
        for reference in [entry["source"], *entry["referenced_by"]]:
            relative = reference if reference in gdds else by_name.get(Path(reference).name)
            if relative:
                members.add(relative)
        if len(members) < 2:
            continue
        cites = [
            {
                "file": path.relative_to(root).as_posix(),
                "line": entry["line"],
                "text": entry["text"],
            }
        ]
        for relative in sorted(members):
            mention = first_mention(gdds[relative], entry["name"])
            if mention:
                cites.append({"file": relative, "line": mention[0], "text": mention[1]})
        signals.append(
            {
                "kind": REGISTRY_LABELS.get(entry["section"], "registry"),
                "name": entry["name"],
                "systems": sorted(members),
                "cites": cites,
            }
        )
    return signals


def connected_components(signals: list[dict], nodes: list[str]) -> list[list[str]]:
    parent = {node: node for node in nodes}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[max(left_root, right_root)] = min(left_root, right_root)

    for signal in signals:
        members = signal["systems"]
        for member in members[1:]:
            union(members[0], member)

    groups: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        groups[find(node)].append(node)
    return [sorted(group) for group in groups.values() if len(group) > 1]


def chain_order(component: list[str], signals: list[dict]) -> tuple[list[str], bool]:
    """Order dependencies before dependents; a cycle falls back to alphabetical."""
    members = set(component)
    ordering: dict[str, set[str]] = {node: set() for node in component}
    indegree = {node: 0 for node in component}
    for signal in signals:
        if signal["kind"] != "dependency":
            continue
        dependent, dependency = signal["systems"]
        if dependent not in members or dependency not in members:
            continue
        if dependent not in ordering[dependency]:
            ordering[dependency].add(dependent)
            indegree[dependent] += 1
    ready = sorted(node for node in component if indegree[node] == 0)
    order: list[str] = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for follower in sorted(ordering[node]):
            indegree[follower] -= 1
            if indegree[follower] == 0:
                ready.append(follower)
        ready.sort()
    cycle = len(order) != len(component)
    if cycle:
        order.extend(sorted(members - set(order)))
    return order, cycle


def pick_trigger(
    component: list[str],
    signals: list[dict],
    gdds: dict[str, Gdd],
    chain: list[str],
) -> dict | None:
    """Best quotable GDD line: shared signal names, another system, a rule section."""
    signal_names = [
        signal["name"].lower() for signal in signals if signal["kind"] != "dependency"
    ]
    tokens: dict[str, set[str]] = {}
    for relative in component:
        words = re.split(r"[^a-z0-9]+", gdds[relative].title.lower())
        tokens[relative] = {word for word in words if len(word) > 2}
    position = {relative: index for index, relative in enumerate(chain)}
    candidates: list[tuple[int, int, int, str, str]] = []
    for relative in component:
        gdd = gdds[relative]
        for number, text in enumerate(gdd.lines, 1):
            stripped = text.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if re.fullmatch(r"\|?[\s:|-]+\|?", stripped):
                continue
            if stripped.strip("[] ").lower() in {"to be designed", "tbd", "todo"}:
                continue
            if re.match(
                r"^>\s*\*\*(status|author|last updated|last verified|implements pillar)\*\*",
                stripped,
                re.IGNORECASE,
            ):
                continue
            if stripped.startswith("|") and number < len(gdd.lines):
                following = gdd.lines[number].strip()
                if re.fullmatch(r"\|?[\s:|-]+\|?", following):
                    continue
            lowered = stripped.lower()
            score = 0
            for name in signal_names:
                if name and name in lowered:
                    score += 3
            for other, other_tokens in tokens.items():
                if other != relative and any(token in lowered for token in other_tokens):
                    score += 1
            if gdd.section_of.get(number) in RULE_SECTIONS:
                score += 2
            candidates.append(
                (score, position.get(relative, len(chain)), number, relative, stripped)
            )
    if not candidates:
        return None
    _, _, number, relative, text = max(
        candidates, key=lambda item: (item[0], -item[1], -item[2])
    )
    return {"file": relative, "line": number, "text": text}


def describe(signal: dict) -> str:
    kind = signal["kind"]
    name = signal["name"]
    cites = signal["cites"]
    if kind == "dependency":
        dependent, dependency = signal["systems"]
        cite = cites[0]
        return (
            f"{dependent} depends on {dependency}: \"{excerpt(cite['text'])}\" "
            f"({cite['file']}:{cite['line']})"
        )
    if kind in ("knob", "tr"):
        label = "tuning knob" if kind == "knob" else "requirement"
        quotes = "; ".join(
            f"\"{excerpt(cite['text'])}\" ({cite['file']}:{cite['line']})"
            for cite in cites
        )
        return f"shared {label} '{name}': {quotes}"
    registry_cite = next(
        (cite for cite in cites if cite["file"].startswith("design/registry/")), None
    )
    gdd_cites = [cite for cite in cites if cite is not registry_cite]
    where = f" ({registry_cite['file']}:{registry_cite['line']})" if registry_cite else ""
    quotes = "; ".join(
        f"\"{excerpt(cite['text'])}\" ({cite['file']}:{cite['line']})" for cite in gdd_cites
    )
    suffix = f": {quotes}" if quotes else ""
    return (
        f"shared {kind} '{name}' referenced by {', '.join(signal['systems'])}"
        f"{where}{suffix}"
    )


def failure_modes(signals: list[dict], systems: list[str], cycle: bool) -> list[dict]:
    kinds: dict[str, list[dict]] = defaultdict(list)
    for signal in signals:
        kinds[signal["kind"]].append(signal)
    state = [
        signal
        for kind in ("entity", "item", "formula", "constant", "registry")
        for signal in kinds.get(kind, [])
    ]
    knobs = kinds.get("knob", [])
    trs = kinds.get("tr", [])
    dependencies = kinds.get("dependency", [])
    found: dict[str, str] = {}
    related: dict[str, list[str]] = {}
    if state:
        found["race"] = (
            "two systems modify the same shared state: "
            + ", ".join(f"'{signal['name']}'" for signal in state)
        )
        related["race"] = [f"{signal['kind']} {signal['name']}" for signal in state]
    if cycle:
        found["feedback loop"] = (
            "the dependency chain is a cycle: " + " → ".join([*systems, systems[0]])
        )
        related["feedback loop"] = [
            f"dependency {signal['name']}" for signal in dependencies
        ]
    elif knobs:
        found["feedback loop"] = (
            "a shared knob is read and written across the chain: "
            + ", ".join(f"'{signal['name']}'" for signal in knobs)
        )
        related["feedback loop"] = [f"knob {signal['name']}" for signal in knobs]
    if dependencies:
        dependent, dependency = dependencies[0]["systems"]
        found["broken state transition"] = (
            f"{dependent} assumes state that {dependency} may have changed"
        )
        related["broken state transition"] = [
            f"dependency {signal['name']}" for signal in dependencies
        ]
    if trs:
        found["contradictory messaging"] = (
            "two systems cite the same requirement: "
            + ", ".join(f"'{signal['name']}'" for signal in trs)
        )
        related["contradictory messaging"] = [f"tr {signal['name']}" for signal in trs]
    if knobs:
        found["compounding difficulty"] = (
            "both systems scale the same knob: "
            + ", ".join(f"'{signal['name']}'" for signal in knobs)
        )
        related["compounding difficulty"] = [f"knob {signal['name']}" for signal in knobs]
    if state and knobs:
        found["reward conflict"] = (
            f"the same trigger can reward through shared state '{state[0]['name']}' "
            f"and knob '{knobs[0]['name']}'"
        )
        related["reward conflict"] = [
            f"{state[0]['kind']} {state[0]['name']}",
            f"knob {knobs[0]['name']}",
        ]
    if len(systems) >= 3:
        found["undefined behavior"] = (
            f"{len(systems)} systems activate together: check whether any GDD "
            "defines the combined state"
        )
        related["undefined behavior"] = list(systems)
    return [
        {"mode": mode, "reason": found[mode], "signals": related.get(mode, [])}
        for mode in FAILURE_MODES
        if mode in found
    ]


def build(root: Path) -> dict:
    gdds = load_gdds(root)
    signals = (
        dependency_signals(gdds)
        + knob_signals(gdds)
        + tr_signals(gdds)
        + registry_signals(root, gdds)
    )
    signals.sort(key=lambda signal: (signal["kind"], signal["name"], signal["systems"]))
    scenarios: list[dict] = []
    for component in connected_components(signals, sorted(gdds)):
        members = set(component)
        chain, cycle = chain_order(component, signals)
        involved = [signal for signal in signals if set(signal["systems"]) <= members]
        trigger = pick_trigger(component, involved, gdds, chain)
        if trigger is None:
            continue
        scenarios.append(
            {
                "name": " → ".join(gdds[relative].title for relative in chain),
                "systems": chain,
                "trigger": trigger,
                "chain": chain,
                "why_risky": [describe(signal) for signal in involved],
                "signals": involved,
                "failure_modes": failure_modes(involved, component, cycle),
            }
        )
    scenarios.sort(
        key=lambda scenario: (
            -len(scenario["systems"]),
            -len(scenario["signals"]),
            scenario["name"],
        )
    )
    scenarios = scenarios[:MAX_SEEDS]
    message = None
    if not signals:
        message = "no multi-system signals found"
    elif not scenarios:
        message = "no scenario could be quoted from the GDDs"
    return {
        "gdds": sorted(gdds),
        "signals": signals,
        "scenarios": scenarios,
        "message": message,
    }


def render_text(data: dict) -> str:
    if not data["scenarios"]:
        return f"{data['message']}\n"
    lines = [
        (
            f"scenario-seeds: {len(data['gdds'])} system GDD(s), "
            f"{len(data['signals'])} multi-system signal(s), "
            f"{len(data['scenarios'])} seed(s)"
        ),
        "",
    ]
    for index, scenario in enumerate(data["scenarios"], 1):
        trigger = scenario["trigger"]
        lines.append(f"## {index}. {scenario['name']}")
        lines.append(f"- Trigger: \"{trigger['text']}\" ({trigger['file']}:{trigger['line']})")
        lines.append(f"- Chain: {' → '.join(scenario['chain'])}")
        lines.append("- Why risky:")
        lines.extend(f"  - {reason}" for reason in scenario["why_risky"])
        lines.append("- Failure modes to check:")
        lines.extend(
            f"  - {failure['mode']}: {failure['reason']}"
            for failure in scenario["failure_modes"]
        )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Seed /review-all-gdds Phase 4 with multi-system scenarios."
    )
    parser.add_argument(
        "--root", default=".", help="project root (default: current directory)"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--out", help="write the seeds to this file instead of stdout")
    args = parser.parse_args(argv)

    data = build(Path(args.root).resolve())
    rendered = (
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if args.json
        else render_text(data)
    )
    if args.out:
        out = Path(args.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
