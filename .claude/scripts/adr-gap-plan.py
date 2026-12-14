#!/usr/bin/env python3
"""Plan the ADRs an architecture review still needs, one per uncovered group.

The review reports gaps as individual requirements, but an ADR is written per
decision, not per row: two requirements of the same system that no Accepted ADR
covers usually need one ADR, while a Foundation gap and a Presentation gap are
different decisions. This script reads the requirement sources and groups the
uncovered ones into a suggested ADR each:

    - docs/architecture/tr-registry.yaml entries (id, system, gdd, requirement,
      status; deprecated and superseded entries are left out);
    - every ADR under docs/architecture, its ## Status and the TR ids under
      ## GDD Requirements Addressed (only an Accepted ADR covers);
    - the latest docs/architecture/architecture-review-*.json ledger, when
      present, quoted per requirement for context. The files win: a ledger
      entry that says covered while no Accepted ADR cites the TR is flagged,
      never trusted.

A group is a (system, domain) pair. The system is the registry `system` field,
or the TR prefix; the domain is the GDD file stem, or the system when there is
no GDD. Each suggested ADR carries the dominant requirement as its title, its
requirements, a layer, its dependencies and a priority:

    layer        the system's layer from design/gdd/systems-index.md (Dependency
                 Map first, then the Systems Enumeration category), falling back
                 to TR-domain keywords, then Core
    priority     blocking for Foundation/Core or 3+ requirements; otherwise
                 high for Feature or 2 requirements, medium else
    dependencies Accepted ADRs covering related TRs of the same system in
                 another group

Groups are ordered by layer (Foundation, Core, Feature, Presentation), then by
requirement count (most first), then title. Every requirement gets one evidence
line naming its GDD, its registry line and any ADR that cites it.

This script only observes: it never writes or edits an ADR.

Usage:
    python3 .claude/scripts/adr-gap-plan.py
    python3 .claude/scripts/adr-gap-plan.py --json
    python3 .claude/scripts/adr-gap-plan.py --out /tmp/opencode/adr-gap-plan.md

An absent or empty registry prints "no TR registry: cross-check skipped" and
exits 0: with no left-hand column the plan is not assessed, not empty.

Exit codes: 0 for every completed run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
TR_ID = re.compile(r"^TR-([a-z0-9-]+)-(\d{3})$")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
HEADING = re.compile(r"^(#+)\s+(.*)$")
LIST_ITEM = re.compile(r"^\s*(?:\d+\.|[-*])\s+(.+)$")
REGISTRY_FIELD = re.compile(r"^\s*(system|gdd|requirement|status):\s*(.*)$")
REGISTRY_ID = re.compile(r"^\s*-?\s*id:\s*[\"']?(TR-[A-Za-z0-9_-]+)")

LAYERS = ("Foundation", "Core", "Feature", "Presentation")
LAYER_RANK = {name: index for index, name in enumerate(LAYERS)}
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
PRESENTATION_WORDS = {
    "ui", "hud", "menu", "screen", "audio", "sound", "music", "dialogue",
    "narrative", "text", "localization", "vfx", "camera", "tutorial",
    "accessibility", "settings",
}
FOUNDATION_WORDS = {
    "engine", "core", "input", "save", "persistence", "data", "network",
    "platform", "physics", "rendering", "asset", "state", "storage",
    "serialization", "loading",
}
FEATURE_WORDS = {
    "progression", "economy", "inventory", "quest", "crafting", "shop", "loot",
    "achievement", "skill", "unlock", "reputation", "season",
}


def relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def normalize(text: str) -> str:
    text = re.sub(r"^\[?(?:e\.g\.,?|example:?)\s*", "", text, flags=re.IGNORECASE)
    text = text.replace("[", " ").replace("]", " ")
    text = re.sub(r"\(inferred\)", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    """(line number, line) under the `## name` heading, up to the next heading."""
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if not match or re.sub(r"\s+", " ", match.group(2)).strip().lower() != name.lower():
            continue
        level = len(match.group(1))
        body: list[tuple[int, str]] = []
        for offset in range(index + 1, len(lines)):
            following = lines[offset]
            heading = HEADING.match(following)
            if heading and len(heading.group(1)) <= level:
                break
            body.append((offset + 1, following))
        return body
    return []


def adr_files(root: Path) -> list[Path]:
    directory = root / "docs/architecture"
    return sorted(directory.rglob("adr-*.md")) if directory.is_dir() else []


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


def adr_records(root: Path) -> dict[str, list[dict]]:
    """TR id -> ADRs citing it under ## GDD Requirements Addressed, with status."""
    mapping: dict[str, list[dict]] = defaultdict(list)
    for path in adr_files(root):
        match = FILE_ID.search(path.name)
        if not match:
            continue
        adr = f"ADR-{int(match.group(1)):04d}"
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        status = adr_status(path) or "NO STATUS"
        seen: set[str] = set()
        for _, line in section(lines, "GDD Requirements Addressed"):
            for tr in TR.findall(line):
                if tr in seen:
                    continue
                seen.add(tr)
                mapping[tr].append(
                    {"adr": adr, "status": status, "file": relative(path, root)}
                )
    return mapping


