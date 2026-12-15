#!/usr/bin/env python3
"""Mine the GDDs for conflicting values of registered entities.

/consistency-check Phase 3 greps every registered name across the GDDs and
compares the values it finds by hand. This script does the deterministic part
mechanically: it reads design/registry/entities.yaml, greps each entry's name
across design/gdd/*.md (whole name, case-insensitive), takes the nearest number
on each citing line (dates and TR ids are masked, never read as values), and
clusters the citations by value. An entry whose citations state two or more
distinct values is a CONFLICT.

Each CONFLICT row carries the entity, the registry value, every citation
(GDD:line and the value it states), a severity and the suggested authoritative
GDD (the registry `source`). Severity is `blocking` when every citing GDD is an
accepted/approved source, `warning` otherwise.

It observes only: it never edits a GDD or the registry. Entries with no
mention and entries whose citations agree on one value are counted, not listed
as conflicts. An entry the GDDs cite with one value different from the registry
is registry-stale, and that is /registry-reconcile.py's job, not this one's.

Usage:
    python3 .claude/scripts/conflict-miner.py --root .
    python3 .claude/scripts/conflict-miner.py --entity goblin --json
    python3 .claude/scripts/conflict-miner.py --entity goblin --entity slime

Exit codes: 0 ran (with or without conflicts); 3 an --entity name is not in the
registry.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REGISTRY = Path("design/registry/entities.yaml")
GDD_DIR = Path("design/gdd")
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)
NUMBER = re.compile(r"(?<![\w.-])(-?\d+(?:\.\d+)?)(?![\w.-])")
NUMBER_FULL = re.compile(r"^-?\d+(?:\.\d+)?$")
DATE = re.compile(r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})\b")
TR_ID = re.compile(r"\bTR[-_][A-Za-z0-9][A-Za-z0-9_-]*\b")
STATUS = re.compile(r"\*{0,2}[Ss]tatus\*{0,2}\s*:\s*([A-Za-z][A-Za-z -]*)")
ACCEPTED = re.compile(r"\b(approved|accepted)\b", re.IGNORECASE)
STRUCTURAL_KEYS = {
    "name", "status", "source", "referenced_by", "added", "revised", "unit", "category",
    "stackable", "expression", "notes", "variables", "output_range", "drops", "tags",
}
CLASSES = ("conflict", "consistent", "no-mention", "no-value")


def scalar(value: str) -> str:
    """A YAML scalar: quotes removed, an inline comment dropped when unquoted."""
    value = value.strip()
    if not value:
        return ""
    if value[0] in "\"'":
        quote = value[0]
        end = value.rfind(quote)
        if end > 0:
            inner = value[1:end]
            return inner.replace('\\"', '"') if quote == '"' else inner.replace("''", "'")
        return value[1:]
    comment = re.search(r"\s+#", value)
    return value[: comment.start()].strip() if comment else value


def split_key_value(text: str) -> tuple[str | None, str]:
    text = text[2:] if text.startswith("- ") else text
    match = re.match(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*):(?:\s+(.*)|\s*)$", text)
    if not match:
        return None, ""
    return match.group(1), match.group(2) or ""


def parse_registry(lines: list[str]) -> list[dict]:
    """Entries as {section, name, line, dash_indent, fields[], source, value, referenced_by}.

    Tolerant on purpose: it survives comments, quoted scalars, empty sections
    (`entities: []`), inline comments and a `value:` nested one level deeper.
    """
    entries: list[dict] = []
    section = ""
    entry: dict | None = None
    current_field: str | None = None
    current_indent = 0

    def close() -> None:
        nonlocal entry
        if entry is not None:
            entries.append(entry)
            entry = None

    for index, line in enumerate(lines, 1):
        text = line.rstrip("\r\n")
        stripped = text.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(text) - len(text.lstrip(" "))
        if stripped.startswith("- name:"):
            close()
            entry = {
                "section": section,
                "name": scalar(stripped[len("- name:"):]),
                "line": index,
                "dash_indent": indent,
                "fields": [],
                "source": "",
                "value": None,
                "referenced_by": [],
            }
            current_field, current_indent = None, indent
            continue
        if indent == 0:
            close()
            current_field = None
            key, value = split_key_value(stripped)
            if key and value.strip() in ("", "[]"):
                section = key
            continue
        if entry is None:
            continue
        if indent <= entry["dash_indent"]:
            close()
            continue
        if stripped.startswith("-"):
            if current_field == "referenced_by":
                entry["referenced_by"].append(scalar(stripped[1:]))
            continue
        key, value = split_key_value(stripped)
        if key is None:
            continue
        if current_field is not None and indent > current_indent:
            # nested under the field above it; still remember a nested value/source
            if key == "value":
                entry["value"] = scalar(value)
            elif key == "source":
                entry["source"] = scalar(value)
            continue
        entry["fields"].append({"key": key, "value": scalar(value)})
        current_field, current_indent = key, indent
        if key == "source":
            entry["source"] = scalar(value)
        elif key == "value":
            entry["value"] = scalar(value)
    close()
    return entries


def parse_number(text: str) -> int | float:
    value = float(text)
    return int(value) if value.is_integer() else value


def format_number(value: int | float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def registry_value(entry: dict) -> int | float | str | None:
    """The entry's `value:`, else its first numeric attribute."""
    candidates = [entry["value"]] if entry["value"] is not None else []
    candidates += [
        field["value"] for field in entry["fields"]
        if field["key"] not in STRUCTURAL_KEYS and NUMBER_FULL.match(field["value"])
    ]
    for candidate in candidates:
        if candidate and NUMBER_FULL.match(candidate):
            return parse_number(candidate)
    return candidates[0] if candidates and candidates[0] else None


