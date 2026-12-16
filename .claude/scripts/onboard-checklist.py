#!/usr/bin/env python3
"""Role-specific onboarding checklist for /onboard.

/onboard's onboarding document says what a role needs in prose. This script turns
that into a checklist a new contributor can work through: which documents to
read, which skills and scripts to run, and which agents the role coordinates
with. Every item is checked against the project tree and marked with what was
actually found, so a missing document or skill is named instead of being
quietly dropped.

Role table (see ROLES below; an unknown role falls back to general and the
output says so):
    programmer, designer, qa, producer, artist, writer, general

Aliases map a concrete title ("gameplay-programmer", "level designer",
"qa-tester", "art-director") to one table row; see ROLE_ALIASES.

Usage:
    python3 .claude/scripts/onboard-checklist.py
    python3 .claude/scripts/onboard-checklist.py --role programmer
    python3 .claude/scripts/onboard-checklist.py --role "level designer" --json
    python3 .claude/scripts/onboard-checklist.py --role qa --root /path/to/project

Exit codes: 0 done, 1 the root is missing or unreadable (argparse uses 2 for a
usage error).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# The documented role table. Each role maps to:
#   read: project paths the role needs (EXISTS / MISSING by file check)
#   run:  skills or scripts the role uses (AVAILABLE when the skill folder or
#         the script exists, NOT FOUND otherwise)
#   know: agents the role coordinates with (REGISTERED when the agent file
#         exists, NOT FOUND otherwise)
# The table is data, not a prompt: edit it here when the studio's roles change.
ROLES: dict[str, dict] = {
    "programmer": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            ".claude/docs/coding-standards.md",
            ".claude/rules/test-standards.md",
            ".claude/docs/run-and-observe.md",
            "docs/architecture",
            "docs/architecture/control-manifest.md",
            "design/gdd/systems-index.md",
            "project.yaml",
        ),
        "run": (
            {"label": "/story-readiness", "skill": "story-readiness"},
            {"label": "/dev-story", "skill": "dev-story"},
            {"label": "/story-done", "skill": "story-done"},
            {"label": "/code-review", "skill": "code-review"},
            {"label": "/smoke-check", "skill": "smoke-check"},
            {"label": "/test-setup", "skill": "test-setup"},
            {"label": "test runner", "script": ".claude/scripts/test-run.sh"},
        ),
        "know": (
            "lead-programmer",
            "gameplay-programmer",
            "engine-programmer",
            "technical-director",
            "qa-tester",
            "technical-artist",
        ),
    },
    "designer": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            "design/CLAUDE.md",
            "design/game-brief.md",
            "design/gdd/systems-index.md",
            "design/registry/entities.yaml",
            "docs/architecture/control-manifest.md",
            "production/sprints",
        ),
        "run": (
            {"label": "/map-systems", "skill": "map-systems"},
            {"label": "/design-system", "skill": "design-system"},
            {"label": "/quick-design", "skill": "quick-design"},
            {"label": "/design-review", "skill": "design-review"},
            {"label": "/review-all-gdds", "skill": "review-all-gdds"},
            {"label": "/balance-check", "skill": "balance-check"},
            {"label": "/consistency-check", "skill": "consistency-check"},
        ),
        "know": (
            "game-designer",
            "systems-designer",
            "creative-director",
            "economy-designer",
            "narrative-director",
            "ux-designer",
            "qa-lead",
        ),
    },
    "qa": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            ".claude/rules/test-standards.md",
            "tests",
            "production/sprints",
            "production/qa",
            "docs/architecture/control-manifest.md",
        ),
        "run": (
            {"label": "/test-setup", "skill": "test-setup"},
            {"label": "/qa-plan", "skill": "qa-plan"},
            {"label": "/smoke-check", "skill": "smoke-check"},
            {"label": "/regression-suite", "skill": "regression-suite"},
            {"label": "/playtest-report", "skill": "playtest-report"},
            {"label": "/bug-triage", "skill": "bug-triage"},
            {"label": "/story-readiness", "skill": "story-readiness"},
            {"label": "/gate-check", "skill": "gate-check"},
        ),
        "know": (
            "qa-lead",
            "qa-tester",
            "lead-programmer",
            "producer",
            "performance-analyst",
            "accessibility-specialist",
        ),
    },
    "producer": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            "project.yaml",
            "production/sprints",
            "production/sprint-status.yaml",
            "production/milestones",
            "production/gate-checks",
            "CHANGELOG.md",
        ),
        "run": (
            {"label": "/sprint-plan", "skill": "sprint-plan"},
            {"label": "/sprint-status", "skill": "sprint-status"},
            {"label": "/milestone-review", "skill": "milestone-review"},
            {"label": "/gate-check", "skill": "gate-check"},
            {"label": "/retrospective", "skill": "retrospective"},
            {"label": "/scope-check", "skill": "scope-check"},
            {"label": "/release-checklist", "skill": "release-checklist"},
            {"label": "/next-step", "skill": "next-step"},
        ),
        "know": (
            "producer",
            "creative-director",
            "technical-director",
            "qa-lead",
            "release-manager",
        ),
    },
    "artist": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            "design/art-bible.md",
            "design/gdd/systems-index.md",
            "docs/architecture",
            "docs/engine-reference",
            "assets",
        ),
        "run": (
            {"label": "/art-bible", "skill": "art-bible"},
            {"label": "/asset-spec", "skill": "asset-spec"},
            {"label": "/asset-audit", "skill": "asset-audit"},
            {"label": "/ux-design", "skill": "ux-design"},
            {"label": "/ux-review", "skill": "ux-review"},
        ),
        "know": (
            "art-director",
            "technical-artist",
            "ux-designer",
            "accessibility-specialist",
            "sound-designer",
        ),
    },
    "writer": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            "design/CLAUDE.md",
            "design/narrative",
            "design/gdd/systems-index.md",
            "design/registry/entities.yaml",
            ".claude/rules/narrative.md",
        ),
        "run": (
            {"label": "/team-narrative", "skill": "team-narrative"},
            {"label": "/consistency-check", "skill": "consistency-check"},
            {"label": "/localize", "skill": "localize"},
            {"label": "/design-system", "skill": "design-system"},
        ),
        "know": (
            "narrative-director",
            "writer",
            "world-builder",
            "localization-lead",
            "level-designer",
        ),
    },
    "general": {
        "read": (
            "AGENTS.md",
            "CLAUDE.md",
            "README.md",
            "project.yaml",
            "design/game-brief.md",
            "docs/architecture",
        ),
        "run": (
            {"label": "/start", "skill": "start"},
            {"label": "/next-step", "skill": "next-step"},
            {"label": "/project-stage-detect", "skill": "project-stage-detect"},
            {"label": "/brainstorm", "skill": "brainstorm"},
            {"label": "/onboard", "skill": "onboard"},
        ),
        "know": (
            "creative-director",
            "technical-director",
            "producer",
        ),
    },
}

# A concrete title is matched against these aliases; longer aliases win, and a
# tie resolves to the earlier row of ROLES (so "ux-designer" is a designer).
ROLE_ALIASES: dict[str, tuple[str, ...]] = {
    "programmer": ("programmer", "programming", "developer", "engineer", "code"),
    "designer": ("designer", "design", "gdd"),
    "qa": ("qa", "tester", "test", "quality"),
    "producer": ("producer", "production", "project-manager", "sprint"),
    "artist": ("artist", "technical-artist", "art-director", "sound-designer", "art", "ux", "ui"),
    "writer": ("writer", "narrative", "world-builder", "localization", "lore"),
    "general": ("general", "all"),
}


def resolve_role(requested: str | None) -> dict:
    """Map a concrete role title to one row of ROLES, or fall back to general."""
    if not requested:
        return {"role": "general", "requested": None, "fallback": False,
                "reason": "No role given; using the general checklist."}
    normalized = re.sub(r"[^a-z0-9]+", "-", requested.lower()).strip("-")
    if normalized in ROLES:
        return {"role": normalized, "requested": requested, "fallback": False, "reason": ""}
    scores = {}
    for role, aliases in ROLE_ALIASES.items():
        score = 0
        for alias in aliases:
            if re.search(rf"(^|-){re.escape(alias)}(-|$)", normalized):
                score += len(alias.split("-"))
        if score:
            scores[role] = score
    if not scores:
        return {
            "role": "general",
            "requested": requested,
            "fallback": True,
            "reason": f"`{requested}` is not in the role table; using `general`.",
        }
    order = list(ROLES)
    role = max(order, key=lambda name: (scores.get(name, 0), -order.index(name)))
    return {"role": role, "requested": requested, "fallback": False, "reason": ""}


def check_run(root: Path, item: dict) -> dict:
    checks = []
    if item.get("skill"):
        checks.append((f"skill `{item['skill']}`", root / ".claude/skills" / item["skill"] / "SKILL.md"))
    if item.get("script"):
        checks.append((f"script `{item['script']}`", root / item["script"]))
    available = any(path.exists() for _, path in checks)
    return {
        "label": item["label"],
        "skill": item.get("skill"),
        "script": item.get("script"),
        "status": "AVAILABLE" if available else "NOT FOUND",
        "checked": [label for label, _ in checks],
    }


def build_checklist(root: Path, requested: str | None) -> dict:
    resolved = resolve_role(requested)
    definition = ROLES[resolved["role"]]
    read = [
        {"path": path, "status": "EXISTS" if (root / path).exists() else "MISSING"}
        for path in definition["read"]
    ]
    run_items = [check_run(root, item) for item in definition["run"]]
    know = []
    for agent in definition["know"]:
        relative = f".claude/agents/{agent}.md"
        know.append(
            {
                "agent": agent,
                "file": relative,
                "status": "REGISTERED" if (root / relative).is_file() else "NOT FOUND",
            }
        )

    not_found = []
    for item in read:
        if item["status"] != "EXISTS":
            not_found.append({"group": "Read", "status": item["status"], "item": item["path"]})
    for item in run_items:
        if item["status"] != "AVAILABLE":
            not_found.append(
                {"group": "Run", "status": item["status"], "item": item["label"],
                 "checked": item["checked"]}
            )
    for item in know:
        if item["status"] != "REGISTERED":
            not_found.append(
                {"group": "Know", "status": item["status"], "item": item["agent"],
                 "checked": [item["file"]]}
            )

    exists = sum(1 for item in read if item["status"] == "EXISTS")
    available = sum(1 for item in run_items if item["status"] == "AVAILABLE")
    registered = sum(1 for item in know if item["status"] == "REGISTERED")
    total = len(read) + len(run_items) + len(know)
    found = exists + available + registered
    return {
        "root": str(root),
        "requested_role": requested,
        "role": resolved["role"],
        "fallback": resolved["fallback"],
        "fallback_reason": resolved["reason"],
        "role_table": list(ROLES),
        "read": read,
        "run": run_items,
        "know": know,
        "summary": {
            "read": {"exists": exists, "missing": len(read) - exists},
            "run": {"available": available, "not_found": len(run_items) - available},
            "know": {"registered": registered, "not_found": len(know) - registered},
            "total": total,
            "found": found,
            "not_found": total - found,
        },
        "not_found": not_found,
    }


def render_markdown(data: dict) -> str:
    lines = [f"# Onboarding checklist: {data['role']}", ""]
    requested = data["requested_role"]
    if requested and requested != data["role"]:
        lines.append(f"Role: `{data['role']}` (requested `{requested}`).")
    else:
        lines.append(f"Role: `{data['role']}`.")
    if data["fallback"]:
        lines.append("")
        lines.append(data["fallback_reason"])
    lines.append("")
    lines.append("Role table: " + ", ".join(f"`{name}`" for name in data["role_table"]) + ".")
    lines.append("")

    lines.append("## Read")
    lines.append("")
    for item in data["read"]:
        box = "x" if item["status"] == "EXISTS" else " "
        lines.append(f"- [{box}] {item['status']} `{item['path']}`")
    lines.append("")

    lines.append("## Run")
    lines.append("")
    for item in data["run"]:
        box = "x" if item["status"] == "AVAILABLE" else " "
        checked = ", ".join(item["checked"]) if item["checked"] else "nothing to check"
        lines.append(f"- [{box}] {item['status']} `{item['label']}` ({checked})")
    lines.append("")

    lines.append("## Know")
    lines.append("")
    for item in data["know"]:
        box = "x" if item["status"] == "REGISTERED" else " "
        lines.append(f"- [{box}] {item['status']} `{item['agent']}` (`{item['file']}`)")
    lines.append("")

    summary = data["summary"]
    lines.append("## Summary")
    lines.append("")
    lines.append(
        f"Summary: {summary['found']} of {summary['total']} items found, "
        f"{summary['not_found']} NOT FOUND."
    )
    lines.append("")
    lines.append("| Group | Found | Not found |")
    lines.append("|-------|-------|-----------|")
    lines.append(f"| Read | {summary['read']['exists']} EXISTS | {summary['read']['missing']} MISSING |")
    lines.append(
        f"| Run | {summary['run']['available']} AVAILABLE | {summary['run']['not_found']} NOT FOUND |"
    )
    lines.append(
        f"| Know | {summary['know']['registered']} REGISTERED | "
        f"{summary['know']['not_found']} NOT FOUND |"
    )
    lines.append(f"| **Total** | **{summary['found']}** | **{summary['not_found']}** |")
    lines.append("")

    lines.append("## NOT FOUND")
    lines.append("")
    if not data["not_found"]:
        lines.append("None: every checklist item was found.")
    else:
        for item in data["not_found"]:
            detail = f" (checked {', '.join(item['checked'])})" if item.get("checked") else ""
            lines.append(f"- {item['group']}: `{item['item']}` — {item['status']}{detail}")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Role-specific onboarding checklist.")
    parser.add_argument("--role", default="general", help="role or area, e.g. programmer, qa, 'level designer'")
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument("--json", action="store_true", help="print the checklist as JSON")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"onboard-checklist: root is not a directory: {args.root}")

    data = build_checklist(root, args.role)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
