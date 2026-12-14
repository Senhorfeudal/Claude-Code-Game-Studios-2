#!/usr/bin/env python3
"""Per-rule impact of ADR and manifest changes on the stories that cite them.

A story embeds the control manifest rules and the Manifest Version it was
written against. When an ADR changes, the manifest is regenerated and the
stories are left behind: some cite a rule that no longer exists, some were
written before the ADR's current text. This script joins the manifest rules
(with their `source: ADR-NNNN`), each story's Manifest Version and cited rules,
each ADR's status and its last git commit date, and prints one row per rule:

    Rule | Source ADR | Stories citing it | Stories written before it |
    ADR changed after that version | Action

Action is `update the story` (the story predates the manifest, or records no
version), `re-read the rule` (the ADR changed after the story was written) or
`none`. Without --adr/--rule only rules with at least one affected story are
listed, worst first. A story citing a rule that no longer exists is an ERROR
row; a story whose Manifest Version predates a changed ADR is a WARNING row.
ERROR rows are never hidden by a filter.

It observes only: it never edits a story or the manifest.

Usage:
    python3 .claude/scripts/manifest-impact.py --root .
    python3 .claude/scripts/manifest-impact.py --adr ADR-0003
    python3 .claude/scripts/manifest-impact.py --rule "scene router" --json

Exit codes: 0 done, also when nothing is affected (an observation, not a
verdict); 1 the root cannot be read. A missing manifest or a project outside git
is reported in the output, never treated as a failure.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

MANIFEST = "docs/architecture/control-manifest.md"
EPICS = "production/epics"
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
VERSION_LINE = re.compile(
    r"Manifest Version[\s*`]*:?[\s*`]*(\d{4}-\d{2}-\d{2})", re.IGNORECASE
)
BULLET = re.compile(r"^\s*-\s+(.*)$")
SOURCE_LINE = re.compile(r"\bsource\s*:\s*(.*)$", re.IGNORECASE)
SECTION_HEADER = re.compile(r"Control Manifest Rules", re.IGNORECASE)
LABEL = re.compile(
    r"^(?:required|forbidden|guardrail|naming|api|library|global)\s*:\s*",
    re.IGNORECASE,
)
STATUS_HEADING = re.compile(r"^#{1,6}\s+Status\s*$", re.MULTILINE | re.IGNORECASE)
ANY_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MIN_PREFIX = 8
SEVERITY_ORDER = {"ERROR": 0, "WARNING": 1, "": 2}


def normalize_rule(text: str) -> str:
    text = text.lower()
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"[`*_>#|]", " ", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def rule_matches(cited: str, rule: str) -> bool:
    """A cited rule matches a manifest rule exactly or by a long enough prefix."""
    if cited == rule:
        return True
    return min(len(cited), len(rule)) >= MIN_PREFIX and (
        rule.startswith(cited) or cited.startswith(rule)
    )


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


def relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def adr_files(root: Path) -> list[Path]:
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob("adr-*.md") if path.is_file())


def adr_id(path: Path) -> str:
    match = ADR_ID.search(path.name)
    return f"ADR-{int(match.group(1)):04d}" if match else ""


def normalize_adr(text: str) -> str:
    match = ADR_ID.search(text)
    return f"ADR-{int(match.group(1)):04d}" if match else text.strip().upper()


def adr_status(text: str) -> str:
    match = STATUS_HEADING.search(text)
    if not match:
        return ""
    rest = text[match.end():]
    following = ANY_HEADING.search(rest)
    if following:
        rest = rest[: following.start()]
    for line in rest.splitlines():
        value = line.strip()
        if not value or value.startswith(">") or value.startswith("<!--"):
            continue
        value = value.strip("`*_ ")
        word = re.match(r"[A-Za-z]+", value)
        if word:
            return word.group(0)
    return ""


def last_commit_date(root: Path, path: Path) -> str:
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "log",
                "-1",
                "--format=%cs",
                "--",
                relative(path, root),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    value = result.stdout.strip()
    return value if result.returncode == 0 and DATE.match(value) else ""


def manifest_rules(lines: list[str]) -> list[dict]:
    rules: list[dict] = []
    for number, line in enumerate(lines, 1):
        bullet = BULLET.match(line)
        if not bullet:
            continue
        text = bullet.group(1).strip()
        source = SOURCE_LINE.search(text)
        if not source:
            continue
        rule_text = text[: source.start()].strip()
        rule_text = re.sub(r"[\s—:-]+$", "", rule_text).strip()
        while rule_text.startswith("**") and rule_text.endswith("**") and len(rule_text) > 4:
            rule_text = rule_text[2:-2].strip()
        if not rule_text:
            continue
        adrs: list[str] = []
        for match in ADR_ID.finditer(source.group(1)):
            adr = f"ADR-{int(match.group(1)):04d}"
            if adr not in adrs:
                adrs.append(adr)
        if not adrs:
            continue
        rules.append({"rule": rule_text, "source_adrs": adrs, "line": number})
    return rules


def story_data(path: Path, root: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    version, _ = version_of(lines)
    return {"path": relative(path, root), "version": version, "cited": cited_rules(lines)}


def rule_row(
    rule: dict,
    citing: list[dict],
    manifest_version: str | None,
    adr_dates: dict[str, str],
    adr_statuses: dict[str, str],
) -> dict:
    source_adrs = rule["source_adrs"]
    dated = sorted((adr_dates[adr], adr) for adr in source_adrs if adr_dates.get(adr))
    adr_date = dated[-1][0] if dated else ""
    adr_name = dated[-1][1] if dated else ""
    older: list[dict] = []
    changed: list[dict] = []
    unversioned: list[str] = []
    for story in citing:
        version = story["version"]
        if version is None:
            unversioned.append(story["path"])
            continue
        if manifest_version and version < manifest_version:
            older.append({"story": story["path"], "version": version})
        if adr_date and version < adr_date:
            changed.append(
                {
                    "story": story["path"],
                    "version": version,
                    "adr": adr_name,
                    "adr_date": adr_date,
                }
            )
    if older or unversioned:
        action = "update the story"
    elif changed:
        action = "re-read the rule"
    else:
        action = "none"
    return {
        "rule": rule["rule"],
        "source_adrs": source_adrs,
        "adr_status": {adr: adr_statuses.get(adr, "") for adr in source_adrs},
        "adr_date": adr_date,
        "stories": [story["path"] for story in citing],
        "older_stories": older,
        "changed_stories": changed,
        "unversioned_stories": unversioned,
        "action": action,
        "severity": "WARNING" if changed else "",
    }


def removed_row(entry: dict) -> dict:
    return {
        "rule": entry["rule"],
        "source_adrs": [],
        "adr_status": {},
        "adr_date": "",
        "stories": sorted(entry["stories"]),
        "older_stories": [],
        "changed_stories": [],
        "unversioned_stories": [],
        "action": "update the story",
        "severity": "ERROR",
    }


def affected_stories(row: dict) -> set[str]:
    if row["severity"] == "ERROR":
        return set(row["stories"])
    stories = {entry["story"] for entry in row["older_stories"]}
    stories |= {entry["story"] for entry in row["changed_stories"]}
    return stories | set(row["unversioned_stories"])


def build(root: Path, adr_filter: str, rule_filter: str) -> dict:
    adr_statuses: dict[str, str] = {}
    adr_dates: dict[str, str] = {}
    adr_paths: dict[str, str] = {}
    for path in adr_files(root):
        adr = adr_id(path)
        if not adr:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        adr_statuses[adr] = adr_status(text)
        adr_dates[adr] = last_commit_date(root, path)
        adr_paths[adr] = relative(path, root)

    manifest_path = root / MANIFEST
    manifest_version: str | None = None
    rules: list[dict] = []
    if manifest_path.is_file():
        lines = manifest_path.read_text(encoding="utf-8", errors="replace").splitlines()
        manifest_version, _ = version_of(lines)
        rules = manifest_rules(lines)

    epics = root / EPICS
    stories = [story_data(path, root) for path in sorted(epics.rglob("story-*.md"))] if epics.is_dir() else []

    rows: list[dict] = []
    matched: set[tuple[int, int]] = set()
    for rule in rules:
        key = normalize_rule(rule["rule"])
        citing: list[dict] = []
        for index, story in enumerate(stories):
            for position, (text, _line) in enumerate(story["cited"]):
                if rule_matches(normalize_rule(text), key):
                    citing.append(story)
                    matched.add((index, position))
                    break
        rows.append(rule_row(rule, citing, manifest_version, adr_dates, adr_statuses))

    removed: dict[str, dict] = {}
    if manifest_path.is_file():
        for index, story in enumerate(stories):
            for position, (text, line) in enumerate(story["cited"]):
                if (index, position) in matched:
                    continue
                key = normalize_rule(text)
                entry = removed.setdefault(key, {"rule": text, "line": line, "stories": []})
                entry["stories"].append(story["path"])
    rows.extend(removed_row(entry) for entry in removed.values())

    if adr_filter:
        rows = [row for row in rows if adr_filter in row["source_adrs"] or row["severity"] == "ERROR"]
    if rule_filter:
        rows = [row for row in rows if rule_filter.lower() in row["rule"].lower() or row["severity"] == "ERROR"]
    if not adr_filter and not rule_filter:
        rows = [row for row in rows if row["severity"] == "ERROR" or row["action"] != "none"]

    rows.sort(
        key=lambda row: (
            SEVERITY_ORDER[row["severity"]],
            -len(affected_stories(row)),
            row["rule"].lower(),
        )
    )

    affected: set[str] = set()
    for row in rows:
        affected |= affected_stories(row)
    return {
        "manifest": relative(manifest_path, root) if manifest_path.is_file() else None,
        "manifest_version": manifest_version,
        "filters": {"adr": adr_filter or None, "rule": rule_filter or None},
        "adr_dates": {
            adr: {
                "file": adr_paths[adr],
                "status": adr_statuses[adr],
                "date": adr_dates[adr],
            }
            for adr in sorted(adr_paths)
        },
        "rows": rows,
        "summary": {
            "rules": len(rules),
            "rows": len(rows),
            "error": sum(1 for row in rows if row["severity"] == "ERROR"),
            "warning": sum(1 for row in rows if row["severity"] == "WARNING"),
            "affected_stories": len(affected),
        },
    }


def short_story(path: str) -> str:
    prefix = f"{EPICS}/"
    return path[len(prefix):] if path.startswith(prefix) else path


def escape_cell(text: str) -> str:
    return text.replace("|", "\\|")


def render(data: dict) -> str:
    lines = [
        f"## Control manifest impact (manifest v{data['manifest_version'] or '?'})",
        "",
    ]
    if data["manifest"] is None:
        lines.extend(["No control manifest found: every cited rule is reported as-is.", ""])
    lines.extend(
        [
            "| Rule | Source ADR | Stories citing it | Stories written before it | ADR changed after that version | Action |",
            "|---|---|---|---|---|---|",
        ]
    )
    for row in data["rows"]:
        sources = ", ".join(
            adr
            if not row["adr_status"].get(adr) or row["adr_status"][adr] == "Accepted"
            else f"{adr} ({row['adr_status'][adr]})"
            for adr in row["source_adrs"]
        ) or "-"
        citing = ", ".join(short_story(story) for story in row["stories"]) or "-"
        older = ", ".join(
            f"{short_story(entry['story'])} ({entry['version']})"
            for entry in row["older_stories"]
        ) or "-"
        changed = ", ".join(
            f"{short_story(entry['story'])} (v{entry['version']} < {entry['adr']} {entry['adr_date']})"
            for entry in row["changed_stories"]
        ) or "-"
        action = f"{row['severity']}: {row['action']}" if row["severity"] else row["action"]
        lines.append(
            f"| {escape_cell(row['rule'])} | {sources} | {citing} | {older} | {changed} | {action} |"
        )
    if not data["rows"]:
        lines.append("| (no rules) | - | - | - | - | - |")
    summary = data["summary"]
    lines.extend(
        [
            "",
            (
                f"manifest-impact: {summary['rules']} rule(s) · {summary['rows']} row(s) · "
                f"{summary['error']} ERROR · {summary['warning']} WARNING · "
                f"{summary['affected_stories']} affected story(ies)"
            ),
        ]
    )
    if not data["rows"]:
        lines.append("No rule has an affected story." if not data["filters"]["adr"] and not data["filters"]["rule"]
                     else "No rule matches the filter.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Per-rule impact of ADR changes on the stories that cite the manifest."
    )
    parser.add_argument("--root", default=".")
    parser.add_argument("--adr", help="limit to the rules of this ADR (ADR-NNNN)")
    parser.add_argument("--rule", help="limit to rules whose text contains this substring")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"manifest-impact: cannot read root {root}")
    data = build(root, normalize_adr(args.adr) if args.adr else "", args.rule or "")
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
