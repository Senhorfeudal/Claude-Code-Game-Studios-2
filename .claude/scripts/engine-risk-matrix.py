#!/usr/bin/env python3
"""Engine risk matrix for /architecture-review.

Every ADR records its engine exposure in `## Engine Compatibility`: a Knowledge
Risk, the post-cutoff APIs it depends on, and the verification it still needs.
Read one ADR at a time those fields are easy to skim and easy to lose: two ADRs
can cover one system at different risk, a HIGH ADR can age past its
`Last Verified` date, and an API can be listed with no verification at all.
This script reads every ADR once and writes the matrix:

    System | ADRs | Domains | max Knowledge Risk | post-cutoff APIs |
    verification needed

It groups the ADRs by the GDD systems under `## GDD Requirements Addressed`,
keeps the highest Knowledge Risk per system, and lists every HIGH item first
with the ADR and the API. It also reads the pinned engine's
docs/engine-reference/<engine>/VERSION.md when present, for the engine version
and the post-cutoff note. With no engine pinned it says
"no engine pinned: risk levels not assessed" and still reports the risks the
ADRs declare themselves.

Flags:
    STALE       Knowledge Risk MEDIUM/HIGH and Last Verified older than 90 days
    UNVERIFIED  post-cutoff APIs listed but Verification Required is empty/None
    ORPHAN      the ADR covers a GDD system with no GDD on disk

Usage:
    python3 .claude/scripts/engine-risk-matrix.py
    python3 .claude/scripts/engine-risk-matrix.py --json
    python3 .claude/scripts/engine-risk-matrix.py --out /tmp/opencode/engine-risk.md

This script only observes: it never writes or edits an ADR.
Exit codes: 0 for every completed run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

STALE_DAYS = 90
RISK_LEVELS = ("HIGH", "MEDIUM", "LOW", "NOT ASSESSED")
RISK_RANK = {level: len(RISK_LEVELS) - index for index, level in enumerate(RISK_LEVELS)}
ENGINE_KEYS = ("godot", "unity", "unreal", "web")
NONE_WORDS = {
    "",
    "-",
    "n/a",
    "na",
    "none",
    "none known",
    "not applicable",
    "nothing",
}
SKIP_SYSTEMS = {
    "all",
    "foundational",
    "general",
    "n-a",
    "na",
    "none",
    "tbd",
    "unmapped",
}
HEADING = re.compile(r"^(#+)\s+(.*)$")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
ADR_ID = re.compile(r"\bADR[-_ ]?(\d{3,4})\b", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)


def relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def section(lines: list[str], name: str) -> list[str]:
    """Lines under the `## name` heading, up to the next heading at its level."""
    collected: list[str] = []
    inside = False
    level = 0
    for line in lines:
        match = HEADING.match(line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            if re.sub(r"\s+", " ", match.group(2)).strip().lower() == name.lower():
                inside, level = True, len(match.group(1))
        elif inside:
            collected.append(line)
    return collected


def cells(line: str) -> list[str]:
    """The cells of a markdown table row, without the outer pipes."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    parts = re.split(r"(?<!\\)\|", stripped)
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [part.replace("\\|", "|").strip() for part in parts]


def table_row(lines: list[str], label: str) -> str | None:
    """The value cell of the `| **label** | value |` row, or None."""
    for line in lines:
        row = cells(line)
        if len(row) < 2:
            continue
        key = re.sub(r"[*_`]", "", row[0]).strip().lower()
        if key == label.lower():
            return "|".join(row[1:]).strip()
    return None


def first_date(lines: list[str]) -> str:
    for line in lines:
        match = DATE.search(line)
        if match:
            return match.group(1)
    return ""


def age_days(value: str) -> int | None:
    try:
        then = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return (date.today() - then).days


def plain(raw: str | None) -> str:
    """A table cell without markdown emphasis; a template placeholder is empty."""
    if raw is None:
        return ""
    value = re.sub(r"[*_`]", "", raw).strip()
    if not value or value.startswith("["):
        return ""
    return value


def risk_of(raw: str | None) -> str:
    value = plain(raw).upper()
    for level in ("HIGH", "MEDIUM", "LOW"):
        if re.search(rf"\b{level}\b", value):
            return level
    return "NOT ASSESSED"


