#!/usr/bin/env python3
"""Read-only settings explorer with the full precedence chain.

Resolves one key, or every known key, the way .claude/docs/config-resolution.md
documents it: project.local.yaml (whitelisted keys) -> project.yaml -> legacy
plain-text mirror -> modes.rigor expansion -> documented default. Each row
carries the winning value and its file:line, every shadowed candidate with the
value it would supply, and the documented default. --all groups keys by
top-level section; --json prints the same data as JSON.

Usage:
    python3 .claude/scripts/settings-show.py --key modes.review_mode
    python3 .claude/scripts/settings-show.py --all
    python3 .claude/scripts/settings-show.py --all --root . --json

YAML is read tolerantly -- flat `key: value` lines, nested blocks, quoted
values, ` #` comments, CRLF and a UTF-8 BOM -- so PyYAML is not required. The
script only reads files; it never writes one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Keys project.local.yaml is consulted for during resolution. It MUST equal the
# /project-settings --local whitelist in yaml-helper.sh (config-resolution.md:
# "Read scope == write whitelist").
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

# Plain-text legacy mirrors, read below every YAML source and above rigor.
LEGACY_FILES = {
    "modes.review_mode": "production/review-mode.txt",
    "project.stage": "production/stage.txt",
}

# The modes.rigor expansion (yaml-helper.sh _yaml_helper_rigor_expansion).
RIGOR_EXPANSION = {
    "minimal": {
        "modes.workflow": "minimal",
        "docs.density": "terse",
        "qa.level": "minimal",
        "modes.story_granularity": "coarse",
        "modes.review_mode": "solo",
        "team.size": "individual",
    },
    "standard": {
        "modes.workflow": "standard",
        "docs.density": "balanced",
        "qa.level": "standard",
        "modes.story_granularity": "balanced",
        "modes.review_mode": "lean",
        "team.size": "individual",
    },
    "full": {
        "modes.workflow": "full",
        "docs.density": "thorough",
        "qa.level": "full",
        "modes.story_granularity": "fine",
        "modes.review_mode": "full",
        "team.size": "studio",
    },
}

# The six knobs rigor fronts. They have no terminal default on purpose, so
# --all must still list them to show the derived value.
FRONTED_KEYS = (
    "modes.workflow",
    "docs.density",
    "qa.level",
    "modes.story_granularity",
    "modes.review_mode",
    "team.size",
)

# Documented terminal defaults (config-resolution.md "Defaults" and the
# effects-map.md sections it points at). A key absent here has none: the six
# fronted knobs, testing.strict.*, qa.coverage_minimum and the unset-by-design
# values (performance budgets, platform.cert_tier, project.goal).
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


def load_enums() -> dict[str, set[str]]:
    """The `_yaml_helper_enums` table from the yaml-helper.sh beside this script.

    Resolution drops an enum-invalid value and continues, so the explorer does
    the same. Without the helper every value is accepted.
    """
    helper = Path(__file__).resolve().parents[1] / "hooks" / "yaml-helper.sh"
    if not helper.is_file():
        return {}
    enums: dict[str, set[str]] = {}
    inside = False
    for line in helper.read_text(encoding="utf-8", errors="replace").splitlines():
        if not inside:
            if line.strip() == '_yaml_helper_enums="\\':
                inside = True
            continue
        last = line.endswith('"')
        if last:
            line = line[:-1]
        key, sep, values = line.partition("::")
        if sep and key.strip():
            enums[key.strip()] = set(values.split("|"))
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


def parse_yaml(path: Path) -> dict[str, tuple[str, int]]:
    """Read leaf `dotted path -> (value, line)` pairs from a YAML file.

    Tolerant by design: indentation is leading spaces, tab-led lines are
    skipped, blank and comment lines are skipped, a repeated key takes its last
    value, and a block scalar's text is never read as keys. A missing file
    reads as no keys.
    """
    leaves: dict[str, tuple[str, int]] = {}
    if not path.is_file():
        return leaves
    stack: list[tuple[int, str]] = []
    block_indent: int | None = None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip("\r")
        stripped = line.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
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
        value = clean_value(rest.strip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join([name for _, name in stack] + [key])
        if value == "":
            stack.append((indent, key))
            continue
        if re.fullmatch(r"[|>][-+0-9]*", value):
            block_indent = indent
            continue
        leaves[full] = (value, number)
    return leaves


def first_legacy_value(path: Path) -> tuple[str, int]:
    """The first non-blank line of a legacy mirror, stripped, with its line."""
    for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        value = raw.strip()
        if value:
            return value, number
    return "", 0


def rigor_level(project: dict[str, tuple[str, int]]) -> str:
    """The rigor level resolution uses: project.yaml (enum-checked) then default."""
    level = project.get("modes.rigor", ("", 0))[0]
    return level if level in RIGOR_EXPANSION else DEFAULTS["modes.rigor"]


def candidates(key: str, root: Path, enums: dict[str, set[str]]) -> list[dict]:
    """Every source that could supply `key`, in precedence order.

    `accepted` is false for an enum-invalid value: resolution rejects it and
    keeps going, and so does this list.
    """
    project = parse_yaml(root / "project.yaml")
    local = parse_yaml(root / "project.local.yaml")
    level = rigor_level(project)
    found: list[dict] = []

    def add(source: str, value: str, location: str) -> None:
        allowed = enums.get(key)
        accepted = allowed is None or value in allowed
        found.append(
            {"source": source, "location": location, "value": value, "accepted": accepted}
        )

    if key in LOCAL_READ_SCOPE and key in local:
        value, line = local[key]
        add("project.local.yaml", value, f"project.local.yaml:{line}")
    if key in project:
        value, line = project[key]
        add("project.yaml", value, f"project.yaml:{line}")
    legacy = LEGACY_FILES.get(key)
    if legacy:
        legacy_path = root / legacy
        if legacy_path.is_file():
            value, line = first_legacy_value(legacy_path)
            if value:
                add(legacy, value, f"{legacy}:{line}")
    if key in RIGOR_EXPANSION[level]:
        add(f"rigor:{level}", RIGOR_EXPANSION[level][key], f"rigor:{level}")
    if key in DEFAULTS:
        add("default", DEFAULTS[key], "default")
    return found


def resolve(key: str, root: Path, enums: dict[str, set[str]]) -> dict:
    """One key with its winner, every shadowed candidate and its default."""
    chain = candidates(key, root, enums)
    winner = next((item for item in chain if item["accepted"]), None)
    return {
        "key": key,
        "value": winner["value"] if winner else None,
        "source": winner["source"] if winner else "unset",
        "location": winner["location"] if winner else "unset",
        "default": DEFAULTS.get(key),
        "shadowed": [item for item in chain if item is not winner],
    }


def all_keys(root: Path) -> list[str]:
    """Keys of both YAML files, then the defaults and fronted knobs they miss."""
    keys = list(parse_yaml(root / "project.yaml"))
    for key in parse_yaml(root / "project.local.yaml"):
        if key not in keys:
            keys.append(key)
    for key in (*DEFAULTS, *FRONTED_KEYS):
        if key not in keys:
            keys.append(key)
    return keys


def section_of(key: str) -> str:
    return key.split(".", 1)[0] if "." in key else "(top-level)"


def group_settings(settings: list[dict]) -> dict[str, list[dict]]:
    """Group settings by top-level section, first-seen order preserved."""
    sections: dict[str, list[dict]] = {}
    for setting in settings:
        sections.setdefault(section_of(setting["key"]), []).append(setting)
    return sections


def table_row(setting: dict) -> list[str]:
    shadowed = (
        "; ".join(
            f"{item['location']}={item['value']}" + ("" if item["accepted"] else " (invalid)")
            for item in setting["shadowed"]
        )
        or "-"
    )
    return [
        setting["key"],
        setting["value"] if setting["value"] is not None else "(not set)",
        setting["location"],
        shadowed,
        setting["default"] if setting["default"] is not None else "-",
    ]


def print_table(rows: list[list[str]]) -> None:
    header = ["Key", "Value", "Source file:line", "Shadowed values", "Default"]
    widths = [len(cell) for cell in header]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    for row in [header, *rows]:
        print("  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip())


def print_all(settings: list[dict]) -> None:
    for index, (section, items) in enumerate(group_settings(settings).items()):
        if index:
            print()
        print(f"{section}:")
        for setting in items:
            path = setting["key"]
            if section != "(top-level)":
                path = path[len(section) + 1 :]
            value = setting["value"] if setting["value"] is not None else "(not set)"
            line = f"  {path}: {value}  * {setting['location']}"
            shadowed = [item for item in setting["shadowed"] if item["accepted"]]
            if setting["source"] == "project.local.yaml" and shadowed:
                line += f"  (shadows {shadowed[0]['location']}={shadowed[0]['value']})"
            rejected = [item for item in setting["shadowed"] if not item["accepted"]]
            if rejected:
                line += "  (invalid: " + ", ".join(
                    f"{item['location']}={item['value']}" for item in rejected
                ) + ")"
            print(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Show project settings with their precedence chain (read-only)."
    )
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--key", metavar="NAME", help="a dotted setting path, e.g. modes.review_mode")
    choice.add_argument("--all", action="store_true", help="every key in both YAML files plus the defaults")
    parser.add_argument("--root", default=".", help="the project directory (default: .)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"cannot read root {args.root}")
    enums = load_enums()

    if args.all:
        settings = [resolve(key, root, enums) for key in all_keys(root)]
        if args.json:
            data = {"root": str(root), "sections": group_settings(settings)}
            print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print_all(settings)
        return 0

    setting = resolve(args.key, root, enums)
    if args.json:
        print(json.dumps({"root": str(root), **setting}, indent=2, ensure_ascii=False))
    else:
        print_table([table_row(setting)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
