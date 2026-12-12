#!/usr/bin/env python3
"""Sync the repository's OpenCode layer into the system-wide installation.

Source of truth: this repository. The script copies generated agents/commands,
upstream skills and Claude agent sources into the system layer, then regenerates
the native files. Run after changing any agent, skill or command:

    python3 .opencode/scripts/sync-system-layer.py

Destinations are configurable: OPENCODE_SYSTEM_DIR for the system layer
(default /etc/opencode) and OPENCODE_RUNTIME_DIR for the app config directory
(default OPENCODE_CONFIG_DIR when set, otherwise ~/.config/opencode). A
destination that does not exist, or a system layer without the native-layer
generator, is skipped with a warning instead of aborting the whole sync.

Copies are merge-based: a manifest records which files this repository
installed, so only those are removed when they disappear from the source. A
user's own agents, skills or plugins in the same directory are never deleted,
and a running OpenCode server cannot leave a half-deleted layer behind.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = Path(os.environ.get("OPENCODE_SYSTEM_DIR", "/etc/opencode"))
RUNTIME = Path(
    os.environ.get("OPENCODE_RUNTIME_DIR")
    or os.environ.get("OPENCODE_CONFIG_DIR")
    or (Path.home() / ".config" / "opencode")
)
MARKER = "## Error-Prevention Rules (non-negotiable)"
MANIFEST = ".ccgs-manifest.json"
# Development artifacts that must never be mirrored into a config directory.
EXCLUDED = {"node_modules", ".git", "__pycache__", ".venv"}


class OwnedSync:
    """Merge a tree into a shared directory, removing only files we installed.

    The manifest at ``destination/.ccgs-manifest.json`` lists the relative
    paths installed by the previous run. Files that are gone from the source
    are deleted one by one (never with ``rmtree``), so unrelated content and a
    half-finished directory survive a failing or interrupted sync.
    """

    def __init__(self, destination: Path, dry_run: bool = False) -> None:
        self.destination = destination
        self.dry_run = dry_run
        self.manifest_path = destination / MANIFEST
        self.previous: set[str] = set()
        if self.manifest_path.is_file():
            try:
                data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                self.previous = {str(item) for item in data}
            except (json.JSONDecodeError, OSError, TypeError):
                self.previous = set()
        self.current: set[str] = set()

    def copy_file(self, source: Path, relative: Path) -> None:
        self.current.add(relative.as_posix())
        if self.dry_run:
            return
        target = self.destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

    def copy_files(self, source: Path, relative: Path, pattern: str = "*") -> int:
        count = 0
        if not source.is_dir():
            return 0
        for path in sorted(source.glob(pattern)):
            if path.is_file():
                self.copy_file(path, relative / path.name)
                count += 1
        return count

    def copy_tree(self, source: Path, relative: Path = Path(".")) -> int:
        count = 0
        if not source.is_dir():
            return 0
        for path in sorted(source.rglob("*")):
            parts = set(path.relative_to(source).parts)
            if path.is_file() and not parts & EXCLUDED:
                self.copy_file(path, relative / path.relative_to(source))
                count += 1
        return count

    def copy_plugins(self, source: Path, relative: Path) -> int:
        """Copy plugin folders only: no package.json, lockfiles or node_modules."""
        count = 0
        if not source.is_dir():
            return 0
        for plugin in sorted(source.iterdir()):
            if plugin.is_dir() and plugin.name not in EXCLUDED:
                count += self.copy_tree(plugin, relative / plugin.name)
        return count

    def _remove(self, item: str) -> bool:
        target = self.destination / item
        try:
            if target.is_file() or target.is_symlink():
                target.unlink()
                parent = target.parent
                while parent != self.destination and parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
                    parent = parent.parent
                return True
        except OSError:
            # A running server may hold or recreate entries; skip quietly.
            return False
        return False

    def finish(self) -> int:
        stale = sorted(self.previous - self.current, reverse=True)
        if self.dry_run:
            return sum(1 for item in stale if (self.destination / item).exists())
        removed = sum(1 for item in stale if self._remove(item))
        self.manifest_path.write_text(
            json.dumps(sorted(self.current), indent=2) + "\n", encoding="utf-8"
        )
        return removed

    def uninstall(self) -> int:
        """Remove every file a previous sync installed, then the manifest."""
        if self.dry_run:
            return sum(1 for item in self.previous if (self.destination / item).exists())
        removed = sum(1 for item in sorted(self.previous, reverse=True) if self._remove(item))
        if self.manifest_path.is_file():
            self.manifest_path.unlink()
        return removed


def has_generator() -> bool:
    return (SYSTEM / "tools/generate-native-layer.py").is_file()


def count_skills() -> int:
    return sum(1 for _ in (ROOT / ".claude/skills").glob("*/SKILL.md"))


def count_plugins() -> int:
    roots = (ROOT / "plugins", ROOT / ".opencode/plugins")
    return sum(
        1
        for root in roots
        if root.is_dir()
        for item in root.iterdir()
        if item.is_dir() and item.name not in EXCLUDED
    )


def sync_system_layer(dry_run: bool = False) -> tuple[int, int, int, int, int, int, int]:
    """Mirror the repository sources into the system layer and regenerate it."""
    sync = OwnedSync(SYSTEM, dry_run=dry_run)
    agents = sync.copy_tree(ROOT / ".claude/agents", Path(".claude/agents"))
    native_agents = sync.copy_tree(ROOT / ".opencode/agents", Path("source/agents"))
    commands = sync.copy_tree(ROOT / ".opencode/commands", Path("source/commands"))
    sync.copy_tree(ROOT / ".claude/skills", Path(".claude/skills"))
    sync.copy_plugins(ROOT / "plugins", Path("plugins"))
    sync.copy_plugins(ROOT / ".opencode/plugins", Path("plugins"))
    sync.copy_files(ROOT / ".opencode/scripts", Path("scripts"), "*.py")
    sync.copy_files(ROOT / ".opencode/config", Path("config"), "*.json")
    skills, plugins = count_skills(), count_plugins()
    cards = 0
    if (ROOT / ".claude/agent-cards").is_dir():
        cards = sync.copy_tree(ROOT / ".claude/agent-cards", Path(".claude/agent-cards"))
    removed = sync.finish()

    if not dry_run:
        subprocess.run([sys.executable, str(SYSTEM / "tools/generate-native-layer.py")], check=True)
    return agents, native_agents, commands, skills, plugins, removed, cards


def sync_runtime_layer(
    source_agents: Path | None = None, dry_run: bool = False
) -> tuple[int, int, int, int, int, int]:
    """Mirror the same layer into the app config dir, hooks included.

    The runtime dir has no ``tools/generate-native-layer.py``, so use the
    already generated native agents from the system layer when it exists and
    fall back to this repository's native layer otherwise. ``opencode.json``
    (MCP servers, permissions, providers) belongs to the person running the
    app and is left untouched.
    """
    sync = OwnedSync(RUNTIME, dry_run=dry_run)
    agent_source = source_agents or ROOT / ".opencode/agents"
    agents = sync.copy_tree(agent_source, Path("agents"))
    if (SYSTEM / ".claude/agent-cards").is_dir():
        sync.copy_tree(SYSTEM / ".claude/agent-cards", Path(".claude/agent-cards"))
    sync.copy_tree(ROOT / ".claude/skills", Path("skills"))
    commands = sync.copy_tree(ROOT / ".opencode/commands", Path("commands"))
    sync.copy_plugins(ROOT / "plugins", Path("plugins"))
    sync.copy_plugins(ROOT / ".opencode/plugins", Path("plugins"))
    skills, plugins = count_skills(), count_plugins()
    scripts = sync.copy_files(ROOT / ".opencode/scripts", Path("scripts"), "*.py")
    config = sync.copy_files(ROOT / ".opencode/config", Path("config"), "*.json")
    # ccgs-bridge resolves <config>/.claude/hooks; without these copies the
    # validators silently no-op in a global install.
    hooks = sync.copy_tree(ROOT / ".claude/hooks", Path(".claude/hooks"))
    helpers = sync.copy_tree(ROOT / ".claude/scripts", Path(".claude/scripts"))
    # config-set.sh and other helpers resolve sibling docs (<config>/.claude/docs);
    # without them the scripts abort in a global install.
    docs = sync.copy_tree(ROOT / ".claude/docs", Path(".claude/docs"))
    instructions = 0
    for source in (
        ROOT / ".opencode/OPENCODE-PORT.md",
        ROOT / "docs/OPENCODE-PORT-REPORT.md",
    ):
        if source.is_file():
            sync.copy_file(source, Path("instructions") / source.name)
            instructions += 1
    removed = sync.finish()
    return agents, skills, commands, plugins, hooks + helpers + docs + scripts + config + instructions, removed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dry-run", action="store_true",
        help="show what would be copied or removed without writing anything",
    )
    parser.add_argument(
        "--uninstall", action="store_true",
        help="remove the files a previous sync installed (from its manifest)",
    )
    args = parser.parse_args(argv)

    if args.uninstall:
        total = 0
        for destination in (SYSTEM, RUNTIME):
            if destination.is_dir():
                removed = OwnedSync(destination, dry_run=args.dry_run).uninstall()
                verb = "would remove" if args.dry_run else "removed"
                print(f"{verb} {removed} files from {destination}")
                total += removed
        if not total:
            print("nothing to uninstall: no manifest found in any destination")
        return

    system_ran = SYSTEM.is_dir() and has_generator()
    runtime_ran = RUNTIME.is_dir()

    if not system_ran:
        if SYSTEM.is_dir():
            print(f"warning: skipping system layer: generator not found in {SYSTEM}")
        else:
            print(f"warning: skipping system layer: {SYSTEM} not found")
    if not runtime_ran:
        print(f"warning: skipping runtime layer: {RUNTIME} not found")
    if not system_ran and not runtime_ran:
        raise SystemExit(
            "no OpenCode destination available: set OPENCODE_SYSTEM_DIR or "
            "OPENCODE_RUNTIME_DIR to an existing directory"
        )

    cards = 0
    if system_ran:
        agents, native_agents, commands, skills, plugins, removed, cards = sync_system_layer(args.dry_run)
        prefix = "dry-run: " if args.dry_run else ""
        print(
            f"{prefix}system layer: {skills} skills, {commands} commands, {plugins} plugins, "
            f"{agents}/{native_agents} agents, {cards} agent cards, {removed} stale files removed "
            f"into {SYSTEM}"
        )
        if not args.dry_run:
            generated = sorted((SYSTEM / "agents").glob("*.md"))
            missing = [path.name for path in generated if MARKER not in path.read_text(encoding="utf-8")]
            if missing:
                raise SystemExit(f"guardrails missing after sync: {missing[:5]}")
            if len(generated) != agents or len(generated) != native_agents:
                raise SystemExit(
                    f"agent count drift: claude={agents} source={native_agents} generated={len(generated)}"
                )
    else:
        agents = len(list((ROOT / ".opencode/agents").glob("*.md")))

    if runtime_ran:
        source_agents = SYSTEM / "agents" if system_ran else ROOT / ".opencode/agents"
        runtime_agents, runtime_skills, runtime_commands, runtime_plugins, extras, runtime_removed = (
            sync_runtime_layer(source_agents, args.dry_run)
        )
        prefix = "dry-run: " if args.dry_run else ""
        print(
            f"{prefix}runtime mirror: {runtime_skills} skills, {runtime_commands} commands, "
            f"{runtime_plugins} plugins, {runtime_agents} agents, {extras} helper files, "
            f"{runtime_removed} stale files removed into {RUNTIME}"
        )
        if not args.dry_run and runtime_agents != agents:
            raise SystemExit(
                f"runtime agent drift: expected={agents} runtime={runtime_agents}"
            )
    else:
        print(f"runtime mirror: skipped - {RUNTIME} not present")


if __name__ == "__main__":
    main()