def registry_entries(path: Path) -> list[dict]:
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
    return entries


def is_active(entry: dict) -> bool:
    status = entry["status"].strip().lower()
    return status in ("", "active")


def system_of(entry: dict) -> str:
    if entry["system"].strip():
        return normalize(entry["system"]).replace(" ", "-")
    match = TR_ID.match(entry["tr"])
    return match.group(1) if match else "unknown"


def domain_of(entry: dict, system: str) -> str:
    if entry["gdd"].strip():
        stem = Path(entry["gdd"]).stem.lower()
        stem = re.sub(r"-(system|gdd|design|doc)$", "", stem)
        stem = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
        if stem:
            return stem
    return system


def systems_index(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """(system -> layer from the Dependency Map, system -> category)."""
    path = root / "design/gdd/systems-index.md"
    layers: dict[str, str] = {}
    categories: dict[str, str] = {}
    if not path.is_file():
        return layers, categories
    current_layer = ""
    in_enumeration = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        heading = HEADING.match(line)
        if heading:
            title = heading.group(2).strip()
            match = re.match(
                r"^(Foundation|Core|Feature|Presentation) Layer", title, re.IGNORECASE
            )
            current_layer = match.group(1).title() if match else ""
            in_enumeration = title.lower().startswith("systems enumeration")
            continue
        if current_layer:
            item = LIST_ITEM.match(line)
            if item:
                name = re.split(r"\s+[-\u2013\u2014]\s+|:\s+", item.group(1), maxsplit=1)[0]
                if name.strip() and not name.strip().startswith("["):
                    layers[normalize(name)] = current_layer
        if in_enumeration and line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[0].isdigit():
                categories[normalize(cells[1])] = cells[2]
    return layers, categories


def lookup(mapping: dict[str, str], slug: str) -> str:
    words = set(normalize(slug).split())
    if not words:
        return ""
    for name, value in mapping.items():
        name_words = set(name.split())
        if name_words and name_words <= words:
            return value
    return ""


def layer_for(system: str, layers: dict[str, str], categories: dict[str, str]) -> str:
    found = lookup(layers, system)
    if found:
        return found
    category = lookup(categories, system).lower()
    if category in CATEGORY_LAYER:
        return CATEGORY_LAYER[category]
    words = set(re.split(r"[-_ ]+", system))
    if words & PRESENTATION_WORDS:
        return "Presentation"
    if words & FOUNDATION_WORDS:
        return "Foundation"
    if words & FEATURE_WORDS:
        return "Feature"
    return "Core"


def priority_for(layer: str, count: int) -> str:
    if layer in ("Foundation", "Core") or count >= 3:
        return "blocking"
    if layer == "Feature" or count >= 2:
        return "high"
    return "medium"


def gdd_evidence(root: Path, entry: dict) -> tuple[str, int]:
    """The GDD path and line that define the TR, or ("", 0)."""
    tr = entry["tr"]
    pattern = re.compile(rf"\b{re.escape(tr)}\b")
    candidates: list[Path] = []
    if entry["gdd"].strip():
        candidates.append(root / entry["gdd"])
    directory = root / "design/gdd"
    if directory.is_dir():
        candidates.extend(sorted(directory.glob("*.md")))
    fallback = ""
    seen: set[Path] = set()
    for path in candidates:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        fallback = fallback or relative(path, root)
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            if pattern.search(line):
                return relative(path, root), number
    return fallback, 0


def latest_ledger(root: Path) -> Path | None:
    candidates = sorted((root / "docs/architecture").glob("architecture-review-*.json"))
    return candidates[-1] if candidates else None


def ledger_coverage(path: Path | None) -> tuple[dict[str, str], str]:
    """TR -> status from the latest review ledger, and the label to report."""
    if path is None:
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}, f"{path.name} (unreadable)"
    mapping: dict[str, str] = {}
    requirements = data.get("requirements", []) if isinstance(data, dict) else []
    for requirement in requirements:
        if not isinstance(requirement, dict):
            continue
        tr = str(requirement.get("tr", "")).strip()
        if tr:
            mapping[tr] = str(requirement.get("status", "")).strip() or "not-assessed"
    return mapping, path.name


def title_for(system: str, domain: str, records: list[dict]) -> str:
    dominant = max(records, key=lambda record: (len(record["text"]), record["tr"]))
    text = re.sub(r"\s+", " ", dominant["text"]).strip().rstrip(".")
    display = (domain or system).replace("-", " ").title()
    if len(text) > 64:
        cut = text[:64]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        text = cut.rstrip(",;:") + "..."
    if not text:
        text = dominant["tr"]
    if text.lower().startswith(display.lower()):
        return text
    return f"{display}: {text}"


