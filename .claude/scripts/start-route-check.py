#!/usr/bin/env python3
"""Compare the route /start chose with the one the project tree implies.

/start asks a few questions and then lays out a path. The answers are the
authority, but the tree is evidence, and the two can drift: a project with code
on disk is not at "brainstorm", and a record that says Production while no
story exists is stale. This script derives the expected route from the tree
alone (no model), reconstructs the route recorded in the intake file, and
reports MATCH or the first divergent step.

Derivation order (first match wins):
    code root has 10+ source files   -> /reverse-document
    no brief (game-brief or concept) -> /brainstorm
    no engine configured            -> /setup-engine
    production/epics has stories    -> /dev-story
    otherwise                       -> the first incomplete step of the
                                       minimal path, or of the ladder

Signals come from .claude/scripts/project-state.sh when it exists (parsed from
its TSV rows); otherwise from the same files read directly: project.yaml's
engine.name, the code root's source files, design/game-brief.md or
design/gdd/game-concept.md, design/gdd/*.md, docs/architecture/adr-*.md,
production/epics/**/story-*.md and production/sprints/*.md. `source_files`
unknown is never treated as 10+.

The record (production/session-state/intake.json, written by start-intake.py)
supplies what the tree cannot show: `path` (minimal or the ladder) and
`project_kind` (app/tool hides the game-only steps). Its `stage` and `engine`
mark the steps already done. This script only reads the record, never edits it.

Usage:
    python3 .claude/scripts/start-route-check.py
    python3 .claude/scripts/start-route-check.py --root . --json

Exit codes: 0 printed the comparison, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RECORD = "production/session-state/intake.json"
STAGES = (
    "Concept",
    "Systems Design",
    "Technical Setup",
    "Pre-Production",
    "Production",
    "Polish",
    "Release",
)
PATHS = ("minimal", "standard", "full")
MINIMAL = ["setup-engine", "brainstorm", "create-stories", "dev-story"]
LADDER = [
    "setup-engine",
    "brainstorm",
    "prototype",
    "art-bible",
    "map-systems",
    "gate-check",
    "design-system",
    "review-all-gdds",
    "gate-check",
    "create-architecture",
    "architecture-decision",
    "architecture-review",
    "create-control-manifest",
    "ux-design",
    "test-setup",
    "gate-check",
    "create-epics",
    "create-stories",
    "sprint-plan",
    "gate-check",
    "dev-story",
]
# The work each stage leaves behind; a recorded stage marks the earlier ones done.
STAGE_GROUPS = {
    "Concept": {"setup-engine", "brainstorm", "prototype", "reverse-document", "art-bible", "map-systems"},
    "Systems Design": {"design-system", "review-all-gdds"},
    "Technical Setup": {
        "create-architecture",
        "architecture-decision",
        "architecture-review",
        "create-control-manifest",
        "ux-design",
        "test-setup",
    },
    "Pre-Production": {"create-epics", "create-stories", "sprint-plan"},
    "Production": {"dev-story"},
    "Polish": {"vertical-slice", "playtest-report", "design-review"},
    "Release": set(),
}
# The documented game-only list, the same one start-check.py uses.
GAME_ONLY = ("prototype", "design-system", "map-systems", "create-architecture", "gate-check")
GAME_ONLY_PREFIXES = ("team-",)
SOURCE_EXTENSIONS = (".gd", ".cs", ".cpp", ".c", ".h", ".hpp", ".rs", ".py", ".js", ".ts")
SOURCE_SKIP = {
    ".claude",
    ".git",
    "production",
    "design",
    "docs",
    "tests",
    "studio-tests",
    "prototypes",
    "tools",
    "node_modules",
    "dist",
}
SRC_MIN = 10


def as_int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def source_count(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def is_game_only(name: str) -> bool:
    return name in GAME_ONLY or name.startswith(GAME_ONLY_PREFIXES)


def path_steps(path: str, project_kind: str = "game") -> list[str]:
    if path == "minimal":
        steps = list(MINIMAL)
    else:
        steps = list(LADDER)
        if path == "full":
            steps.insert(steps.index("sprint-plan"), "vertical-slice")
            steps.insert(steps.index("sprint-plan"), "playtest-report")
            steps.insert(steps.index("design-system") + 1, "design-review")
    # gate-check is a checkpoint between stages, not a step of the route.
    steps = [step for step in steps if step != "gate-check"]
    if project_kind == "app/tool":
        steps = [step for step in steps if not is_game_only(step)]
    return steps


def first_incomplete(path: str, done: set[str], project_kind: str) -> str | None:
    for step in path_steps(path, project_kind):
        if step not in done:
            return step
    return None


def build_route(entry: str | None, path: str, done: set[str], project_kind: str) -> list[str]:
    if entry is None:
        return []
    steps = path_steps(path, project_kind)
    if entry in steps:
        position = steps.index(entry)
    elif entry == "reverse-document" and "brainstorm" in steps:
        position = steps.index("brainstorm")
    else:
        position = 0
    route = [entry]
    # With no engine set, /setup-engine follows the brief step (SKILL.md Phase 6).
    if "setup-engine" not in done and "setup-engine" not in route:
        route.append("setup-engine")
    for step in steps[position:]:
        if step not in done and step not in route:
            route.append(step)
    return route


# --- signals ---------------------------------------------------------------


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_project_state(root: Path) -> dict[str, str] | None:
    script = root / ".claude/scripts/project-state.sh"
    if not script.is_file():
        return None
    try:
        result = subprocess.run(
            ["bash", str(script), "--root", str(root)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    rows: dict[str, str] = {}
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        rows[parts[0]] = "" if parts[1] == "-" else parts[1]
    return rows


def yaml_engine(root: Path) -> str:
    for name in ("project.local.yaml", "project.yaml"):
        path = root / name
        if not path.is_file():
            continue
        inside = False
        for line in read_text(path).splitlines():
            if re.match(r"^engine:\s*(#.*)?$", line):
                inside = True
                continue
            if inside:
                match = re.match(r"^\s+name:\s*[\"']?([^\"'\s#]+)", line)
                if match:
                    return match.group(1)
                if re.match(r"^\S", line):
                    inside = False
    return ""


def fallback_code_root(root: Path) -> str:
    for name in ("src", "Assets", "Source"):
        if (root / name).is_dir():
            return name
    return ""


def count_sources(root: Path, code_root: str) -> int | str:
    if not code_root:
        return "unknown"
    base = root / code_root
    if not base.is_dir():
        return "unknown"
    total = 0
    for path in base.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SOURCE_EXTENSIONS:
            continue
        if code_root == "." and any(
            part in SOURCE_SKIP for part in path.relative_to(root).parts[:-1]
        ):
            continue
        total += 1
    return total


def count_files(directory: Path, pattern: str, recursive: bool = False) -> int:
    if not directory.is_dir():
        return 0
    matches = directory.rglob(pattern) if recursive else directory.glob(pattern)
    return sum(1 for path in matches if path.is_file())


def fallback_signals(root: Path) -> dict:
    code_root = fallback_code_root(root)
    concept = ""
    for name in ("design/gdd/game-concept.md", "design/game-brief.md"):
        if (root / name).is_file():
            concept = name
            break
    return {
        "engine": yaml_engine(root),
        "code_root": code_root,
        "source_files": count_sources(root, code_root),
        "concept": concept,
        "gdd_files": count_files(root / "design/gdd", "*.md"),
        "adr": count_files(root / "docs/architecture", "adr-*.md"),
        "story": count_files(root / "production/epics", "story-*.md", recursive=True),
        "sprint": count_files(root / "production/sprints", "*.md"),
        "stage": "",
    }


def collect(root: Path) -> dict:
    rows = run_project_state(root)
    if rows is None:
        return fallback_signals(root)
    return {
        "engine": rows.get("engine", ""),
        "code_root": rows.get("code_root", ""),
        "source_files": rows.get("source_files", "unknown"),
        "concept": rows.get("concept", ""),
        "gdd_files": rows.get("gdd_files", "0"),
        "adr": rows.get("adr", "0"),
        "story": rows.get("story", "0"),
        "sprint": rows.get("sprint", "0"),
        "stage": rows.get("stage", ""),
    }


# --- routes ----------------------------------------------------------------


def stage_done(stage: str) -> set[str]:
    if stage not in STAGES:
        return set()
    done: set[str] = set()
    for earlier in STAGES[: STAGES.index(stage)]:
        done |= STAGE_GROUPS[earlier]
    return done


def tree_done(signals: dict) -> set[str]:
    done: set[str] = set()
    if signals.get("engine"):
        done.add("setup-engine")
    if signals.get("concept"):
        done.add("brainstorm")
    if as_int(signals.get("gdd_files")) >= 1:
        done.add("design-system")
    if as_int(signals.get("adr")) >= 1:
        done.add("create-architecture")
    if as_int(signals.get("story")) >= 1:
        done.add("create-stories")
    if as_int(signals.get("sprint")) >= 1:
        done.add("sprint-plan")
    return done


def tree_entry(signals: dict, path: str, done: set[str], project_kind: str) -> str | None:
    count = source_count(signals.get("source_files"))
    if count is not None and count >= SRC_MIN:
        return "reverse-document"
    if not signals.get("concept"):
        return "brainstorm"
    if not signals.get("engine"):
        return "setup-engine"
    if as_int(signals.get("story")) >= 1:
        return "dev-story"
    return first_incomplete(path, done, project_kind)


def derived_route(signals: dict, path: str, project_kind: str) -> dict:
    done = tree_done(signals)
    entry = tree_entry(signals, path, done, project_kind)
    return {
        "path": path,
        "entry": entry,
        "route": build_route(entry, path, done, project_kind),
    }


def load_record(root: Path) -> tuple[dict | None, str]:
    path = root / RECORD
    if not path.is_file():
        return None, "no record"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        return None, f"cannot read {path}: {error.strerror}"
    except json.JSONDecodeError as error:
        return None, f"{path} is not valid JSON: {error}"
    if not isinstance(data, dict):
        return None, f"{path} is not a JSON object"
    return data, ""


def recorded_route(record: dict | None) -> dict | None:
    if record is None:
        return None
    path = record.get("path") or "minimal"
    if path not in PATHS:
        path = "minimal"
    project_kind = record.get("project_kind") or "game"
    if project_kind not in ("game", "app/tool"):
        project_kind = "game"
    stage = record.get("stage", "")
    engine = record.get("engine", "")
    done = stage_done(stage)
    if engine:
        done.add("setup-engine")
    entry = first_incomplete(path, done, project_kind)
    return {
        "path": path,
        "stage": stage,
        "engine": engine,
        "project_kind": project_kind,
        "entry": entry,
        "route": build_route(entry, path, done, project_kind),
    }


def compare(derived: list[str], recorded: list[str] | None) -> tuple[str, dict | None]:
    if recorded is None:
        return "NO RECORD", None
    for index in range(max(len(derived), len(recorded))):
        left = derived[index] if index < len(derived) else None
        right = recorded[index] if index < len(recorded) else None
        if left != right:
            return "MISMATCH", {"index": index + 1, "derived": left, "recorded": right}
    return "MATCH", None


# --- output ----------------------------------------------------------------


def format_route(route: list[str]) -> str:
    if not route:
        return "(complete)"
    return " → ".join(f"/{step}" for step in route)


def print_human(
    root: Path,
    signals: dict,
    derived: dict,
    recorded: dict | None,
    verdict: str,
    divergence: dict | None,
    note: str,
) -> None:
    print(f"start-route-check: {root}")
    print(
        "  tree: "
        f"engine {signals.get('engine') or 'none'} · "
        f"brief {'yes' if signals.get('concept') else 'no'} · "
        f"code {signals.get('source_files')} · "
        f"stories {signals.get('story')} · "
        f"stage {signals.get('stage') or 'unset'}"
    )
    if recorded:
        print(
            f"  record: path {recorded['path']} · stage {recorded['stage'] or 'unset'} · "
            f"engine {recorded['engine'] or 'none'} · kind {recorded['project_kind']}"
        )
    print(f"  derived route:  {format_route(derived['route'])}")
    print(
        "  recorded route: "
        + (format_route(recorded["route"]) if recorded else f"({note})")
    )
    if verdict == "MATCH":
        print(f"  MATCH: both routes agree ({len(derived['route'])} step(s))")
    elif verdict == "NO RECORD":
        print("  NO RECORD: only the derived route is available")
    else:
        left = f"/{divergence['derived']}" if divergence["derived"] else "(end of route)"
        right = f"/{divergence['recorded']}" if divergence["recorded"] else "(end of route)"
        print(
            f"  MISMATCH: first divergent step {divergence['index']}: "
            f"derived {left}, recorded {right}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare the /start route with the project tree."
    )
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    record, note = load_record(root)
    path = (record or {}).get("path") or "minimal"
    if path not in PATHS:
        path = "minimal"
    project_kind = (record or {}).get("project_kind") or "game"
    if project_kind not in ("game", "app/tool"):
        # unknown: the tree cannot tell, so the game path is the default.
        project_kind = "game"

    signals = collect(root)
    derived = derived_route(signals, path, project_kind)
    recorded = recorded_route(record)
    verdict, divergence = compare(
        derived["route"], recorded["route"] if recorded else None
    )

    if args.json:
        print(
            json.dumps(
                {
                    "root": root.as_posix(),
                    "signals": signals,
                    "derived": derived,
                    "recorded": recorded,
                    "verdict": verdict,
                    "divergence": divergence,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print_human(root, signals, derived, recorded, verdict, divergence, note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
