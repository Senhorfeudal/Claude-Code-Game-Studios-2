#!/usr/bin/env python3
"""Deterministic cross-GDD checks for /review-all-gdds Phase 2.

The model judges meaning; this script counts and compares what can be verified
mechanically: dependency bidirectionality (2a), cross-reference targets (2c),
duplicate tuning knobs (2d) and numeric acceptance-criteria conflicts (2f,
heuristic). Every finding carries file:line and the excerpt, so the report can
separate "verified by script" from "model judgment".

Usage:
    python3 .claude/scripts/cross-check.py
    python3 .claude/scripts/cross-check.py --json
    python3 .claude/scripts/cross-check.py --only 2a,2c design/gdd/combat.md
    python3 .claude/scripts/cross-check.py --fail-on blocking

Exit code is 0 unless --fail-on names a severity that was found.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# Governance and registry docs that live in design/gdd/ but are not system GDDs.
# Kept in sync with gdd-structure-check.sh and review-scope.sh.
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)

SEVERITY_ORDER = {"blocking": 0, "warning": 1, "info": 2}


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def read_gdd(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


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


def excerpt(lines: list[str], number: int, width: int = 120) -> str:
    text = lines[number - 1].strip() if 0 < number <= len(lines) else ""
    return text[:width]


class Checker:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.gdd_dir = root / "design/gdd"
        self.files = sorted(
            path
            for path in self.gdd_dir.glob("*.md")
            if not NON_SYSTEM_GDD.match(path.name)
        )
        self.by_name = {path.name: path for path in self.files}
        self.text = {path.name: read_gdd(path) for path in self.files}
        self.sections = {path.name: sections(self.text[path.name]) for path in self.files}
        self.findings: list[dict] = []

    def add(
        self,
        check: str,
        kind: str,
        severity: str,
        file: str,
        line: int,
        message: str,
        target: str = "",
    ) -> None:
        self.findings.append(
            {
                "check": check,
                "kind": kind,
                "severity": severity,
                "file": file,
                "line": line,
                "target": target,
                "message": message,
                "excerpt": excerpt(self.text.get(file, []), line),
            }
        )

    def resolve_system(self, name: str) -> Path | None:
        cleaned = re.sub(r"\.md$", "", name.strip().strip("[]`").strip(), flags=re.I)
        cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")
        if not cleaned:
            return None
        stems = {path.stem.lower(): path for path in self.files}
        if cleaned in stems:
            return stems[cleaned]
        for stem, path in stems.items():
            if stem.startswith(cleaned) or cleaned.startswith(stem):
                return path
        return None

    # 2a -----------------------------------------------------------------
    def check_dependencies(self) -> None:
        declared_depends: dict[str, set[str]] = defaultdict(set)
        declared_dependents: dict[str, set[str]] = defaultdict(set)
        for name, section in self.sections.items():
            rows = table_rows(section.get("dependencies", []))
            if not rows and "dependencies" in section:
                for _number, line in section["dependencies"]:
                    for match in re.finditer(r"([A-Za-z0-9_-]+)\.md", line):
                        target = self.resolve_system(match.group(1))
                        if target:
                            declared_depends[name].add(target.name)
            for number, row in rows:
                system = cell(row, "system", "gdd", "dependency")
                direction = cell(row, "direction").lower()
                if not system:
                    continue
                target = self.resolve_system(system)
                if not target:
                    self.add(
                        "2a", "unresolved-dependency", "warning", name, number,
                        f"Dependencies row names '{system}', which matches no GDD file",
                        target=system,
                    )
                    continue
                if target.name == name:
                    continue
                if "depends on this" in direction:
                    declared_dependents[name].add(target.name)
                elif "depends on" in direction:
                    declared_depends[name].add(target.name)
                else:
                    self.add(
                        "2a", "ambiguous-direction", "info", name, number,
                        f"Dependencies row for {target.name} has no direction "
                        f"('this depends on' or 'depends on this')",
                        target=target.name,
                    )
        for source, targets in declared_depends.items():
            for target in sorted(targets):
                if source not in declared_dependents.get(target, set()):
                    self.add(
                        "2a", "dependency-asymmetry", "warning", source,
                        self._row_line(source, target),
                        f"{source} depends on {target}, but {target} does not list "
                        f"{source} as a dependent",
                        target=target,
                    )
        for source, targets in declared_dependents.items():
            for target in sorted(targets):
                if source not in declared_depends.get(target, set()):
                    self.add(
                        "2a", "dependency-asymmetry", "warning", source,
                        self._row_line(source, target),
                        f"{source} says {target} depends on it, but {target} does "
                        f"not list {source} as a dependency",
                        target=target,
                    )

    def _row_line(self, gdd: str, target: str) -> int:
        for number, line in self.sections[gdd].get("dependencies", []):
            if target.replace(".md", "") in line.lower():
                return number
        return 1

    # 2c -----------------------------------------------------------------
    def check_cross_references(self) -> None:
        for name, section in self.sections.items():
            rows = table_rows(section.get("cross references", []))
            if not rows and "cross references" not in section:
                continue
            for number, row in rows:
                target_cell = cell(row, "target gdd", "target")
                element = cell(row, "specific element", "element")
                if "[e.g." in target_cell or "[e.g." in element:
                    self.add(
                        "2c", "cross-reference-placeholder", "info", name, number,
                        "Cross-References table still holds the template example",
                    )
                    continue
                match = re.search(r"([\w./-]+\.md)", target_cell)
                if not match:
                    self.add(
                        "2c", "cross-reference-malformed", "info", name, number,
                        "Cross-References row has no Target GDD path",
                    )
                    continue
                raw = match.group(1)
                target = (
                    self.root / raw
                    if "/" in raw
                    else self.gdd_dir / Path(raw).name
                )
                if not target.is_file():
                    self.add(
                        "2c", "cross-reference-missing-target", "blocking", name,
                        number, f"Cross-reference target does not exist: {raw}",
                        target=raw,
                    )
                    continue
                target_name = target.name
                if element and target_name in self.text:
                    tokens = re.findall(r"`([^`]+)`", element) or [element]
                    missing = [
                        token for token in tokens
                        if token.strip() and token.strip().lower()
                        not in "\n".join(self.text[target_name]).lower()
                    ]
                    if missing:
                        self.add(
                            "2c", "cross-reference-stale-element", "blocking", name,
                            number,
                            f"Element '{missing[0]}' referenced from {target_name} "
                            f"was not found there",
                            target=target_name,
                        )

    # 2d -----------------------------------------------------------------
    def check_tuning_knobs(self) -> None:
        owners: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for name, section in self.sections.items():
            for number, row in table_rows(section.get("tuning knobs", [])):
                parameter = cell(row, "parameter", "knob", "name").strip("` ")
                if not parameter:
                    continue
                key = re.sub(r"[^a-z0-9]+", "_", parameter.lower()).strip("_")
                owners[key].append((name, number))
        for knob, places in sorted(owners.items()):
            files = {file for file, _ in places}
            if len(files) > 1:
                file, number = places[0]
                self.add(
                    "2d", "duplicate-tuning-knob", "warning", file, number,
                    f"Tuning knob '{knob}' is defined in {', '.join(sorted(files))}; "
                    f"one system must own the final value",
                    target=",".join(sorted(files)),
                )

    # 2f -----------------------------------------------------------------
    def check_acceptance_criteria(self) -> None:
        percents: dict[str, list[tuple[int, str, float]]] = defaultdict(list)
        single_hit_forbids: list[tuple[int, str]] = []
        for name, section in self.sections.items():
            for number, line in section.get("acceptance criteria", []):
                lowered = line.lower()
                for match in re.finditer(
                    r"(\d+(?:\.\d+)?)\s*%\s*(?:of\s+)?([a-z][a-z ]{2,40})", lowered
                ):
                    value, target = float(match.group(1)), match.group(2).strip()
                    target = re.sub(r"\s+(?:and|or|per|in|at)\b.*$", "", target)
                    percents[target].append((number, name, value))
                if "cannot die from a single hit" in lowered:
                    single_hit_forbids.append((number, name))
        for target, entries in percents.items():
            files = {file for _, file, _ in entries}
            if len(files) < 2:
                continue
            values = {value for _, _, value in entries}
            if len(values) > 1:
                number, file, _ = entries[0]
                self.add(
                    "2f", "acceptance-numeric-conflict", "warning", file, number,
                    f"Acceptance criteria for '{target}' disagree across GDDs: "
                    + ", ".join(f"{v:.0f}% in {f}" for _, f, v in sorted(entries)),
                    target=target,
                )
        if single_hit_forbids:
            lethal = [
                (number, file, value)
                for target, entries in percents.items()
                if "max health" in target
                for number, file, value in entries
                if value >= 100
            ]
            if lethal:
                number, file, value = lethal[0]
                self.add(
                    "2f", "acceptance-contradiction", "blocking", file, number,
                    "Acceptance criteria contradict: one GDD forbids a single-hit "
                    f"death, another defines a hit of {value:.0f}% of max health",
                    target="max health",
                )

    def run(self, only: set[str] | None) -> list[dict]:
        checks = {
            "2a": self.check_dependencies,
            "2c": self.check_cross_references,
            "2d": self.check_tuning_knobs,
            "2f": self.check_acceptance_criteria,
        }
        for check, function in checks.items():
            if only and check not in only:
                continue
            function()
        self.findings.sort(
            key=lambda item: (
                SEVERITY_ORDER[item["severity"]],
                item["file"],
                item["line"],
            )
        )
        return self.findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic cross-GDD checks for /review-all-gdds."
    )
    parser.add_argument(
        "--root", default=".", help="project root (default: current directory)"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--only", default="", help="comma-separated checks to run (2a,2c,2d,2f)"
    )
    parser.add_argument(
        "--fail-on",
        choices=("blocking", "warning", "info"),
        help="exit 1 when a finding at this severity or worse exists",
    )
    parser.add_argument("gdds", nargs="*", help="optional GDD paths to restrict to")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    checker = Checker(root)
    if args.gdds:
        names = {Path(item).name for item in args.gdds}
        checker.files = [path for path in checker.files if path.name in names]
        checker.by_name = {path.name: path for path in checker.files}
        checker.text = {name: checker.text[name] for name in checker.by_name}
        checker.sections = {name: checker.sections[name] for name in checker.by_name}

    only = {item.strip() for item in args.only.split(",") if item.strip()}
    findings = checker.run(only or None)
    counts = defaultdict(int)
    for finding in findings:
        counts[finding["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "gdds": sorted(checker.by_name),
                    "checks": sorted(only) or ["2a", "2c", "2d", "2f"],
                    "counts": dict(counts),
                    "findings": findings,
                },
                indent=2,
            )
        )
    else:
        print(
            f"cross-check: {len(checker.by_name)} system GDDs, "
            f"{len(findings)} findings "
            f"({counts.get('blocking', 0)} blocking, "
            f"{counts.get('warning', 0)} warning, {counts.get('info', 0)} info)"
        )
        for finding in findings:
            where = f"{finding['file']}:{finding['line']}"
            target = f" → {finding['target']}" if finding["target"] else ""
            print(
                f"{finding['severity'].upper():8} {finding['check']} "
                f"{finding['kind']} {where}{target}: {finding['message']}"
            )

    if args.fail_on:
        wanted = SEVERITY_ORDER[args.fail_on]
        if any(SEVERITY_ORDER[f["severity"]] <= wanted for f in findings):
            return 1
    return 0


def fingerprint(finding: dict) -> str:
    """Stable identity of a finding across reviews."""
    key = "|".join(
        [
            finding.get("kind", ""),
            finding.get("file", ""),
            finding.get("target", ""),
            re.sub(r"\s+", " ", finding.get("message", "")).strip().lower(),
        ]
    )
    return hashlib.sha1(key.encode()).hexdigest()[:12]


if __name__ == "__main__":
    sys.exit(main())
