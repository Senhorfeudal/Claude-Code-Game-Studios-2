#!/usr/bin/env python3
"""Plan (and, on explicit consent, apply) entity-registry corrections.

/consistency-check finds registry entries whose value no longer matches the
GDDs. This script does that comparison mechanically: for every entry in
design/registry/entities.yaml it greps the entry's name across design/gdd/*.md,
takes the nearest number on each matching line, and classifies the entry:

    in-sync        every citing GDD states the registry value
    registry-stale every citing GDD agrees on a different value
    gdd-conflict   the citing GDDs disagree with each other
    no-gdd-mention no in-scope GDD mentions the name
    no-value       the entry states no numeric value to compare

Only `registry-stale` entries get a proposal: the entry, old -> new value, the
citing GDD:line, and a unified diff of the exact YAML edit (the value line, a
`# was <old> (from <gdd>)` comment and `revised: <today>`).

`--write` edits design/registry/entities.yaml only, one line at a time, keeping
comments, entry order and each line's own ending (LF or CRLF): never a GDD,
never a `gdd-conflict` entry (that one needs a person to choose the
authoritative GDD first), and never a `no-value` or `no-gdd-mention` entry.
It needs `--yes`; without it the write is refused.

Usage:
    python3 .claude/scripts/registry-reconcile.py --root .
    python3 .claude/scripts/registry-reconcile.py --entity goblin --json
    python3 .claude/scripts/registry-reconcile.py --write --yes

Exit codes: 0 ran; 1 the registry cannot be read; 2 usage error (--write
without --yes); 3 an --entity name is not in the registry.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from datetime import date
from pathlib import Path

REGISTRY = Path("design/registry/entities.yaml")
GDD_DIR = Path("design/gdd")
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)
NUMBER_FULL = re.compile(r"^-?\d+(?:\.\d+)?$")
NUMBER = re.compile(r"(?<![\w.-])(-?\d+(?:\.\d+)?)(?![\w.-])")
STRUCTURAL_KEYS = {
    "name", "status", "source", "referenced_by", "added", "revised", "unit", "category",
    "stackable", "expression", "notes", "variables", "output_range", "drops", "tags",
}
CLASSES = ("in-sync", "registry-stale", "gdd-conflict", "no-gdd-mention", "no-value")


def split_ending(line: str) -> tuple[str, str]:
    for ending in ("\r\n", "\n", "\r"):
        if line.endswith(ending):
            return line[: -len(ending)], ending
    return line, ""


def read_lines(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read().splitlines(keepends=True)


def write_lines(path: Path, lines: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("".join(lines))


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
    """Entries as {section, name, line, dash_indent, fields[], source, referenced_by, revised_line}."""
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

    for index, line in enumerate(lines):
        text, _ = split_ending(line)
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
                "referenced_by": [],
                "revised_line": None,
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
            continue  # nested under the field above it
        entry["fields"].append(
            {"key": key, "raw": value, "value": scalar(value), "line": index, "indent": indent}
        )
        current_field, current_indent = key, indent
        if key == "source":
            entry["source"] = scalar(value)
        if key == "revised":
            entry["revised_line"] = index
    close()
    return entries


def compared_field(entry: dict) -> dict | None:
    """The entry's `value:` field, else its first numeric attribute."""
    numeric = [
        field for field in entry["fields"]
        if field["key"] not in STRUCTURAL_KEYS and NUMBER_FULL.match(field["value"])
    ]
    for field in numeric:
        if field["key"] == "value":
            return field
    return numeric[0] if numeric else None


def parse_number(text: str) -> int | float:
    value = float(text)
    return int(value) if value.is_integer() else value


