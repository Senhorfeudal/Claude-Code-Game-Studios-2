#!/usr/bin/env python3
"""Validate design/gdd/systems-index.md against the /map-systems template.

/map-systems Phase 5 writes the systems index from
.claude/docs/templates/systems-index.md. A hand-edited index drifts: a row is
copied with its old number, a dependency points at a renamed system, a template
placeholder survives, a GDD exists with no row. This script checks the written
document against the template contract before the ledger comparison.

Checks (all errors):
  - the '# Systems Index: <title>' heading and the four '> **...**' metadata
    lines (Status, Created, Last Updated, Source Concept);
  - the Systems Enumeration table has exactly the template columns
    (# | System Name | Category | Priority | Status | Design Doc | Depends On);
  - no template placeholder is left ([System], [N], [layer], [Game Title], ...);
  - system names are unique (case, whitespace, markdown and a trailing
    "(inferred)" ignored) and design-order numbers are unique and contiguous
    from 1, in the enumeration and in the Recommended Design Order table;
  - Priority is one of MVP / Vertical Slice / Alpha / Full Vision, Status one of
    Not Started / In Design / In Review / Approved / Implemented, and every
    Dependency Map or Recommended Design Order layer is one of Foundation /
    Core / Feature / Presentation / Polish;
  - every dependency names a system in the index and the dependency graph has
    no cycle;
  - every Design Doc named by a row exists, and every system GDD in
    design/gdd/ (the index itself and other non-system docs excluded) is named
    by exactly one row;
  - Progress Tracker counts match the table when they are numeric. Derived
    values: Total systems identified = rows; Design docs started = rows naming
    a Design Doc; reviewed = rows with status In Review/Approved/Implemented;
    approved = rows with status Approved/Implemented; MVP/ Vertical Slice
    systems designed = rows with a Design Doc / rows in that tier.

The index is authoritative: this script reports, it never edits it.

Usage:
    python3 .claude/scripts/systems-index-check.py
    python3 .claude/scripts/systems-index-check.py --root . --strict
    python3 .claude/scripts/systems-index-check.py --json

Exit codes: 0 no errors (or errors without --strict), 1 errors with --strict,
2 index missing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

INDEX = "design/gdd/systems-index.md"
COLUMNS = ("#", "System Name", "Category", "Priority", "Status", "Design Doc", "Depends On")
METADATA = ("Status", "Created", "Last Updated", "Source Concept")
PRIORITIES = ("MVP", "Vertical Slice", "Alpha", "Full Vision")
STATUSES = ("Not Started", "In Design", "In Review", "Approved", "Implemented")
LAYERS = ("Foundation", "Core", "Feature", "Presentation", "Polish")
REVIEWED = ("In Review", "Approved", "Implemented")
APPROVED = ("Approved", "Implemented")
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)
PLACEHOLDER = re.compile(r"\[(?![ xX]\])[^\[\]]{1,200}\](?!\()", re.DOTALL)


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


def norm_path(value: object) -> str:
    text = normalize(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def norm_gdd(value: object) -> str:
    text = clean_cell(value)
    if text.casefold() in EMPTY_CELLS:
        return ""
    text = norm_path(text)
    if "/" not in text:
        text = f"design/gdd/{text}"
    return text


def split_dependencies(value: object) -> list[str]:
    text = clean_cell(value)
    if text.casefold().startswith("depends on:"):
        text = text[len("depends on:"):].strip()
    dependencies: list[str] = []
    for part in re.split(r"[,;]", text):
        dependency = part.strip()
        if dependency.casefold() in EMPTY_CELLS:
            continue
        dependencies.append(dependency)
    return dependencies


def canonical(value: str, vocabulary: tuple[str, ...]) -> str | None:
    key = normalize(value).casefold()
    for candidate in vocabulary:
        if candidate.casefold() == key:
            return candidate
    return None


def issue(check: str, line: int, message: str, severity: str = "error") -> dict:
    return {"severity": severity, "check": check, "line": line, "message": message}


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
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


def fenced_lines(lines: list[str]) -> set[int]:
    inside = False
    blocked: set[int] = set()
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            inside = not inside
            blocked.add(number)
            continue
        if inside:
            blocked.add(number)
    return blocked


def check_header(lines: list[str]) -> list[dict]:
    issues: list[dict] = []
    first = next(((number, line) for number, line in enumerate(lines, 1) if line.strip()), (1, ""))
    if not re.match(r"^#\s+Systems Index:", first[1]):
        issues.append(issue("index-title", first[0], "expected a '# Systems Index: <title>' heading"))
    text = "\n".join(lines)
    for field in METADATA:
        if not re.search(rf"^>\s*\*\*{re.escape(field)}\*\*:\s*\S", text, re.MULTILINE):
            issues.append(issue("index-metadata", first[0], f"missing '> **{field}**: ...' line"))
    return issues


def check_placeholders(lines: list[str]) -> list[dict]:
    text = "\n".join(lines)
    blocked = fenced_lines(lines)
    issues: list[dict] = []
    for match in PLACEHOLDER.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        if line in blocked:
            continue
        value = normalize(match.group(0))
        issues.append(issue("template-placeholder", line, f"template placeholder left: {value}"))
    return issues


def check_enumeration(lines: list[str]) -> tuple[list[dict], list[dict]]:
    issues: list[dict] = []
    rows: list[dict] = []
    found = tables(section(lines, "Systems Enumeration"))
    if not found:
        issues.append(issue("enumeration-table", 1, "no Systems Enumeration table found"))
        return rows, issues
    header_line, header, cells = found[0]
    if [cell.casefold() for cell in header] != [column.casefold() for column in COLUMNS]:
        issues.append(
            issue(
                "enumeration-columns",
                header_line,
                "expected columns '" + " | ".join(COLUMNS) + "', found '" + " | ".join(header) + "'",
            )
        )
    for line, values in cells:
        cell = {COLUMNS[index]: (values[index] if index < len(values) else "")
                for index in range(len(COLUMNS))}
        name = normalize(cell["System Name"])
        if not name or name.casefold() in EMPTY_CELLS:
            issues.append(issue("row-name", line, "row has no system name"))
            continue
        raw_number = normalize(cell["#"])
        number: int | None = None
        if raw_number.isdigit():
            number = int(raw_number)
        else:
            issues.append(
                issue("design-order-invalid", line, f"{name}: '#' is not a number: {raw_number!r}")
            )
        priority = canonical(cell["Priority"], PRIORITIES) or normalize(cell["Priority"])
        if canonical(cell["Priority"], PRIORITIES) is None:
            issues.append(
                issue(
                    "priority-invalid",
                    line,
                    f"{name}: unknown priority {cell['Priority']!r}; expected {', '.join(PRIORITIES)}",
                )
            )
        status = canonical(cell["Status"], STATUSES) or normalize(cell["Status"])
        if canonical(cell["Status"], STATUSES) is None:
            issues.append(
                issue(
                    "status-invalid",
                    line,
                    f"{name}: unknown status {cell['Status']!r}; expected {', '.join(STATUSES)}",
                )
            )
        rows.append(
            {
                "line": line,
                "number": number,
                "name": name,
                "priority": priority,
                "status": status,
                "gdd": norm_gdd(cell["Design Doc"]),
                "dependencies": split_dependencies(cell["Depends On"]),
            }
        )
    return rows, issues


def check_names(rows: list[dict]) -> list[dict]:
    issues: list[dict] = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[name_key(row["name"])].append(row)
    for entries in grouped.values():
        if len(entries) < 2:
            continue
        lines = ", ".join(str(entry["line"]) for entry in entries)
        issues.append(
            issue(
                "duplicate-name",
                entries[1]["line"],
                f"{entries[0]['name']!r} appears {len(entries)} times (lines {lines})",
            )
        )
    return issues


def check_numbers(rows: list[dict]) -> list[dict]:
    issues: list[dict] = []
    seen: dict[int, int] = {}
    numbers: list[int] = []
    for row in rows:
        number = row["number"]
        if number is None:
            continue
        numbers.append(number)
        if number in seen:
            issues.append(
                issue(
                    "design-order-duplicate",
                    row["line"],
                    f"design-order number {number} already used on line {seen[number]}",
                )
            )
        else:
            seen[number] = row["line"]
    if len(numbers) != len(set(numbers)):
        return issues
    expected = set(range(1, len(rows) + 1))
    missing = sorted(expected - set(numbers))
    unexpected = sorted(set(numbers) - expected)
    if missing or unexpected:
        details = []
        if missing:
            details.append("missing: " + ", ".join(str(value) for value in missing))
        if unexpected:
            details.append("unexpected: " + ", ".join(str(value) for value in unexpected))
        issues.append(
            issue(
                "design-order-gap",
                rows[0]["line"] if rows else 1,
                "design-order numbers are not contiguous from 1 (" + "; ".join(details) + ")",
            )
        )
    return issues


def check_layers(lines: list[str]) -> list[dict]:
    issues: list[dict] = []
    known = {layer.casefold() for layer in LAYERS}
    for number, line in section(lines, "Dependency Map"):
        heading = re.match(r"^###\s+(.*)$", line)
        if not heading:
            continue
        title = heading.group(1).strip()
        found = re.match(r"^(.*?)\s+layer\b", title, re.IGNORECASE)
        layer = (found.group(1) if found else title).strip()
        if layer.casefold() not in known:
            issues.append(
                issue(
                    "layer-invalid",
                    number,
                    f"unknown layer {layer!r}; expected {', '.join(LAYERS)}",
                )
            )
    for _, header, cells in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "layer" not in lowered:
            continue
        index = lowered.index("layer")
        for number, values in cells:
            value = normalize(values[index]) if index < len(values) else ""
            if value and value.casefold() not in known:
                issues.append(
                    issue(
                        "layer-invalid",
                        number,
                        f"unknown layer {value!r}; expected {', '.join(LAYERS)}",
                    )
                )
    return issues


def check_recommended_order(lines: list[str]) -> list[dict]:
    issues: list[dict] = []
    for _, header, cells in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "order" not in lowered:
            continue
        index = lowered.index("order")
        numbers: list[int] = []
        for number, values in cells:
            raw = normalize(values[index]) if index < len(values) else ""
            if not raw:
                continue
            if not raw.isdigit():
                issues.append(issue("design-order-invalid", number, f"order is not a number: {raw!r}"))
                continue
            numbers.append(int(raw))
        if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
            issues.append(
                issue(
                    "design-order-gap",
                    cells[0][0] if cells else 1,
                    f"Recommended Design Order is not contiguous from 1: {sorted(numbers)}",
                )
            )
    return issues


def strongly_connected(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """Kosaraju's algorithm, iterative, deterministic on sorted nodes."""
    order: list[str] = []
    visited: set[str] = set()
    for start in nodes:
        if start in visited:
            continue
        visited.add(start)
        stack: list[tuple[str, Iterator[str]]] = [
            (start, iter(sorted(edges.get(start, ()))))
        ]
        while stack:
            node, iterator = stack[-1]
            for neighbor in iterator:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append((neighbor, iter(sorted(edges.get(neighbor, ())))))
                    break
            else:
                order.append(node)
                stack.pop()
    reverse: dict[str, set[str]] = {node: set() for node in nodes}
    for node in nodes:
        for neighbor in edges.get(node, ()):
            reverse.setdefault(neighbor, set()).add(node)
    assigned: set[str] = set()
    components: list[list[str]] = []
    for start in reversed(order):
        if start in assigned:
            continue
        component: list[str] = []
        stack = [start]
        assigned.add(start)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in sorted(reverse.get(node, ())):
                if neighbor not in assigned:
                    assigned.add(neighbor)
                    stack.append(neighbor)
        components.append(sorted(component))
    return components


