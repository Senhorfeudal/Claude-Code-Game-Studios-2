#!/usr/bin/env python3
"""Deterministic impact scan for /propagate-design-change.

Phase 2 reads the GDD diff by hand. This script does the mechanical half of the
same pass: it runs the same git diff (with the skill's committed-change
fallback), parses the hunks into changed sections and change tokens, searches
the ADRs for the GDD filename and every token with file:line evidence, and
reads the entity registry for downstream GDDs of entities this GDD owns whose
values changed.

It is an evidence collector, never a verdict: "no evidence found" does not mean
"unaffected". The skill reconciles its output with its own reading and uses the
union as the scope.

Usage:
    python3 .claude/scripts/impact-scan.py --gdd design/gdd/combat.md
    python3 .claude/scripts/impact-scan.py --gdd design/gdd/combat.md --base HEAD~2 --json
    python3 .claude/scripts/impact-scan.py --gdd design/gdd/combat.md --root . --json

Exit codes: always 0 for a completed scan, including "no git history" (an empty
scan with a warning) and an empty diff.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
SECTION_HEADING = re.compile(r"^##\s+(.+?)\s*$")
BACKTICK = re.compile(r"`([^`\n]+)`")
NUMBER = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?(?!\w)")
TR_ID = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR_FILE = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
REGISTRY_META = {"name", "status", "source", "referenced_by", "added", "revised"}
TOKEN_ORDER = {"tr": 0, "backtick": 1, "entity": 2, "number": 3}


def git(root: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def resolve_gdd(root: Path, value: str) -> tuple[Path, str]:
    path = Path(value)
    if not path.is_file():
        path = root / value
    if not path.is_file():
        raise SystemExit(f"impact-scan: GDD not found: {value}")
    return path, rel(path, root)


def history(root: Path, base: str, gdd_rel: str) -> tuple[bool, str]:
    repo = git(root, "rev-parse", "--is-inside-work-tree")
    if repo is None or repo.returncode != 0 or repo.stdout.strip() != "true":
        return False, f"no git history: {root} is not a git repository"
    commit = git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    if commit is None or commit.returncode != 0:
        return False, f"no git history: base {base} not found"
    log = git(root, "log", "--oneline", "-1", "--", gdd_rel)
    if log is None or log.returncode != 0 or not log.stdout.strip():
        return False, f"no git history: no commits touch {gdd_rel}"
    return True, ""


def diff_for(root: Path, base: str, gdd_rel: str) -> tuple[str, str]:
    direct = git(root, "diff", base, "--", gdd_rel)
    if direct is not None and direct.returncode == 0 and direct.stdout.strip():
        return direct.stdout, base
    fallback = git(root, "diff", f"{base}~1", base, "--", gdd_rel)
    if fallback is not None and fallback.returncode == 0 and fallback.stdout.strip():
        return fallback.stdout, f"{base}~1..{base}"
    return "", base


def nearest_section(headings: list[tuple[int, str]], line: int) -> str:
    found = ""
    for number, name in headings:
        if number > line:
            break
        found = name
    return found


def parse_diff(diff_text: str, gdd_lines: list[str]) -> tuple[list[str], list[str], list[str]]:
    headings = [
        (number, match.group(1))
        for number, line in enumerate(gdd_lines, 1)
        if (match := SECTION_HEADING.match(line))
    ]
    sections: list[str] = []
    added: list[str] = []
    removed: list[str] = []

    def add_section(name: str) -> None:
        name = name.strip()
        if name and name not in sections:
            sections.append(name)

    current = ""
    for line in diff_text.splitlines():
        hunk = HUNK.match(line)
        if hunk:
            current = nearest_section(headings, int(hunk.group(3))) or SECTION_HEADING.sub(
                r"\1", hunk.group(5).strip()
            )
            continue
        if line.startswith("+") and not line.startswith("+++"):
            content = line[1:]
            added.append(content)
            heading = SECTION_HEADING.match(content)
            if heading:
                current = heading.group(1)
            add_section(current)
        elif line.startswith("-") and not line.startswith("---"):
            content = line[1:]
            removed.append(content)
            heading = SECTION_HEADING.match(content)
            if heading:
                current = heading.group(1)
            add_section(current)
        elif line.startswith(" "):
            heading = SECTION_HEADING.match(line[1:])
            if heading:
                current = heading.group(1)
    return sections, added, removed


def registry_entries(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    entries: list[dict] = []
    current: dict | None = None
    referenced = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.match(r"^\s*-\s+name:\s*", raw):
            if current:
                entries.append(current)
            current = {"name": raw.split(":", 1)[1].strip(), "referenced_by": []}
            referenced = False
            continue
        if current is None:
            continue
        match = re.match(r"^\s+([A-Za-z_]+):\s*(.*)$", raw)
        if match:
            key, value = match.group(1), match.group(2).strip()
            referenced = key == "referenced_by"
            if referenced and value:
                current["referenced_by"].extend(re.findall(r"[\w./-]+", value))
            elif not referenced:
                current[key] = value
            continue
        if referenced:
            found = re.search(r"([\w./-]+\.(?:md|yaml))", raw)
            if found:
                current["referenced_by"].append(found.group(1))
    if current:
        entries.append(current)
    return entries


def value_pattern(value: str) -> re.Pattern | None:
    value = value.strip().strip('"').strip("'")
    if not value:
        return None
    if re.fullmatch(r"[\d.]+", value):
        return re.compile(rf"(?<![\w.-]){re.escape(value)}(?!\w)")
    return re.compile(rf"(?<![\w-]){re.escape(value)}(?![\w-])", re.IGNORECASE)


def owned_by(entry: dict, gdd_rel: str) -> bool:
    source = str(entry.get("source", ""))
    return bool(source) and (
        source == gdd_rel or Path(source).name == Path(gdd_rel).name
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Impact scan for /propagate-design-change.")
    parser.add_argument("--gdd", required=True, help="the changed GDD")
    parser.add_argument("--base", default="HEAD", help="git revision to diff against (default: HEAD)")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    gdd_path, gdd_rel = resolve_gdd(root, args.gdd)
    gdd_lines = gdd_path.read_text(encoding="utf-8", errors="replace").splitlines()

    scan = {
        "gdd": gdd_rel,
        "base": args.base,
        "history": False,
        "range": "",
        "changed_sections": [],
        "tokens": [],
        "adrs": [],
        "suggested_m": 0,
        "downstream": [],
        "warnings": [],
    }

    present, reason = history(root, args.base, gdd_rel)
    if not present:
        scan["warnings"].append(reason)
    else:
        scan["history"] = True
        diff_text, scan["range"] = diff_for(root, args.base, gdd_rel)
        sections, added, removed = parse_diff(diff_text, gdd_lines)
        scan["changed_sections"] = sections
        if not added and not removed:
            scan["warnings"].append(
                f"empty diff: no changed lines between {scan['range']} and the working tree"
            )

        registry = registry_entries(root / "design/registry/entities.yaml")
        registry_names = [str(entry.get("name", "")) for entry in registry if entry.get("name")]
        changed_text = "\n".join(added + removed)

        tokens: dict[str, set[str]] = {}

        def add_token(kind: str, value: str) -> None:
            value = value.strip()
            if value:
                tokens.setdefault(value, set()).add(kind)

        for line in added + removed:
            for value in BACKTICK.findall(line):
                add_token("backtick", value)
            for value in NUMBER.findall(line):
                add_token("number", value)
            for value in TR_ID.findall(line):
                add_token("tr", value)
        for name in registry_names:
            pattern = value_pattern(name)
            if pattern and pattern.search(changed_text):
                add_token("entity", name)
        scan["tokens"] = [
            {"kind": kind, "value": value}
            for value in sorted(tokens, key=lambda item: (min(TOKEN_ORDER[k] for k in tokens[item]), item))
            for kind in sorted(tokens[value], key=lambda item: TOKEN_ORDER[item])
        ]

        gdd_name = Path(gdd_rel).name
        adr_paths = sorted(
            path
            for path in (root / "docs/architecture").rglob("*.md")
            if ADR_FILE.search(path.name)
        )
        for path in adr_paths:
            match = ADR_FILE.search(path.name)
            adr = f"ADR-{int(match.group(1)):04d}" if match else path.stem
            evidence: list[dict] = []
            seen: set[tuple[int, str]] = set()
            for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                if gdd_name in line and (number, gdd_name) not in seen:
                    seen.add((number, gdd_name))
                    evidence.append({"line": number, "match": gdd_name})
                for token in scan["tokens"]:
                    kind, value = token["kind"], token["value"]
                    pattern = value_pattern(value) if kind == "number" else (
                        re.compile(re.escape(value), re.IGNORECASE)
                        if kind in ("tr", "entity")
                        else re.compile(re.escape(value))
                    )
                    if pattern and pattern.search(line) and (number, value) not in seen:
                        seen.add((number, value))
                        evidence.append({"line": number, "match": value})
            if evidence:
                scan["adrs"].append(
                    {"adr": adr, "file": rel(path, root), "evidence": sorted(evidence, key=lambda item: item["line"])}
                )
        scan["adrs"].sort(key=lambda item: item["adr"])
        scan["suggested_m"] = len(scan["adrs"])

        downstream: dict[tuple[str, str], dict] = {}
        for entry in registry:
            if not owned_by(entry, gdd_rel):
                continue
            values = [
                value
                for key, value in entry.items()
                if key not in REGISTRY_META and isinstance(value, str)
            ]
            changed = any(
                pattern and pattern.search(changed_text)
                for value in values
                if (pattern := value_pattern(value))
            )
            if not changed:
                continue
            for reference in entry.get("referenced_by", []):
                if Path(reference).name == Path(gdd_rel).name:
                    continue
                downstream[(reference, str(entry.get("name", "")))] = {
                    "gdd": reference,
                    "entity": entry.get("name", ""),
                }
        scan["downstream"] = list(downstream.values())

        if not scan["adrs"] and not scan["downstream"]:
            scan["warnings"].append(
                "no evidence found in the ADRs or the registry for this diff "
                "(this is not a claim that nothing is affected)"
            )

    if args.json:
        print(json.dumps(scan, indent=2, ensure_ascii=False))
        return 0

    print(f"# Impact scan — {scan['gdd']} (base {scan['base']})")
    if scan["range"]:
        print(f"Diff range: {scan['range']}")
    for warning in scan["warnings"]:
        print(f"WARNING: {warning}")
    print(f"\nChanged sections ({len(scan['changed_sections'])}):")
    for section in scan["changed_sections"]:
        print(f"- {section}")
    print(f"\nTokens ({len(scan['tokens'])}):")
    for token in scan["tokens"]:
        print(f"- {token['kind']}: {token['value']}")
    print(f"\nAffected ADRs: {scan['suggested_m']} (suggested M)")
    for adr in scan["adrs"]:
        print(f"- {adr['adr']} {adr['file']}")
        for item in adr["evidence"]:
            print(f"  - line {item['line']}: {item['match']}")
    print(f"\nDownstream GDDs to re-check ({len(scan['downstream'])}):")
    for item in scan["downstream"]:
        print(f"- {item['gdd']} (via {item['entity']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