def format_number(value: int | float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def gdd_citations(root: Path, name: str) -> list[dict]:
    """Every (GDD, line, nearest number) where an in-scope GDD mentions name."""
    found: list[dict] = []
    seen: set[tuple[str, int, float]] = set()
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", re.IGNORECASE
    )
    directory = root / GDD_DIR
    if not directory.is_dir() or not name:
        return found
    for path in sorted(directory.glob("*.md")):
        if NON_SYSTEM_GDD.match(path.name):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            mentions = list(pattern.finditer(line))
            if not mentions:
                continue
            numbers = [(match.start(), parse_number(match.group(1))) for match in NUMBER.finditer(line)]
            if not numbers:
                continue
            for mention in mentions:
                centre = (mention.start() + mention.end()) / 2
                start, value = min(
                    numbers, key=lambda item: (abs(item[0] - centre), item[0] < centre)
                )
                key = (f"design/gdd/{path.name}", number, float(value))
                if key not in seen:
                    seen.add(key)
                    found.append({"gdd": key[0], "line": number, "value": value})
    return found


def classify(entry: dict, field: dict | None, citations: list[dict]) -> tuple[str, list[float]]:
    distinct = sorted({float(citation["value"]) for citation in citations})
    if field is None:
        return "no-value", distinct
    if not citations:
        return "no-gdd-mention", distinct
    if len(distinct) > 1:
        return "gdd-conflict", distinct
    if distinct[0] == float(parse_number(field["value"])):
        return "in-sync", distinct
    return "registry-stale", distinct


def replace_field_value(body: str, key: str, new_value: str) -> str:
    match = re.match(r"^(\s*(?:-\s+)?" + re.escape(key) + r"\s*:\s*)(.*)$", body)
    if not match:
        return body
    rest = match.group(2)
    comment = re.search(r"(\s+#.*)$", rest)
    return f"{match.group(1)}{new_value}{comment.group(1) if comment else ''}"


def replace_revised(body: str, today: str) -> str:
    match = re.match(r"^(\s*revised\s*:\s*)(.*)$", body)
    if not match:
        return body
    comment = re.search(r"(\s+#.*)$", match.group(2))
    return f"{match.group(1)}{today}{comment.group(1) if comment else ''}"


def plan(entry: dict, field: dict, new_value: int | float, citation: dict, lines: list[str]) -> dict:
    """The exact edits and the unified diff for one registry-stale entry."""
    today = date.today().isoformat()
    old_value = parse_number(field["value"])
    body, ending = split_ending(lines[field["line"]])
    value_body = replace_field_value(body, field["key"], format_number(new_value))
    comment = (
        f"{' ' * field['indent']}# was {format_number(old_value)} "
        f"(from {citation['gdd']}:{citation['line']})"
    )
    edits: dict[int, list[tuple[str, str]]] = {
        field["line"]: [(value_body, ending), (comment, ending)]
    }
    if entry["revised_line"] is not None:
        revised_body, revised_ending = split_ending(lines[entry["revised_line"]])
        edits[entry["revised_line"]] = [
            (replace_revised(revised_body, today), revised_ending)
        ]
    else:
        edits[field["line"]].append((f"{' ' * field['indent']}revised: {today}", ending))

    updated: list[str] = []
    for index, line in enumerate(lines):
        if index in edits:
            updated.extend(body + ending for body, ending in edits[index])
        else:
            updated.append(line)
    diff = list(
        difflib.unified_diff(
            [split_ending(line)[0] for line in lines],
            [split_ending(line)[0] for line in updated],
            fromfile=f"a/{REGISTRY.as_posix()}",
            tofile=f"b/{REGISTRY.as_posix()}",
            n=1,
            lineterm="",
        )
    )
    return {"old": old_value, "new": new_value, "from": f"{citation['gdd']}:{citation['line']}",
            "today": today, "edits": edits, "diff": diff}


def summary_counts(rows: list[dict]) -> dict[str, int]:
    counts = {name: 0 for name in CLASSES}
    for row in rows:
        counts[row["status"]] += 1
    return counts