def check_dependencies(rows: list[dict]) -> list[dict]:
    issues: list[dict] = []
    by_key: dict[str, dict] = {}
    for row in rows:
        by_key.setdefault(name_key(row["name"]), row)
    for row in rows:
        for dependency in row["dependencies"]:
            if name_key(dependency) not in by_key:
                issues.append(
                    issue(
                        "dangling-dependency",
                        row["line"],
                        f"{row['name']} depends on {dependency!r}, which is not in the index",
                    )
                )
    edges: dict[str, set[str]] = {key: set() for key in by_key}
    for row in rows:
        key = name_key(row["name"])
        for dependency in row["dependencies"]:
            dependency_key = name_key(dependency)
            if dependency_key in by_key:
                edges[key].add(dependency_key)
    for component in strongly_connected(sorted(edges), edges):
        if len(component) == 1 and component[0] not in edges.get(component[0], set()):
            continue
        members = [by_key[key]["name"] for key in component]
        line = min(by_key[key]["line"] for key in component)
        issues.append(
            issue("dependency-cycle", line, "dependency cycle among: " + ", ".join(members))
        )
    return issues


def check_gdd(rows: list[dict], root: Path) -> list[dict]:
    issues: list[dict] = []
    references: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        gdd = row["gdd"]
        if not gdd:
            continue
        references[gdd].append(row)
        if not (root / gdd).is_file():
            issues.append(
                issue("gdd-missing", row["line"], f"{row['name']} names {gdd}, which does not exist")
            )
    for gdd, entries in references.items():
        if len(entries) > 1:
            lines = ", ".join(str(entry["line"]) for entry in entries)
            issues.append(
                issue(
                    "gdd-duplicate-row",
                    entries[1]["line"],
                    f"{gdd} is named by {len(entries)} rows (lines {lines})",
                )
            )
    if (root / "design/gdd").is_dir():
        for path in sorted((root / "design/gdd").glob("*.md")):
            if NON_SYSTEM_GDD.match(path.name):
                continue
            relative = path.relative_to(root).as_posix()
            if relative not in references:
                issues.append(
                    issue("gdd-without-row", 1, f"{relative} has no row in the systems index")
                )
    return issues


