#!/usr/bin/env python3
"""Validate a written ADR against the ADR template and its references.

The template is the contract for what an ADR must contain, so this script reads
`.claude/docs/templates/architecture-decision-record.md` from the project and
requires every `##` section it defines. It then checks what a heading alone
cannot: template placeholders left in place, a Status that is not a real value
(or a Superseded one that names no successor), ISO dates that are missing or in
the future, Engine Compatibility fields that are empty or carry an invalid
Layer, ADR dependencies that point at no file (and an Accepted ADR resting on a
non-Accepted one), TR ids that are malformed or absent from
`docs/architecture/tr-registry.yaml`, GDD paths that are not on disk, and a
`# ADR-NNNN: title` heading whose number disagrees with the file name.

Usage:
    python3 .claude/scripts/adr-check.py --adr docs/architecture/adr-0003-hitbox.md
    python3 .claude/scripts/adr-check.py --adr docs/architecture/adr-0003-hitbox.md --strict --json

Rows carry the ADR line they came from. A missing section has no line, so its
row names only the file. `--strict` exits 1 on errors; warnings never fail the
run. A missing template is an error: without it the required sections cannot be
assessed, and a silent pass would be indistinguishable from a validation that
never ran. Never edits an ADR.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

TEMPLATE = ".claude/docs/templates/architecture-decision-record.md"
REGISTRY = "docs/architecture/tr-registry.yaml"
LAYERS = ("Foundation", "Core", "Feature", "Presentation")
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH")
STATUSES = ("Proposed", "Accepted", "Deprecated", "Superseded")
PLACEHOLDER_MARKERS = ("to be configured", "tbd", "todo", "yyyy-mm-dd", "nnnn", "xxxx")
SECTION = re.compile(r"^(#+)\s+(.*)$")
FENCE = re.compile(r"^(`{3,}|~{3,})")
HEADING = re.compile(r"^#\s+ADR[-_ ]?(\d{3,4})\s*:\s*(.*)$", re.IGNORECASE)
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
FILE_ID = re.compile(r"adr[-_]?(\d{3,4})", re.IGNORECASE)
TR_TOKEN = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9-]*\b")
TR_VALID = re.compile(r"TR-[a-z0-9-]+-\d{3}")
GDD_FILE = re.compile(r"[\w./-]+\.md")
BRACKET = re.compile(r"\[([^\[\]]+)\]", re.DOTALL)
TABLE_ROW = re.compile(r"^\|\s*\*\*(.+?)\*\*\s*\|(.*)\|\s*$")


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_span(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def heading_index(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line number, level, title) for headings outside fenced code blocks."""
    found: list[tuple[int, int, str]] = []
    fence_char = ""
    fence_len = 0
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line.lstrip())
        if fence_char:
            if match and match.group(1)[0] == fence_char and len(match.group(1)) >= fence_len:
                fence_char = ""
            continue
        if match:
            fence_char, fence_len = match.group(1)[0], len(match.group(1))
            continue
        heading = SECTION.match(line)
        if heading:
            found.append((number, len(heading.group(1)), heading.group(2)))
    return found


def section_entries(lines: list[str], name: str) -> list[tuple[int, str]] | None:
    index = heading_index(lines)
    target = normalize_heading(name)
    for position, (number, level, title) in enumerate(index):
        if normalize_heading(title) != target:
            continue
        end = len(lines) + 1
        for next_number, next_level, _ in index[position + 1:]:
            if next_level <= level:
                end = next_number
                break
        return [(line_number, lines[line_number - 1]) for line_number in range(number + 1, end)]
    return None


def first_text(entries: list[tuple[int, str]] | None) -> tuple[int, str]:
    for number, line in entries or []:
        value = line.strip()
        if value and not value.startswith(">"):
            return number, value
    return 0, ""


def table_rows(entries: list[tuple[int, str]] | None) -> dict[str, tuple[int, str]]:
    rows: dict[str, tuple[int, str]] = {}
    for number, line in entries or []:
        match = TABLE_ROW.match(line)
        if match:
            rows[normalize_heading(match.group(1))] = (number, match.group(2).strip())
    return rows


