#!/usr/bin/env python3
"""Menu checker for /next-step's Step 7b option list.

/next-step builds a small menu before asking which action to take. A typo in an
option (a command that is not a skill, a crew agent the routing file does not
assign, no recommended option) sends the user to a dead end and the widget hides
it. This checker reads the menu text and validates it against the repository
before the question is asked.

Menu format (written to /tmp/opencode/next-step-menu.md):
    ## Where You Are: Production
    Gate: close

    ### → Next up
    - `/dev-story production/epics/core/story-002.md` (recommended)
      Crew: gameplay-programmer, qa-tester

    ### ~ Also available
    - `/gate-check`
      Crew: producer, qa-lead

    ---
    Approaching the **Production → Polish** stage gate → run `/gate-check` when ready.

Rules (every failure is an ERROR):
    - the `## Where You Are:` header is present and names a stage;
    - the `Gate:` marker is close or far, and close requires the gate warning
      line (the line naming the stage gate and /gate-check);
    - every option names a skill (.claude/skills/<id>/SKILL.md) or an agent
      (.claude/agents/<id>.md) in its first backticked token, or one of its crew;
    - no two options name the same action;
    - exactly one option is marked (recommended);
    - every named crew agent is an agent and is listed for that action in
      .claude/skills/next-step/references/agent-routing.md;
    - no template placeholders ([...], <...>, {{...}}, ${...}, TODO, TBD).

The **Nothing right now** stop option is added to the widget, not to the menu.

Usage:
    python3 .claude/scripts/next-step-check.py --report /tmp/opencode/next-step-menu.md
    python3 .claude/scripts/next-step-check.py --report - --root . --strict
    python3 .claude/scripts/next-step-check.py --report menu.md --json

Exit codes: 0 clean (or errors without --strict), 1 with --strict and errors.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROUTING = Path(".claude/skills/next-step/references/agent-routing.md")
SKILLS = Path(".claude/skills")
AGENTS = Path(".claude/agents")
PLACEHOLDER = re.compile(
    r"\{\{[^}]*\}\}|<[^>]+>|\$\{[^}]*\}|\[[^\]]+\]|\bTODO\b|\bTBD\b"
)
OPTION_ACTION = re.compile(r"`([^`]+)`")
RECOMMENDED = re.compile(r"\(recommended\)", re.IGNORECASE)
GATE_WARNING = re.compile(r"stage gate|Approaching", re.IGNORECASE)


def finding(line: int | None, check: str, message: str) -> dict:
    return {"line": line, "level": "error", "check": check, "message": message}


def parse_menu(content: str) -> dict:
    menu = {
        "stage": None,
        "stage_line": None,
        "gate": None,
        "gate_line": None,
        "options": [],
        "gate_warning": None,
        "gate_warning_line": None,
    }
    current = None
    for number, raw in enumerate(content.splitlines(), 1):
        line = raw.rstrip()
        header = re.match(r"^##\s+Where You Are:\s*(.*)$", line)
        if header:
            menu["stage"] = header.group(1).strip()
            menu["stage_line"] = number
            continue
        gate = re.match(r"^Gate:\s*(\S+)\s*$", line, re.IGNORECASE)
        if gate:
            menu["gate"] = gate.group(1).lower()
            menu["gate_line"] = number
            continue
        option = re.match(r"^-\s+(.*)$", line)
        if option:
            current = {
                "line": number,
                "text": option.group(1).strip(),
                "crew": [],
                "crew_line": None,
            }
            menu["options"].append(current)
            continue
        crew = re.match(r"^\s+Crew:\s*(.*)$", line, re.IGNORECASE)
        if crew and current is not None:
            current["crew"] = [
                part.strip() for part in crew.group(1).split(",") if part.strip()
            ]
            current["crew_line"] = number
            continue
        if GATE_WARNING.search(line) and "/gate-check" in line:
            menu["gate_warning"] = line.strip()
            menu["gate_warning_line"] = number
    return menu


def action_id(action: str) -> str:
    parts = action.split()
    return parts[0].lstrip("/").lower() if parts else ""


def action_signature(action: str) -> str:
    return re.sub(r"\s+", " ", action).strip().lower()


def is_skill(root: Path, identifier: str) -> bool:
    return (root / SKILLS / identifier / "SKILL.md").is_file()


def is_agent(root: Path, identifier: str) -> bool:
    return (root / AGENTS / f"{identifier}.md").is_file()


def routing_rows(root: Path) -> list[dict]:
    path = root / ROUTING
    if not path.is_file():
        raise SystemExit(f"next-step-check: no {ROUTING} found under {root}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0].startswith("Step id") or set(cells[0]) <= {"-"}:
            continue
        rows.append(
            {
                "action": cells[0].strip("`"),
                "commands": set(re.findall(r"/[a-z0-9-]+", cells[1])),
                "crew": re.findall(r"`([a-z0-9-]+)`", cells[2]),
            }
        )
    return rows


def rows_for(rows: list[dict], identifier: str) -> list[dict]:
    return [
        row
        for row in rows
        if identifier == row["action"]
        or f"/{identifier}" in row["commands"]
        or identifier in row["crew"]
    ]


def check(root: Path, content: str) -> dict:
    menu = parse_menu(content)
    findings: list[dict] = []
    if menu["stage"] is None:
        findings.append(finding(1, "header", "missing '## Where You Are:' header"))
    elif not menu["stage"]:
        findings.append(finding(menu["stage_line"], "header", "the header names no stage"))
    if menu["gate"] is None:
        findings.append(finding(1, "gate", "missing 'Gate: close|far' line"))
    elif menu["gate"] not in ("close", "far"):
        findings.append(
            finding(
                menu["gate_line"],
                "gate",
                f"Gate must be close or far, got {menu['gate']!r}",
            )
        )

    rows = routing_rows(root)
    seen: dict[str, int] = {}
    recommended: list[int] = []
    for option in menu["options"]:
        match = OPTION_ACTION.search(option["text"])
        if not match:
            findings.append(
                finding(option["line"], "action", "option names no action: wrap it in backticks")
            )
            continue
        action = match.group(1).strip()
        identifier = action_id(action)
        crew = [agent.lower() for agent in option["crew"]]
        if not (is_skill(root, identifier) or is_agent(root, identifier) or identifier in crew):
            findings.append(
                finding(
                    option["line"],
                    "action",
                    f"unknown action: /{identifier} is neither a skill nor an agent",
                )
            )
        signature = action_signature(action)
        if signature in seen:
            findings.append(
                finding(
                    option["line"],
                    "duplicate",
                    f"duplicate option: {action} (first at line {seen[signature]})",
                )
            )
        else:
            seen[signature] = option["line"]
        if RECOMMENDED.search(option["text"]):
            recommended.append(option["line"])
        for agent in option["crew"]:
            if not is_agent(root, agent.lower()):
                findings.append(
                    finding(
                        option["crew_line"],
                        "crew",
                        f"crew agent {agent} is not in .claude/agents/",
                    )
                )
                continue
            matches = rows_for(rows, identifier)
            allowed = {name.lower() for row in matches for name in row["crew"]}
            if not matches:
                findings.append(
                    finding(
                        option["crew_line"],
                        "crew",
                        f"no routing row for {action}, cannot place crew agent {agent}",
                    )
                )
            elif agent.lower() not in allowed:
                findings.append(
                    finding(
                        option["crew_line"],
                        "crew",
                        f"crew agent {agent} is not listed in references/agent-routing.md "
                        f"for {identifier} (routing crew: {', '.join(sorted(allowed)) or 'none'})",
                    )
                )

    if not menu["options"]:
        findings.append(finding(1, "options", "no options: the menu needs at least one action"))
    if not recommended and menu["options"]:
        findings.append(
            finding(menu["options"][0]["line"], "recommended", "no option is marked (recommended)")
        )
    elif len(recommended) > 1:
        for line in recommended[1:]:
            findings.append(
                finding(
                    line,
                    "recommended",
                    f"more than one option is marked (recommended) ({len(recommended)} total)",
                )
            )

    if menu["gate"] == "close" and menu["gate_warning"] is None:
        findings.append(
            finding(
                menu["gate_line"],
                "gate-warning",
                "stage is close to a gate but the warning line is missing: "
                "'Approaching the **A → B** stage gate → run /gate-check when ready.'",
            )
        )

    for number, line in enumerate(content.splitlines(), 1):
        placeholder = PLACEHOLDER.search(line)
        if placeholder:
            findings.append(
                finding(
                    number,
                    "placeholder",
                    f"template placeholder left in: {placeholder.group(0)}",
                )
            )

    findings.sort(key=lambda item: (item["line"] is None, item["line"] or 0))
    return {
        "stage": menu["stage"],
        "gate": menu["gate"],
        "options": len(menu["options"]),
        "findings": findings,
    }


def render_text(report: str, result: dict) -> str:
    lines = [f"next-step-check: {report}"]
    for item in result["findings"]:
        line = "-" if item["line"] is None else str(item["line"])
        lines.append(f"{item['level'].upper():5} {line:>3}  {item['check']}: {item['message']}")
    errors = sum(1 for item in result["findings"] if item["level"] == "error")
    warnings = sum(1 for item in result["findings"] if item["level"] == "warning")
    if result["findings"]:
        lines.append(f"{errors} error(s), {warnings} warning(s)")
    else:
        lines.append(
            f"OK: {result['options']} option(s), stage {result['stage'] or '-'}, "
            f"gate {result['gate'] or '-'}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the /next-step option menu.")
    parser.add_argument("--report", required=True, help="menu markdown file, or - for stdin")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if args.report == "-":
        content = sys.stdin.read()
        label = "<stdin>"
    else:
        path = Path(args.report)
        if not path.is_file():
            raise SystemExit(f"next-step-check: no report at {path}")
        content = path.read_text(encoding="utf-8")
        label = str(path)

    result = check(root, content)
    if args.json:
        print(json.dumps({"report": label, **result}, indent=2))
    else:
        print(render_text(label, result))
    errors = sum(1 for item in result["findings"] if item["level"] == "error")
    return 1 if args.strict and errors else 0


if __name__ == "__main__":
    sys.exit(main())
