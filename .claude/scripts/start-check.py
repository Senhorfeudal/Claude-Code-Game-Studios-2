#!/usr/bin/env python3
"""Check a /start path block before it is shown.

/start lays out a path of skills in Phase 6 and hands off to the first one.
A path can be wrong in ways prose hides: a step that is not a skill, a game
path that offers a software skill, the full ladder on a minimal project, a
leftover [engine], or a first step that skips an earlier incomplete one. This
script reads the path block and reports each problem with its line number.

Report format (the skill writes it to /tmp/opencode/start-path.md):

    workflow: minimal            # required: minimal | standard | full
    stage: Concept               # optional: one of the 7 production stages
    branch: game                 # optional: game | app/tool
    completed: /setup-engine     # optional: comma-separated steps already done
    next: /brainstorm            # required: the step that will be offered
    1. /setup-engine
    2. /brainstorm
    3. /create-stories
    4. /dev-story

Blank lines and `#` comment lines are ignored. A `[placeholder]` or
`<placeholder>` anywhere in the file is an error.

Checks:
    command      every step names a /command, and it exists under
                 .claude/skills/ (or is a documented built-in)
    branch       a game path never offers sw-* or software-only skills; an
                 app/tool path never offers the game-only list
    workflow     minimal shows setup-engine, one brief source (brainstorm or
                 reverse-document), create-stories and dev-story, with no
                 full-ladder step; standard and full show at least one ladder
                 step
    stage        a named stage is one of the 7 production stages
    placeholder  no template text is left in the path
    next         the offered step is the first step not marked completed

Usage:
    python3 .claude/scripts/start-check.py --report /tmp/opencode/start-path.md
    python3 .claude/scripts/start-check.py --report /tmp/opencode/start-path.md --strict
    python3 .claude/scripts/start-check.py --report - --json

Exit codes: 0 no errors (or errors without --strict), 1 errors with --strict
or an unreadable report, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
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
WORKFLOWS = ("minimal", "standard", "full")
BRANCHES = ("game", "app/tool")
# The documented game-only list: steps that only make sense for a game.
GAME_ONLY = ("prototype", "design-system", "map-systems", "create-architecture", "gate-check")
GAME_ONLY_PREFIXES = ("team-",)
# Software roles are the sw-* agents; no skill folder is software-only today.
SOFTWARE_ONLY: tuple[str, ...] = ()
SOFTWARE_ONLY_PREFIXES = ("sw-",)
# Commands the harness provides without a skill folder. Never add a skill here.
BUILTIN_COMMANDS = ("clear", "compact", "init")
# The minimal path, plus the steps a path D project can meet on it.
MINIMAL_ALLOWED = {
    "setup-engine",
    "brainstorm",
    "reverse-document",
    "prototype",
    "create-stories",
    "dev-story",
    "project-stage-detect",
    "adopt",
}
# Steps that only the standard/full ladder shows.
FULL_LADDER_ONLY = {
    "art-bible",
    "map-systems",
    "design-system",
    "review-all-gdds",
    "create-architecture",
    "architecture-decision",
    "architecture-review",
    "create-control-manifest",
    "ux-design",
    "test-setup",
    "create-epics",
    "sprint-plan",
    "gate-check",
    "vertical-slice",
    "playtest-report",
    "design-review",
}
HEADER_KEYS = ("workflow", "stage", "branch", "completed", "next")
PLACEHOLDER = re.compile(r"\[[^\]\n]+\]|<[A-Za-z][^<>\n]*>")
STEP = re.compile(r"^\s*(\d+)\.\s+(\S+)(.*)$")
HEADER = re.compile(r"^\s*([A-Za-z_][\w-]*):\s*(.*)$")
COMMAND = re.compile(r"^/([A-Za-z0-9][\w-]*)$")


def row(line: int, severity: str, check: str, message: str) -> dict:
    return {"line": line, "severity": severity, "check": check, "message": message}


def parse(text: str) -> tuple[dict[str, dict], list[dict], list[dict]]:
    headers: dict[str, dict] = {}
    steps: list[dict] = []
    rows: list[dict] = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        step = STEP.match(line)
        if step:
            steps.append(
                {
                    "line": number,
                    "number": step.group(1),
                    "token": step.group(2).rstrip(":.,;"),
                    "command": "",
                }
            )
            continue
        header = HEADER.match(line)
        if header and header.group(1).lower() in HEADER_KEYS:
            key = header.group(1).lower()
            if key in headers:
                rows.append(row(number, "error", "duplicate", f"{key} is declared more than once"))
            headers[key] = {"value": header.group(2).strip(), "line": number}
            continue
        if header:
            rows.append(
                row(
                    number,
                    "error",
                    "unknown-key",
                    f"unknown header {header.group(1)!r}; expected one of {', '.join(HEADER_KEYS)}",
                )
            )
            continue
        rows.append(
            row(number, "error", "unrecognized", "expected `key: value` or `N. /command`")
        )
    return headers, steps, rows


def skill_exists(root: Path, name: str) -> bool:
    return (root / ".claude/skills" / name / "SKILL.md").is_file()


def is_software(name: str) -> bool:
    return name in SOFTWARE_ONLY or name.startswith(SOFTWARE_ONLY_PREFIXES)


def is_game_only(name: str) -> bool:
    return name in GAME_ONLY or name.startswith(GAME_ONLY_PREFIXES)


def check_steps(steps: list[dict], root: Path, branch: str, rows: list[dict]) -> None:
    for step in steps:
        match = COMMAND.match(step["token"])
        if not match:
            rows.append(
                row(
                    step["line"],
                    "error",
                    "no-command",
                    f"step {step['number']} does not name a /command: {step['token']!r}",
                )
            )
            continue
        name = match.group(1)
        step["command"] = name
        if not skill_exists(root, name) and name not in BUILTIN_COMMANDS:
            rows.append(
                row(
                    step["line"],
                    "error",
                    "unknown-command",
                    f"/{name} is not a skill under .claude/skills and not a built-in",
                )
            )
        if branch == "game" and is_software(name):
            rows.append(
                row(step["line"], "error", "branch", f"/{name} is a software skill on a game path")
            )
        if branch == "app/tool" and is_game_only(name):
            rows.append(
                row(step["line"], "error", "branch", f"/{name} is game-only on an app/tool path")
            )


def check_headers(headers: dict[str, dict], rows: list[dict]) -> tuple[str, str, str]:
    workflow = headers.get("workflow", {}).get("value", "")
    stage = headers.get("stage", {}).get("value", "")
    branch = headers.get("branch", {}).get("value", "")
    if not workflow:
        rows.append(
            row(
                headers.get("workflow", {}).get("line", 1),
                "error",
                "workflow",
                f"workflow: is missing; use one of {', '.join(WORKFLOWS)}",
            )
        )
    elif workflow not in WORKFLOWS:
        rows.append(
            row(
                headers["workflow"]["line"],
                "error",
                "workflow",
                f"{workflow!r} is not a workflow; use one of {', '.join(WORKFLOWS)}",
            )
        )
        workflow = ""
    if stage and stage not in STAGES:
        rows.append(
            row(
                headers["stage"]["line"],
                "error",
                "stage",
                f"{stage!r} is not a stage; use one of {', '.join(STAGES)}",
            )
        )
    if branch and branch not in BRANCHES:
        rows.append(
            row(
                headers["branch"]["line"],
                "error",
                "branch",
                f"{branch!r} is not a branch; use game or app/tool",
            )
        )
        branch = ""
    elif not branch:
        rows.append(row(1, "warning", "branch", "branch not declared; branch coherence was not checked"))
    return workflow, stage, branch


def check_workflow(workflow: str, line: int, steps: list[dict], rows: list[dict]) -> None:
    names = [step["command"] for step in steps if step["command"]]
    if workflow == "minimal":
        briefs = [name for name in names if name in ("brainstorm", "reverse-document")]
        if "setup-engine" not in names:
            rows.append(row(line, "error", "workflow", "the minimal path needs /setup-engine"))
        if len(briefs) != 1:
            rows.append(
                row(
                    line,
                    "error",
                    "workflow",
                    "the minimal path needs exactly one brief source: /brainstorm or /reverse-document",
                )
            )
        for required in ("create-stories", "dev-story"):
            if required not in names:
                rows.append(
                    row(line, "error", "workflow", f"the minimal path needs /{required}")
                )
        # With no engine set, /prototype goes between the brief and
        # /setup-engine (SKILL.md Phase 6), so only these orders are fixed.
        for before, after in (("setup-engine", "create-stories"), ("create-stories", "dev-story")):
            if before in names and after in names and names.index(before) > names.index(after):
                rows.append(
                    row(
                        line,
                        "error",
                        "workflow",
                        f"/{before} comes after /{after} on the minimal path",
                    )
                )
        if briefs and "create-stories" in names and names.index(briefs[0]) > names.index("create-stories"):
            rows.append(
                row(
                    line,
                    "error",
                    "workflow",
                    f"/{briefs[0]} comes after /create-stories on the minimal path",
                )
            )
        for step in steps:
            name = step["command"]
            if name in FULL_LADDER_ONLY:
                rows.append(
                    row(
                        step["line"],
                        "error",
                        "workflow",
                        f"/{name} is a full-ladder step on a minimal path",
                    )
                )
            elif name and name not in MINIMAL_ALLOWED:
                rows.append(
                    row(step["line"], "error", "workflow", f"/{name} is not part of the minimal path")
                )
    elif not any(name in FULL_LADDER_ONLY for name in names):
        rows.append(
            row(line, "error", "workflow", f"workflow {workflow} shows no ladder step; this is the minimal path")
        )


def check_next(headers: dict[str, dict], steps: list[dict], rows: list[dict]) -> None:
    next_entry = headers.get("next")
    completed_entry = headers.get("completed")
    completed: list[str] = []
    if completed_entry:
        for raw in completed_entry["value"].split(","):
            token = raw.strip()
            if not token:
                continue
            match = COMMAND.match(token)
            if not match:
                rows.append(
                    row(
                        completed_entry["line"],
                        "error",
                        "completed",
                        f"completed entries must be /commands: {token!r}",
                    )
                )
                continue
            completed.append(match.group(1))
    names = [step["command"] for step in steps if step["command"]]
    for name in completed:
        if name not in names:
            rows.append(
                row(
                    completed_entry["line"],
                    "error",
                    "completed",
                    f"completed /{name} is not one of the path steps",
                )
            )
    if not next_entry or not next_entry["value"]:
        rows.append(
            row(
                next_entry["line"] if next_entry else 1,
                "error",
                "next",
                "next: is missing; name the step that will be offered",
            )
        )
        return
    match = COMMAND.match(next_entry["value"])
    if not match:
        rows.append(
            row(next_entry["line"], "error", "next", f"next must be a /command: {next_entry['value']!r}")
        )
        return
    next_name = match.group(1)
    if next_name not in names:
        rows.append(
            row(next_entry["line"], "error", "next", f"/{next_name} is not one of the path steps")
        )
        return
    first = next((name for name in names if name not in completed), None)
    if first is None:
        rows.append(
            row(next_entry["line"], "error", "next", "every step is completed; nothing is left to offer")
        )
    elif next_name != first:
        rows.append(
            row(
                next_entry["line"],
                "error",
                "next",
                f"next is /{next_name} but the first incomplete step is /{first}",
            )
        )


def check_placeholders(text: str, rows: list[dict]) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        for match in PLACEHOLDER.finditer(line):
            rows.append(
                row(
                    number,
                    "error",
                    "placeholder",
                    f"template placeholder {match.group(0)!r} left in the path",
                )
            )


def check_report(text: str, root: Path) -> dict:
    headers, steps, rows = parse(text)
    check_placeholders(text, rows)
    workflow, stage, branch = check_headers(headers, rows)
    if not steps:
        rows.append(row(1, "error", "steps", "the path has no numbered steps"))
    check_steps(steps, root, branch, rows)
    if workflow:
        check_workflow(workflow, headers["workflow"]["line"], steps, rows)
    check_next(headers, steps, rows)
    rows.sort(key=lambda item: (item["line"], item["severity"] != "error", item["check"]))
    return {
        "workflow": workflow,
        "stage": stage,
        "branch": branch,
        "rows": rows,
        "summary": {
            "errors": sum(1 for item in rows if item["severity"] == "error"),
            "warnings": sum(1 for item in rows if item["severity"] == "warning"),
        },
    }


def read_report(name: str) -> tuple[str, str]:
    if name == "-":
        return sys.stdin.read(), "(stdin)"
    path = Path(name)
    try:
        return path.read_text(encoding="utf-8"), path.as_posix()
    except OSError as error:
        raise SystemExit(f"start-check: cannot read {path}: {error.strerror}") from error


def print_report(name: str, data: dict) -> None:
    print(f"start-check: {name}")
    header = " · ".join(
        f"{key}: {value}"
        for key, value in (
            ("workflow", data["workflow"]),
            ("branch", data["branch"]),
            ("stage", data["stage"]),
        )
        if value
    )
    if header:
        print(f"  {header}")
    for item in data["rows"]:
        print(
            f"line {item['line']}: {item['severity'].upper():7} "
            f"{item['check']}: {item['message']}"
        )
    summary = data["summary"]
    print(f"{summary['errors']} error(s), {summary['warnings']} warning(s)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a /start path block.")
    parser.add_argument("--report", required=True, help="the path block, or - for stdin")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    text, name = read_report(args.report)
    data = check_report(text, Path(args.root).resolve())
    if args.json:
        print(json.dumps({"file": name, **data}, indent=2, ensure_ascii=False))
    else:
        print_report(name, data)
    if args.strict and data["summary"]["errors"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