def mask(line: str, spans: list[tuple[int, int]]) -> str:
    """Blank dates, TR ids and the mention spans, keeping every index in place."""
    characters = list(line)
    ranges = [(match.start(), match.end()) for pattern in (DATE, TR_ID) for match in pattern.finditer(line)]
    ranges += spans
    for start, end in ranges:
        for index in range(start, end):
            characters[index] = " "
    return "".join(characters)


def gdd_citations(root: Path, name: str) -> list[dict]:
    """Every (GDD, line, nearest number) where an in-scope GDD mentions name."""
    found: list[dict] = []
    seen: set[tuple[str, int, float | None]] = set()
    if not name:
        return found
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", re.IGNORECASE
    )
    directory = root / GDD_DIR
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("*.md")):
        if NON_SYSTEM_GDD.match(path.name):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            mentions = list(pattern.finditer(line))
            if not mentions:
                continue
            cleaned = mask(line, [(mention.start(), mention.end()) for mention in mentions])
            numbers = [(match.start(), parse_number(match.group(1))) for match in NUMBER.finditer(cleaned)]
            for mention in mentions:
                value: int | float | None = None
                if numbers:
                    centre = (mention.start() + mention.end()) / 2
                    _, value = min(
                        numbers, key=lambda item: (abs(item[0] - centre), item[0] < centre)
                    )
                key = (f"design/gdd/{path.name}", number, float(value) if value is not None else None)
                if key in seen:
                    continue
                seen.add(key)
                found.append({"gdd": key[0], "line": number, "value": value})
    return found


def gdd_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines()[:15]:
        match = STATUS.search(line)
        if match:
            return match.group(1).strip()
    return ""


def severity(citations: list[dict], accepted: dict[str, bool]) -> str:
    gdds = sorted({citation["gdd"] for citation in citations if citation["value"] is not None})
    if len(gdds) >= 2 and all(accepted.get(gdd, False) for gdd in gdds):
        return "blocking"
    return "warning"


