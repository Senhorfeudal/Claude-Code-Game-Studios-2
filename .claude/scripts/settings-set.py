#!/usr/bin/env python3
"""Guarded settings writer for project.yaml and project.local.yaml.

Validates a setting before writing it, previews the change as a unified diff,
and writes only with --yes. The write is line-based: comments, key order and
each line's own LF/CRLF ending are kept, and an unchanged value is never
written.

Usage:
    python3 .claude/scripts/settings-set.py --key modes.automation --value guided
    python3 .claude/scripts/settings-set.py --key modes.automation --value guided --yes
    python3 .claude/scripts/settings-set.py --local --key team.size --value studio --yes
    python3 .claude/scripts/settings-set.py --key qa.coverage_minimum --value 80 --json

Validation, before anything is written:
  - the key is known: it is in project.yaml or project.local.yaml, or it is a
    documented default, a locally overridable key, or an enum key from
    yaml-helper.sh beside this script
  - the value matches the key's type and enum (yaml-helper.sh is the enum table)
  - the six knobs modes.rigor fronts are refused in project.yaml: seeding one
    pins it and shadows the rigor expansion (project.yaml's own note)
  - --local is refused for a key outside the local whitelist

Exit codes: 0 preview, write or unchanged; 1 cannot read or write; 2 usage;
3 invalid value; 4 --local on a non-overridable key; 5 a layout this script will
not edit; 6 project.yaml is missing; 7 the value read back is not the new one;
8 a pinned knob refused in project.yaml.
"""

from __future__ import annotations

import argparse
import difflib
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

# The six knobs modes.rigor fronts. project.yaml's note says they must stay
# absent there: seeding one pins it and shadows the rigor expansion.
FRONTED_KEYS = (
    "modes.review_mode",
    "modes.workflow",
    "docs.density",
    "qa.level",
    "modes.story_granularity",
    "team.size",
)

# Documented terminal defaults (config-resolution.md "Defaults"). Keep in step
# with settings-show.py's DEFAULTS.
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

# Type rules for keys whose values are not plain strings. Enums come from
# yaml-helper.sh; these cover the numeric and list shapes it does not express.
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
AUTOMATION_CATEGORIES = (
    "scope_changes",
    "file_deletions",
    "schema_changes",
    "architecture_decisions",
    "version_bumps",
    "external_calls",
)
LIST_KEYS = {"modes.automation_always_ask": AUTOMATION_CATEGORIES}

LOCAL_HEADER = "# project.local.yaml — per-developer overrides (gitignored)"


