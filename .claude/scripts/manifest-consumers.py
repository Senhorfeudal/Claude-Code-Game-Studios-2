#!/usr/bin/env python3
"""Cross-check the artifacts that embed or cite the control manifest.

Regenerating docs/architecture/control-manifest.md changes rule text and the
Manifest Version date, while stories, epics and docs keep the version and rules
they were written against. This script reads the manifest's Manifest Version
and rule bullets, then scans production/epics/**/story-*.md, EPIC.md,
production/epics/index.md and the docs that cite control-manifest.md with a
version line. It prints one matrix row per artifact and reports stale versions,
missing versions and cited rules that no longer exist (a normalized prefix
match tolerates the abbreviated rule text stories embed).

It observes only: it never edits a story or the manifest.

Usage:
    python3 .claude/scripts/manifest-consumers.py
    python3 .claude/scripts/manifest-consumers.py --json --strict

--strict exits 1 on errors only. A stale version or an absent version is never
an error. A removed rule cited by an EPIC, the index or a doc is a warning; the
same rule cited by a story is an error, because the story was written against a
rule that no longer exists and must be refreshed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERSION_LINE = re.compile(
    r"Manifest Version[\s*`]*:?[\s*`]*(\d{4}-\d{2}-\d{2})", re.IGNORECASE
)
RULE_BULLET = re.compile(r"^\s*-\s+\*\*(.+?)\*\*")
SECTION_HEADER = re.compile(r"Control Manifest Rules", re.IGNORECASE)
BULLET = re.compile(r"^\s*-\s+(.*)$")
LABEL = re.compile(
    r"^(?:required|forbidden|guardrail|naming|api|library)\s*:\s*", re.IGNORECASE
)
MIN_PREFIX = 8


def normalize_rule(text: str) -> str:
    text = text.lower()
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"[`*_>#|]", " ", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def rule_exists(cited: str, rules: list[str]) -> bool:
    for rule in rules:
        if cited == rule:
            return True
        if min(len(cited), len(rule)) >= MIN_PREFIX and (
            rule.startswith(cited) or cited.startswith(rule)
        ):
            return True
    return False


def version_of(lines: list[str]) -> tuple[str | None, int]:
    for number, line in enumerate(lines, 1):
        match = VERSION_LINE.search(line)
        if match:
            return match.group(1), number
    return None, 0


def cited_rules(lines: list[str]) -> list[tuple[str, int]]:
    cited: list[tuple[str, int]] = []
    inside = False
    for number, line in enumerate(lines, 1):
        if not inside:
            if SECTION_HEADER.search(line):
                inside = True
            continue
        bullet = BULLET.match(line)
        if bullet:
            text = LABEL.sub("", bullet.group(1).strip()).strip()
            if text and "[" not in text:
                cited.append((text, number))
        elif line.strip():
            inside = False
    return cited


def artifact_paths(root: Path) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    epics = root / "production/epics"
    if epics.is_dir():
        items.extend(("story", path) for path in sorted(epics.rglob("story-*.md")))
        items.extend(("epic", path) for path in sorted(epics.rglob("EPIC.md")))
        index = epics / "index.md"
        if index.is_file():
            items.append(("index", index))
    docs = root / "docs"
    if docs.is_dir():
        items.extend(("doc", path) for path in sorted(docs.rglob("*.md")))
    return items


def relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cross-check control manifest consumers.")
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
    rows: list[dict] = []

    def add(severity: str, check: str, message: str, artifact: str, line: int = 0) -> None:
        problems.append(
            {
                "severity": severity,
                "check": check,
                "message": message,
                "artifact": artifact,
                "line": line,
            }
        )

    manifest_version: str | None = None
    rules: list[str] = []
    if not manifest_path.is_file():
        add("error", "manifest", "manifest not found", relative(manifest_path, root))
    else:
        lines = manifest_path.read_text(encoding="utf-8", errors="replace").splitlines()
        manifest_version, _ = version_of(lines)
        if manifest_version is None:
            add("error", "manifest-version", "the manifest has no Manifest Version date",
                relative(manifest_path, root))
        rules = [
            normalize_rule(match.group(1))
            for line in lines
            if (match := RULE_BULLET.match(line))
        ]

    for kind, path in artifact_paths(root):
        if path.resolve() == manifest_path.resolve():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        version, version_line = version_of(lines)
        if kind == "doc" and ("control-manifest.md" not in text or version is None):
            continue
        artifact = relative(path, root)
        cited = cited_rules(lines)
        removed = [
            (rule, number)
            for rule, number in cited
            if not rule_exists(normalize_rule(rule), rules)
        ]
        if version is None:
            state = "absent"
        elif version == manifest_version:
            state = "current"
        else:
            state = "stale"
        rows.append(
            {
                "artifact": artifact,
                "kind": kind,
                "manifest_version": version,
                "state": state,
                "removed_rules": [rule for rule, _ in removed],
            }
        )
        if state == "absent":
            add("info", "absent-version", "no Manifest Version", artifact)
        elif state == "stale":
            add(
                "warning",
                "stale-version",
                f"Manifest Version {version} != {manifest_version}",
                artifact,
                version_line,
            )
        for rule, number in removed:
            add(
                "error" if kind == "story" else "warning",
                "removed-rule",
                f"cites a rule no longer in the manifest: {rule}",
                artifact,
                number,
            )

    counts = {
        "artifacts": len(rows),
        "current": sum(1 for row in rows if row["state"] == "current"),
        "stale": sum(1 for row in rows if row["state"] == "stale"),
        "absent": sum(1 for row in rows if row["state"] == "absent"),
        "removed_rules": sum(len(row["removed_rules"]) for row in rows),
        "error": sum(1 for problem in problems if problem["severity"] == "error"),
        "warning": sum(1 for problem in problems if problem["severity"] == "warning"),
        "info": sum(1 for problem in problems if problem["severity"] == "info"),
    }

    if args.json:
        print(
            json.dumps(
                {
                    "manifest": str(manifest_path),
                    "manifest_version": manifest_version,
                    "counts": counts,
                    "artifacts": rows,
                    "problems": problems,
                },
                indent=2,
            )
        )
    else:
        print(f"## Control manifest consumers (manifest v{manifest_version or '?'})")
        print()
        print("| Artifact | Manifest Version | State | Removed rules cited |")
        print("|---|---|---|---|")
        for row in rows:
            removed = "; ".join(row["removed_rules"]) or "-"
            print(
                f"| {row['artifact']} | {row['manifest_version'] or '-'} | "
                f"{row['state']} | {removed} |"
            )
        if not rows:
            print("| (no artifacts) | - | - | - |")
        print()
        for problem in problems:
            where = problem["artifact"]
            if problem["line"]:
                where = f"{where}:{problem['line']}"
            print(
                f"{problem['severity'].upper():8} {problem['check']} "
                f"{where}: {problem['message']}"
            )
        print(
            f"manifest-consumers: {counts['artifacts']} artifact(s) · "
            f"current {counts['current']} · stale {counts['stale']} · "
            f"absent {counts['absent']} · removed rule(s) {counts['removed_rules']} · "
            f"{counts['error']} error, {counts['warning']} warning, {counts['info']} info"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
