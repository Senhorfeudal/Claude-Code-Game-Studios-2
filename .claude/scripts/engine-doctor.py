#!/usr/bin/env python3
"""Engine doctor: verify the pinned engine is actually usable.

/setup-engine writes the engine pin into project.yaml, the reference docs under
docs/engine-reference/<engine>/, and the specialist ids into project.yaml. Each
of those can silently disagree with the others, and an unusable pin looks
exactly like a working one: a VERSION.md for another release, a code root that
does not exist, a specialist that was never authored. This script checks them
together and gives every finding a fix.

It checks:
  - engine.name and engine.version in project.yaml (ERROR when missing)
  - the engine row in .claude/engines/engines.tsv (ERROR when absent)
  - the code and test roots, per .claude/docs/code-root-resolution.md
    (an invalid engine.code_root/engine.test_root is an ERROR, never a
    fallback to the engine's folder)
  - docs/engine-reference/<engine>/VERSION.md exists and its version matches
    the pin (ERROR when missing or mismatched)
  - docs/engine-reference/<engine>/deprecated-apis.md exists (WARNING)
  - the engine specialists named in project.yaml exist in .claude/agents/
    (WARNING)
  - the engine executable is on PATH or engine.path is usable: absent is
    NOT ASSESSED with the exact command to run, never a silent pass
  - the engine project file (project.godot / package.json / *.uproject /
    Assets/) when the stage is past Technical Setup (WARNING)

Usage:
    python3 .claude/scripts/engine-doctor.py
    python3 .claude/scripts/engine-doctor.py --json
    python3 .claude/scripts/engine-doctor.py --strict

Exit codes: 0 no errors (or errors without --strict), 1 errors with --strict,
2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

STAGES = (
    "Concept",
    "Systems Design",
    "Technical Setup",
    "Pre-Production",
    "Production",
    "Polish",
    "Release",
)
ENGINE_KEYS = ("godot", "unity", "unreal", "web")
# The program the engine's own toolchain needs on PATH. Unity and Unreal both
# drive their C#/C++ toolchains through dotnet; a web project through npm.
EXECUTABLES = {"godot": "godot", "unity": "dotnet", "unreal": "dotnet", "web": "npm"}
PROJECT_FILES = {
    "godot": "project.godot",
    "unity": "Assets/",
    "unreal": "*.uproject",
    "web": "package.json",
}
PROJECT_FILE_FIX = {
    "godot": "run /setup-engine (Section 7.5 scaffolds project.godot)",
    "unity": "open the project in Unity once, or run /setup-engine",
    "unreal": "generate the Unreal project files (.uproject), or run /setup-engine",
    "web": "run /setup-engine web to scaffold package.json",
}
# The folders a code root may not name. engine.code_root and engine.test_root
# use the same list as resolve_code_root/_yh_code_root_check in
# .claude/hooks/yaml-helper.sh, except that a test root may be tests/.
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
SEVERITIES = ("error", "warning", "not-assessed", "pass")
SUMMARY_KEYS = ("pass", "warning", "error", "not-assessed")
LABELS = {
    "error": "ERROR",
    "warning": "WARNING",
    "not-assessed": "NOT ASSESSED",
    "pass": "PASS",
}
UNSET = {"", "~", "null", "Null", "NULL"}


def finding(check: str, severity: str, message: str, fix: str = "") -> dict:
    return {"check": check, "severity": severity, "message": message, "fix": fix}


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


def engine_row(root: Path, engine: str) -> dict[str, str]:
    """The engine's row of .claude/engines/engines.tsv, or {} when absent."""
    path = root / ".claude/engines/engines.tsv"
    if not engine or not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return {}
    header = [cell.strip() for cell in lines[0].split("\t")]
    wanted = engine.strip().lower()
    for line in lines[1:]:
        if not line.strip() or line.startswith("#"):
            continue
        row = dict(zip(header, line.split("\t"), strict=False))
        name = row.get("engine", "").strip().lower()
        if name == wanted or (name == "unreal" and wanted.startswith("unreal")):
            return row
    return {}