def print_row(row: dict) -> None:
    entry = row["entry"]
    head = f"{row['status'].upper():14} {entry['name']} ({entry['section']})"
    if row["attribute"]:
        head += f" {row['attribute']}: {row['registry_value']}"
    print(head)
    for citation in row["citations"]:
        print(f"  {citation['gdd']}:{citation['line']} says {citation['value']}")
    if row["status"] == "gdd-conflict":
        print("  → GDDs disagree; choose the authoritative GDD. Not written.")
    elif row["status"] == "no-gdd-mention":
        print("  → no in-scope GDD mentions this name.")
    elif row["status"] == "no-value":
        print("  → entry states no numeric value to compare.")
    if row.get("proposal"):
        proposal = row["proposal"]
        print(
            f"  → {row['attribute']}: {format_number(proposal['old'])} → "
            f"{format_number(proposal['new'])} (from {proposal['from']})"
        )
        for line in proposal["diff"]:
            print(f"  {line}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile the entity registry against the GDDs."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--entity", action="append", default=[], help="only this entry (repeatable)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", action="store_true", help="apply registry-stale edits (needs --yes)")
    parser.add_argument("--yes", action="store_true", help="confirm writing the registry")
    args = parser.parse_args(argv)

    if args.write and not args.yes:
        print(
            "registry-reconcile: --write needs --yes; the registry was not changed",
            file=sys.stderr,
        )
        return 2

    root = Path(args.root).resolve()
    registry_path = root / REGISTRY
    try:
        lines = read_lines(registry_path)
    except OSError as error:
        print(f"registry-reconcile: cannot read {registry_path}: {error}", file=sys.stderr)
        return 1
    entries = parse_registry(lines)

    wanted = [name.lower() for name in args.entity]
    if wanted:
        selected = [entry for entry in entries if entry["name"].lower() in wanted]
    else:
        selected = entries
    missing = sorted(set(wanted) - {entry["name"].lower() for entry in selected})

    rows: list[dict] = []
    for entry in selected:
        field = compared_field(entry)
        citations = gdd_citations(root, entry["name"])
        status, distinct = classify(entry, field, citations)
        row = {
            "entry": entry,
            "status": status,
            "attribute": field["key"] if field else "",
            "registry_value": parse_number(field["value"]) if field else None,
            "gdd_values": distinct,
            "citations": sorted(citations, key=lambda item: (item["gdd"], item["line"])),
        }
        if status == "registry-stale":
            row["proposal"] = plan(entry, field, distinct[0], row["citations"][0], lines)
        rows.append(row)

    written = 0
    if args.write:
        edits: dict[int, list[tuple[str, str]]] = {}
        for row in rows:
            if row["status"] == "registry-stale":
                edits.update(row["proposal"]["edits"])
                written += 1
        if edits:
            updated: list[str] = []
            for index, line in enumerate(lines):
                if index in edits:
                    updated.extend(body + ending for body, ending in edits[index])
                else:
                    updated.append(line)
            write_lines(registry_path, updated)

    counts = summary_counts(rows)
    if args.json:
        print(
            json.dumps(
                {
                    "registry": REGISTRY.as_posix(),
                    "entries": [
                        {
                            "section": row["entry"]["section"],
                            "name": row["entry"]["name"],
                            "line": row["entry"]["line"] + 1,
                            "status": row["status"],
                            "attribute": row["attribute"],
                            "registry_value": row["registry_value"],
                            "gdd_values": row["gdd_values"],
                            "citations": row["citations"],
                            "proposal": (
                                {
                                    key: row["proposal"][key]
                                    for key in ("old", "new", "from", "today", "diff")
                                }
                                if row.get("proposal")
                                else None
                            ),
                        }
                        for row in rows
                    ],
                    "counts": counts,
                    "not_found": missing,
                    "written": written,
                },
                indent=2,
            )
        )
    else:
        print(
            f"registry-reconcile: {len(rows)} entries · "
            + " · ".join(f"{name} {counts[name]}" for name in CLASSES)
        )
        for row in rows:
            print_row(row)
        if args.write:
            if written:
                plural = "entry" if written == 1 else "entries"
                print(f"Wrote {registry_path} ({written} {plural} updated)")
            else:
                print(f"No registry-stale entries to write; {registry_path} unchanged")
        for name in missing:
            print(f"NOT_FOUND {name}")
    if missing:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
