#!/usr/bin/env python3
"""Sync the repository's OpenCode layer into the system-wide installation.

Source of truth: this repository. The script copies generated agents/commands,
upstream skills and Claude agent sources into the system layer, then regenerates
the native files. Run after changing any agent, skill or command:

    python3 .opencode/scripts/sync-system-layer.py

Override the destination with OPENCODE_SYSTEM_DIR when testing elsewhere.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = Path(os.environ.get("OPENCODE_SYSTEM_DIR", "/etc/opencode"))
# OpenCode Mobile keeps a second, app-owned config directory. When both exist
# they must carry the same layer; otherwise a session started from the app sees
# an older copy (for example 80 skills / 89 agents vs 81 / 91 here).
RUNTIME = Path(os.environ.get(
    "OPENCODE_RUNTIME_DIR", "/root/.oc-opencode2/config/opencode"
))
MARKER = "## Error-Prevention Rules (non-negotiable)"


def sync_markdown(source: Path, destination: Path) -> int:
    destination.mkdir(parents=True, exist_ok=True)
    for stale in destination.glob("*.md"):
        stale.unlink()
    paths = sorted(source.glob("*.md"))
    for path in paths:
        shutil.copy2(path, destination / path.name)
    return len(paths)


def sync_tree(source: Path, destination: Path) -> int:
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    return sum(1 for _ in source.glob("*/SKILL.md"))


def sync_plugins(source: Path, destination: Path) -> int:
    """Copy only plugin folders owned by the repo; keep other system plugins."""
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    for plugin in sorted(p for p in source.iterdir() if p.is_dir()):
        target = destination / plugin.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(plugin, target)
        count += 1
    return count


def sync_files(source: Path, destination: Path, pattern: str = "*") -> int:
    """Copy flat files such as scripts and config; keep unrelated system files."""
    if not source.is_dir():
        return 0
    destination.mkdir(parents=True, exist_ok=True)
    paths = sorted(p for p in source.glob(pattern) if p.is_file())
    for path in paths:
        shutil.copy2(path, destination / path.name)
    return len(paths)


def sync_runtime_layer() -> tuple[int, int, int]:
    """Mirror the same layer into the app's runtime config dir when present.

    The runtime dir has no `tools/generate-native-layer.py`, so copy the already
    generated native layer from SYSTEM instead of the upstream Claude files:
    OpenCode V2 rejects the Claude `tools: Read, Glob, ...` frontmatter and would
    skip every agent (404). Skills are upstream copies; commands are native.
    `opencode.json` (MCP servers, permissions, providers) is left untouched — it
    belongs to the person running the app.
    """
    if not RUNTIME.is_dir():
        return 0, 0, 0
    agents = sync_markdown(SYSTEM / "agents", RUNTIME / "agents")
    if (SYSTEM / ".claude/agent-cards").is_dir():
        sync_tree(SYSTEM / ".claude/agent-cards", RUNTIME / ".claude/agent-cards")
    skills = sync_tree(ROOT / ".claude/skills", RUNTIME / "skills")
    commands = sync_markdown(ROOT / ".opencode/commands", RUNTIME / "commands")
    sync_plugins(ROOT / "plugins", RUNTIME / "plugins")
    sync_files(ROOT / ".opencode/scripts", RUNTIME / "scripts", "*.py")
    sync_files(ROOT / ".opencode/config", RUNTIME / "config", "*.json")
    instructions = RUNTIME / "instructions"
    instructions.mkdir(parents=True, exist_ok=True)
    for source in (
        ROOT / ".opencode/OPENCODE-PORT.md",
        ROOT / "docs/OPENCODE-PORT-REPORT.md",
    ):
        if source.is_file():
            shutil.copy2(source, instructions / source.name)
    return agents, skills, commands


def main() -> None:
    if not SYSTEM.is_dir():
        raise SystemExit(f"system directory not found: {SYSTEM}")
    if not (SYSTEM / "tools/generate-native-layer.py").is_file():
        raise SystemExit(f"generator not found in {SYSTEM}")

    claude_agents = sync_markdown(ROOT / ".claude/agents", SYSTEM / ".claude/agents")
    if (ROOT / ".claude/agent-cards").is_dir():
        dest_cards = SYSTEM / ".claude/agent-cards"
        if dest_cards.exists():
            shutil.rmtree(dest_cards)
        shutil.copytree(ROOT / ".claude/agent-cards", dest_cards)
        agent_cards = sum(1 for _ in dest_cards.glob("*.md"))
    else:
        agent_cards = 0
    native_agents = sync_markdown(ROOT / ".opencode/agents", SYSTEM / "source/agents")
    commands = sync_markdown(ROOT / ".opencode/commands", SYSTEM / "source/commands")
    skills = sync_tree(ROOT / ".claude/skills", SYSTEM / ".claude/skills")
    plugins = sync_plugins(ROOT / "plugins", SYSTEM / "plugins")
    scripts = sync_files(ROOT / ".opencode/scripts", SYSTEM / "scripts", "*.py")
    config = sync_files(ROOT / ".opencode/config", SYSTEM / "config", "*.json")

    subprocess.run([sys.executable, str(SYSTEM / "tools/generate-native-layer.py")], check=True)

    runtime_agents, runtime_skills, runtime_commands = sync_runtime_layer()

    generated = sorted((SYSTEM / "agents").glob("*.md"))
    missing = [path.name for path in generated if MARKER not in path.read_text(encoding="utf-8")]
    if missing:
        raise SystemExit(f"guardrails missing after sync: {missing[:5]}")
    if len(generated) != claude_agents or len(generated) != native_agents:
        raise SystemExit(
            f"agent count drift: claude={claude_agents} source={native_agents} generated={len(generated)}"
        )
    if RUNTIME.is_dir():
        runtime_generated = sorted((RUNTIME / "agents").glob("*.md"))
        if len(runtime_generated) != claude_agents:
            raise SystemExit(
                f"runtime agent drift: claude={claude_agents} runtime={len(runtime_generated)}"
            )

    print(
        f"synced {skills} skills, {commands} commands, {plugins} plugins, "
        f"{scripts} scripts, {config} config files, {agent_cards} agent cards, "
        f"{claude_agents}/{native_agents}/{len(generated)} agents into {SYSTEM}"
    )
    if runtime_agents or runtime_skills or runtime_commands:
        print(
            f"runtime mirror: {runtime_skills} skills, {runtime_commands} commands, "
            f"{runtime_agents} agents into {RUNTIME}"
        )
    else:
        print(f"runtime mirror: skipped — {RUNTIME} not present")


if __name__ == "__main__":
    main()
