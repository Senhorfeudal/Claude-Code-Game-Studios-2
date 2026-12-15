#!/usr/bin/env python3
"""Engine upgrade planner: what /setup-engine upgrade must change, and in what order.

An engine upgrade touches more than one version number. The pin lives in
project.yaml (mirrored in technical-preferences.md), the reference under
docs/engine-reference/<engine>/ pins its own version and risk rows, the
deprecated-API tables accumulate per version, and the specialist agents carry
Version Awareness notes that point at all of it. Read one at a time they drift;
this script reads them together and prints one plan.

It reads:
  - the current pin: project.yaml, else .claude/docs/technical-preferences.md
  - docs/engine-reference/<engine>/VERSION.md: Engine Version, Risk Level,
    LLM Knowledge Cutoff and the Post-Cutoff Version Timeline
  - docs/engine-reference/<engine>/deprecated-apis.md: rows with a Since version
  - the engine specialists named in project.yaml, and their agent files

It plans: the files to update, the knowledge-risk change (before -> after, with
the version steps HIGH first), the deprecated-API rows in range, the reference
docs to re-check, and the verification commands to run before and after.

Flags:
  ERROR  no engine or version pinned
  ERROR  docs/engine-reference/<engine>/VERSION.md is missing
  ERROR  the target has no VERSION.md row: update the reference first
  WARNING  the target is older than the pin (a downgrade)
  HIGH  the target is beyond the recorded LLM knowledge cutoff
  INFO  the target is the pinned version: nothing to do

It never edits a file. --out writes a copy of the output, and only under
/tmp/opencode.

Usage:
    python3 .claude/scripts/engine-upgrade-plan.py --to 4.7
    python3 .claude/scripts/engine-upgrade-plan.py --to 4.7 --json
    python3 .claude/scripts/engine-upgrade-plan.py --to 4.7 --out /tmp/opencode/plan.md

Exit codes: 0 plan produced, 1 the plan has an ERROR flag, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

OUTPUT_ROOT = Path("/tmp/opencode")
ENGINE_KEYS = ("godot", "unity", "unreal", "web")
EXECUTABLES = {"godot": "godot", "unity": "dotnet", "unreal": "dotnet", "web": "npm"}
RISK_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "NOT ASSESSED": 0}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def clean_scalar(value: str) -> str:
    text = value.strip().strip("'\"")
    if not text or text.lower() in ("~", "null"):
        return ""
    if text.startswith("[") and text.endswith("]"):
        return ""
    return text


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path from the small YAML subset project.yaml uses."""
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if tuple(item for _, item in stack) == keys and value:
            return clean_scalar(value)
    return ""


def yaml_list(text: str, keys: tuple[str, ...]) -> list[str]:
    """Read a list by key path: inline [a, b] or block `- item` lines."""
    stack: list[tuple[int, str]] = []
    items: list[str] = []
    parent_indent: int | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if parent_indent is not None:
            if indent > parent_indent:
                match = re.match(r"^\s*-\s*(.+)$", line)
                if match:
                    value = clean_scalar(match.group(1))
                    if value:
                        items.append(value)
                continue
            parent_indent = None
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if tuple(item for _, item in stack) != keys:
            continue
        if value.startswith("["):
            for part in value.strip().strip("[]").split(","):
                item = clean_scalar(part)
                if item:
                    items.append(item)
        elif not value:
            parent_indent = indent
    return items


def engine_key(name: str) -> str:
    """The reference folder for an engine name: Godot -> godot, Unreal Engine -> unreal."""
    value = name.strip().lower()
    for key in ENGINE_KEYS:
        if value.startswith(key):
            return key
    return ""


def parse_engine_line(value: str) -> tuple[str, str]:
    """`Godot 4.7` / `Unreal Engine 5.8` / `Web` -> (engine name, version or '')."""
    text = value.strip().strip("*_` ")
    if not text or text.startswith("["):
        return "", ""
    match = re.match(r"^([A-Za-z][A-Za-z ]*?)\s+([0-9][\w.\-+]*)", text)
    if match:
        return match.group(1).strip(), match.group(2)
    word = re.match(r"[A-Za-z][\w.-]*", text)
    return (word.group(0), "") if word else ("", "")