def mine(root: Path, entries: list[dict]) -> list[dict]:
    accepted: dict[str, bool] = {}
    rows: list[dict] = []
    for entry in entries:
        citations = gdd_citations(root, entry["name"])
        for citation in citations:
            gdd = citation["gdd"]
            if gdd not in accepted:
                accepted[gdd] = bool(ACCEPTED.search(gdd_status(root / gdd)))
        values = sorted({float(citation["value"]) for citation in citations if citation["value"] is not None})
        if not citations:
            status = "no-mention"
        elif not values:
            status = "no-value"
        elif len(values) == 1:
            status = "consistent"
        else:
            status = "conflict"
        row = {
            "section": entry["section"],
            "name": entry["name"],
            "line": entry["line"],
            "source": entry["source"],
            "referenced_by": entry["referenced_by"],
            "registry_value": registry_value(entry),
            "citations": sorted(citations, key=lambda item: (item["gdd"], item["line"])),
            "values": [int(value) if value.is_integer() else value for value in values],
            "status": status,
            "severity": severity(citations, accepted) if status == "conflict" else None,
            "authoritative": entry["source"] or None,
        }
        rows.append(row)
    return rows


def summary_counts(rows: list[dict]) -> dict[str, int]:
    counts = {name.replace("-", "_"): 0 for name in CLASSES}
    counts["entries"] = len(rows)
    counts["conflicts"] = 0
    counts["blocking"] = 0
    counts["warning"] = 0
    for row in rows:
        counts[row["status"].replace("-", "_")] += 1
        if row["status"] == "conflict":
            counts["conflicts"] += 1
            counts[row["severity"]] += 1
    return counts


def print_row(row: dict) -> None:
    value = row["registry_value"]
    registry = f"registry value {format_number(value) if isinstance(value, (int, float)) else value}"
    print(f"CONFLICT {row['name']} ({row['section'] or 'entry'}) {registry}")
    for citation in row["citations"]:
        if citation["value"] is None:
            print(f"  {citation['gdd']}:{citation['line']} states no value")
        else:
            print(f"  {citation['gdd']}:{citation['line']} says {format_number(citation['value'])}")
    reason = (
        "every citing GDD is accepted/approved"
        if row["severity"] == "blocking"
        else "not every citing GDD is accepted/approved"
    )
    print(f"  severity: {row['severity']} ({reason})")
    print(f"  → authoritative GDD: {row['authoritative'] or 'none in the registry'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mine the GDDs for conflicting values of registered entities."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--entity", action="append", default=[], help="only this entry (repeatable)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    registry_path = root / REGISTRY
    lines: list[str] = []
    if registry_path.is_file():
        lines = registry_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    entries = parse_registry(lines)

    if not entries:
        message = "registry empty: nothing to mine"
        if args.json:
            print(
                json.dumps(
                    {
                        "registry": REGISTRY.as_posix(),
                        "message": message,
                        "entries": [],
                        "conflicts": [],
                        "counts": summary_counts([]),
                        "not_found": [name for name in args.entity],
                    },
                    indent=2,
                )
            )
        else:
            print(message)
            for name in args.entity:
                print(f"NOT_FOUND {name}")
        return 3 if args.entity else 0

    wanted = [name.lower() for name in args.entity]
    selected = [entry for entry in entries if entry["name"].lower() in wanted] if wanted else entries
    missing = sorted(set(wanted) - {entry["name"].lower() for entry in selected})

    rows = mine(root, selected)
    conflicts = [row for row in rows if row["status"] == "conflict"]
    counts = summary_counts(rows)

    if args.json:
        print(
            json.dumps(
                {
                    "registry": REGISTRY.as_posix(),
                    "entries": rows,
                    "conflicts": conflicts,
                    "counts": counts,
                    "not_found": missing,
                },
                indent=2,
            )
        )
    else:
        conflict_word = "conflict" if counts["conflicts"] == 1 else "conflicts"
        print(
            f"conflict-miner: {counts['entries']} entr{'y' if counts['entries'] == 1 else 'ies'} · "
            f"{counts['conflicts']} {conflict_word} "
            f"({counts['blocking']} blocking, {counts['warning']} warning) · "
            f"{counts['consistent']} consistent · {counts['no_mention']} no-mention · "
            f"{counts['no_value']} no-value"
        )
        for row in conflicts:
            print_row(row)
        for name in missing:
            print(f"NOT_FOUND {name}")
    return 3 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
