#!/usr/bin/env python3
"""Cross-check the studio catalog against the project tree.

studio-tests/catalog.yaml is the registry behind /skill-test: every skill and
agent the studio ships should be listed there, and every listed name should
still exist. The tree drifts in both directions (a new skill never registered,
a renamed agent left behind), and an empty catalog silently "passes" every
check, so this script compares both sides, reports each direction, and refuses
to call an empty catalog consistent.

What is checked:
    - .claude/skills/*/SKILL.md vs catalog skills: on disk but not listed, and
      listed but no folder;
    - every on-disk skill has a generated .opencode/commands/<id>.md (warning:
      the command layer is generated, run .opencode/scripts/generate-opencode-layer.py);
    - .claude/agents/*.md vs catalog agents: the same two directions;
    - references/agent-routing.md crew cells naming an agent that does not
      exist (error), and on-disk agents never routed (info);
    - duplicate names inside the catalog.

An empty or missing catalog is reported and exits 2, never "all consistent".

Usage:
    python3 .claude/scripts/catalog-check.py
    python3 .claude/scripts/catalog-check.py --root . --strict
    python3 .claude/scripts/catalog-check.py --json

Exit codes: 0 clean or non-strict, 1 errors with --strict, 2 catalog missing
or empty.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CATALOG = Path("studio-tests/catalog.yaml")
ROUTING = Path(".claude/skills/next-step/references/agent-routing.md")
# Legacy aliases kept for compatibility: they live in .claude/skills/ but are
# deliberately not part of the 80 current skills the catalog registers.
LEGACY_ALIASES = {"changelog", "help", "settings"}
SKILLS = Path(".claude/skills")
AGENTS = Path(".claude/agents")
COMMANDS = Path(".opencode/commands")
LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}


def finding(level: str, check: str, message: str) -> dict:
    return {"level": level, "check": check, "message": message}


def parse_catalog(path: Path) -> dict[str, list[str]]:
    """Read the skills and agents name lists with a line-based YAML subset."""
    sections: dict[str, list[str]] = {"skills": [], "agents": []}
    if not path.is_file():
        return sections
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        section = re.match(r"^(skills|agents):\s*$", line)
        if section:
            current = section.group(1)
            continue
        item = re.match(r"^-\s+name:\s*(.+)$", line)
        if item and current:
            name = item.group(1).split("#", 1)[0].strip().strip("\"'")
            if name:
                sections[current].append(name)
            continue
        if raw[:1] not in ("", " ", "\t"):
            current = None
    return sections


def disk_names(directory: Path, pattern: str, attribute: str) -> list[str]:
    if not directory.is_dir():
        return []
    names = []
    for path in sorted(directory.glob(pattern)):
        value = path.parent.name if attribute == "parent" else path.stem
        names.append(value)
    return names


def routing_agents(path: Path) -> set[str]:
    """Agents named in the crew column of the routing table."""
    found: set[str] = set()
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0].startswith("Step id") or set(cells[0]) <= {"-"}:
            continue
        found.update(re.findall(r"`([a-z0-9-]+)`", cells[2]))
    return found


def check(root: Path) -> dict:
    catalog = parse_catalog(root / CATALOG)
    skills = disk_names(root / SKILLS, "*/SKILL.md", "parent")
    agents = disk_names(root / AGENTS, "*.md", "stem")
    findings: list[dict] = []

    for section, disk, label, folder in (
        ("skills", skills, "skill", ".claude/skills/{}/SKILL.md"),
        ("agents", agents, "agent", ".claude/agents/{}.md"),
    ):
        listed = catalog[section]
        for name in sorted(set(disk) - set(listed)):
            legacy = label == "skill" and name in LEGACY_ALIASES
            findings.append(
                finding(
                    "info" if legacy else "error",
                    f"{label}-not-in-catalog",
                    f"{name} is on disk but not in {CATALOG}"
                    + (" (legacy alias — expected)" if legacy else ""),
                )
            )
        for name in sorted(set(listed) - set(disk)):
            findings.append(
                finding(
                    "error",
                    f"catalog-{label}-missing",
                    f"{name} is in {CATALOG} but {folder.format(name)} does not exist",
                )
            )
        seen: dict[str, int] = {}
        for name in listed:
            seen[name] = seen.get(name, 0) + 1
        for name in sorted(item for item, count in seen.items() if count > 1):
            findings.append(
                finding(
                    "error",
                    "catalog-duplicate",
                    f"duplicate {label} name in catalog: {name} ({seen[name]} entries)",
                )
            )

    for name in skills:
        command = root / COMMANDS / f"{name}.md"
        if not command.is_file():
            findings.append(
                finding(
                    "warning",
                    "command-missing",
                    f"{command.relative_to(root)} is missing: "
                    "run .opencode/scripts/generate-opencode-layer.py",
                )
            )

    routing = root / ROUTING
    if routing.is_file():
        routed = routing_agents(routing)
        for name in sorted(routed - set(agents)):
            findings.append(
                finding(
                    "error",
                    "routing-agent-missing",
                    f"{ROUTING} routes agent {name}, but .claude/agents/{name}.md does not exist",
                )
            )
        for name in sorted(set(agents) - routed):
            findings.append(
                finding(
                    "info",
                    "agent-never-routed",
                    f"{name} is never routed in {ROUTING}",
                )
            )
    else:
        findings.append(
            finding("warning", "routing-missing", f"{ROUTING} not found: routing checks skipped")
        )

    findings.sort(
        key=lambda item: (LEVEL_ORDER[item["level"]], item["check"], item["message"])
    )
    counts = {
        level: sum(1 for item in findings if item["level"] == level)
        for level in ("error", "warning", "info")
    }
    return {
        "empty": not catalog["skills"] and not catalog["agents"],
        "skills": {"disk": len(skills), "catalog": len(catalog["skills"])},
        "agents": {"disk": len(agents), "catalog": len(catalog["agents"])},
        "findings": findings,
        "counts": counts,
    }


def render_text(root: Path, result: dict) -> str:
    lines = [f"catalog-check: {root}"]
    for item in result["findings"]:
        lines.append(f"{item['level'].upper():7} {item['check']}: {item['message']}")
    counts = result["counts"]
    if result["findings"]:
        lines.append(
            f"{counts['error']} error(s), {counts['warning']} warning(s), {counts['info']} info"
        )
    else:
        lines.append(
            f"OK: {result['skills']['disk']} skill(s), {result['agents']['disk']} agent(s), "
            "catalog matches the tree"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cross-check the studio catalog against the project tree."
    )
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    result = check(root)
    if result["empty"]:
        message = f"catalog-check: {CATALOG} is missing or empty: no skills or agents listed"
        if args.json:
            print(
                json.dumps(
                    {
                        "root": str(root),
                        "catalog": str(root / CATALOG),
                        "skills": result["skills"],
                        "agents": result["agents"],
                        "findings": [
                            finding("error", "catalog-empty", message)
                        ],
                        "counts": {"error": 1, "warning": 0, "info": 0},
                    },
                    indent=2,
                )
            )
        print(message, file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "catalog": str(root / CATALOG),
                    "skills": result["skills"],
                    "agents": result["agents"],
                    "findings": result["findings"],
                    "counts": result["counts"],
                },
                indent=2,
            )
        )
    else:
        print(render_text(root, result))
    return 1 if args.strict and result["counts"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