def template_sections(text: str) -> list[str]:
    names: list[str] = []
    for _, level, title in heading_index(text.splitlines()):
        if level == 2 and title.strip() not in names:
            names.append(title.strip())
    return names


def template_spans(text: str) -> set[str]:
    return {normalize_span(match.group(1)) for match in BRACKET.finditer(text)}


def adr_files(root: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("adr-*.md")):
        match = FILE_ID.search(path.name)
        if match:
            found.setdefault(f"ADR-{int(match.group(1)):04d}", []).append(path)
    return found


def adr_status(path: Path) -> str:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    _, raw = first_text(section_entries(lines, "Status"))
    value = re.sub(r"[*_`]", "", raw).strip()
    for candidate in STATUSES:
        if value.lower().startswith(candidate.lower()):
            return candidate
    return ""


def filled(value: str) -> bool:
    value = value.strip()
    return bool(value) and not value.startswith("[") and value.lower() not in {"-", "none", "n/a", "tbd"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a written ADR against the ADR template.")
    parser.add_argument("--adr", required=True, help="the ADR file to validate")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    adr_path = Path(args.adr)
    if not adr_path.is_file():
        raise SystemExit(f"adr-check: ADR not found: {adr_path}")
    adr_path = adr_path.resolve()
    try:
        display = adr_path.relative_to(root).as_posix()
    except ValueError:
        display = adr_path.as_posix()
    text = adr_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "file": display, "line": line}
        )

    template_path = root / TEMPLATE
    if template_path.is_file():
        template = template_path.read_text(encoding="utf-8", errors="replace")
        required = template_sections(template)
        spans = template_spans(template)
    else:
        required, spans = [], set()
        add("error", "template", f"ADR template not found: {TEMPLATE}")

    heading_line = 0
    heading = None
    for number, line in enumerate(lines, 1):
        match = HEADING.match(line)
        if match:
            heading_line, heading = number, match
            break
    file_id = FILE_ID.search(adr_path.name)
    if not file_id:
        add("error", "file-name", "ADR file name does not carry adr-NNNN")
    if heading is None:
        add("error", "heading", "no '# ADR-NNNN: title' heading")
    else:
        heading_number = int(heading.group(1))
        if not heading.group(2).strip():
            add("error", "heading-title", "ADR heading has no title", heading_line)
        if file_id and int(file_id.group(1)) != heading_number:
            add(
                "error",
                "heading-number",
                f"heading says ADR-{heading_number:04d} but the file name says "
                f"ADR-{int(file_id.group(1)):04d}",
                heading_line,
            )

    present = {normalize_heading(title) for _, _, title in heading_index(lines)}
    for name in required:
        if normalize_heading(name) not in present:
            add("error", "required-section", f"missing required section: {name}")

    for match in BRACKET.finditer(text):
        content = normalize_span(match.group(1))
        if not content:
            continue
        if content in spans or content.startswith("e.g.") or any(
            marker in content for marker in PLACEHOLDER_MARKERS
        ):
            line = text.count("\n", 0, match.start()) + 1
            shown = re.sub(r"\s+", " ", match.group(0)).strip()[:90]
            add("error", "placeholder", f"template placeholder left: {shown}", line)

    status_entries = section_entries(lines, "Status")
    status_line, status_raw = first_text(status_entries)
    own_status = ""
    if status_entries is not None:
        value = re.sub(r"[*_`]", "", status_raw).strip()
        if not value:
            add("error", "status", "Status is empty", status_line)
        elif value.startswith("["):
            pass  # the placeholder row already names it
        else:
            own_status = next((item for item in STATUSES if value.lower().startswith(item.lower())), "")
            if not own_status:
                add("error", "status", f"Status must be one of {'/'.join(STATUSES)}: got {value}", status_line)
            elif own_status == "Superseded" and not ADR_ID.search(value):
                add("error", "status-successor", "Superseded status must name its successor: Superseded by ADR-NNNN", status_line)

    for label in ("Date", "Last Verified"):
        entries = section_entries(lines, label)
        if entries is None:
            continue
        number, raw = first_text(entries)
        match = re.search(r"\d{4}-\d{2}-\d{2}", raw)
        if not match:
            add("error", label.lower().replace(" ", "-"), f"{label} has no ISO date (YYYY-MM-DD)", number)
            continue
        try:
            value = date.fromisoformat(match.group(0))
        except ValueError:
            add("error", label.lower().replace(" ", "-"), f"{label} is not a valid date: {match.group(0)}", number)
            continue
        if value > date.today():
            add("error", label.lower().replace(" ", "-"), f"{label} is in the future: {value.isoformat()}", number)

    engine_entries = section_entries(lines, "Engine Compatibility")
    if engine_entries is not None:
        rows = table_rows(engine_entries)
        for field in ("Engine", "Domain", "Layer", "Knowledge Risk"):
            row = rows.get(normalize_heading(field))
            if row is None:
                add("error", "engine-field", f"Engine Compatibility has no **{field}** row")
                continue
            number, value = row
            if not filled(value):
                add("error", "engine-field", f"**{field}** is empty or still a placeholder", number)
            elif field == "Layer" and value.strip().lower() not in {name.lower() for name in LAYERS}:
                add("error", "layer", f"Layer must be one of {'/'.join(LAYERS)}: got {value}", number)
            elif field == "Knowledge Risk" and value.strip().upper() not in RISK_LEVELS:
                add("warning", "knowledge-risk", f"Knowledge Risk should be LOW/MEDIUM/HIGH: got {value}", number)

    files = adr_files(root)
    dependency_entries = section_entries(lines, "ADR Dependencies")
    if dependency_entries is not None:
        referenced: dict[str, int] = {}
        for number, line in dependency_entries:
            for match in ADR_ID.finditer(line):
                referenced.setdefault(f"ADR-{int(match.group(1)):04d}", number)
        for adr_id, number in sorted(referenced.items()):
            if adr_id not in files:
                add("error", "dependency-exists", f"{adr_id} is referenced but no ADR file exists", number)
        depends = table_rows(dependency_entries).get("depends on")
        if depends and own_status == "Accepted":
            number, value = depends
            for match in ADR_ID.finditer(value):
                adr_id = f"ADR-{int(match.group(1)):04d}"
                paths = files.get(adr_id)
                if not paths:
                    continue
                dependency_status = adr_status(paths[0])
                if dependency_status != "Accepted":
                    add(
                        "warning",
                        "dependency-status",
                        f"this ADR is Accepted but depends on {adr_id}, which is "
                        f"{dependency_status or 'without status'}",
                        number,
                    )

    gdd_entries = section_entries(lines, "GDD Requirements Addressed")
    if gdd_entries is not None:
        registry_path = root / REGISTRY
        registry_ids: set[str] | None = None
        if registry_path.is_file():
            active = "\n".join(
                line
                for line in registry_path.read_text(encoding="utf-8", errors="replace").splitlines()
                if not line.strip().startswith("#")
            )
            registry_ids = set(re.findall(r"TR-[a-z0-9-]+-\d{3}", active))
        for number, line in gdd_entries:
            for match in TR_TOKEN.finditer(line):
                tr = match.group(0)
                if not TR_VALID.fullmatch(tr):
                    add("error", "tr-format", f"{tr} does not match TR-[a-z0-9-]+-\\d{{3}}", number)
                elif registry_ids is not None and tr not in registry_ids:
                    add("error", "tr-registry", f"{tr} is not in {REGISTRY}", number)
            if not line.strip().startswith("|"):
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            first = cells[0] if cells else ""
            if not first or first.lower().startswith("gdd system") or set(first) <= {"-", ":", " "}:
                continue
            for token in GDD_FILE.findall(first):
                gdd_path = root / token if "/" in token else root / "design/gdd" / token
                if not gdd_path.is_file():
                    add("error", "gdd-path", f"GDD not found: {token}", number)

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {"adr": display, "status": own_status, "counts": counts, "problems": problems},
                indent=2,
            )
        )
    else:
        print(
            f"adr-check: {counts['error']} error, {counts['warning']} warning ({display})"
        )
        for problem in problems:
            where = problem["file"]
            if where and problem["line"]:
                where = f"{where}:{problem['line']}"
            print(
                f"{problem['severity'].upper():8} {problem['check']} "
                f"{where + ': ' if where else ''}{problem['message']}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
