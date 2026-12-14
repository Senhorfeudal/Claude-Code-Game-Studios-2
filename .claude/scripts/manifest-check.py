#!/usr/bin/env python3
"""Validate a written control manifest against its own contract.

docs/architecture/control-manifest.md is read by /create-stories and
/story-readiness, so an incomplete manifest silently weakens every story
written from it. This script checks it mechanically: the header and its two
versions, the layer sections, a source on every rule, ADR ids that exist and
are Accepted, forbidden APIs the engine reference really lists, naming and
performance rows with a value and a source, leftover template placeholders,
and the same rule repeated across layers.

Usage:
    python3 .claude/scripts/manifest-check.py
    python3 .claude/scripts/manifest-check.py --manifest docs/architecture/control-manifest.md --strict
    python3 .claude/scripts/manifest-check.py --json --strict

Severities: error (blocks with --strict), warning (reported, does not block),
info (a check that could not run because an input is absent).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LAYER_SECTIONS = {
    "Foundation": ("foundation layer",),
    "Core": ("core layer",),
    "Feature": ("feature layer",),
    "Presentation": ("presentation layer",),
    "Global": ("global rules",),
}
HEADER_FIELDS = ("Engine", "Last Updated", "Manifest Version", "ADRs Covered")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
PROJECT_KEY = re.compile(r"\b(?:naming|performance)\.[a-z_]+\b")
ENGINE_FILE = re.compile(
    r"(?:engine-reference|deprecated-apis\.md|current-best-practices\.md|VERSION\.md)"
)
SOURCE_LINE = re.compile(r"source\s*:\s*(.+)$", re.IGNORECASE)
BULLET = re.compile(r"^\s*-\s+\*\*(.+?)\*\*")
PLACEHOLDER = re.compile(r"\[([^\[\]]+)\](?!\()")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
TABLE_SEPARATOR = re.compile(r":?-{2,}:?")


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def adr_ids(text: str) -> list[str]:
    found: list[str] = []
    for number in ADR_ID.findall(text):
        adr = f"ADR-{int(number):04d}"
        if adr not in found:
            found.append(adr)
    return found


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = re.search(r"ADR[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
            if match:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""
    value = match.group(1).strip().strip("`")
    for candidate in ("Accepted", "Proposed", "Deprecated", "Superseded"):
        if candidate.lower() in value.lower():
            return candidate
    return value.split("|")[0].strip()


def section(lines: list[str], predicate, level: int) -> tuple[int | None, list[tuple[int, str]]]:
    """First heading at `level` matching `predicate`, with its body entries."""
    for number, line in enumerate(lines, 1):
        match = HEADING.match(line)
        if not match or len(match.group(1)) != level:
            continue
        if not predicate(normalize_heading(match.group(2))):
            continue
        entries: list[tuple[int, str]] = []
        for inner_number, inner in enumerate(lines[number:], number + 1):
            inner_match = HEADING.match(inner)
            if inner_match and len(inner_match.group(1)) <= level:
                break
            entries.append((inner_number, inner))
        return number, entries
    return None, []


def header_fields(lines: list[str]) -> dict[str, tuple[int, str]]:
    fields: dict[str, tuple[int, str]] = {}
    for number, line in enumerate(lines, 1):
        match = re.match(r"^\s*>\s*\*\*(.+?)\*\*\s*:\s*(.*)$", line)
        if match:
            fields.setdefault(match.group(1).strip().lower(), (number, match.group(2).strip()))
    return fields


def placeholder_tokens(line: str) -> list[str]:
    """Bracketed template tokens such as [rule], [N] or [engine version].

    Markdown links, checkboxes, ADR ids, footnotes and anything with an
    uppercase letter other than the single-letter counters are left alone.
    """
    found: list[str] = []
    for match in PLACEHOLDER.finditer(line):
        token = match.group(1).strip()
        if token in {"", "x", "X"}:
            continue
        if re.fullmatch(r"adr[-_ ]?\d{3,4}", token, re.IGNORECASE):
            continue
        if re.fullmatch(r"[NMP]", token):
            found.append(token)
            continue
        if token != token.lower():
            continue
        if re.fullmatch(r"[a-z0-9 ._/|+:-]+", token) and re.search(r"[a-z]", token):
            found.append(token)
    return found


def engine_dir(root: Path, engine: str) -> Path | None:
    base = root / "docs/engine-reference"
    if not base.is_dir():
        return None
    candidates = sorted(path for path in base.iterdir() if path.is_dir())
    lowered = engine.lower()
    for path in candidates:
        if path.name.lower() in lowered:
            return path
    first = re.split(r"[^a-z]+", lowered)[0]
    for path in candidates:
        if path.name.lower() == first:
            return path
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a control manifest.")
    parser.add_argument("--manifest", default="docs/architecture/control-manifest.md")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = root / manifest_path
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {
                "severity": severity,
                "check": check,
                "message": message,
                "file": str(manifest_path),
                "line": line,
            }
        )

    if not manifest_path.is_file():
        add("error", "manifest", "manifest not found")
        return report(args.json, problems, manifest_path, args.strict)

    text = manifest_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    adrs = adr_files(root)
    statuses = {adr: adr_status(path) for adr, path in adrs.items()}
    fields = header_fields(lines)

    engine = ""
    for name in HEADER_FIELDS:
        entry = fields.get(name.lower())
        if entry is None or not entry[1]:
            add("error", "header", f"header is missing '{name}'")
    if fields.get("engine"):
        engine = fields["engine"][1]
    last_updated = fields.get("last updated", (0, ""))[1]
    manifest_version = fields.get("manifest version", (0, ""))[1]
    if last_updated and manifest_version and last_updated != manifest_version:
        add(
            "error",
            "version-dates",
            f"Manifest Version ({manifest_version}) != Last Updated ({last_updated})",
            fields["manifest version"][0],
        )
    if "adrs covered" in fields and not adr_ids(fields["adrs covered"][1]):
        add(
            "error",
            "adrs-covered",
            "ADRs Covered lists no ADR id",
            fields["adrs covered"][0],
        )

    sections: dict[str, list[tuple[int, str]]] = {}
    for layer, prefixes in LAYER_SECTIONS.items():
        start, entries = section(
            lines,
            lambda heading, prefixes=prefixes: any(heading.startswith(p) for p in prefixes),
            2,
        )
        if start is None:
            add("error", "layer-section", f"missing '## {layer} Layer Rules' section")
        else:
            sections[layer] = entries

    rules_by_text: dict[str, list[tuple[str, int]]] = {}
    for layer, entries in sections.items():
        for number, line in entries:
            match = BULLET.match(line)
            if not match:
                continue
            rules_by_text.setdefault(normalize_heading(match.group(1)), []).append((layer, number))
            source_match = SOURCE_LINE.search(line)
            if source_match is None:
                add("error", "rule-source", "rule bullet has no source", number)
                continue
            source = source_match.group(1).strip()
            named = adr_ids(source)
            if named:
                for adr in named:
                    if adr not in adrs:
                        add("error", "adr-missing", f"rule sources {adr}, which is not in docs/architecture", number)
                    elif statuses.get(adr, "").lower() != "accepted":
                        status = statuses.get(adr) or "no Status"
                        add(
                            "error",
                            "adr-not-accepted",
                            f"rule sources {adr} ({status}); the manifest encodes only Accepted decisions",
                            number,
                        )
                continue
            if "technical-preferences.md" in source:
                continue
            if "project.yaml" in source or PROJECT_KEY.search(source):
                continue
            if ENGINE_FILE.search(source):
                continue
            add(
                "error",
                "rule-source",
                "rule source is not an ADR id, project.yaml key, technical-preferences.md "
                f"or engine-reference file: {source}",
                number,
            )

    reported_missing: set[str] = set()
    for number, line in enumerate(lines, 1):
        for adr in adr_ids(line):
            if adr in adrs or adr in reported_missing:
                continue
            reported_missing.add(adr)
            add("error", "adr-missing", f"{adr} is named but not found in docs/architecture", number)

    api_start, api_entries = section(lines, lambda heading: heading.startswith("forbidden api"), 3)
    apis: list[tuple[str, int]] = []
    if api_start is None:
        add("warning", "forbidden-apis", "missing '### Forbidden APIs' section")
    else:
        for number, line in api_entries:
            if not re.match(r"^\s*-\s+", line) or re.match(r"^\s*-\s*source\s*:", line, re.IGNORECASE):
                continue
            apis.extend((token, number) for token in re.findall(r"`([^`]+)`", line))
    if apis:
        directory = engine_dir(root, engine)
        if directory is None:
            add(
                "warning",
                "forbidden-api",
                f"cannot resolve an engine reference directory for '{engine or '?'}'; "
                f"{len(apis)} forbidden API(s) not cross-checked",
            )
        else:
            deprecated = directory / "deprecated-apis.md"
            if not deprecated.is_file():
                add(
                    "info",
                    "forbidden-api",
                    f"{deprecated.relative_to(root)} does not exist; forbidden APIs not cross-checked",
                )
            else:
                reference = deprecated.read_text(encoding="utf-8", errors="replace")
                for token, number in apis:
                    if token not in reference:
                        add(
                            "warning",
                            "forbidden-api",
                            f"'{token}' is not listed in {deprecated.relative_to(root)}",
                            number,
                        )

    tables = (("naming conventions", "naming"), ("performance budgets", "performance"))
    for heading, kind in tables:
        start, entries = section(lines, lambda value, heading=heading: value.startswith(heading), 3)
        if start is None:
            add("warning", "table", f"missing '### {heading.title()}' section")
            continue
        rows = 0
        for number, line in entries:
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if all(not cell or TABLE_SEPARATOR.fullmatch(cell.replace(" ", "")) for cell in cells):
                continue
            if cells and cells[0].lower() in ("element", "target"):
                continue
            rows += 1
            value = cells[1] if len(cells) > 1 else ""
            source = cells[-1]
            if not value:
                add("error", "table-value", f"{kind} row has no value", number)
            if not source:
                add("error", "table-source", f"{kind} row has no source", number)
        if rows == 0:
            add("warning", "table", f"'{heading}' table has no rows", start)

    for number, line in enumerate(lines, 1):
        for token in placeholder_tokens(line):
            add("error", "placeholder", f"template placeholder left: [{token}]", number)

    for places in rules_by_text.values():
        first_layer, first_line = places[0]
        for layer, number in places[1:]:
            if layer != first_layer:
                add(
                    "warning",
                    "duplicate-rule",
                    f"rule text repeats the {first_layer} rule at line {first_line}",
                    number,
                )

    return report(args.json, problems, manifest_path, args.strict)


def report(as_json: bool, problems: list[dict], manifest_path: Path, strict: bool) -> int:
    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1
    problems.sort(key=lambda problem: (problem["line"] == 0, problem["line"]))
    if as_json:
        print(
            json.dumps(
                {"manifest": str(manifest_path), "counts": counts, "problems": problems},
                indent=2,
            )
        )
    else:
        print(
            f"manifest-check: {manifest_path} "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = problem["file"]
            if problem["line"]:
                where = f"{where}:{problem['line']}"
            print(
                f"{problem['severity'].upper():8} {problem['check']} "
                f"{where}: {problem['message']}"
            )
    if strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