def read_pin(root: Path) -> dict:
    """The current pin: project.yaml first, then technical-preferences.md."""
    pin = {"name": "", "version": "", "source": "unset"}
    config = root / "project.yaml"
    if config.is_file():
        text = read_text(config)
        pin["name"] = yaml_scalar(text, ("engine", "name"))
        pin["version"] = yaml_scalar(text, ("engine", "version"))
        if pin["name"] or pin["version"]:
            pin["source"] = "project.yaml"
    if pin["name"] and pin["version"]:
        return pin
    preferences = root / ".claude/docs/technical-preferences.md"
    if preferences.is_file():
        for line in read_text(preferences).splitlines():
            match = re.match(r"^\s*[-*]?\s*\*{0,2}Engine\*{0,2}\s*:\s*(.+)$", line, re.IGNORECASE)
            if not match:
                continue
            name, version = parse_engine_line(match.group(1))
            if not pin["name"] and name:
                pin["name"] = name
                pin["source"] = "technical-preferences.md"
            if not pin["version"] and version:
                pin["version"] = version
                pin["source"] = "technical-preferences.md"
            break
    return pin


def cells(line: str) -> list[str]:
    """The cells of a markdown table row, without the outer pipes."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    parts = re.split(r"(?<!\\)\|", stripped)
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [part.replace("\\|", "|").strip() for part in parts]


def is_separator(row: list[str]) -> bool:
    return bool(row) and all(set(cell) <= set("-: ") for cell in row)


def table_row(lines: list[str], label: str) -> str:
    """The value cell of the `| **label** | value |` row, or ''."""
    for line in lines:
        row = cells(line)
        if len(row) < 2:
            continue
        key = re.sub(r"[*_`]", "", row[0]).strip().lower()
        if key == label.lower():
            return "|".join(row[1:]).strip()
    return ""


def risk_of(value: str) -> str:
    text = (value or "").upper()
    for level in ("HIGH", "MEDIUM", "LOW"):
        if level in text:
            return level
    return "NOT ASSESSED"


def timeline_rows(lines: list[str]) -> list[dict]:
    """Risk rows of every table whose header names a version and a risk.

    The reference has several tables (post-cutoff timeline, newer releases,
    pre-cutoff releases); only the ones with a Risk column carry a risk level,
    so a status table is skipped rather than read as a risk.
    """
    rows: list[dict] = []
    section = ""
    header: list[str] | None = None
    for line in lines:
        heading = re.match(r"^#+\s+(.*)$", line)
        if heading:
            section = heading.group(1).strip()
            header = None
            continue
        row = cells(line)
        if not row:
            header = None
            continue
        if header is None:
            header = row
            continue
        if is_separator(row):
            continue
        lowered = [cell.lower() for cell in header]
        version_index = next((i for i, cell in enumerate(lowered) if cell in ("version", "package")), None)
        risk_index = next((i for i, cell in enumerate(lowered) if "risk" in cell), None)
        if version_index is None or risk_index is None:
            continue
        if version_index >= len(row) or risk_index >= len(row):
            continue
        theme_index = next((i for i, cell in enumerate(lowered) if "theme" in cell or "change" in cell), None)
        release_index = next((i for i, cell in enumerate(lowered) if "release" in cell), None)
        rows.append(
            {
                "version": row[version_index],
                "risk": risk_of(row[risk_index]),
                "release": row[release_index]
                if release_index is not None and release_index < len(row)
                else "",
                "theme": row[theme_index]
                if theme_index is not None and theme_index < len(row)
                else "",
                "post_cutoff": "post-cutoff" in section.lower(),
                "section": section,
                "synthetic": False,
            }
        )
    return rows


def deprecated_rows(lines: list[str]) -> list[dict]:
    """Rows of deprecated-apis tables that carry a Since version."""
    rows: list[dict] = []
    header: list[str] | None = None
    for line in lines:
        row = cells(line)
        if not row:
            header = None
            continue
        if header is None:
            header = row
            continue
        if is_separator(row):
            continue
        lowered = [cell.lower() for cell in header]
        since_index = next((i for i, cell in enumerate(lowered) if cell == "since"), None)
        if since_index is None or since_index >= len(row):
            continue
        old = row[0] if row else ""
        new = row[1] if len(row) > 1 else ""
        if old and row[since_index]:
            rows.append({"old": old, "new": new, "since": row[since_index]})
    return rows


def version_numbers(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", value or ""))


def normalize_version(numbers: tuple[int, ...]) -> tuple[int, ...]:
    """Unity numbers one editor two ways: 6000.3 is marketed as 6.3."""
    if numbers and numbers[0] == 6000:
        return (6, *numbers[1:])
    return numbers


def compare_versions(left: str, right: str) -> int | None:
    """-1/0/1 on the common prefix; None when either side has no number.

    A patch difference is not a direction: 4.7.2 and 4.7 compare equal, as
    VERSION.md pins the series and engine.version the full release.
    """
    a = normalize_version(version_numbers(left))
    b = normalize_version(version_numbers(right))
    common = min(len(a), len(b))
    if common == 0:
        return None
    if a[:common] < b[:common]:
        return -1
    if a[:common] > b[:common]:
        return 1
    return 0


def between(version: str, lower: str, upper: str) -> bool:
    """Is version in (lower, upper]?"""
    low = compare_versions(version, lower)
    high = compare_versions(version, upper)
    if low is None or high is None:
        return False
    return low > 0 and high <= 0


def match_row(rows: list[dict], version: str) -> dict | None:
    """The most specific row matching a version, or None."""
    want = normalize_version(version_numbers(version))
    best: dict | None = None
    best_common = 0
    for row in rows:
        got = normalize_version(version_numbers(row["version"]))
        common = min(len(want), len(got))
        if common > best_common and want[:common] == got[:common]:
            best, best_common = row, common
    return best


def risk_delta(before: str, after: str) -> str:
    if before not in RISK_RANK or after not in RISK_RANK:
        return "unknown"
    if RISK_RANK[after] > RISK_RANK[before]:
        return "increase"
    if RISK_RANK[after] < RISK_RANK[before]:
        return "decrease"
    return "same"


def step_rows(rows: list[dict], current: str, target: str, status: str) -> list[dict]:
    """Timeline steps the upgrade crosses, HIGH risk first."""
    found: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if row.get("synthetic"):
            continue
        inside = (
            between(row["version"], target, current)
            if status == "downgrade"
            else between(row["version"], current, target)
        )
        if not inside or row["version"] in seen:
            continue
        seen.add(row["version"])
        found.append(row)
    found.sort(key=lambda row: (-RISK_RANK.get(row["risk"], 0), version_numbers(row["version"])))
    return found


def specialist_notes(root: Path, text: str) -> list[dict]:
    """The specialists named in project.yaml and the state of their agent file."""
    roles = {
        "code": [yaml_scalar(text, ("specialists", "code"))],
        "shader": [yaml_scalar(text, ("specialists", "shader"))],
        "ui": [yaml_scalar(text, ("specialists", "ui"))],
        "additional": yaml_list(text, ("specialists", "additional")),
    }
    notes: list[dict] = []
    for role, values in roles.items():
        for value in values:
            if not value:
                continue
            path = root / ".claude/agents" / f"{value}.md"
            if not path.is_file():
                state = "missing"
            elif "Version Awareness" in read_text(path):
                state = "recheck"
            else:
                state = "add-section"
            notes.append(
                {
                    "role": role,
                    "agent": value,
                    "path": path.relative_to(root).as_posix(),
                    "state": state,
                }
            )
    return notes


def reference_docs(root: Path, key: str) -> list[str]:
    """Every reference doc under the engine folder, VERSION.md first."""
    directory = root / "docs/engine-reference" / key
    if not directory.is_dir():
        return []
    docs = sorted(path.relative_to(root).as_posix() for path in directory.rglob("*.md"))
    version = f"docs/engine-reference/{key}/VERSION.md"
    if version in docs:
        docs.remove(version)
        return [version, *docs]
    return docs


def verification(key: str, target: str) -> dict:
    """Commands before and after applying the upgrade."""
    before = [
        "python3 .claude/scripts/engine-doctor.py",
        "bash .claude/scripts/project-coherence.sh",
    ]
    after = [
        "python3 .claude/scripts/engine-doctor.py --strict",
        "bash .claude/scripts/project-coherence.sh",
    ]
    if key:
        probe = f"{EXECUTABLES[key]} --version"
        before.extend([probe, f"bash .claude/scripts/test-run.sh {key}"])
        after.extend([probe, f"bash .claude/scripts/test-run.sh {key}"])
        if target:
            after.append(f"python3 .claude/scripts/engine-upgrade-plan.py --to {target}")
        after.append("/architecture-review")
    return {"before": before, "after": after}


def build(root: Path, target: str) -> dict:
    pin = read_pin(root)
    name, current = pin["name"], pin["version"]
    key = engine_key(name)

    reference_path = root / "docs/engine-reference" / key / "VERSION.md" if key else None
    lines: list[str] = []
    reference = {"engine_version": "", "cutoff": "", "risk_level": "", "timeline": []}
    if reference_path is not None and reference_path.is_file():
        lines = read_text(reference_path).splitlines()
        reference = {
            "engine_version": table_row(lines, "Engine Version"),
            "cutoff": table_row(lines, "LLM Knowledge Cutoff"),
            "risk_level": table_row(lines, "Risk Level"),
            "timeline": timeline_rows(lines),
        }

    rows = list(reference["timeline"])
    if reference["engine_version"]:
        rows.append(
            {
                "version": reference["engine_version"],
                "risk": risk_of(reference["risk_level"]) if reference["risk_level"] else "NOT ASSESSED",
                "release": "",
                "theme": "current pin",
                "post_cutoff": False,
                "section": "Engine Version",
                "synthetic": True,
            }
        )
    if not target and rows:
        target = max((row["version"] for row in rows), key=version_numbers)

    target_row = match_row(rows, target) if target else None
    current_row = match_row(rows, current) if current else None

    order = compare_versions(target, current) if target and current else None
    if not current or not target:
        status = "unpinned"
    elif order == 0:
        status = "same"
    elif order is not None and order < 0:
        status = "downgrade"
    else:
        status = "upgrade"

    flags: list[dict] = []
    if not name:
        flags.append(
            {
                "severity": "error",
                "message": "no engine pinned in project.yaml or technical-preferences.md",
                "fix": "/setup-engine",
            }
        )
    if not current:
        flags.append(
            {
                "severity": "error",
                "message": "no engine version pinned: run /setup-engine first",
                "fix": "/setup-engine",
            }
        )
    if name and not key:
        flags.append(
            {
                "severity": "error",
                "message": f"'{name}' is not one of Godot/Unity/Unreal/Web: no reference to plan from",
                "fix": "/setup-engine",
            }
        )
    if key and reference_path is not None and not reference_path.is_file():
        flags.append(
            {
                "severity": "error",
                "message": f"docs/engine-reference/{key}/VERSION.md is missing: the reference must be created first",
                "fix": "/setup-engine refresh",
            }
        )
    if status == "downgrade":
        flags.append(
            {
                "severity": "warning",
                "message": f"downgrade: target {target} is older than the pinned {current}",
            }
        )
    if status == "same":
        flags.append(
            {
                "severity": "info",
                "message": f"nothing to do: {current} is already the pin",
            }
        )
    if target and reference_path is not None and reference_path.is_file() and target_row is None:
        flags.append(
            {
                "severity": "error",
                "message": f"no VERSION.md row for {target}: update docs/engine-reference/{key}/VERSION.md first",
                "fix": "/setup-engine refresh",
            }
        )
    if target_row is not None and target_row["post_cutoff"]:
        flags.append(
            {
                "severity": "high",
                "message": f"target {target} is past the LLM knowledge cutoff "
                f"({reference['cutoff'] or 'unknown'}): HIGH risk, verify post-cutoff APIs "
                f"against the reference",
            }
        )

    before_risk = (
        current_row["risk"]
        if current_row
        else (risk_of(reference["risk_level"]) if reference["risk_level"] else "NOT ASSESSED")
    )
    after_risk = target_row["risk"] if target_row else "NOT ASSESSED"

    files: list[dict] = []
    deprecated = root / "docs/engine-reference" / key / "deprecated-apis.md" if key else None
    deprecated_lines = (
        read_text(deprecated).splitlines() if deprecated is not None and deprecated.is_file() else []
    )
    if (root / "project.yaml").is_file():
        files.append(
            {
                "path": "project.yaml",
                "action": f"engine.version: {current or 'unset'} -> {target or 'unset'}",
            }
        )
    else:
        files.append({"path": "project.yaml", "action": "create the engine block (/setup-engine)"})
    if key:
        files.append(
            {
                "path": f"docs/engine-reference/{key}/VERSION.md",
                "action": f"Engine Version -> {target or 'unset'}; Project Pinned and Last Docs "
                f"Verified -> today; add or review the {target or 'new version'} timeline row "
                f"and Risk Level",
            }
        )
        deprecated = root / "docs/engine-reference" / key / "deprecated-apis.md"
        if deprecated.is_file():
            entry_count = len(
                [
                    entry
                    for entry in deprecated_rows(deprecated_lines)
                    if between(entry["since"], *risk_range(current, target, status))
                ]
            )
            files.append(
                {
                    "path": f"docs/engine-reference/{key}/deprecated-apis.md",
                    "action": f"append the {target or 'new version'} migration-guide deprecations; "
                    f"review {entry_count} recorded row(s) in range",
                }
            )
        else:
            files.append(
                {
                    "path": f"docs/engine-reference/{key}/deprecated-apis.md",
                    "action": "missing: create it with /setup-engine refresh before relying on the plan",
                }
            )

    notes = specialist_notes(root, read_text(root / "project.yaml") if (root / "project.yaml").is_file() else "")
    for note in notes:
        if note["state"] == "missing":
            action = "missing: author it, or fix the specialists entry via /project-settings"
        elif note["state"] == "add-section":
            action = f"add a Version Awareness section for {target or 'the new version'}"
        else:
            action = (
                f"re-check Version Awareness for {target or 'the new version'}: VERSION.md, "
                f"deprecated-apis.md, breaking-changes.md"
            )
        files.append({"path": note["path"], "action": action})
    if not notes:
        files.append(
            {
                "path": ".claude/agents/<engine specialist>.md",
                "action": "no specialists named in project.yaml: run /setup-engine",
            }
        )
    files.append(
        {
            "path": ".claude/docs/technical-preferences.md",
            "action": f"Engine line -> {name or '<engine>'} {target or '<version>'} (legacy mirror)",
        }
    )

    relevant = [
        entry
        for entry in deprecated_rows(deprecated_lines)
        if between(entry["since"], *risk_range(current, target, status))
    ]

    severities = {flag["severity"] for flag in flags}
    if "error" in severities:
        verdict = "BLOCKED"
    elif status == "same":
        verdict = "NOTHING TO DO"
    elif "warning" in severities:
        verdict = "CONCERNS"
    else:
        verdict = "PROCEED"

    return {
        "engine": {
            "name": name,
            "key": key,
            "current": current,
            "current_source": pin["source"],
            "target": target,
            "stage": yaml_scalar(
                read_text(root / "project.yaml") if (root / "project.yaml").is_file() else "",
                ("project", "stage"),
            ),
        },
        "status": status,
        "verdict": verdict,
        "flags": flags,
        "risk": {
            "before": before_risk,
            "after": after_risk,
            "delta": risk_delta(before_risk, after_risk),
            "steps": step_rows(rows, current, target, status),
        },
        "files": files,
        "deprecated_entries": relevant,
        "specialists": notes,
        "reference_docs": reference_docs(root, key) if key else [],
        "verification": verification(key, target),
    }


def risk_range(current: str, target: str, status: str) -> tuple[str, str]:
    """The (lower, upper] version range an upgrade crosses; a same pin is empty."""
    if not current or not target or status == "same":
        return "", ""
    if status == "downgrade":
        return target, current
    return current, target


def render_text(plan: dict) -> str:
    engine = plan["engine"]
    title = (
        f"Engine upgrade plan: {engine['name'] or '(no engine)'} "
        f"{engine['current'] or '(unpinned)'} -> {engine['target'] or '(no target)'}"
    )
    lines = [
        title,
        "=" * len(title),
        f"Status: {plan['status']}   Verdict: {plan['verdict']}",
        f"Pin source: {engine['current_source']}",
        "",
        f"Knowledge risk: {plan['risk']['before']} -> {plan['risk']['after']} ({plan['risk']['delta']})",
    ]

    if plan["flags"]:
        lines.extend(["", "Flags:"])
        for flag in plan["flags"]:
            fix = f" FIX: {flag['fix']}" if flag.get("fix") else ""
            lines.append(f"- {flag['severity'].upper()}: {flag['message']}{fix}")

    lines.extend(["", "Files to update:"])
    for item in plan["files"]:
        lines.append(f"- {item['path']}: {item['action']}")

    lines.extend(["", "Knowledge risk by step (HIGH first):"])
    if plan["risk"]["steps"]:
        for step in plan["risk"]["steps"]:
            theme = f" {step['theme']}" if step["theme"] else ""
            release = f" [{step['release']}]" if step["release"] else ""
            lines.append(f"- {step['version']}: {step['risk']}{release}{theme}")
    else:
        lines.append("- none in range")

    lines.extend(["", "Deprecated API rows in range:"])
    if plan["deprecated_entries"]:
        for entry in plan["deprecated_entries"]:
            lines.append(f"- {entry['old']} -> {entry['new'] or '(removed)'} (since {entry['since']})")
    else:
        lines.append("- none recorded; append the migration guide's entries")

    lines.extend(["", "Specialist notes:"])
    if plan["specialists"]:
        for note in plan["specialists"]:
            lines.append(f"- {note['path']} ({note['role']}): {note['state']}")
    else:
        lines.append("- none: no specialists named in project.yaml")

    lines.extend(["", "Reference docs to re-check:"])
    if plan["reference_docs"]:
        lines.extend(f"- {doc}" for doc in plan["reference_docs"])
    else:
        lines.append("- none: no engine reference folder")

    lines.extend(["", "Verification before:"])
    lines.extend(f"- {command}" for command in plan["verification"]["before"])
    lines.extend(["", "Verification after:"])
    lines.extend(f"- {command}" for command in plan["verification"]["after"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan an engine upgrade; never edits a file.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--to", default="", help="target engine version (default: newest documented)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help=f"write a copy of the output under {OUTPUT_ROOT}")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"--root is not a directory: {root}")
    out = None
    if args.out:
        out = Path(args.out).resolve()
        if not out.is_relative_to(OUTPUT_ROOT.resolve()):
            parser.error(f"--out must be under {OUTPUT_ROOT}: {out}")

    plan = build(root, args.to)
    text = json.dumps(plan, indent=2) if args.json else render_text(plan)
    print(text)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    return 1 if any(flag["severity"] == "error" for flag in plan["flags"]) else 0


if __name__ == "__main__":
    sys.exit(main())