def folder_names(parent: Path) -> list[str]:
    try:
        return sorted(entry.name for entry in parent.iterdir() if entry.is_dir())
    except OSError:
        return []


def validate_root(base: Path, value: str, key: str, deny: set[str]) -> tuple[str, str]:
    """A usable repo-relative folder, or '' and the reason it is invalid.

    Mirrors resolve_code_root's checks in .claude/hooks/yaml-helper.sh: a
    placeholder is unset, and a value that cannot be used is invalid rather
    than silently replaced by the engine's folder.
    """
    value = value.replace("\r", "")
    if value in UNSET or value.startswith("["):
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


def reference_version(lines: list[str]) -> str:
    """The version VERSION.md pins: its Engine Version row, else the vite row.

    A web project has no single engine: engine.version is the bundler's version
    (references/web.md), so the vite row of the pinned-versions table stands in
    for the Engine Version row it does not have.
    """
    version = table_row(lines, "Engine Version")
    if version:
        return version
    for line in lines:
        row = cells(line)
        if len(row) >= 2 and re.sub(r"[*_`]", "", row[0]).strip().lower() == "vite":
            return row[1]
    return ""


def version_series(value: str) -> str:
    """Major.minor of the first version in a value; Unity's 6000.3 reads as 6.3."""
    match = re.search(r"\d+\.\d+", value or "")
    if not match:
        return ""
    return re.sub(r"^6000\.", "6.", match.group(0))


def versions_match(pin: str, reference: str) -> bool:
    """The pin agrees with the reference: it is named there, or same major.minor.

    A patch difference is normal (engine.version is often the full release,
    VERSION.md the series), so 4.7.2 agrees with Godot 4.7.
    """
    if not pin or not reference:
        return False
    if pin in reference:
        return True
    return bool(version_series(pin)) and version_series(pin) == version_series(reference)


def project_file(root: Path, key: str) -> tuple[bool, str]:
    if key == "godot":
        return (root / "project.godot").is_file(), PROJECT_FILES[key]
    if key == "unity":
        return (root / "Assets").is_dir(), PROJECT_FILES[key]
    if key == "unreal":
        return bool(sorted(root.glob("*.uproject"))), PROJECT_FILES[key]
    return (root / "package.json").is_file(), PROJECT_FILES[key]


