#!/usr/bin/env python3
"""Engine config checker: do the engine configuration files agree with each other?

The pin is written in several places by /setup-engine (project.yaml, the legacy
technical-preferences.md mirror, the engine table, the version reference, the
deprecated-API tables, the specialist ids, the technology-stack line). Each file
is valid alone while disagreeing with the others, and a disagreement sends the
agents to a version or a specialist the project does not use.

This script validates those CONFIGURATION files. Runtime availability (the
executable, the engine project file) is engine-doctor.py's job; this script
never runs the engine.

It checks:
  - project.yaml has engine.name and engine.version, with no duplicate keys
  - .claude/engines/engines.tsv has exactly one row for the pinned engine and
    its code/test roots are the engine's documented ones; an invalid
    engine.code_root/engine.test_root override is an ERROR (a valid different
    one is an INFO: the override is meant to win)
  - docs/engine-reference/<engine>/VERSION.md exists, its Engine Version
    matches the pin, and it records a Risk Level and a timeline row for it
  - docs/engine-reference/<engine>/deprecated-apis.md exists and no `Since`
    version is past the pin
  - .claude/docs/technical-preferences.md's legacy Engine line agrees with
    project.yaml (drift = WARNING, [TO BE CONFIGURED] = INFO)
  - the specialists named in project.yaml exist in .claude/agents/ (ERROR) and
    belong to the pinned engine family (WARNING)
  - CLAUDE.md / AGENTS.md technology stack names the pinned engine (WARNING
    when it names another engine, INFO when it is still a placeholder)

Usage:
    python3 .claude/scripts/engine-config-check.py
    python3 .claude/scripts/engine-config-check.py --json
    python3 .claude/scripts/engine-config-check.py --strict

Exit codes: 0 no errors (or errors without --strict), 1 errors with --strict,
2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ENGINE_KEYS = ("godot", "unity", "unreal", "web")
# The code/test roots .claude/docs/directory-structure.md documents per engine.
EXPECTED_ROOTS = {
    "godot": ("src", "tests"),
    "unity": ("Assets", "Assets/Tests"),
    "unreal": ("Source", "Source/<Module>/Private/Tests"),
    "web": ("src", "tests"),
}
CODE_ROOT_DENY = {
    ".claude",
    ".git",
    "production",
    "design",
    "docs",
    "tests",
    "studio-tests",
    "prototypes",
}
TEST_ROOT_DENY = CODE_ROOT_DENY - {"tests"}
SEVERITIES = ("error", "warning", "info", "not-assessed", "pass")
SUMMARY_KEYS = ("pass", "info", "warning", "error", "not-assessed")
LABELS = {
    "error": "ERROR",
    "warning": "WARNING",
    "info": "INFO",
    "not-assessed": "NOT ASSESSED",
    "pass": "PASS",
}
PLACEHOLDER = re.compile(r"\[(?:CHOOSE|TO BE CONFIGURED|SPECIFY)", re.IGNORECASE)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def finding(check: str, severity: str, message: str, where: str = "", fix: str = "") -> dict:
    return {"check": check, "severity": severity, "message": message, "where": where, "fix": fix}


def clean_scalar(value: str) -> str:
    text = value.strip().strip("'\"")
    if not text or text.lower() in ("~", "null"):
        return ""
    if text.startswith("[") and text.endswith("]"):
        return ""
    return text


def mapping_entries(text: str) -> list[dict]:
    """(line, indent, key, value, path) for every mapping key in the YAML subset."""
    stack: list[tuple[int, str]] = []
    entries: list[dict] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key, value = match.group(1), match.group(2).strip()
        entries.append(
            {
                "line": number,
                "indent": indent,
                "key": key,
                "value": value,
                "path": tuple(item for _, item in stack) + (key,),
            }
        )
        stack.append((indent, key))
    return entries


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path; the last occurrence wins, as YAML reads it."""
    value = ""
    for entry in mapping_entries(text):
        if entry["path"] == keys and entry["value"]:
            value = clean_scalar(entry["value"])
    return value


def yaml_entry(text: str, keys: tuple[str, ...]) -> dict | None:
    found = None
    for entry in mapping_entries(text):
        if entry["path"] == keys:
            found = entry
    return found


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


