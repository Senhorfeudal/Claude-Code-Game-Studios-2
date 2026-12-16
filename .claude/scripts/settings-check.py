#!/usr/bin/env python3
"""Consistency checker for project.yaml and project.local.yaml.

Reads both files the way resolution does and reports, as rows with file:line:

  ERROR    unknown key (not in effects-map's schema, the documented defaults,
           the enum table from yaml-helper.sh beside this script, or a known
           open map such as commands.*)
  ERROR    wrong type or value outside the key's enum
  ERROR    one of the six knobs modes.rigor fronts seeded in project.yaml
  ERROR    duplicate key in one file (the last value silently wins)
  WARNING  a project.local.yaml key outside the local whitelist: ignored by
           resolution (schema_version and framework.* are file metadata,
           exempt as config-resolution.md documents)
  INFO     a local value shadowing the project.yaml one (never an error)

Usage:
    python3 .claude/scripts/settings-check.py
    python3 .claude/scripts/settings-check.py --json
    python3 .claude/scripts/settings-check.py --root . --strict

Exit codes: 0 checked (errors or not, unless --strict); 1 with --strict when
any ERROR row exists; 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Keys project.local.yaml may carry. Mirrors _yaml_helper_locally_overridable
# (yaml-helper.sh) and /project-settings --local's write whitelist.
LOCAL_READ_SCOPE = frozenset(
    {
        "modes.review_mode",
        "modes.automation",
        "modes.automation_always_ask",
        "team.size",
        "testing.strict.logic",
        "testing.strict.integration",
        "testing.strict.visual",
        "testing.strict.ui",
        "testing.strict.config",
        "performance.enforce",
        "features.session_state",
        "features.token_budget_warn_at",
        "features.read_guard",
        "features.read_guard_kb",
        "updates.check",
    }
)

# The six knobs modes.rigor fronts; project.yaml must never seed them.
FRONTED_KEYS = (
    "modes.review_mode",
    "modes.workflow",
    "docs.density",
    "qa.level",
    "modes.story_granularity",
    "team.size",
)

# Documented terminal defaults (config-resolution.md "Defaults"). Keep in step
# with settings-show.py and settings-set.py.
DEFAULTS = {
    "modes.automation": "collaborative",
    "modes.rigor": "minimal",
    "modes.automation_always_ask": "scope_changes, file_deletions, schema_changes",
    "performance.enforce": "warn",
    "project.stage": "Concept",
    "project.kind": "game",
    "strict_gate_checks": "true",
    "accessibility.target": "none",
    "cadence.sprint_length": "2w",
    "cadence.milestone_length": "8w",
    "features.session_state": "on",
    "features.token_budget_warn_at": "0.7",
    "features.read_guard": "on",
    "features.read_guard_kb": "40",
    "updates.check": "true",
}

# Type rules for keys the enum table does not constrain.
INTEGER_KEYS = frozenset(
    {
        "performance.target_framerate",
        "performance.draw_call_limit",
        "performance.memory_ceiling_mb",
        "features.read_guard_kb",
        "qa.coverage_minimum",
    }
)
NUMBER_KEYS = frozenset({"performance.frame_budget_ms", "features.token_budget_warn_at"})
RANGES = {"qa.coverage_minimum": (0, 100), "features.token_budget_warn_at": (0, 1)}
NULLABLE_KEYS = frozenset(
    {
        "qa.coverage_minimum",
        "performance.target_framerate",
        "performance.frame_budget_ms",
        "performance.draw_call_limit",
        "performance.memory_ceiling_mb",
    }
)
BOOLEAN_KEYS = frozenset({"platform.multiplayer", "strict_gate_checks"})
AUTOMATION_CATEGORIES = (
    "scope_changes",
    "file_deletions",
    "schema_changes",
    "architecture_decisions",
    "version_bumps",
    "external_calls",
)
LIST_KEYS = {"modes.automation_always_ask": AUTOMATION_CATEGORIES}

# Fallbacks so stage and engine are checked even without yaml-helper.sh.
STAGES = (
    "Concept",
    "Systems Design",
    "Technical Setup",
    "Pre-Production",
    "Production",
    "Polish",
    "Release",
)
ENGINES = ("Godot", "Unity", "Unreal", "Web")

# Maps whose child names are project-chosen rather than schema keys.
OPEN_PREFIXES = ("commands", "workflow_overrides.system_overrides", "specialists")

PINNED_MESSAGE = (
    "must not be seeded in project.yaml: the six knobs modes.rigor fronts "
    "(modes.review_mode, modes.workflow, docs.density, qa.level, "
    "modes.story_granularity, team.size) must stay absent, because seeding one "
    "pins that value and shadows the rigor expansion, so the rigor /start "
    "infers and saves would stop changing anything. Set modes.rigor instead."
)

LEVEL_ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}
FILE_ORDER = {"project.yaml": 0, "project.local.yaml": 1}


def read_text(path: Path, encoding: str = "utf-8") -> str:
    """Read without newline translation, so every line keeps its LF/CRLF."""
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        return handle.read()


def load_enums() -> dict[str, list[str]]:
    """The `_yaml_helper_enums` table from the yaml-helper.sh beside this script."""
    helper = Path(__file__).resolve().parents[1] / "hooks" / "yaml-helper.sh"
    if not helper.is_file():
        return {}
    enums: dict[str, list[str]] = {}
    inside = False
    for line in read_text(helper).splitlines():
        if not inside:
            if line.strip() == '_yaml_helper_enums="\\':
                inside = True
            continue
        last = line.endswith('"')
        if last:
            line = line[:-1]
        key, separator, values = line.partition("::")
        if separator and key.strip():
            enums[key.strip()] = values.split("|")
        if last:
            break
    return enums


def clean_value(value: str) -> str:
    """The value the shared YAML readers would see on one `key: value` line."""
    if not value or value.startswith("#"):
        return ""
    quote = value[0]
    if quote in "\"'":
        end = value.find(quote, 1)
        return value[1:end] if end > 0 else value[1:]
    cut = value.find(" #")
    if cut >= 0:
        value = value[:cut]
    return value.rstrip()


def parse_yaml(path: Path) -> dict[str, dict]:
    """`dotted path -> {value, line, lines}` for one file; last value wins.

    The same tolerant rules as the other settings scripts: leading spaces
    indent, tab-led lines are skipped, blank/comment lines are skipped, a block
    scalar's text is never a key. `lines` keeps every occurrence so a duplicate
    can be reported with all of its line numbers.
    """
    found: dict[str, dict] = {}
    if not path.is_file():
        return found
    stack: list[tuple[int, str]] = []
    block_indent: int | None = None
    for number, raw in enumerate(read_text(path, "utf-8-sig").splitlines(keepends=True), 1):
        body = raw.rstrip("\r\n")
        stripped = body.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(body) - len(stripped)
        if stripped.startswith("\t"):
            continue
        if block_indent is not None:
            if indent > block_indent:
                continue
            block_indent = None
        if stripped[0] in ":-":
            continue
        key_part, separator, rest = stripped.partition(":")
        if not separator:
            continue
        key = key_part.strip()
        if not key:
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join([name for _, name in stack] + [key])
        value = clean_value(rest.strip())
        entry = found.setdefault(full, {"value": "", "line": number, "lines": []})
        entry["value"] = value
        entry["line"] = number
        entry["lines"].append(number)
        if value == "":
            stack.append((indent, key))
        elif re.fullmatch(r"[|>][-+0-9]*", value):
            block_indent = indent
    return found


def documented_keys() -> set[str]:
    """Keys effects-map.md documents: its `## ` headings and complete example."""
    path = Path(__file__).resolve().parents[1] / "docs" / "effects-map.md"
    if not path.is_file():
        return set()
    lines = read_text(path).splitlines()
    known: set[str] = set()
    for line in lines:
        if line.startswith("## "):
            for part in line[3:].strip().split(" and "):
                part = part.strip()
                if re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", part):
                    known.add(part)

    in_section = False
    in_block = False
    stack: list[tuple[int, str]] = []
    for line in lines:
        if line.startswith("## "):
            in_section = line.startswith("## Complete example")
            in_block = False
            continue
        if not in_section:
            continue
        if not in_block:
            if line.strip().startswith("```"):
                in_block = True
            continue
        if line.strip().startswith("```"):
            break
        body = line.rstrip()
        stripped = body.lstrip(" ")
        if not stripped or stripped.startswith(("#", "-")):
            continue
        if ":" not in stripped:
            continue
        key = stripped.split(":", 1)[0].strip()
        indent = len(body) - len(stripped)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join([name for _, name in stack] + [key])
        known.add(full)
        value = stripped.split(":", 1)[1].strip()
        if value == "" or value.startswith("#"):
            stack.append((indent, key))
    return known


def known_keys(enums: dict[str, list[str]]) -> set[str]:
    """The documented schema: effects-map, defaults, enums, whitelist, types."""
    known = documented_keys() | set(DEFAULTS) | set(enums) | set(LOCAL_READ_SCOPE)
    known |= set(INTEGER_KEYS) | set(NUMBER_KEYS) | set(RANGES) | set(LIST_KEYS)
    known |= set(BOOLEAN_KEYS)
    return known


def is_known(key: str, known: set[str]) -> bool:
    if key in known:
        return True
    return any(key == prefix or key.startswith(prefix + ".") for prefix in OPEN_PREFIXES)


def value_problem(key: str, value: str, enums: dict[str, list[str]]) -> str | None:
    """The first type or enum violation for `key`, or None when it is valid."""
    if key in NULLABLE_KEYS and value in ("null", "~"):
        return None
    if key in INTEGER_KEYS and not re.fullmatch(r"\d+", value):
        return f"takes a whole number, not '{value}'."
    if key in NUMBER_KEYS and not re.fullmatch(r"\d+(\.\d+)?", value):
        return f"takes a number, not '{value}'."
    if key in RANGES:
        low, high = RANGES[key]
        try:
            number = float(value)
        except ValueError:
            return f"takes a number between {low} and {high}, not '{value}'."
        if not low <= number <= high:
            return f"must be between {low} and {high}, not {value}."
    if key in BOOLEAN_KEYS and value not in ("true", "false"):
        return f"takes true or false, not '{value}'."
    if key in LIST_KEYS:
        if value == "":
            return None  # a YAML list under the key is a valid shape
        allowed = LIST_KEYS[key]
        text = value.strip()
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        items = [item.strip().strip("\"'") for item in text.split(",") if item.strip()]
        if not items:
            return f"takes a list; allowed: {', '.join(allowed)}."
        bad = [item for item in items if item not in allowed]
        if bad:
            return f"has unknown entries: {', '.join(bad)}. Allowed: {', '.join(allowed)}."
    if key == "testing.strict" and value != "" and value not in ("true", "false"):
        return f"takes true or false, not '{value}'."
    allowed = enums.get(key)
    if allowed is not None and value not in allowed:
        return f"invalid value '{value}' (expected: {'|'.join(allowed)})"
    return None


def is_parent(key: str, entries: dict[str, dict]) -> bool:
    """True when another key is nested under `key` (it is a block, not a setting)."""
    return any(other.startswith(key + ".") for other in entries)


def row(level: str, file: str, line: int, key: str, message: str) -> dict:
    return {"level": level, "file": file, "line": line, "key": key, "message": message}


def check(root: Path) -> list[dict]:
    """Every finding for the pair of files under `root`, unsorted."""
    rows: list[dict] = []
    project_path = root / "project.yaml"
    local_path = root / "project.local.yaml"
    if not project_path.is_file():
        rows.append(row("ERROR", "project.yaml", 0, "-", "project.yaml is missing (run /start)"))
    project = parse_yaml(project_path)
    local = parse_yaml(local_path)
    enums = load_enums()
    enums.setdefault("project.stage", list(STAGES))
    enums.setdefault("engine.name", list(ENGINES))
    known = known_keys(enums)

    for name, entries in (("project.yaml", project), ("project.local.yaml", local)):
        for key, entry in entries.items():
            if not is_known(key, known):
                rows.append(
                    row(
                        "ERROR",
                        name,
                        entry["line"],
                        key,
                        "unknown key: not in effects-map's schema, the documented "
                        "defaults or the enum table",
                    )
                )
            if len(entry["lines"]) > 1:
                lines = ", ".join(str(number) for number in entry["lines"])
                rows.append(
                    row(
                        "ERROR",
                        name,
                        entry["line"],
                        key,
                        f"duplicate key (lines {lines}): the last value silently wins",
                    )
                )
            problem = value_problem(key, entry["value"], enums)
            if problem:
                rows.append(row("ERROR", name, entry["line"], key, problem))

    for key in FRONTED_KEYS:
        entry = project.get(key)
        if entry:
            rows.append(row("ERROR", "project.yaml", entry["line"], key, PINNED_MESSAGE))

    for key, entry in local.items():
        if key in LOCAL_READ_SCOPE or key == "schema_version" or key.startswith("framework."):
            continue
        if entry["value"] == "" and is_parent(key, local):
            continue
        rows.append(
            row(
                "WARNING",
                "project.local.yaml",
                entry["line"],
                key,
                "ignored by resolution: not on the local whitelist "
                "(move it to project.yaml or delete it)",
            )
        )

    for key, entry in local.items():
        base = project.get(key)
        if key not in LOCAL_READ_SCOPE or base is None:
            continue
        if entry["value"] == "" and is_parent(key, local):
            continue
        if base["value"] and base["value"] != entry["value"]:
            rows.append(
                row(
                    "INFO",
                    "project.local.yaml",
                    entry["line"],
                    key,
                    f'local value "{entry["value"]}" shadows "{base["value"]}" '
                    f"(project.yaml:{base['line']})",
                )
            )
    return rows


def sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(
        rows,
        key=lambda item: (
            FILE_ORDER.get(item["file"], 9),
            item["line"],
            LEVEL_ORDER.get(item["level"], 9),
            item["key"],
        ),
    )


def counts_of(rows: list[dict]) -> dict[str, int]:
    return {level: sum(1 for item in rows if item["level"] == level) for level in LEVEL_ORDER}


def print_rows(rows: list[dict]) -> None:
    if rows:
        where_width = max(len(f"{item['file']}:{item['line']}") for item in rows)
        key_width = max(len(item["key"]) for item in rows)
        for item in rows:
            where = f"{item['file']}:{item['line']}"
            print(
                f"{where:<{where_width}}  {item['level']:<7}  "
                f"{item['key']:<{key_width}}  {item['message']}".rstrip()
            )
    counts = counts_of(rows)
    if not rows:
        print("settings-check: clean")
    else:
        print(
            f"settings-check: {counts['ERROR']} error(s), "
            f"{counts['WARNING']} warning(s), {counts['INFO']} info(s)"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check project.yaml and project.local.yaml against the documented schema."
    )
    parser.add_argument("--root", default=".", help="the project directory (default: .)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--strict", action="store_true", help="exit 1 when an ERROR is found")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"cannot read root {args.root}")
    rows = sort_rows(check(root))
    counts = counts_of(rows)
    if args.json:
        data = {"root": str(root), "rows": rows, "summary": counts}
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print_rows(rows)
    return 1 if args.strict and counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