class Refusal(Exception):
    """A check that stops the write; carries its documented exit code."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def load_enums() -> dict[str, list[str]]:
    """The `_yaml_helper_enums` table from the yaml-helper.sh beside this script.

    The helper is the one copy of the allowed values; without it no key is
    enum-constrained. Order is kept so an error can print the allowed list as
    documented.
    """
    helper = Path(__file__).resolve().parents[1] / "hooks" / "yaml-helper.sh"
    if not helper.is_file():
        return {}
    enums: dict[str, list[str]] = {}
    inside = False
    for line in helper.read_text(encoding="utf-8", errors="replace").splitlines():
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


def read_text(path: Path, encoding: str = "utf-8") -> str:
    """Read without newline translation, so every line keeps its LF/CRLF."""
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        return handle.read()


def scan(text: str) -> tuple[list[dict], dict[str, list[int]]]:
    """Line records plus `dotted path -> line numbers` for a YAML text.

    Same reading rules as settings-show.py: leading spaces indent, tab-led
    lines are skipped, blank/comment lines are skipped, a block scalar's text
    is never a key, and a repeated key keeps every line (the last one wins for
    readers). Each record keeps its body and its own line ending.
    """
    records: list[dict] = []
    keys_at: dict[str, list[int]] = {}
    stack: list[tuple[int, str]] = []
    block_indent: int | None = None
    for number, raw in enumerate(text.splitlines(keepends=True), 1):
        body = raw.rstrip("\r\n")
        ending = raw[len(body) :]
        stripped = body.lstrip(" ")
        record = {
            "index": number,
            "body": body,
            "ending": ending,
            "kind": "other",
            "indent": 0,
            "key": None,
            "path": None,
            "value": None,
            "colon": None,
        }
        records.append(record)
        if not stripped or stripped.startswith("#"):
            record["kind"] = "blank" if not stripped else "comment"
            continue
        indent = len(body) - len(stripped)
        record["indent"] = indent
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
        record.update(
            kind="key", key=key, path=full, value=value, colon=indent + len(key_part)
        )
        keys_at.setdefault(full, []).append(number)
        if value == "":
            stack.append((indent, key))
        elif re.fullmatch(r"[|>][-+0-9]*", value):
            block_indent = indent
    return records, keys_at


def detect_eol(text: str) -> str:
    """The first line ending in the file; LF when it has none."""
    match = re.search(r"\r\n|\n|\r", text)
    return match.group(0) if match else "\n"


def block_end(records: list[dict], index: int) -> int:
    """Index of the last content line inside the block opened at records[index]."""
    parent = records[index]
    last = index
    for position in range(index + 1, len(records)):
        record = records[position]
        if record["kind"] in ("key", "other") and record["indent"] <= parent["indent"]:
            break
        if record["kind"] in ("key", "other"):
            last = position
    return last


def replace_line(record: dict, value: str) -> str:
    """Rewrite one `key: value` line, keeping indentation, quoting and comment."""
    body = record["body"]
    colon = record["colon"]
    prefix = body[: colon + 1]
    after = body[colon + 1 :]
    lead_match = re.match(r"[ \t]*", after)
    lead = lead_match.group(0) if lead_match else ""
    if not lead:
        lead = " "
    rest = after.lstrip(" \t")
    if rest == "":
        tail = ""
    elif rest.startswith("#"):
        tail = " " + rest
    elif rest[0] in "\"'":
        quote = rest[0]
        end = rest.find(quote, 1)
        tail = rest[end + 1 :] if end >= 0 else ""
        other = "'" if quote == '"' else '"'
        if quote not in value:
            value = quote + value + quote
        elif other not in value:
            value = other + value + other
    else:
        cut = rest.find(" #")
        if cut >= 0:
            token = rest[:cut].rstrip()
            tail = rest[len(token) :]
        else:
            tail = ""
    return prefix + lead + value + tail + record["ending"]


def build_block(parts: list[str], value: str, base_indent: int, eol: str) -> list[str]:
    """The lines for a missing dotted path, one block per segment."""
    lines = []
    for depth, name in enumerate(parts):
        pad = " " * (base_indent + 2 * depth)
        leaf = depth == len(parts) - 1
        lines.append(f"{pad}{name}:{' ' + value if leaf else ''}{eol}")
    return lines


def plan_change(target: Path, key: str, value: str) -> dict:
    """Validate the layout and build the new text; never touches the disk."""
    exists = target.is_file()
    text = read_text(target) if exists else ""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    if bom:
        text = text[1:]
    records, keys_at = scan(text)
    eol = detect_eol(text)
    hits = keys_at.get(key, [])

    if hits:
        line = hits[-1]
        record = records[line - 1]
        if block_end(records, line - 1) > line - 1:
            raise Refusal(
                f"{target.name} line {line}: {key} is a block with entries under it; edit it by hand.",
                5,
            )
        if record["value"] == value:
            return {
                "action": "unchanged",
                "line": line,
                "before": record["value"],
                "after": value,
                "old": text,
                "new": text,
                "bom": bom,
                "eol": eol,
                "duplicates": hits if len(hits) > 1 else [],
            }
        lines = text.splitlines(keepends=True)
        lines[line - 1] = replace_line(record, value)
        return {
            "action": "replaced",
            "line": line,
            "before": record["value"],
            "after": value,
            "old": text,
            "new": "".join(lines),
            "bom": bom,
            "eol": eol,
            "duplicates": hits if len(hits) > 1 else [],
        }

    parts = key.split(".")
    lines = text.splitlines(keepends=True) if exists else [LOCAL_HEADER + eol]
    base = None
    for size in range(len(parts) - 1, 0, -1):
        prefix = ".".join(parts[:size])
        found = [
            index
            for index, record in enumerate(records)
            if record["kind"] == "key" and record["path"] == prefix
        ]
        if not found:
            continue
        index = found[-1]
        record = records[index]
        if record["value"] != "":
            raise Refusal(
                f"{target.name} line {record['index']}: {prefix} is a one-line value, "
                f"so {key} cannot be set under it.",
                5,
            )
        end = block_end(records, index)
        child_indent = record["indent"] + 2
        for position in range(index + 1, end + 1):
            if records[position]["kind"] == "key":
                child_indent = records[position]["indent"]
                break
        base = (end, child_indent, parts[size:])
        break

    if base is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += eol
        if exists and lines and lines[-1].strip():
            lines.append(eol)
        start = len(lines)
        new_lines = build_block(parts, value, 0, eol)
        lines.extend(new_lines)
        line = start + len(new_lines)
        action = "added-block" if exists else "created"
    else:
        end, indent, missing = base
        if not lines[end].endswith(("\n", "\r")):
            lines[end] += eol
        new_lines = build_block(missing, value, indent, eol)
        position = end + 1
        lines[position:position] = new_lines
        line = position + len(new_lines)
        action = "inserted"

    return {
        "action": action,
        "line": line,
        "before": None,
        "after": value,
        "old": text,
        "new": "".join(lines),
        "bom": bom,
        "eol": eol,
        "duplicates": [],
    }


def unified(old: str, new: str, name: str) -> str:
    """A unified diff of two texts; empty when they are equal."""
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), fromfile=name, tofile=name, lineterm=""
    )
    return "\n".join(lines)


def known_keys(root: Path, enums: dict[str, list[str]]) -> set[str]:
    """Every key the writer accepts as real: files, defaults, enums, typed keys."""
    known: set[str] = set()
    for name in ("project.yaml", "project.local.yaml"):
        path = root / name
        if path.is_file():
            known |= set(scan(read_text(path, "utf-8-sig"))[1])
    known |= set(enums)
    known |= set(DEFAULTS)
    known |= set(LOCAL_READ_SCOPE)
    known |= set(INTEGER_KEYS) | set(NUMBER_KEYS) | set(RANGES) | set(LIST_KEYS)
    return known


def value_problem(key: str, value: str, enums: dict[str, list[str]]) -> str | None:
    """The first type or enum violation for `key`, or None when it is valid."""
    if key in INTEGER_KEYS and not re.fullmatch(r"\d+", value):
        return f"'{key}' takes a whole number, not '{value}'."
    if key in NUMBER_KEYS and not re.fullmatch(r"\d+(\.\d+)?", value):
        return f"'{key}' takes a number, not '{value}'."
    if key in RANGES:
        low, high = RANGES[key]
        try:
            number = float(value)
        except ValueError:
            return f"'{key}' takes a number between {low} and {high}, not '{value}'."
        if not low <= number <= high:
            return f"'{key}' must be between {low} and {high}, not {value}."
    if key in LIST_KEYS:
        allowed = LIST_KEYS[key]
        items = [item.strip() for item in value.split(",") if item.strip()]
        if not items:
            return f"'{key}' takes a comma-separated list; allowed: {', '.join(allowed)}."
        bad = [item for item in items if item not in allowed]
        if bad:
            return f"'{key}' has unknown entries: {', '.join(bad)}. Allowed: {', '.join(allowed)}."
    if key == "testing.strict" and value not in ("true", "false"):
        return f"'testing.strict' takes true or false, not '{value}'."
    allowed = enums.get(key)
    if allowed is not None and value not in allowed:
        return f"Invalid value '{value}' for '{key}'. Allowed: {'|'.join(allowed)}"
    return None


def pinned_message(key: str) -> str:
    """The refusal for a knob project.yaml must never seed, from its own note."""
    message = (
        f"{key} must not be seeded in project.yaml.\n"
        "  The six knobs modes.rigor fronts -- modes.review_mode, modes.workflow,\n"
        "  docs.density, qa.level, modes.story_granularity, team.size -- must stay\n"
        "  absent from project.yaml: seeding one pins that value and shadows the\n"
        "  rigor expansion, so the rigor /start infers and saves would stop\n"
        "  changing anything.\n"
        "  Set modes.rigor instead"
    )
    if key in LOCAL_READ_SCOPE:
        message += ", or use --local for a personal override (gitignored)."
    else:
        message += "; it is a project-wide knob, so --local is not an option either."
    return message


def write_text(path: Path, text: str) -> None:
    """Write in place: the file keeps its mode, and a symlink stays one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def report(plan: dict, target_name: str, written: bool, as_json: bool) -> None:
    before = plan["before"] if plan["before"] is not None else "(not set)"
    diff = unified(plan["old"], plan["new"], target_name)
    if as_json:
        data = {
            "key": plan["key"],
            "value": plan["after"],
            "file": target_name,
            "line": plan["line"],
            "before": plan["before"],
            "after": plan["after"],
            "action": plan["action"],
            "written": written,
            "diff": diff,
        }
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    print(f"{plan['key']}: {before} -> {plan['after']}")
    print(f"file: {target_name}:{plan['line']}")
    if diff:
        print(diff)
    if plan["action"] == "unchanged":
        print("unchanged: nothing written")
    elif written:
        print(f"written to {target_name}:{plan['line']}")
    else:
        print("preview only: pass --yes to write")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Set one project setting after validation (preview unless --yes)."
    )
    parser.add_argument("--key", required=True, metavar="NAME", help="a dotted setting path")
    parser.add_argument("--value", required=True, metavar="VALUE", help="the new value")
    parser.add_argument("--local", action="store_true", help="write project.local.yaml (gitignored)")
    parser.add_argument("--root", default=".", help="the project directory (default: .)")
    parser.add_argument("--yes", action="store_true", help="write; without it only preview")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"cannot read root {args.root}")
    key = args.key.strip()
    value = args.value
    if not key:
        parser.error("the key is empty")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", key) or key.startswith(".") or key.endswith(".") or ".." in key:
        parser.error(f"'{key}' is not a dotted key (letters, digits, _ and -, joined by dots)")
    if not value:
        return refuse(f"no value given for {key}.", 2)
    if "\n" in value or "\r" in value:
        return refuse("the value has a newline.", 3)
    if value != value.strip():
        return refuse("the value has leading or trailing spaces, which YAML drops.", 3)
    if value.startswith("#") or " #" in value:
        return refuse("the value starts with # or holds ' #', which YAML reads as a comment.", 3)
    if value.startswith(("\"", "'")):
        return refuse("the value starts with a quote; give it bare, the file's quoting is kept.", 3)

    target_name = "project.local.yaml" if args.local else "project.yaml"
    target = root / target_name
    enums = load_enums()
    known = known_keys(root, enums)
    if key not in known:
        nearest = difflib.get_close_matches(key, sorted(known), n=1, cutoff=0.75)
        message = f"unknown key '{key}'"
        if nearest:
            message += f"; nearest: {nearest[0]}"
        return refuse(message + ".", 2)
    if args.local and key not in LOCAL_READ_SCOPE:
        return refuse(
            f"{key} cannot be locally overridden: it is a project-wide setting. "
            "Set it in project.yaml without --local.",
            4,
        )
    if not args.local and key in FRONTED_KEYS:
        return refuse(pinned_message(key), 8)
    problem = value_problem(key, value, enums)
    if problem:
        return refuse(problem, 3)
    if not (root / "project.yaml").is_file():
        return refuse(
            "project.yaml is missing, so there is nothing to set or override. "
            "Run /start to create one first.",
            6,
        )

    try:
        plan = plan_change(target, key, value)
    except Refusal as refusal:
        return refuse(str(refusal), refusal.code)
    plan["key"] = key
    for duplicate in plan["duplicates"][:-1]:
        print(
            f"settings-set: {key} is set more than once in {target_name} (line {duplicate}); "
            f"line {plan['line']} is the one readers use, so that is the one edited.",
            file=sys.stderr,
        )

    if plan["action"] == "unchanged":
        report(plan, target_name, written=False, as_json=args.json)
        return 0
    if not args.yes:
        report(plan, target_name, written=False, as_json=args.json)
        return 0

    write_text(target, plan["bom"] + plan["new"])
    records, keys_at = scan(plan["new"])
    hits = keys_at.get(key, [])
    readback = records[hits[-1] - 1]["value"] if hits else None
    if readback != value:
        return refuse(
            f"the edited {target_name} reads '{readback}' for {key}, not '{value}'. "
            "The write landed but is wrong; fix the file by hand.",
            7,
        )
    report(plan, target_name, written=True, as_json=args.json)
    return 0


def refuse(message: str, code: int) -> int:
    print(f"settings-set: {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
