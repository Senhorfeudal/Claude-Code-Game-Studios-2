#!/usr/bin/env python3
"""Extract candidate control-manifest rules from the Accepted ADRs.

/create-control-manifest reads four ADR sections (Decision, Alternatives
Considered, Performance Implications, Engine Compatibility) and turns them into
programmer rules. Doing that by eye is slow and inconsistent, so this script
does the mechanical pass: for every Accepted ADR it reads only those four
sections, classifies each matching line as required / forbidden / guardrail /
engine, takes the layer from the ADR's Engine Compatibility table, and groups
the rows by layer.

It only proposes candidates. A keyword match is not a decision ("must" in a
sentence about the past matches too), so the skill curates every row: keeps it
with its source, or drops it with a reason. An ADR with no matching line is
listed as `no extractable rules` instead of disappearing, and a section an ADR
lacks is noted for that ADR.

Usage:
    python3 .claude/scripts/manifest-rules.py --root .
    python3 .claude/scripts/manifest-rules.py --json
    python3 .claude/scripts/manifest-rules.py --json --out /tmp/opencode/manifest-rules.json

`--out` writes a copy; the rendered output is always printed. It never writes
docs/architecture/control-manifest.md: an --out path named control-manifest.md
is refused.

Exit codes: 0 done, also with no ADRs or no Accepted ADRs (an observation, not
an error); 1 the root cannot be read; 2 usage error, including an --out path
that names the manifest.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECTIONS = (
    "Decision",
    "Alternatives Considered",
    "Performance Implications",
    "Engine Compatibility",
)
LAYERS = ("Foundation", "Core", "Feature", "Presentation")
KINDS = ("required", "forbidden", "guardrail", "engine")
LAYER_ORDER = {name: index for index, name in enumerate((*LAYERS, "Unassigned"))}
KIND_ORDER = {name: index for index, name in enumerate(KINDS)}
MANIFEST = "docs/architecture/control-manifest.md"
# Engine Compatibility rows that describe the ADR, not a constraint to follow.
ENGINE_METADATA = {"engine", "domain", "layer", "knowledge risk"}

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE = re.compile(r"^(`{3,}|~{3,})")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
CHECKBOX = re.compile(r"^\[[ xX]\]\s*")
TABLE_SEPARATOR = re.compile(r":?-{2,}:?")

REQUIRED = re.compile(
    r"\b(?:must|should|always|required?)\b|\buse\b[^.;]{0,120}\binstead\b",
    re.IGNORECASE,
)
FORBIDDEN = re.compile(
    r"\b(?:never|avoid|deprecated)\b|\b(?:do not|don't|must not|instead of)\b",
    re.IGNORECASE,
)
GUARDRAIL = re.compile(
    r"\b(?:max|maximum|min|minimum|budget|milliseconds?|memory|frames?|fps|mb|kb|gb)\b"
    r"|\bms\b|\d\s*ms\b",
    re.IGNORECASE,
)
VERSION = re.compile(r"\bv?\d+\.\d+(?:\.\d+)*\b")
CODE_SPAN = re.compile(r"`([^`]+)`")
CAMEL = re.compile(r"\b[A-Z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")
DOTTED = re.compile(r"\b[A-Z]\w*\.[a-z_]\w*")
CALL = re.compile(r"\b[a-z_]\w*\(")
CONSTANT = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")


def adr_files(root: Path) -> list[Path]:
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob("adr-*.md") if path.is_file())


def strip_comments(lines: list[str]) -> list[str]:
    """Remove HTML comments, which may span lines, keeping line numbers."""
    cleaned: list[str] = []
    inside = False
    for line in lines:
        rest = line
        kept: list[str] = []
        while rest:
            if inside:
                end = rest.find("-->")
                if end == -1:
                    rest = ""
                else:
                    rest = rest[end + 3:]
                    inside = False
                continue
            start = rest.find("<!--")
            if start == -1:
                kept.append(rest)
                rest = ""
            else:
                kept.append(rest[:start])
                rest = rest[start + 4:]
                inside = True
        cleaned.append("".join(kept))
    return cleaned


def heading_index(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line number, level, title) for headings outside fenced code."""
    found: list[tuple[int, int, str]] = []
    fence = ""
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line.lstrip())
        if fence:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                fence = ""
            continue
        if match:
            fence = match.group(1)
            continue
        heading = HEADING.match(line)
        if heading:
            found.append((number, len(heading.group(1)), heading.group(2)))
    return found