def evidence_for(record: dict, registry: str) -> str:
    parts = [
        record["tr"],
        record["system"].replace("-", " ").title(),
        record["layer"],
    ]
    text = re.sub(r"\s+", " ", record["text"]).strip()
    if text:
        parts.append(f'"{text}"')
    if record["gdd"]:
        parts.append(
            f"{record['gdd']}:{record['gdd_line']}"
            if record["gdd_line"]
            else f"{record['gdd']} (TR not found)"
        )
    else:
        parts.append("no GDD")
    parts.append(f"{registry}:{record['registry_line']}")
    if not any(adr["status"] == "Accepted" for adr in record["adrs"]):
        parts.append("no Accepted ADR")
    other = [adr for adr in record["adrs"] if adr["status"] != "Accepted"]
    if other:
        parts.append(
            "other ADRs: "
            + ", ".join(f"{adr['adr']} ({adr['status']})" for adr in other)
        )
    if record["ledger"]:
        parts.append(f"ledger: {record['ledger']}")
    if record["stale"]:
        parts.append("ledger says covered but no Accepted ADR is on disk")
    return " · ".join(parts)


def build(root: Path) -> dict:
    registry_path = root / "docs/architecture/tr-registry.yaml"
    entries = (
        [entry for entry in registry_entries(registry_path) if is_active(entry)]
        if registry_path.is_file()
        else []
    )
    if not entries:
        return {
            "registry": relative(registry_path, root) if registry_path.is_file() else None,
            "ledger": None,
            "message": "no TR registry: cross-check skipped",
            "summary": {"requirements": 0, "uncovered": 0, "groups": 0},
            "groups": [],
        }

    adrs = adr_records(root)
    ledger, ledger_note = ledger_coverage(latest_ledger(root))
    layers, categories = systems_index(root)
    registry = relative(registry_path, root)

    records: list[dict] = []
    for entry in entries:
        system = system_of(entry)
        domain = domain_of(entry, system)
        layer = layer_for(system, layers, categories)
        gdd, gdd_line = gdd_evidence(root, entry)
        adr_list = adrs.get(entry["tr"], [])
        accepted = any(adr["status"] == "Accepted" for adr in adr_list)
        ledger_status = ledger.get(entry["tr"], "")
        records.append(
            {
                "tr": entry["tr"],
                "system": system,
                "domain": domain,
                "layer": layer,
                "text": entry["requirement"],
                "gdd": gdd,
                "gdd_line": gdd_line,
                "registry_line": entry["line"],
                "adrs": adr_list,
                "ledger": ledger_status,
                "stale": ledger_status == "covered" and not accepted,
                "group": (system, domain),
            }
        )

    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_system: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        by_system[record["system"]].append(record)
        if not any(adr["status"] == "Accepted" for adr in record["adrs"]):
            grouped[record["group"]].append(record)

    groups: list[dict] = []
    for (system, domain), members in grouped.items():
        dependencies = sorted(
            {
                adr["adr"]
                for other in by_system[system]
                if other["group"] != (system, domain)
                for adr in other["adrs"]
                if adr["status"] == "Accepted"
            }
        )
        ordered = sorted(members, key=lambda member: member["tr"])
        groups.append(
            {
                "title": title_for(system, domain, members),
                "system": system,
                "domain": domain,
                "layer": members[0]["layer"],
                "priority": priority_for(members[0]["layer"], len(members)),
                "dependencies": dependencies,
                "requirements": [
                    {
                        **{key: value for key, value in member.items() if key != "group"},
                        "evidence": evidence_for(member, registry),
                    }
                    for member in ordered
                ],
            }
        )
    groups.sort(
        key=lambda group: (
            LAYER_RANK[group["layer"]],
            -len(group["requirements"]),
            group["title"],
        )
    )
    return {
        "registry": registry,
        "ledger": ledger_note or None,
        "summary": {
            "requirements": len(records),
            "uncovered": sum(len(group["requirements"]) for group in groups),
            "groups": len(groups),
        },
        "groups": groups,
    }


def render_text(data: dict) -> str:
    if data.get("message"):
        return data["message"]
    lines = ["### Required ADRs", ""]
    summary = data["summary"]
    header = (
        f"{summary['uncovered']} requirement(s) uncovered by an Accepted ADR · "
        f"{summary['groups']} ADR(s) to write · registry {data['registry']}"
    )
    if data["ledger"]:
        header += f" · ledger {data['ledger']}"
    lines.append(header)
    lines.append("")
    if not data["groups"]:
        lines.append("Every registered requirement is covered by an Accepted ADR.")
        return "\n".join(lines)
    lines.append("| # | Layer | Priority | Suggested ADR | Requirements | Depends on |")
    lines.append("|---|---|---|---|---|---|")
    for index, group in enumerate(data["groups"], 1):
        title = group["title"].replace("|", "\\|")
        trs = ", ".join(requirement["tr"] for requirement in group["requirements"])
        dependencies = ", ".join(group["dependencies"]) or "none"
        lines.append(
            f"| {index} | {group['layer']} | {group['priority']} | {title} | "
            f"{trs} | {dependencies} |"
        )
    lines.append("")
    lines.append("Evidence:")
    for group in data["groups"]:
        for requirement in group["requirements"]:
            lines.append(f"- {requirement['evidence']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan the ADRs a review still needs.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the rendered plan to this file too")
    args = parser.parse_args(argv)

    data = build(Path(args.root).resolve())
    text = json.dumps(data, indent=2) if args.json else render_text(data)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
