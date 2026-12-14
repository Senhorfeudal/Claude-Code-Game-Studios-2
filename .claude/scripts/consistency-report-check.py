#!/usr/bin/env python3
"""Validate a /consistency-check Phase 5 report against its own contract.

The report is the sign-off that Phase 6 acts on, so its internal claims must
agree: summary counts that do not match the conflict blocks, a "conflict" with
a single source, a source that states no value, a registry-correction row for
an entity no conflict mentions, a verdict outside the skill's verdicts, or a
template placeholder left in the text all make the report unsafe to hand on.
This script checks those mechanically.

Report grammar (documented, so the checker and the skill agree):

    Conflicts: N total (B blocking, W warning)   # summary counts

    ### Conflicts Found ...
    🔴 goblin (blocking)                          # block start: 🔴 = blocking,
       design/gdd/combat.md:42 (source): health = 40   # ⚠️ = warning
       design/gdd/economy.md:118: health = 55
       → Resolution needed: update economy.md to 40

A conflict block starts with 🔴 or ⚠️ (or `[blocking]` / `[warning]`) followed
by the entity. Each block needs:
- an entity name;
- at least two distinct GDD sources, each as `design/gdd/<name>.md:<line>`
  with `attribute = value` on the same line (one source is not a conflict);
- a severity: the marker, `(blocking)`/`(warning)` on the start line, or a
  `Severity: blocking|warning` line;
- a `→ Resolution ...` line or an authoritative GDD (`(source)` tag or an
  `Authoritative GDD: design/gdd/...` line).

### Registry Corrections    # optional
| Entity | Field | Registry value | Corrected value |
| goblin | health | 40 | 55 |

Every correction row must name an entity a conflict block mentions (no orphan
rows), and a conflict whose text asks to update the registry must have a row.

Verdict: the last `Verdict:` line must be PASS, CONFLICTS FOUND or NOT ASSESSED.

Bare `[...]` tokens are template placeholders (except `[x]`, `[ ]`,
`[blocking]`, `[warning]` and numeric citations).

Usage:
    python3 .claude/scripts/consistency-report-check.py --report /tmp/opencode/consistency-report.md
    cat report.md | python3 .claude/scripts/consistency-report-check.py --strict
    python3 .claude/scripts/consistency-report-check.py --report report.md --root . --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("PASS", "CONFLICTS FOUND", "NOT ASSESSED")
GDD_PATH = re.compile(r"(design/gdd/[A-Za-z0-9_./-]+\.md)(?::(\d+))?")
BLOCK_START = re.compile(
    r"^\s*(?:[-*]\s*)?(?P<mark>🔴|⚠\ufe0f?|\[(?:blocking|warning)\])\s*(?P<entity>.+?)\s*$",
    re.IGNORECASE,
)
SEVERITY_LINE = re.compile(r"^\s*Severity\s*:\s*(blocking|warning)\b", re.IGNORECASE)
INLINE_SEVERITY = re.compile(r"\((blocking|warning)\)\s*$", re.IGNORECASE)
AUTHORITATIVE_TAG = re.compile(r"\((?:authoritative|source|owner)\b[^)]*\)", re.IGNORECASE)
AUTHORITATIVE_LINE = re.compile(
    r"^\s*Authoritative\s+GDD\s*:\s*(design/gdd/[A-Za-z0-9_./-]+\.md)", re.IGNORECASE
)
RESOLUTION = re.compile(
    r"^\s*(?:→|->)\s*\S|^\s*(?:proposed\s+)?resolution(?:\s+needed)?\s*:", re.IGNORECASE
)
VALUE = re.compile(r"=\s*(\S.*)$")
TABLE_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
TABLE_SEPARATOR = re.compile(r"^:?-{2,}:?$")
PLACEHOLDER = re.compile(r"\[([^\[\]\n]+)\]")
PLACEHOLDER_ALLOWED = {"", "x", "blocking", "warning"}
CORRECTION_NEEDED = re.compile(
    r"design/registry/entities\.yaml|update\s+(?:the\s+)?registry|registry\s+correction",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def normalize_heading(text: str) -> str:
    return normalize(re.sub(r"[^a-z0-9 ]+", " ", text.lower()))


def section(lines: list[str], prefix: str) -> list[tuple[int, str]]:
    """Lines under the first heading whose text starts with prefix, as (number, text)."""
    start = level = None
    wanted = normalize_heading(prefix)
    for number, line in enumerate(lines, 1):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match:
            continue
        if start is None and normalize_heading(match.group(2)).startswith(wanted):
            start, level = number, len(match.group(1))
            continue
        if start is not None and len(match.group(1)) <= level:
            return [(n, lines[n - 1]) for n in range(start + 1, number)]
    if start is not None:
        return [(n, lines[n - 1]) for n in range(start + 1, len(lines) + 1)]
    return []


def placeholders(text: str) -> list[str]:
    found: list[str] = []
    for match in PLACEHOLDER.finditer(text):
        content = match.group(1).strip().lower()
        if text[match.end():match.end() + 1] == "(":
            continue
        if content in PLACEHOLDER_ALLOWED or content.isdigit():
            continue
        found.append(match.group(0))
    return found


def blocks(entries: list[tuple[int, str]]) -> list[dict]:
    found: list[dict] = []
    current: dict | None = None
    for number, text in entries:
        start = BLOCK_START.match(text)
        if start:
            if current is not None:
                found.append(current)
            current = {
                "line": number,
                "marker": start.group("mark"),
                "raw_entity": start.group("entity"),
                "lines": [(number, text)],
            }
        elif current is not None:
            current["lines"].append((number, text))
    if current is not None:
        found.append(current)
    return found


def entity_name(block: dict) -> str:
    text = block["raw_entity"].strip().strip("*").strip()
    text = INLINE_SEVERITY.sub("", text).strip()
    return text.strip("*").strip()


def block_severity(block: dict, entity: str, add) -> str:
    marker = block["marker"].lower()
    implied = "blocking" if marker in {"🔴", "[blocking]"} else "warning"
    explicit = ""
    for _, text in block["lines"]:
        match = SEVERITY_LINE.match(text)
        if match:
            explicit = match.group(1).lower()
            break
    if not explicit:
        inline = INLINE_SEVERITY.search(block["lines"][0][1])
        if inline:
            explicit = inline.group(1).lower()
    if explicit and explicit != implied:
        add("error", "severity-marker",
            f"{entity}: severity {explicit} disagrees with the {block['marker']} marker",
            block["line"])
    severity = explicit or implied
    return severity


def block_sources(block: dict, entity: str, add) -> tuple[list[tuple], set[str]]:
    sources: list[tuple[str, int, str, int]] = []
    authoritative: set[str] = set()
    for number, text in block["lines"]:
        for match in GDD_PATH.finditer(text):
            path, line_text = match.group(1), match.group(2)
            if not line_text:
                add("error", "source-line",
                    f"{entity}: {path} is cited without a line number (file:line)", number)
                line_number = 0
            else:
                line_number = int(line_text)
            value_match = VALUE.search(text[match.end():])
            value = value_match.group(1).strip() if value_match else ""
            if not value or placeholders(value):
                add("error", "source-value",
                    f"{entity}: {path}:{line_number} states no value "
                    "(expected 'attribute = value')", number)
            if AUTHORITATIVE_TAG.search(text):
                authoritative.add(path)
            sources.append((path, line_number, value, number))
        auth = AUTHORITATIVE_LINE.match(text)
        if auth:
            authoritative.add(auth.group(1))
    distinct = {path for path, _, _, _ in sources}
    if not sources:
        add("error", "conflict-sources", f"{entity}: no GDD source cited", block["line"])
    elif len(distinct) < 2:
        add("error", "conflict-sources",
            f"{entity}: only one GDD source ({next(iter(distinct))}); "
            "a conflict needs at least two", block["line"])
    for path in sorted(authoritative - distinct):
        add("warning", "authoritative-source",
            f"{entity}: authoritative GDD {path} is not cited as a source", block["line"])
    if not any(RESOLUTION.search(text) for _, text in block["lines"]) and not authoritative:
        add("error", "conflict-resolution",
            f"{entity}: no proposed resolution and no authoritative GDD", block["line"])
    return sources, authoritative


def parse_counts(lines: list[str], add) -> tuple[int, int, int, int] | None:
    for number, line in enumerate(lines, 1):
        if not re.match(r"^\s*Conflicts\s*:", line, re.IGNORECASE):
            continue
        rest = line.split(":", 1)[1]
        total = re.search(r"(\d+)", rest)
        blocking = re.search(r"(\d+)\s*blocking", rest, re.IGNORECASE)
        warning = re.search(r"(\d+)\s*warning", rest, re.IGNORECASE)
        if not total or not blocking or not warning:
            add("error", "summary",
                "summary line must state total, blocking and warning counts "
                "('Conflicts: N total (B blocking, W warning)')", number)
            return None
        return int(total.group(1)), int(blocking.group(1)), int(warning.group(1)), number
    add("error", "summary",
        "no 'Conflicts: N total (B blocking, W warning)' summary line", 0)
    return None


def parse_verdict(lines: list[str], add) -> tuple[str | None, int]:
    found = [
        (number, match.group(1).strip(" *`."))
        for number, line in enumerate(lines, 1)
        if (match := re.match(r"^\s*#*\s*Verdict\s*:\s*(.+?)\s*$", line, re.IGNORECASE))
    ]
    if not found:
        add("error", "verdict", "no 'Verdict: PASS|CONFLICTS FOUND|NOT ASSESSED' line", 0)
        return None, 0
    number, value = found[-1]
    upper = value.upper()
    verdict = next(
        (
            candidate
            for candidate in VERDICTS
            if "|" not in value
            and (upper == candidate or upper.startswith(candidate + " ") or upper.startswith(candidate + "("))
        ),
        None,
    )
    if verdict is None:
        add("error", "verdict",
            f"'{value}' is not one of {', '.join(VERDICTS)}", number)
    return verdict, number


def check_corrections(
    entries: list[tuple[int, str]],
    conflict_entities: set[str],
    needing: list[tuple[str, int]],
    add,
) -> None:
    rows: list[tuple[str, str, int]] = []
    for number, text in entries:
        match = TABLE_ROW.match(text)
        if not match:
            continue
        cells = [cell.strip() for cell in match.group(1).split("|")]
        if all(TABLE_SEPARATOR.match(cell) for cell in cells if cell):
            continue
        if cells and normalize(cells[0]) in {"entity", "conflict", "name"}:
            continue
        entity = cells[0].strip("*` ") if cells else ""
        if not entity:
            continue
        field = cells[1] if len(cells) > 1 else ""
        rows.append((entity, field, number))
    seen: set[tuple[str, str]] = set()
    corrected: set[str] = set()
    for entity, field, number in rows:
        key = (normalize(entity), normalize(field))
        if key in seen:
            add("error", "correction-duplicate",
                f"duplicate registry correction row for {entity} ({field or 'no field'})", number)
        seen.add(key)
        corrected.add(normalize(entity))
        if normalize(entity) not in conflict_entities:
            add("error", "correction-orphan",
                f"registry correction row for {entity} matches no conflict in the report", number)
    for entity, number in needing:
        if normalize(entity) not in corrected:
            add("error", "correction-missing",
                f"{entity}: the conflict asks for a registry correction but the "
                "Registry Corrections table has no row for it", number)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a consistency-check report.")
    parser.add_argument("--report", default="-", help="report file or - for stdin")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    text = (
        sys.stdin.read()
        if args.report == "-"
        else Path(args.report).read_text(encoding="utf-8", errors="replace")
    )
    lines = text.splitlines()
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "line": line}
        )

    for number, line in enumerate(lines, 1):
        for token in placeholders(line):
            add("error", "placeholder", f"template placeholder left: {token}", number)

    parsed = blocks(section(lines, "Conflicts Found"))
    entities: set[str] = set()
    severities: list[str] = []
    sources: list[tuple] = []
    needing: list[tuple[str, int]] = []
    for block in parsed:
        entity = entity_name(block)
        if not entity:
            add("error", "conflict-entity", "conflict block names no entity", block["line"])
            entity = "(unnamed)"
        entities.add(normalize(entity))
        severities.append(block_severity(block, entity, add))
        block_sources_found, _ = block_sources(block, entity, add)
        sources.extend(block_sources_found)
        text_of_block = " ".join(line for _, line in block["lines"])
        if CORRECTION_NEEDED.search(text_of_block):
            needing.append((entity, block["line"]))

    declared = parse_counts(lines, add)
    actual_blocking = sum(1 for severity in severities if severity == "blocking")
    actual = (len(parsed), actual_blocking, len(parsed) - actual_blocking)
    if declared is not None:
        for label, claimed, real in zip(
            ("total", "blocking", "warning"), declared[:3], actual, strict=True
        ):
            if claimed != real:
                add("error", "summary-count",
                    f"summary says {claimed} {label} conflict(s) but the report "
                    f"has {real}", declared[3])

    check_corrections(section(lines, "Registry Correction"), entities, needing, add)

    verdict, verdict_line = parse_verdict(lines, add)
    if verdict == "PASS" and parsed:
        add("error", "verdict-conflicts",
            f"PASS verdict with {len(parsed)} conflict block(s)", verdict_line)
    elif verdict == "CONFLICTS FOUND" and not parsed:
        add("warning", "verdict-conflicts",
            "CONFLICTS FOUND verdict with no conflict block", verdict_line)

    root = Path(args.root)
    checked: set[tuple[str, str]] = set()
    for path, line_number, _, source_line in sources:
        target = root / path
        if not target.is_file():
            key = (path, "missing")
            if key not in checked:
                checked.add(key)
                add("warning", "source-missing",
                    f"cited GDD not found under {root}: {path}", source_line)
            continue
        total = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
        if line_number > total:
            key = (path, "range")
            if key not in checked:
                checked.add(key)
                add("warning", "source-line-range",
                    f"{path}:{line_number} is beyond the end of the file "
                    f"({total} lines)", source_line)

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "verdict": verdict,
                    "counts": counts,
                    "conflicts": {
                        "total": len(parsed),
                        "blocking": actual_blocking,
                        "warning": len(parsed) - actual_blocking,
                    },
                    "problems": problems,
                },
                indent=2,
            )
        )
    else:
        label = args.report if args.report != "-" else "<stdin>"
        print(
            f"consistency-report-check: verdict={verdict or '?'} "
            f"({counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = f"{label}:{problem['line']}: " if problem["line"] else ""
            print(
                f"{problem['severity'].upper():8} {problem['check']:18} "
                f"{where}{problem['message']}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