def duplicate_keys(text: str) -> list[dict]:
    seen: dict[tuple[str, ...], int] = {}
    duplicates: list[dict] = []
    for entry in mapping_entries(text):
        path = entry["path"]
        if path in seen:
            duplicates.append({"path": path, "line": entry["line"], "first": seen[path]})
        else:
            seen[path] = entry["line"]
    return duplicates


def engine_key(name: str) -> str:
    value = name.strip().lower()
    for key in ENGINE_KEYS:
        if value.startswith(key):
            return key
    return ""


def engine_matches(row_name: str, name: str) -> bool:
    row = row_name.strip().lower()
    want = name.strip().lower()
    return bool(want) and (row == want or (row == "unreal" and want.startswith("unreal")))


def engine_rows(root: Path, engine: str) -> list[dict]:
    """Every row of .claude/engines/engines.tsv for the engine, with its line."""
    path = root / ".claude/engines/engines.tsv"
    if not engine or not path.is_file():
        return []
    lines = read_text(path).splitlines()
    if not lines:
        return []
    header = [cell.strip() for cell in lines[0].split("\t")]
    rows: list[dict] = []
    for number, line in enumerate(lines[1:], 2):
        if not line.strip() or line.startswith("#"):
            continue
        row = dict(zip(header, line.split("\t"), strict=False))
        row["_line"] = number
        if engine_matches(row.get("engine", ""), engine):
            rows.append(row)
    return rows


def folder_names(parent: Path) -> list[str]:
    try:
        return sorted(entry.name for entry in parent.iterdir() if entry.is_dir())
    except OSError:
        return []


def validate_root(base: Path, value: str, key: str, deny: set[str]) -> tuple[str, str]:
    """A usable repo-relative folder, or '' and the reason it is invalid.

    Mirrors _yh_code_root_check in .claude/hooks/yaml-helper.sh: a placeholder
    is unset, and a value that cannot be used is invalid rather than silently
    replaced by the engine's folder.
    """
    value = value.replace("\r", "")
    if value in ("", "~", "null", "Null", "NULL") or value.startswith("["):
        return "", ""
    if "\\" in value:
        return "", f"{key}: use / not \\\\ in '{value}'"
    if value.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", value):
        return "", f"{key}: absolute path '{value}'"
    while True:
        if value.endswith("/"):
            value = value[:-1]
        elif value.startswith("./"):
            value = value[2:]
        else:
            break
    if not value:
        value = "."
    if value == ".":
        return ".", ""
    segments = value.split("/")
    if ".." in segments:
        return "", f"{key}: '..' not allowed in '{value}'"
    if any(segment in ("", ".") for segment in segments):
        return "", f"{key}: '{value}' is not a plain folder path"
    if segments[0].lower() in deny:
        return "", f"{key}: framework folder '{segments[0]}'"
    parent = base
    resolved: list[str] = []
    for segment in segments:
        names = folder_names(parent)
        if segment not in names:
            shown = "/".join([*resolved, segment])
            actual = next((name for name in names if name.lower() == segment.lower()), "")
            if actual:
                spelled = "/".join([*resolved, actual])
                return "", f"{key}: spelled '{spelled}' on disk, not '{shown}'"
            return "", f"{key}: no folder '{shown}'"
        resolved.append(segment)
        parent = parent / segment
    return "/".join(resolved), ""


def cells(line: str) -> list[str]:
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


def table_row(lines: list[str], label: str) -> tuple[str, int]:
    """The value cell of the `| **label** | value |` row and its line, or ('', 0)."""
    for number, line in enumerate(lines, 1):
        row = cells(line)
        if len(row) < 2:
            continue
        key = re.sub(r"[*_`]", "", row[0]).strip().lower()
        if key == label.lower():
            return "|".join(row[1:]).strip(), number
    return "", 0


def risk_of(value: str) -> str:
    text = (value or "").upper()
    for level in ("HIGH", "MEDIUM", "LOW"):
        if level in text:
            return level
    return "NOT ASSESSED"