def engine_path_usable(root: Path, key: str, engine_path: str) -> bool:
    if not engine_path:
        return False
    candidate = Path(engine_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    if key == "unreal":
        return candidate.is_dir()
    return candidate.is_file()


def build(root: Path) -> dict:
    config = root / "project.yaml"
    text = config.read_text(encoding="utf-8", errors="replace") if config.is_file() else ""
    name = yaml_scalar(text, ("engine", "name"))
    version = yaml_scalar(text, ("engine", "version"))
    engine_path = yaml_scalar(text, ("engine", "path"))
    stage = yaml_scalar(text, ("project", "stage"))
    key = engine_key(name)
    checks: list[dict] = []

    # --- the pin itself ------------------------------------------------------
    if name:
        checks.append(finding("engine.name", "pass", name))
    else:
        checks.append(
            finding("engine.name", "error", "engine.name is not set in project.yaml", "/setup-engine")
        )
    if version:
        checks.append(finding("engine.version", "pass", version))
    else:
        checks.append(
            finding("engine.version", "error", "engine.version is not set in project.yaml", "/setup-engine")
        )

    # --- the engine table and the roots it feeds -----------------------------
    table = root / ".claude/engines/engines.tsv"
    row = engine_row(root, name)
    if not name:
        checks.append(
            finding("engines-table", "not-assessed", "no engine pinned: the engine row was not read", "/setup-engine")
        )
    elif not table.is_file():
        checks.append(
            finding(
                "engines-table",
                "error",
                ".claude/engines/engines.tsv is missing",
                "restore .claude/engines/engines.tsv from the template",
            )
        )
    elif not row:
        checks.append(
            finding(
                "engines-table",
                "error",
                f"no row for '{name}' in .claude/engines/engines.tsv",
                "add the row or fix engine.name via /setup-engine",
            )
        )
    else:
        checks.append(
            finding(
                "engines-table",
                "pass",
                f"{row.get('engine', name)}: code_root={row.get('code_root') or '-'}, "
                f"test_root={row.get('test_root') or '-'}",
            )
        )

    for check, yaml_key, column, deny, label in (
        ("code-root", "code_root", "code_root", CODE_ROOT_DENY, "code"),
        ("test-root", "test_root", "test_root", TEST_ROOT_DENY, "test"),
    ):
        override = yaml_scalar(text, ("engine", yaml_key))
        cell = row.get(column, "")
        if cell == "-":
            cell = ""
        if not name:
            checks.append(
                finding(check, "not-assessed", f"no engine pinned: the {label} root was not resolved", "/setup-engine")
            )
        elif override:
            resolved, reason = validate_root(root, override, f"engine.{yaml_key}", deny)
            if reason:
                checks.append(
                    finding(
                        check,
                        "error",
                        reason,
                        f"fix engine.{yaml_key} in project.yaml or remove it, then run /setup-engine",
                    )
                )
            else:
                checks.append(finding(check, "pass", f"{resolved} (engine.{yaml_key})"))
        elif cell:
            checks.append(finding(check, "pass", f"{cell} (engine row)"))
        else:
            checks.append(
                finding(
                    check,
                    "error",
                    f"the engine row has no {column} and engine.{yaml_key} is unset",
                    f"add {column} to .claude/engines/engines.tsv or set engine.{yaml_key} in project.yaml",
                )
            )

    # --- the specialists the pin delegates to --------------------------------
    roles = {
        "code": [yaml_scalar(text, ("specialists", "code"))],
        "shader": [yaml_scalar(text, ("specialists", "shader"))],
        "ui": [yaml_scalar(text, ("specialists", "ui"))],
        "additional": yaml_list(text, ("specialists", "additional")),
    }
    named_any = False
    for role, values in roles.items():
        wanted = [value for value in values if value]
        if not wanted:
            continue
        named_any = True
        missing = [
            value for value in wanted if not (root / ".claude/agents" / f"{value}.md").is_file()
        ]
        if missing:
            checks.append(
                finding(
                    f"specialists.{role}",
                    "warning",
                    "no agent file for " + ", ".join(missing),
                    "restore .claude/agents/<id>.md or fix specialists."
                    + role
                    + " via /project-settings",
                )
            )
        else:
            checks.append(finding(f"specialists.{role}", "pass", ", ".join(wanted)))
    if not named_any:
        checks.append(
            finding("specialists", "warning", "no engine specialists are named in project.yaml", "/setup-engine")
        )

    # --- the version reference the agents consult ---------------------------
    reference = root / "docs/engine-reference" / key / "VERSION.md" if key else None
    if not name:
        checks.append(
            finding("version-reference", "not-assessed", "no engine pinned: VERSION.md was not checked", "/setup-engine")
        )
    elif reference is None:
        checks.append(
            finding(
                "version-reference",
                "not-assessed",
                f"'{name}' is not one of Godot/Unity/Unreal/Web: no reference folder to check",
            )
        )
    elif not reference.is_file():
        checks.append(
            finding(
                "version-reference",
                "error",
                f"docs/engine-reference/{key}/VERSION.md is missing",
                f"run /setup-engine (Section 7 creates docs/engine-reference/{key}/VERSION.md)",
            )
        )
    else:
        lines = reference.read_text(encoding="utf-8", errors="replace").splitlines()
        pinned = reference_version(lines)
        if not pinned:
            checks.append(
                finding(
                    "version-reference",
                    "error",
                    f"docs/engine-reference/{key}/VERSION.md has no Engine Version row",
                    "add the Engine Version row or run /setup-engine refresh",
                )
            )
        elif not version:
            checks.append(
                finding(
                    "version-reference",
                    "not-assessed",
                    f"engine.version is not set: {pinned} was not compared",
                    "/setup-engine",
                )
            )
        elif versions_match(version, pinned):
            checks.append(finding("version-reference", "pass", pinned))
        else:
            checks.append(
                finding(
                    "version-reference",
                    "error",
                    f"docs/engine-reference/{key}/VERSION.md pins '{pinned}' but engine.version is '{version}'",
                    f"update docs/engine-reference/{key}/VERSION.md or engine.version via /project-settings",
                )
            )

    if key:
        deprecated = root / "docs/engine-reference" / key / "deprecated-apis.md"
        if deprecated.is_file():
            checks.append(finding("deprecated-apis", "pass", deprecated.relative_to(root).as_posix()))
        else:
            checks.append(
                finding(
                    "deprecated-apis",
                    "warning",
                    f"docs/engine-reference/{key}/deprecated-apis.md is missing",
                    f"run /setup-engine refresh to add docs/engine-reference/{key}/deprecated-apis.md",
                )
            )
    else:
        checks.append(
            finding(
                "deprecated-apis",
                "not-assessed",
                "no engine reference folder: deprecated-apis.md was not checked",
                "/setup-engine",
            )
        )

    # --- the engine actually installed --------------------------------------
    if not name or not key:
        checks.append(
            finding(
                "engine-executable",
                "not-assessed",
                "no known engine pinned: the executable was not probed",
                "/setup-engine",
            )
        )
    else:
        command = EXECUTABLES[key]
        found = shutil.which(command)
        if engine_path_usable(root, key, engine_path):
            checks.append(finding("engine-executable", "pass", f"engine.path: {engine_path}"))
        elif found:
            checks.append(finding("engine-executable", "pass", f"{command} on PATH ({found})"))
        else:
            kind = "folder" if key == "unreal" else "file"
            reason = (
                f"engine.path '{engine_path}' is not a usable {kind}"
                if engine_path
                else "engine.path is not set"
            )
            checks.append(
                finding(
                    "engine-executable",
                    "not-assessed",
                    f"no '{command}' on PATH and {reason}: the installed engine could not be probed",
                    f"command -v {command}",
                )
            )

    # --- the engine project, once the stage expects it ----------------------
    if not name or not key:
        checks.append(
            finding(
                "engine-project-file",
                "not-assessed",
                "no known engine pinned: the engine project file was not checked",
                "/setup-engine",
            )
        )
    elif not stage:
        checks.append(
            finding(
                "engine-project-file",
                "not-assessed",
                "project.stage is not set: cannot tell whether the engine project file is required",
                "set project.stage in project.yaml",
            )
        )
    elif stage not in STAGES:
        checks.append(
            finding(
                "engine-project-file",
                "not-assessed",
                f"unrecognized project.stage '{stage}': the engine project file was not checked",
                "set one of " + " | ".join(STAGES) + " in project.yaml",
            )
        )
    elif STAGES.index(stage) <= STAGES.index("Technical Setup"):
        checks.append(
            finding("engine-project-file", "pass", f"not required at stage '{stage}'")
        )
    else:
        exists, label = project_file(root, key)
        if exists:
            checks.append(finding("engine-project-file", "pass", f"{label} exists"))
        else:
            checks.append(
                finding(
                    "engine-project-file",
                    "warning",
                    f"{label} is missing at stage '{stage}'",
                    PROJECT_FILE_FIX[key],
                )
            )

    summary = {
        severity: sum(1 for check in checks if check["severity"] == severity)
        for severity in SEVERITIES
    }
    return {
        "engine": {"name": name, "version": version, "key": key, "stage": stage},
        "summary": summary,
        "checks": checks,
    }


def render_text(data: dict) -> str:
    engine = data["engine"]
    header = f"{engine['name']} {engine['version']}".strip() or "(no engine pinned)"
    if engine["stage"]:
        header += f" · stage {engine['stage']}"
    lines = [f"engine-doctor: {header}", ""]
    for check in data["checks"]:
        lines.append(f"{LABELS[check['severity']]:<12} {check['check']}: {check['message']}")
        if check["fix"]:
            lines.append(f"{'':<12} FIX: {check['fix']}")
    summary = data["summary"]
    lines.append("")
    lines.append(
        "Summary: "
        + " · ".join(f"{summary[key]} {key.replace('-', ' ')}" for key in SUMMARY_KEYS)
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the pinned engine is actually usable.")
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