def items_of(raw: str | None) -> list[str]:
    """Split an API cell on commas/semicolons outside parentheses; drop None."""
    value = plain(raw)
    if not value or value.lower().strip(".") in NONE_WORDS:
        return []
    value = re.sub(r"<br\s*/?>", ";", value, flags=re.IGNORECASE)
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for char in value:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        if char in ",;\n" and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    found: list[str] = []
    seen: set[str] = set()
    for part in parts:
        item = part.strip().strip(".")
        if item.lower() in NONE_WORDS:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            found.append(item)
    return found


def verification_of(raw: str | None) -> str:
    value = plain(raw)
    if value.lower().strip(".") in NONE_WORDS:
        return ""
    return value


def system_name(raw: str) -> str:
    """A GDD system as a slug: `combat.md` -> `combat`; placeholders/None -> ''."""
    value = plain(raw)
    if not value:
        return ""
    value = value.replace("\\", "/").split("|")[0].strip()
    name = Path(value).name if "/" in value else value
    name = re.sub(r"\.md$", "", name, flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
    return "" if slug in SKIP_SYSTEMS else slug


def gdd_systems(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in section(lines, "GDD Requirements Addressed"):
        row = cells(line)
        if len(row) < 1:
            continue
        first = row[0]
        if set(first) <= set("-: "):
            continue
        if first.lower().startswith("gdd system"):
            continue
        name = system_name(first)
        if name and name not in found:
            found.append(name)
    return found


def adr_paths(root: Path) -> list[Path]:
    directory = root / "docs/architecture"
    return sorted(directory.rglob("adr-*.md")) if directory.is_dir() else []


def parse_adr(path: Path, root: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    match = FILE_ID.search(path.name)
    if match:
        adr_id = f"ADR-{int(match.group(1)):04d}"
    else:
        heading = next((line for line in lines if line.startswith("#")), "")
        found = ADR_ID.search(heading)
        adr_id = f"ADR-{int(found.group(1)):04d}" if found else path.stem

    engine_lines = section(lines, "Engine Compatibility")
    last_verified = first_date(section(lines, "Last Verified"))
    date_source = "Last Verified"
    if not last_verified:
        last_verified = first_date(section(lines, "Date"))
        date_source = "Date" if last_verified else ""

    apis = items_of(table_row(engine_lines, "Post-Cutoff APIs Used"))
    verification = verification_of(table_row(engine_lines, "Verification Required"))
    risk = risk_of(table_row(engine_lines, "Knowledge Risk"))
    days = age_days(last_verified)
    return {
        "id": adr_id,
        "file": relative(path, root),
        "systems": gdd_systems(lines),
        "domain": plain(table_row(engine_lines, "Domain")),
        "layer": plain(table_row(engine_lines, "Layer")),
        "engine": plain(table_row(engine_lines, "Engine")),
        "risk": risk,
        "apis": apis,
        "verification": verification,
        "last_verified": last_verified,
        "date_source": date_source,
        "days_since_verified": days,
        "stale": risk in ("HIGH", "MEDIUM") and days is not None and days > STALE_DAYS,
        "unverified": bool(apis) and not verification,
    }


def read_engine_name(root: Path) -> str:
    """engine.name from project.local.yaml/project.yaml, then technical-preferences."""
    name = ""
    for filename in ("project.yaml", "project.local.yaml"):
        path = root / filename
        if not path.is_file():
            continue
        in_engine = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^engine:\s*", line):
                inline = re.search(r"name\s*:\s*['\"]?([^,'\"}]+)", line)
                if inline:
                    name = inline.group(1).strip()
                in_engine = True
                continue
            if in_engine:
                if re.match(r"^\S", line):
                    break
                match = re.match(r"^\s+name:\s*(.+?)\s*$", line)
                if match:
                    name = match.group(1).strip().strip("'\"")
    if name:
        return name

    preferences = root / ".claude/docs/technical-preferences.md"
    if preferences.is_file():
        inside = False
        for line in preferences.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^##\s+Engine Specialists\b", line, re.IGNORECASE):
                inside = True
                continue
            if inside and line.startswith("## "):
                break
            if inside:
                match = re.search(r"\*\*Primary\*\*\s*:\s*(.+)", line)
                if match:
                    value = match.group(1).strip()
                    return "" if value.startswith("[") else value
    return ""


def engine_key(name: str) -> str:
    lowered = name.lower()
    for key in ENGINE_KEYS:
        if key in lowered:
            return key
    return ""


def read_version_reference(root: Path, key: str) -> dict:
    path = root / "docs/engine-reference" / key / "VERSION.md"
    if not path.is_file():
        return {"version": "", "knowledge_cutoff": "", "post_cutoff_note": "", "version_file": None}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    body = section(lines, "Knowledge Gap Warning")
    paragraphs = [
        re.sub(r"\s+", " ", paragraph).strip()
        for paragraph in re.split(r"\n\s*\n", "\n".join(body))
        if paragraph.strip()
    ]
    note = paragraphs[1] if len(paragraphs) > 1 else (paragraphs[0] if paragraphs else "")
    return {
        "version": plain(table_row(lines, "Engine Version")),
        "knowledge_cutoff": plain(table_row(lines, "LLM Knowledge Cutoff")),
        "post_cutoff_note": note,
        "version_file": relative(path, root),
    }


def engine_info(root: Path) -> dict:
    name = read_engine_name(root)
    key = engine_key(name)
    reference = read_version_reference(root, key) if key else {
        "version": "",
        "knowledge_cutoff": "",
        "post_cutoff_note": "",
        "version_file": None,
    }
    if not name:
        return {
            "name": "",
            **reference,
            "status": "not assessed",
            "message": "no engine pinned: risk levels not assessed",
        }
    if not reference["version_file"]:
        return {
            "name": name,
            **reference,
            "status": "not assessed",
            "message": f"no engine reference for {name}: risk levels not assessed",
        }
    return {"name": name, **reference, "status": "assessed", "message": ""}


def matrix_rows(adrs: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for adr in adrs:
        for system in adr["systems"] or ["(unmapped)"]:
            grouped[system].append(adr)

    rows: list[dict] = []
    for system, members in grouped.items():
        risk = max((member["risk"] for member in members), key=lambda level: RISK_RANK[level])
        domains: list[str] = []
        apis: list[str] = []
        verifications: list[str] = []
        for member in members:
            if member["domain"] and member["domain"] not in domains:
                domains.append(member["domain"])
            for api in member["apis"]:
                if api not in apis:
                    apis.append(api)
            if member["verification"] and member["verification"] not in verifications:
                verifications.append(member["verification"])
        missing = any(member["apis"] and not member["verification"] for member in members)
        verification = "; ".join((["MISSING"] if missing else []) + verifications) or "None"
        rows.append(
            {
                "system": system,
                "adrs": [member["id"] for member in members],
                "domains": domains,
                "max_risk": risk,
                "post_cutoff_apis": apis,
                "verification_needed": verification,
            }
        )
    rows.sort(key=lambda row: (-RISK_RANK[row["max_risk"]], row["system"]))
    return rows


def build(root: Path) -> dict:
    adrs = [parse_adr(path, root) for path in adr_paths(root)]
    gdd_dir = root / "design/gdd"
    gdd_stems = (
        {path.stem.lower() for path in gdd_dir.rglob("*.md")} if gdd_dir.is_dir() else set()
    )
    for adr in adrs:
        adr["orphan_systems"] = [
            system for system in adr["systems"] if system not in gdd_stems
        ]

    matrix = matrix_rows(adrs)
    high_items = [
        {
            "adr": adr["id"],
            "system": adr["systems"][0] if adr["systems"] else "(unmapped)",
            "api": api,
            "file": adr["file"],
        }
        for adr in adrs
        if adr["risk"] == "HIGH"
        for api in (adr["apis"] or [""])
    ]
    high_items.sort(key=lambda item: (item["adr"], item["api"]))
    stale = [
        {
            "adr": adr["id"],
            "risk": adr["risk"],
            "last_verified": adr["last_verified"],
            "days": adr["days_since_verified"],
            "file": adr["file"],
        }
        for adr in adrs
        if adr["stale"]
    ]
    unverified = [
        {"adr": adr["id"], "apis": adr["apis"], "file": adr["file"]}
        for adr in adrs
        if adr["unverified"]
    ]
    orphan = [
        {"adr": adr["id"], "system": system, "file": adr["file"]}
        for adr in adrs
        for system in adr["orphan_systems"]
    ]
    by_risk = Counter(adr["risk"] for adr in adrs)
    systems_by_risk = Counter(row["max_risk"] for row in matrix)
    return {
        "engine": engine_info(root),
        "summary": {
            "adrs": len(adrs),
            "systems": len(matrix),
            "by_risk": {level: by_risk.get(level, 0) for level in RISK_LEVELS},
            "systems_by_risk": {level: systems_by_risk.get(level, 0) for level in RISK_LEVELS},
            "high_items": len(high_items),
            "stale": len(stale),
            "unverified": len(unverified),
            "orphan": len(orphan),
        },
        "high_items": high_items,
        "matrix": matrix,
        "flags": {"stale": stale, "unverified": unverified, "orphan": orphan},
        "adrs": [dict(adr) for adr in adrs],
    }


def clipped(text: str, limit: int = 320) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "..."


def risk_line(label: str, counts: dict[str, int]) -> str:
    return f"{label}: " + " · ".join(f"{level} {counts[level]}" for level in RISK_LEVELS)


def render_text(data: dict) -> str:
    engine = data["engine"]
    summary = data["summary"]
    lines = ["### Engine Risk Matrix", ""]
    if engine["status"] == "assessed":
        header = f"Engine: {engine['version'] or engine['name']}"
        header += f" · knowledge cutoff {engine['knowledge_cutoff'] or 'unknown'}"
        header += f" · {engine['version_file']}"
        lines.append(header)
        if engine["post_cutoff_note"]:
            lines.append(f"Post-cutoff note: {clipped(engine['post_cutoff_note'])}")
    else:
        lines.append(f"Engine: {engine['name'] or 'none pinned'}")
        lines.append(engine["message"])
    lines.append("")
    lines.append(risk_line("Risk (ADRs)", summary["by_risk"]))
    lines.append(risk_line("Risk (systems, max)", summary["systems_by_risk"]))
    lines.append("")

    if not summary["adrs"]:
        lines.append("no ADRs: nothing to assess")
        return "\n".join(lines)

    lines.append(f"HIGH items ({summary['high_items']}):")
    if not data["high_items"]:
        lines.append("- none")
    for item in data["high_items"]:
        api = f"API: {item['api']}" if item["api"] else "no post-cutoff API named"
        lines.append(f"- {item['adr']} · {item['system']} · {api}")
    lines.append("")

    lines.append("| System | ADRs | Domains | Max Knowledge Risk | Post-Cutoff APIs | Verification Needed |")
    lines.append("|---|---|---|---|---|---|")
    for row in data["matrix"]:
        lines.append(
            "| {system} | {adrs} | {domains} | {risk} | {apis} | {verification} |".format(
                system=row["system"].replace("|", "\\|"),
                adrs=", ".join(row["adrs"]).replace("|", "\\|"),
                domains=", ".join(row["domains"]).replace("|", "\\|") or "-",
                risk=row["max_risk"],
                apis=", ".join(row["post_cutoff_apis"]).replace("|", "\\|") or "None",
                verification=row["verification_needed"].replace("|", "\\|"),
            )
        )
    lines.append("")

    flags = data["flags"]
    lines.append("Flags:")
    if not any(flags.values()):
        lines.append("- none")
    for item in flags["stale"]:
        lines.append(
            f"- STALE {item['adr']} ({item['risk']}): last verified "
            f"{item['last_verified']} ({item['days']} days ago)"
        )
    for item in flags["unverified"]:
        lines.append(
            f"- UNVERIFIED {item['adr']}: post-cutoff APIs "
            f"{', '.join(item['apis'])} but Verification Required is None"
        )
    for item in flags["orphan"]:
        lines.append(
            f"- ORPHAN {item['adr']}: covers {item['system']}, "
            f"no GDD at design/gdd/{item['system']}.md"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Engine risk matrix for /architecture-review.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the rendered matrix to this file too")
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
