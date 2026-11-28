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


def main() -> None:
    if not SYSTEM.is_dir():
        raise SystemExit(f"system directory not found: {SYSTEM}")
    if not (SYSTEM / "tools/generate-native-layer.py").is_file():
        raise SystemExit(f"generator not found in {SYSTEM}")

    claude_agents = sync_markdown(ROOT / ".claude/agents", SYSTEM / ".claude/agents")
    native_agents = sync_markdown(ROOT / ".opencode/agents", SYSTEM / "source/agents")
    commands = sync_markdown(ROOT / ".opencode/commands", SYSTEM / "source/commands")
    skills = sync_tree(ROOT / ".claude/skills", SYSTEM / ".claude/skills")
    plugins = sync_plugins(ROOT / "plugins", SYSTEM / "plugins")
    scripts = sync_files(ROOT / ".opencode/scripts", SYSTEM / "scripts", "*.py")
    config = sync_files(ROOT / ".opencode/config", SYSTEM / "config", "*.json")

    subprocess.run([sys.executable, str(SYSTEM / "tools/generate-native-layer.py")], check=True)

    generated = sorted((SYSTEM / "agents").glob("*.md"))
    missing = [path.name for path in generated if MARKER not in path.read_text(encoding="utf-8")]
    if missing:
        raise SystemExit(f"guardrails missing after sync: {missing[:5]}")
    if len(generated) != claude_agents or len(generated) != native_agents:
        raise SystemExit(
            f"agent count drift: claude={claude_agents} source={native_agents} generated={len(generated)}"
        )

    print(
        f"synced {skills} skills, {commands} commands, {plugins} plugins, "
        f"{scripts} scripts, {config} config files, "
        f"{claude_agents}/{native_agents}/{len(generated)} agents into {SYSTEM}"
    )


if __name__ == "__main__":
    main()