def expected_metrics(rows: list[dict]) -> dict[str, str]:
    mvp = [row for row in rows if row["priority"] == "MVP"]
    vertical = [row for row in rows if row["priority"] == "Vertical Slice"]
    return {
        "total systems identified": str(len(rows)),
        "design docs started": str(sum(1 for row in rows if row["gdd"])),
        "design docs reviewed": str(sum(1 for row in rows if row["status"] in REVIEWED)),
        "design docs approved": str(sum(1 for row in rows if row["status"] in APPROVED)),
        "mvp systems designed": f"{sum(1 for row in mvp if row['gdd'])}/{len(mvp)}",
        "vertical slice systems designed": (
            f"{sum(1 for row in vertical if row['gdd'])}/{len(vertical)}"
        ),
    }


def check_summary(lines: list[str], rows: list[dict]) -> list[dict]:
    issues: list[dict] = []
    expected = expected_metrics(rows)
    for _, header, cells in tables(section(lines, "Progress Tracker")):
        lowered = [cell.casefold() for cell in header]
        if "metric" not in lowered or "count" not in lowered:
            continue
        metric_index = lowered.index("metric")
        count_index = lowered.index("count")
        for number, values in cells:
            metric = normalize(values[metric_index]) if metric_index < len(values) else ""
            raw = normalize(values[count_index]) if count_index < len(values) else ""
            key = metric.casefold()
            if key not in expected:
                continue
            compact = raw.replace(" ", "")
            if not re.fullmatch(r"\d+(?:/\d+)?", compact):
                continue
            if compact != expected[key]:
                issues.append(
                    issue(
                        "summary-mismatch",
                        number,
                        f"{metric}: index says {raw}, the table computes {expected[key]}",
                    )
                )
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the systems index against the /map-systems template."
    )
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    path = root / INDEX
    if not path.is_file():
        print(f"systems-index-check: {path} not found", file=sys.stderr)
        return 2

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    rows, issues = check_enumeration(lines)
    issues = check_header(lines) + check_placeholders(lines) + issues
    issues += check_names(rows) + check_numbers(rows) + check_layers(lines)
    issues += check_recommended_order(lines) + check_dependencies(rows)
    issues += check_gdd(rows, root) + check_summary(lines, rows)
    issues.sort(key=lambda entry: (entry["line"], entry["check"], entry["message"]))

    errors = sum(1 for entry in issues if entry["severity"] == "error")
    warnings = sum(1 for entry in issues if entry["severity"] == "warning")
    report = {
        "index": INDEX,
        "rows": rows,
        "issues": issues,
        "summary": {"rows": len(rows), "errors": errors, "warnings": warnings},
    }
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"## Systems index check: {INDEX}")
        print(f"ROWS {len(rows)} · ERRORS {errors} · WARNINGS {warnings}")
        for row in rows:
            number = row["number"] if row["number"] is not None else "?"
            details = f"#{number} {row['name']} [{row['priority']}/{row['status']}]"
            if row["dependencies"]:
                details += " deps: " + ", ".join(row["dependencies"])
            if row["gdd"]:
                details += f" · {row['gdd']}"
            print(f"- line {row['line']}: {details}")
        for entry in issues:
            print(
                f"{entry['severity'].upper():7} line {entry['line']} "
                f"{entry['check']}: {entry['message']}"
            )
        if not issues:
            print("OK: the index matches the template.")
    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