def fenced_lines(lines: list[str]) -> set[int]:
    found: set[int] = set()
    fence = ""
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line.lstrip())
        if fence:
            found.add(number)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                fence = ""
            continue
        if match:
            fence = match.group(1)
            found.add(number)
    return found


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^[0-9]+[.)]?\s*", "", text)
    text = re.sub(r"[*_`]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def section_entries(
    lines: list[str], headings: list[tuple[int, int, str]], name: str
) -> list[tuple[int, str]] | None:
    """The lines under the first heading matching `name`, subsections included."""
    target = normalize_heading(name)
    for position, (number, level, title) in enumerate(headings):
        if normalize_heading(title) != target:
            continue
        end = len(lines) + 1
        for next_number, next_level, _ in headings[position + 1:]:
            if next_level <= level:
                end = next_number
                break
        return [(line_number, lines[line_number - 1]) for line_number in range(number + 1, end)]
    return None


def adr_id(path: Path, lines: list[str]) -> str:
    match = re.search(r"adr[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
    if not match:
        for line in lines:
            heading = HEADING.match(line)
            if heading:
                match = re.search(r"ADR[-_ ]?(\d{3,4})", heading.group(2), re.IGNORECASE)
                if match:
                    break
    return f"ADR-{int(match.group(1)):04d}" if match else path.stem


def status_of(lines: list[str], headings: list[tuple[int, int, str]]) -> str:
    for _, line in section_entries(lines, headings, "Status") or []:
        text = line.strip()
        if not text or text.startswith(">"):
            continue
        text = text.strip("`*_ ")
        word = re.match(r"[A-Za-z]+", text)
        if word:
            return word.group(0)
    return ""


def table_cells(line: str) -> list[str]:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def is_separator(cells: list[str]) -> bool:
    values = [cell.replace(" ", "") for cell in cells if cell]
    return bool(values) and all(TABLE_SEPARATOR.fullmatch(value) for value in values)


def normalize_layer(value: str) -> str:
    text = value.strip().strip("`*_ ")
    if not text or text.startswith("["):
        return "Unassigned"
    for layer in LAYERS:
        if re.match(rf"{layer}\b", text, re.IGNORECASE):
            return layer
    return text


def layer_of(entries: list[tuple[int, str]] | None) -> str:
    for _, line in entries or []:
        cells = table_cells(line)
        if cells and re.fullmatch(r"\**\s*layer\s*\**", cells[0], re.IGNORECASE):
            return normalize_layer(cells[1] if len(cells) > 1 else "")
    return "Unassigned"


def useful_engine_value(value: str) -> bool:
    bare = value.strip().strip("`*_ ")
    if not bare or bare.startswith("["):
        return False
    return bare.lower().rstrip(".") not in {"none", "n/a", "na", "-", "tbd", "todo"}


def clean_line(line: str, section: str) -> str:
    text = line.strip()
    if not text or text.startswith("#") or text.startswith(">"):
        return ""
    if re.fullmatch(r"[-*_]{3,}", text):
        return ""
    if text.startswith("|"):
        cells = table_cells(text)
        if not cells or is_separator(cells):
            return ""
        if section == "Engine Compatibility":
            field = cells[0].strip("*`_ ").strip()
            value = " | ".join(cells[1:]).strip()
            if not value or not useful_engine_value(value):
                return ""
            if normalize_heading(field) in ENGINE_METADATA:
                return ""
            return f"{field}: {value}"
        text = " — ".join(cells)
    text = CHECKBOX.sub("", BULLET.sub("", text))
    text = re.sub(r"\s+", " ", text).strip()
    if not text or (text.startswith("[") and text.endswith("]")):
        return ""
    return text


def names_engine_token(text: str) -> bool:
    """Whether a line names an API, a class or a version."""
    if VERSION.search(text):
        return True
    for span in CODE_SPAN.findall(text):
        if "/" not in span and re.search(r"[A-Za-z_]", span):
            return True
    for match in CAMEL.finditer(text):
        if match.group(0) != match.group(0).upper():
            return True
    return bool(
        DOTTED.search(text) or CALL.search(text) or CONSTANT.search(text)
    )


def classify(text: str, section: str) -> str | None:
    """One kind per line, by documented precedence: forbidden, engine, guardrail, required."""
    if FORBIDDEN.search(text):
        return "forbidden"
    if section == "Engine Compatibility" and names_engine_token(text):
        return "engine"
    if GUARDRAIL.search(text):
        return "guardrail"
    if REQUIRED.search(text):
        return "required"
    return None


def normalize_rule(text: str) -> str:
    text = re.sub(r"[`*]", "", text).lower()
    return re.sub(r"\s+", " ", text).strip(" .;:-")


def extract(path: Path, root: Path) -> dict:
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    lines = strip_comments(raw_lines)
    headings = heading_index(lines)
    fenced = fenced_lines(lines)
    adr = adr_id(path, lines)
    status = status_of(lines, headings)
    engine_entries = section_entries(lines, headings, "Engine Compatibility")
    layer = layer_of(engine_entries)
    rules: list[dict] = []
    missing: list[str] = []
    present: list[str] = []
    for name in SECTIONS:
        entries = section_entries(lines, headings, name)
        if entries is None:
            missing.append(name)
            continue
        present.append(name)
        for number, line in entries:
            if number in fenced:
                continue
            text = clean_line(line, name)
            if not text:
                continue
            kind = classify(text, name)
            if kind is None:
                continue
            rules.append(
                {
                    "layer": layer,
                    "kind": kind,
                    "rule": text,
                    "source": adr,
                    "section": name,
                    "line": number,
                    "duplicate": False,
                }
            )
    return {
        "id": adr,
        "file": path.relative_to(root).as_posix(),
        "status": status or "no Status",
        "layer": layer,
        "sections": present,
        "missing_sections": missing,
        "rules": rules,
    }


def build(root: Path) -> dict:
    adrs: list[dict] = []
    skipped: list[dict] = []
    unique: list[dict] = []
    seen: dict[str, dict] = {}
    duplicates = 0
    entries = [extract(path, root) for path in adr_files(root)]
    entries.sort(key=lambda entry: entry["id"])
    for entry in entries:
        if entry["status"].lower() != "accepted":
            skipped.append({"id": entry["id"], "status": entry["status"]})
            continue
        adrs.append(entry)
        for rule in entry["rules"]:
            key = normalize_rule(rule["rule"])
            if key in seen:
                rule["duplicate"] = True
                duplicates += 1
                continue
            seen[key] = rule
            unique.append(rule)
    unique.sort(
        key=lambda rule: (
            LAYER_ORDER.get(rule["layer"], len(LAYER_ORDER)),
            rule["layer"],
            KIND_ORDER[rule["kind"]],
            rule["source"],
            normalize_rule(rule["rule"]),
        )
    )
    by_kind = {kind: sum(1 for rule in unique if rule["kind"] == kind) for kind in KINDS}
    by_layer = {layer: sum(1 for rule in unique if rule["layer"] == layer) for layer in LAYERS}
    extra_layers = sorted({rule["layer"] for rule in unique} - set(LAYERS))
    for layer in extra_layers:
        by_layer[layer] = sum(1 for rule in unique if rule["layer"] == layer)
    no_rules = [entry["id"] for entry in adrs if not entry["rules"]]
    return {
        "adrs": [
            {
                "id": entry["id"],
                "file": entry["file"],
                "layer": entry["layer"],
                "sections": entry["sections"],
                "missing_sections": entry["missing_sections"],
                "rules": len(entry["rules"]),
                "kept": sum(1 for rule in entry["rules"] if not rule["duplicate"]),
                "no_extractable_rules": not entry["rules"],
            }
            for entry in adrs
        ],
        "rules": [{key: rule[key] for key in ("layer", "kind", "rule", "source", "section", "line")} for rule in unique],
        "summary": {
            "adrs": len(adrs) + len(skipped),
            "accepted": len(adrs),
            "skipped": skipped,
            "rules": len(unique),
            "by_kind": by_kind,
            "by_layer": by_layer,
            "no_extractable_rules": no_rules,
            "duplicates_removed": duplicates,
        },
    }


def escape_cell(text: str) -> str:
    return text.replace("|", "\\|")


def render(data: dict) -> str:
    lines = ["| Layer | Kind | Rule | Source |", "|---|---|---|---|"]
    for rule in data["rules"]:
        lines.append(
            f"| {rule['layer']} | {rule['kind']} | {escape_cell(rule['rule'])} | {rule['source']} |"
        )
    notes: list[str] = []
    for adr in data["adrs"]:
        if adr["no_extractable_rules"]:
            notes.append(f"- {adr['id']}: no extractable rules")
        if adr["missing_sections"]:
            notes.append(f"- {adr['id']}: missing section(s): {', '.join(adr['missing_sections'])}")
    if data["summary"]["adrs"] == 0:
        notes.append("- no ADRs found in docs/architecture")
    elif data["summary"]["accepted"] == 0:
        notes.append("- no Accepted ADRs")
    if notes:
        lines.append("")
        lines.extend(notes)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract candidate control-manifest rules from the Accepted ADRs."
    )
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write a copy of the output to this file")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"manifest-rules: cannot read root {root}")

    out = Path(args.out) if args.out else None
    if out is not None:
        resolved = out.resolve()
        manifest = (root / MANIFEST).resolve()
        if resolved == manifest or resolved.name.lower() == "control-manifest.md":
            parser.error("--out never writes the control manifest")

    data = build(root)
    text = json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