def timeline_rows(lines: list[str]) -> list[dict]:
    """Version/risk rows of every table whose header names a version and a risk."""
    rows: list[dict] = []
    header: list[str] | None = None
    for number, line in enumerate(lines, 1):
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
        rows.append(
            {
                "version": row[version_index],
                "risk": risk_of(row[risk_index]),
                "line": number,
            }
        )
    return rows


def deprecated_rows(lines: list[str]) -> list[dict]:
    """Rows of deprecated-apis tables that carry a Since version, with the line."""
    rows: list[dict] = []
    header: list[str] | None = None
    for number, line in enumerate(lines, 1):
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
            rows.append({"old": old, "new": new, "since": row[since_index], "line": number})
    return rows


def version_numbers(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", value or ""))


def normalize_version(numbers: tuple[int, ...]) -> tuple[int, ...]:
    """Unity numbers one editor two ways: 6000.3 is marketed as 6.3."""
    if numbers and numbers[0] == 6000:
        return (6, *numbers[1:])
    return numbers


def compare_versions(left: str, right: str) -> int | None:
    """-1/0/1 on the common prefix; None when either side has no number."""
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


def version_series(value: str) -> str:
    match = re.search(r"\d+\.\d+", value or "")
    if not match:
        return ""
    return re.sub(r"^6000\.", "6.", match.group(0))


def versions_match(pin: str, reference: str) -> bool:
    """The pin agrees with the reference: it is named there, or same major.minor."""
    if not pin or not reference:
        return False
    if pin in reference:
        return True
    return bool(version_series(pin)) and version_series(pin) == version_series(reference)


def match_row(rows: list[dict], version: str) -> dict | None:
    want = normalize_version(version_numbers(version))
    best: dict | None = None
    best_common = 0
    for row in rows:
        got = normalize_version(version_numbers(row["version"]))
        common = min(len(want), len(got))
        if common > best_common and want[:common] == got[:common]:
            best, best_common = row, common
    return best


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


def agent_family(name: str) -> str:
    value = name.lower()
    if value.startswith("godot"):
        return "godot"
    if value.startswith("unity"):
        return "unity"
    if value.startswith("unreal") or value.startswith("ue-"):
        return "unreal"
    if value.startswith("web"):
        return "web"
    return ""


def engine_line(path: Path) -> tuple[int, str]:
    """The line number and value of the `Engine:` line in a markdown file."""
    for number, line in enumerate(read_text(path).splitlines(), 1):
        match = re.match(r"^\s*[-*]?\s*\*{0,2}Engine\*{0,2}\s*:\s*(.+)$", line, re.IGNORECASE)
        if match:
            return number, match.group(1).strip()
    return 0, ""


def build(root: Path) -> dict:
    config = root / "project.yaml"
    text = read_text(config) if config.is_file() else ""
    name = yaml_scalar(text, ("engine", "name"))
    version = yaml_scalar(text, ("engine", "version"))
    key = engine_key(name)
    checks: list[dict] = []

    # --- 1. project.yaml -----------------------------------------------------
    if not config.is_file():
        checks.append(finding("project-yaml", "error", "project.yaml is missing", fix="/setup-engine"))
    for field in ("name", "version"):
        entry = yaml_entry(text, ("engine", field))
        value = yaml_scalar(text, ("engine", field))
        where = f"project.yaml:{entry['line']}" if entry else "project.yaml"
        if value:
            checks.append(finding("engine-block", "pass", f"engine.{field}: {value}", where))
        else:
            checks.append(
                finding("engine-block", "error", f"engine.{field} is not set", where, "/setup-engine")
            )
    duplicates = duplicate_keys(text)
    if duplicates:
        for duplicate in duplicates:
            path = ".".join(duplicate["path"])
            checks.append(
                finding(
                    "duplicate-key",
                    "error",
                    f"duplicate key '{path}' (first at line {duplicate['first']})",
                    f"project.yaml:{duplicate['line']}",
                    "remove one of the two keys",
                )
            )
    else:
        checks.append(finding("duplicate-key", "pass", "no duplicate keys in project.yaml", "project.yaml"))

    # --- 2. engines.tsv ------------------------------------------------------
    table = root / ".claude/engines/engines.tsv"
    if not name:
        checks.append(
            finding("engines-tsv", "not-assessed", "no engine pinned: the table row was not checked", "/setup-engine")
        )
    elif not table.is_file():
        checks.append(
            finding(
                "engines-tsv",
                "error",
                ".claude/engines/engines.tsv is missing",
                fix="restore .claude/engines/engines.tsv from the template",
            )
        )
    else:
        rows = engine_rows(root, name)
        if not rows:
            checks.append(
                finding(
                    "engines-tsv",
                    "error",
                    f"no row for '{name}' in .claude/engines/engines.tsv",
                    ".claude/engines/engines.tsv",
                    "add the row or fix engine.name via /setup-engine",
                )
            )
        elif len(rows) > 1:
            lines = ", ".join(str(row["_line"]) for row in rows)
            checks.append(
                finding(
                    "engines-tsv",
                    "error",
                    f"{len(rows)} rows for '{name}' (lines {lines}): exactly one is expected",
                    ".claude/engines/engines.tsv",
                    "remove the extra rows",
                )
            )
        else:
            row = rows[0]
            where = f".claude/engines/engines.tsv:{row['_line']}"
            expected = EXPECTED_ROOTS.get(key)
            code = (row.get("code_root") or "").strip()
            test = (row.get("test_root") or "").strip()
            code = "" if code == "-" else code
            test = "" if test == "-" else test
            if expected and (code, test) != expected:
                checks.append(
                    finding(
                        "engines-tsv",
                        "error",
                        f"the {name} row has code_root={code or '-'}, test_root={test or '-'}; "
                        f"expected {expected[0]}, {expected[1]}",
                        where,
                        "fix the row (or engine.name, if the wrong engine is pinned)",
                    )
                )
            else:
                checks.append(
                    finding(
                        "engines-tsv",
                        "pass",
                        f"exactly one {name} row: code_root={code or '-'}, test_root={test or '-'}",
                        where,
                    )
                )
            for column, deny in (("code_root", CODE_ROOT_DENY), ("test_root", TEST_ROOT_DENY)):
                override = yaml_scalar(text, ("engine", column))
                if not override:
                    continue
                resolved, reason = validate_root(root, override, f"engine.{column}", deny)
                entry = yaml_entry(text, ("engine", column))
                override_where = f"project.yaml:{entry['line']}" if entry else "project.yaml"
                if reason:
                    checks.append(
                        finding("code-root", "error", reason, override_where, f"fix engine.{column} or remove it")
                    )
                else:
                    checks.append(
                        finding(
                            "code-root",
                            "info",
                            f"engine.{column}: {resolved} overrides the row's {row.get(column, '-')}",
                            override_where,
                        )
                    )

    # --- 3. VERSION.md ------------------------------------------------------
    reference = root / "docs/engine-reference" / key / "VERSION.md" if key else None
    reference_where = f"docs/engine-reference/{key}/VERSION.md" if key else "docs/engine-reference"
    lines: list[str] = []
    if not name:
        checks.append(
            finding("version-reference", "not-assessed", "no engine pinned: VERSION.md was not checked", "/setup-engine")
        )
    elif not key:
        checks.append(
            finding(
                "version-reference",
                "not-assessed",
                f"'{name}' is not one of Godot/Unity/Unreal/Web: no reference folder to check",
                reference_where,
            )
        )
    elif reference is None or not reference.is_file():
        checks.append(
            finding(
                "version-reference",
                "error",
                "VERSION.md is missing",
                reference_where,
                f"run /setup-engine (Section 7 creates {reference_where})",
            )
        )
    else:
        lines = read_text(reference).splitlines()
        pinned, pinned_line = table_row(lines, "Engine Version")
        pinned_where = f"{reference_where}:{pinned_line}" if pinned_line else reference_where
        if not pinned:
            checks.append(
                finding("version-reference", "error", "no Engine Version row", reference_where, "/setup-engine refresh")
            )
        elif versions_match(version, pinned):
            checks.append(finding("version-reference", "pass", f"Engine Version: {pinned}", pinned_where))
        else:
            checks.append(
                finding(
                    "version-reference",
                    "error",
                    f"Engine Version '{pinned}' does not match engine.version '{version or 'unset'}'",
                    pinned_where,
                    "fix VERSION.md or the pin via /project-settings",
                )
            )
        timeline = timeline_rows(lines)
        row = match_row(timeline, version) if version else None
        if row:
            checks.append(
                finding(
                    "risk-level",
                    "pass",
                    f"timeline row {row['version']}: {row['risk']}",
                    f"{reference_where}:{row['line']}",
                )
            )
        else:
            checks.append(
                finding(
                    "risk-level",
                    "error",
                    f"no timeline row for {version or 'the pin'}",
                    reference_where,
                    "add the row or run /setup-engine refresh",
                )
            )
        declared, declared_line = table_row(lines, "Risk Level")
        if declared or (row and row["risk"] != "NOT ASSESSED"):
            risk = declared or row["risk"]
            where = f"{reference_where}:{declared_line}" if declared_line else reference_where
            checks.append(finding("risk-level", "pass", f"risk level: {risk}", where))
        else:
            checks.append(
                finding(
                    "risk-level",
                    "error",
                    "no Risk Level row and no risk on the pin's timeline row",
                    reference_where,
                    "add a Risk Level (or run /setup-engine refresh)",
                )
            )

    # --- 4. deprecated-apis.md ----------------------------------------------
    deprecated = root / "docs/engine-reference" / key / "deprecated-apis.md" if key else None
    deprecated_where = f"docs/engine-reference/{key}/deprecated-apis.md" if key else "docs/engine-reference"
    if not name or not key:
        checks.append(
            finding(
                "deprecated-apis",
                "not-assessed",
                "no engine reference folder: deprecated-apis.md was not checked",
                "/setup-engine",
            )
        )
    elif deprecated is None or not deprecated.is_file():
        checks.append(
            finding(
                "deprecated-apis",
                "error",
                "deprecated-apis.md is missing",
                deprecated_where,
                f"run /setup-engine refresh to create {deprecated_where}",
            )
        )
    elif not version:
        checks.append(
            finding("deprecated-apis", "not-assessed", "no pin to compare against", deprecated_where, "/setup-engine")
        )
    else:
        entries = deprecated_rows(read_text(deprecated).splitlines())
        beyond = [
            entry
            for entry in entries
            if (compare_versions(entry["since"], version) or 0) > 0
        ]
        for entry in beyond:
            checks.append(
                finding(
                    "deprecated-apis",
                    "error",
                    f"Since {entry['since']} is past the pin {version}: {entry['old']}",
                    f"{deprecated_where}:{entry['line']}",
                    "remove or re-date the row, or upgrade the pin first",
                )
            )
        if not beyond:
            checks.append(
                finding(
                    "deprecated-apis",
                    "pass",
                    f"{len(entries)} versioned row(s), none past {version}",
                    deprecated_where,
                )
            )

    # --- 5. technical-preferences.md ----------------------------------------
    preferences = root / ".claude/docs/technical-preferences.md"
    if not preferences.is_file():
        checks.append(
            finding(
                "technical-preferences",
                "info",
                "technical-preferences.md is absent (legacy mirror not written)",
                ".claude/docs/technical-preferences.md",
            )
        )
    else:
        number, value = engine_line(preferences)
        where = f".claude/docs/technical-preferences.md:{number}" if number else ".claude/docs/technical-preferences.md"
        if not name or not version:
            checks.append(
                finding("technical-preferences", "not-assessed", "no pin to compare against", where, "/setup-engine")
            )
        elif not number or not value or PLACEHOLDER.search(value) or value.startswith("["):
            checks.append(
                finding(
                    "technical-preferences",
                    "info",
                    f"legacy Engine line is not configured: {value or '(no Engine line)'}",
                    where,
                )
            )
        else:
            legacy_name, legacy_version = parse_engine_line(value)
            problems = []
            if engine_key(legacy_name) != key:
                problems.append(f"names {legacy_name or 'no engine'}, project.yaml pins {name}")
            if legacy_version and version and compare_versions(legacy_version, version) != 0:
                problems.append(f"version {legacy_version}, project.yaml pins {version}")
            if problems:
                checks.append(
                    finding(
                        "technical-preferences",
                        "warning",
                        "legacy Engine line disagrees with project.yaml: " + "; ".join(problems),
                        where,
                        "run /setup-engine to dual-write, or fix the legacy line",
                    )
                )
            else:
                checks.append(
                    finding("technical-preferences", "pass", f"Engine: {value} agrees with project.yaml", where)
                )

    # --- 6. specialists -----------------------------------------------------
    roles = {
        "code": [yaml_scalar(text, ("specialists", "code"))],
        "shader": [yaml_scalar(text, ("specialists", "shader"))],
        "ui": [yaml_scalar(text, ("specialists", "ui"))],
        "additional": yaml_list(text, ("specialists", "additional")),
    }
    named_any = False
    for role, values in roles.items():
        for value in values:
            if not value:
                continue
            named_any = True
            path = root / ".claude/agents" / f"{value}.md"
            where = path.relative_to(root).as_posix()
            if not path.is_file():
                checks.append(
                    finding(
                        f"specialists.{role}",
                        "error",
                        f"no agent file for {value}",
                        where,
                        "author it or fix the specialists entry via /project-settings",
                    )
                )
                continue
            family = agent_family(value)
            if key and family and family != key:
                checks.append(
                    finding(
                        f"specialists.{role}",
                        "warning",
                        f"{value} is a {family} specialist but the project is pinned to {name}",
                        where,
                        "replace it with the matching engine specialist",
                    )
                )
            else:
                checks.append(finding(f"specialists.{role}", "pass", value, where))
    if not named_any:
        checks.append(
            finding("specialists", "info", "no engine specialists named in project.yaml", "project.yaml")
        )

    # --- 7. CLAUDE.md / AGENTS.md technology stack --------------------------
    for filename in ("CLAUDE.md", "AGENTS.md"):
        path = root / filename
        if not path.is_file():
            continue
        number, value = engine_line(path)
        where = f"{filename}:{number}" if number else filename
        if not number:
            checks.append(finding("technology-stack", "info", f"no Engine line in {filename}", filename))
            continue
        if PLACEHOLDER.search(value) or value.startswith("["):
            checks.append(
                finding("technology-stack", "info", f"Engine line is still a placeholder: {value}", where)
            )
            continue
        named = [engine for engine in ENGINE_KEYS if engine in value.lower()]
        if not key:
            checks.append(finding("technology-stack", "not-assessed", f"no pin; {filename} names {value}", where))
        elif key not in named:
            checks.append(
                finding(
                    "technology-stack",
                    "warning",
                    f"technology stack names {value or 'no engine'}, but the project is pinned to {name}",
                    where,
                    "update the technology stack to the pinned engine",
                )
            )
        elif len(named) > 1:
            checks.append(
                finding(
                    "technology-stack",
                    "warning",
                    f"technology stack names several engines ({', '.join(named)}); the pin is {name}",
                    where,
                )
            )
        else:
            checks.append(finding("technology-stack", "pass", f"Engine: {value}", where))

    summary = {
        severity: sum(1 for check in checks if check["severity"] == severity)
        for severity in SEVERITIES
    }
    return {
        "engine": {"name": name, "version": version, "key": key},
        "summary": summary,
        "checks": checks,
    }


def render_text(data: dict) -> str:
    engine = data["engine"]
    header = f"{engine['name']} {engine['version']}".strip() or "(no engine pinned)"
    lines = [f"engine-config-check: {header}", ""]
    for check in data["checks"]:
        suffix = f" [{check['where']}]" if check["where"] else ""
        lines.append(f"{LABELS[check['severity']]:<12} {check['check']}: {check['message']}{suffix}")
        if check["fix"]:
            lines.append(f"{'':<12} FIX: {check['fix']}")
    summary = data["summary"]
    lines.append("")
    lines.append(
        "Summary: " + " · ".join(f"{summary[key]} {key.replace('-', ' ')}" for key in SUMMARY_KEYS)
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the engine configuration files agree.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"--root is not a directory: {root}")

    data = build(root)
    print(json.dumps(data, indent=2) if args.json else render_text(data))
    return 1 if args.strict and data["summary"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
