#!/usr/bin/env python3
"""Structured change digest for /propagate-design-change.

Phase 2 reads the GDD diff by hand to know what changed. This script does that
mechanically: it runs the same git diff (with the skill's committed-change
fallback), pairs each removed/added line into a before → after entry with its
nearest `## ` section, and extracts per entry the numbers changed (old → new),
the backticked identifiers and the TR ids. It reads the entity registry and
lists the entries this GDD owns whose name or value appears in the changed
text, with their referenced_by GDDs, then prints the Phase 3 Change Summary in
expanded form.

It observes, never decides: an empty digest means nothing changed in this
diff, not that nothing is affected.

Usage:
    python3 .claude/scripts/change-digest.py --gdd design/gdd/combat.md
    python3 .claude/scripts/change-digest.py --gdd design/gdd/combat.md --base HEAD~2 --json
    python3 .claude/scripts/change-digest.py --gdd design/gdd/combat.md --out /tmp/opencode/combat-digest.md

Exit codes: always 0 for a completed digest, including "no git history" and an
empty diff; 1 when the GDD is not found; 2 on a usage error.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
SECTION_HEADING = re.compile(r"^##\s+(.+?)\s*$")
BACKTICK = re.compile(r"`([^`\n]+)`")
NUMBER = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?(?!\w)")
TR_ID = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
REGISTRY_META = {"name", "status", "source", "referenced_by", "added", "revised"}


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
        raise SystemExit(f"change-digest: GDD not found: {value}")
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


def ordered_unique(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        value = value.strip()
        if value and value not in seen:
            seen.append(value)
    return seen


def section_headings(lines: list[str]) -> list[tuple[int, str]]:
    return [
        (number, match.group(1).strip())
        for number, line in enumerate(lines, 1)
        if (match := SECTION_HEADING.match(line))
    ]


def nearest_section(headings: list[tuple[int, str]], line: int) -> str:
    found = ""
    for number, name in headings:
        if number > line:
            break
        found = name
    return found


def numbers_changed(before: str, after: str) -> list[dict]:
    old = NUMBER.findall(before)
    new = NUMBER.findall(after)
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        olds, news = old[i1:i2], new[j1:j2]
        for index in range(max(len(olds), len(news))):
            changes.append(
                {
                    "old": olds[index] if index < len(olds) else None,
                    "new": news[index] if index < len(news) else None,
                }
            )
    return changes


def make_entry(section: str, before: str, after: str) -> dict:
    return {
        "section": section,
        "before": before,
        "after": after,
        "numbers": numbers_changed(before, after),
        "identifiers": ordered_unique(BACKTICK.findall(before) + BACKTICK.findall(after)),
        "trs": sorted(set(TR_ID.findall(before)) | set(TR_ID.findall(after))),
    }


def parse_diff(diff_text: str, gdd_lines: list[str]) -> tuple[list[str], list[dict]]:
    headings = section_headings(gdd_lines)
    sections: list[str] = []
    entries: list[dict] = []
    current = ""
    removed: list[tuple[str, str]] = []
    added: list[tuple[str, str]] = []

    def note_section(name: str) -> None:
        name = name.strip()
        if name and name not in sections:
            sections.append(name)

    def flush() -> None:
        nonlocal removed, added
        for index in range(max(len(removed), len(added))):
            before_section, before = removed[index] if index < len(removed) else ("", "")
            after_section, after = added[index] if index < len(added) else ("", "")
            if not before.strip() and not after.strip():
                continue
            section = before_section or after_section
            entries.append(make_entry(section, before, after))
            note_section(section)
        removed, added = [], []

    for line in diff_text.splitlines():
        hunk = HUNK.match(line)
        if hunk:
            flush()
            current = nearest_section(headings, int(hunk.group(3))) or SECTION_HEADING.sub(
                r"\1", hunk.group(5).strip()
            )
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("+") and not line.startswith("+++"):
            content = line[1:]
            heading = SECTION_HEADING.match(content)
            added.append((heading.group(1).strip() if heading else current, content))
            if heading:
                current = heading.group(1).strip()
                note_section(current)
        elif line.startswith("-") and not line.startswith("---"):
            content = line[1:]
            heading = SECTION_HEADING.match(content)
            removed.append((heading.group(1).strip() if heading else current, content))
            if heading:
                current = heading.group(1).strip()
                note_section(current)
        elif line.startswith(" "):
            flush()
            heading = SECTION_HEADING.match(line[1:])
            if heading:
                current = heading.group(1).strip()
    flush()
    return sections, entries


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


def registry_touched(entries: list[dict], gdd_rel: str, changed_text: str) -> list[dict]:
    touched: list[dict] = []
    for entry in entries:
        if not owned_by(entry, gdd_rel):
            continue
        name = str(entry.get("name", ""))
        matched: list[str] = []
        pattern = value_pattern(name)
        if pattern and pattern.search(changed_text):
            matched.append(name)
        for key, value in entry.items():
            if key in REGISTRY_META or not isinstance(value, str):
                continue
            pattern = value_pattern(value)
            if pattern and pattern.search(changed_text):
                matched.append(f"{key}={value}")
        if not matched:
            continue
        touched.append(
            {
                "name": name,
                "source": entry.get("source", ""),
                "matched": matched,
                "referenced_by": [
                    reference
                    for reference in entry.get("referenced_by", [])
                    if Path(reference).name != Path(gdd_rel).name
                ],
            }
        )
    return touched


def format_number(change: dict) -> str:
    old = change.get("old")
    new = change.get("new")
    if old is None:
        return f"(added) {new}"
    if new is None:
        return f"{old} → (removed)"
    return f"{old} → {new}"


def key_changes(entries: list[dict], registry: list[dict]) -> list[str]:
    lines: list[str] = []
    for entry in entries:
        section = entry["section"] or "(no section)"
        facts: list[str] = []
        if entry["numbers"]:
            facts.append("numbers " + ", ".join(format_number(item) for item in entry["numbers"]))
        before_ids = ordered_unique(BACKTICK.findall(entry["before"]))
        after_ids = ordered_unique(BACKTICK.findall(entry["after"]))
        if before_ids != after_ids:
            facts.append(
                "identifiers "
                + (", ".join(before_ids) or "(none)")
                + " → "
                + (", ".join(after_ids) or "(none)")
            )
        if entry["trs"]:
            facts.append("TR ids " + ", ".join(entry["trs"]))
        if entry["before"] and not entry["after"]:
            facts.append(f'rule removed: "{entry["before"]}"')
        elif entry["after"] and not entry["before"]:
            facts.append(f'rule added: "{entry["after"]}"')
        if not facts:
            facts.append(f'text changed: "{entry["before"]}" → "{entry["after"]}"')
        lines.append(f"- [{section}] " + "; ".join(facts))
    for item in registry:
        references = ", ".join(item["referenced_by"]) or "(none)"
        lines.append(f"- [{item['name']}] registry entry touched (referenced_by: {references})")
    return lines


def render(digest: dict) -> str:
    lines = [
        f"## Change Summary: {Path(digest['gdd']).name}",
        f"Date of revision: {digest['date']}",
        f"Base: {digest['base']}",
    ]
    if digest["range"]:
        lines.append(f"Diff range: {digest['range']}")
    for warning in digest["warnings"]:
        lines.append(f"WARNING: {warning}")
    if not digest["history"]:
        return "\n".join(lines) + "\n"
    lines.append("")
    lines.append(f"Changed sections ({len(digest['changed_sections'])}):")
    if digest["changed_sections"]:
        lines.extend(f"- {section}" for section in digest["changed_sections"])
    else:
        lines.append("- (none in this diff)")
    lines.append("")
    lines.append(f"Unchanged sections ({len(digest['unchanged_sections'])}):")
    if digest["unchanged_sections"]:
        lines.extend(f"- {section}" for section in digest["unchanged_sections"])
    else:
        lines.append("- (none)")
    lines.append("")
    lines.append(f"Before → after entries ({len(digest['entries'])}):")
    if not digest["entries"]:
        lines.append("- (none in this diff)")
    for index, entry in enumerate(digest["entries"], 1):
        lines.append(f"{index}. [{entry['section'] or '(no section)'}]")
        lines.append(f"   before: {entry['before'] if entry['before'] else '(added)'}")
        lines.append(f"   after:  {entry['after'] if entry['after'] else '(removed)'}")
        numbers = ", ".join(format_number(item) for item in entry["numbers"])
        lines.append(f"   numbers: {numbers or '(none)'}")
        lines.append(f"   identifiers: {', '.join(entry['identifiers']) or '(none)'}")
        lines.append(f"   TR ids: {', '.join(entry['trs']) or '(none)'}")
    lines.append("")
    if digest["registry_populated"]:
        lines.append(f"Registry entries touched ({len(digest['registry_entries'])}):")
        if not digest["registry_entries"]:
            lines.append("- (no owned entry matches the changed text)")
        for item in digest["registry_entries"]:
            lines.append(
                f"- {item['name']} (source {item['source']}; matched: {', '.join(item['matched'])})"
            )
            lines.append(f"  referenced_by: {', '.join(item['referenced_by']) or '(none)'}")
    else:
        lines.append(
            "Registry entries touched: skipped (design/registry/entities.yaml not populated)"
        )
    lines.append("")
    lines.append(f"Key changes affecting architecture ({len(digest['key_changes'])}):")
    if digest["key_changes"]:
        lines.extend(digest["key_changes"])
    else:
        lines.append("- (none detected in this diff; this is not a claim that nothing is affected)")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Structured change digest for /propagate-design-change.")
    parser.add_argument("--gdd", required=True, help="the changed GDD")
    parser.add_argument("--base", default="HEAD", help="git revision to diff against (default: HEAD)")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true", help="print the digest as JSON")
    parser.add_argument("--out", help="also write the rendered digest to this file")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    gdd_path, gdd_rel = resolve_gdd(root, args.gdd)
    out_path: Path | None = None
    if args.out:
        out_path = Path(args.out)
        if out_path.resolve() == gdd_path.resolve():
            parser.error(f"--out resolves to the GDD itself: {args.out}")

    digest = {
        "gdd": gdd_rel,
        "base": args.base,
        "date": date.today().isoformat(),
        "history": False,
        "range": "",
        "diff_empty": True,
        "changed_sections": [],
        "unchanged_sections": [],
        "entries": [],
        "registry_populated": False,
        "registry_entries": [],
        "key_changes": [],
        "warnings": [],
    }

    present, reason = history(root, args.base, gdd_rel)
    if not present:
        digest["warnings"].append(reason)
    else:
        digest["history"] = True
        gdd_lines = gdd_path.read_text(encoding="utf-8", errors="replace").splitlines()
        diff_text, digest["range"] = diff_for(root, args.base, gdd_rel)
        digest["diff_empty"] = not diff_text.strip()
        if digest["diff_empty"]:
            digest["warnings"].append(
                f"empty diff: no changed lines between {digest['range']} and the working tree"
            )
        sections, entries = parse_diff(diff_text, gdd_lines)
        digest["changed_sections"] = sections
        digest["entries"] = entries
        digest["unchanged_sections"] = [
            name
            for _, name in section_headings(gdd_lines)
            if name not in sections
        ]
        registry = registry_entries(root / "design/registry/entities.yaml")
        digest["registry_populated"] = bool(registry)
        changed_text = "\n".join(
            f"{entry['before']}\n{entry['after']}" for entry in entries
        )
        digest["registry_entries"] = registry_touched(registry, gdd_rel, changed_text)
        digest["key_changes"] = key_changes(entries, digest["registry_entries"])

    rendered = json.dumps(digest, indent=2, ensure_ascii=False) if args.json else render(digest)
    if not rendered.endswith("\n"):
        rendered += "\n"
    sys.stdout.write(rendered)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
