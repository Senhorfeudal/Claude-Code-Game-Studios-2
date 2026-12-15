#!/usr/bin/env python3
"""Gap-to-stage planner for /project-stage-detect.

The stage report says where the project is; this script says what stands
between it and a target stage. It lists exactly the required artifacts that
are missing, each with the skill that produces it, in dependency order, and
ends with a READY / BLOCKED line and the shortest path as a numbered list.

It observes only: it reads the tree, never creates a file and never changes
the stage.

Target: --target, else `next_stage` from production/session-state/project-stage.json
when that record exists, else the next stage stage-record.py detects.
A target earlier than the current stage reports `already past <stage>` and
lists nothing.

The artifact list is the workflow catalog's required steps up to the target,
kept in the PLAN table below (the stage table's file list, each artifact with
its producing skill and its dependencies). When .claude/scripts/artifact-check.sh
is in the project its STEP rows decide whether an artifact is present; without
it the files are checked directly. A missing artifact is one whose status is
not PRESENT (SHORT counts: it exists but not in the required count).

Documented artifact -> skill map (the PLAN rows use it):
    brief -> /brainstorm              GDD -> /design-system
    systems index -> /map-systems    ADR -> /architecture-decision
    architecture doc -> /create-architecture
    control manifest -> /create-control-manifest
    epics -> /create-epics           stories -> /create-stories
    tests -> /test-setup             sprint -> /sprint-plan
    playtests -> /playtest-report    smoke -> /smoke-check
    security audit -> /security-audit
    release checklist -> /release-checklist
    launch checklist -> /launch-checklist

Usage:
    python3 .claude/scripts/stage-path.py --root .
    python3 .claude/scripts/stage-path.py --target technical-setup
    python3 .claude/scripts/stage-path.py --target production --json

Exit codes: 0 done, 1 the root is missing or unreadable (argparse uses 2 for a
usage error).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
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
# Target ids are workflow-catalog phase keys (there is no `concept` target:
# nothing earlier than the starting point needs a plan).
TARGETS = {
    "systems-design": "Systems Design",
    "technical-setup": "Technical Setup",
    "pre-production": "Pre-Production",
    "production": "Production",
    "polish": "Polish",
    "release": "Release",
}
STAGE_TO_TARGET = {stage: target for target, stage in TARGETS.items()}
RECORD = "production/session-state/project-stage.json"
SOURCE_MIN = 10
SOURCE_EXTENSIONS = {
    ".gd", ".cs", ".cpp", ".c", ".h", ".hpp", ".rs", ".py", ".js", ".ts",
    ".tsx", ".jsx", ".mjs", ".lua", ".go", ".java", ".kt", ".swift",
}
SKIP_DIRS = {
    ".claude", ".git", "production", "design", "docs", "tests", "studio-tests",
    "prototypes", "tools", "node_modules", "dist",
}
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)

# One row per required artifact: where it belongs, who produces it, what must
# come first, how to check it, and the artifact-check.sh step that covers it.
# `after` names PLAN ids; a dependency that is already present is satisfied.
PLAN = (
    {
        "id": "brief",
        "artifact": "design/gdd/game-concept.md (or design/game-brief.md)",
        "stage": "Concept", "skill": "/brainstorm", "after": (),
        "check": {"paths": ("design/gdd/game-concept.md", "design/game-brief.md")},
        "steps": ("game-concept",),
    },
    {
        "id": "engine",
        "artifact": "project.yaml engine.name",
        "stage": "Concept", "skill": "/setup-engine", "after": ("brief",),
        "check": {"engine": True},
        "steps": ("engine-setup",),
    },
    {
        "id": "art-bible",
        "artifact": "design/art/art-bible.md",
        "stage": "Concept", "skill": "/art-bible", "after": ("brief",),
        "check": {"paths": ("design/art/art-bible.md",)},
        "steps": ("art-bible",),
    },
    {
        "id": "systems-index",
        "artifact": "design/gdd/systems-index.md",
        "stage": "Systems Design", "skill": "/map-systems", "after": ("brief",),
        "check": {"paths": ("design/gdd/systems-index.md",)},
        "steps": ("map-systems",),
    },
    {
        "id": "gdds",
        "artifact": "design/gdd/*.md (system GDDs)",
        "stage": "Systems Design", "skill": "/design-system", "after": ("systems-index",),
        "check": {"gdd": True, "min": 1},
        "steps": ("design-system",),
    },
    {
        "id": "cross-review",
        "artifact": "design/gdd/gdd-cross-review-*.md",
        "stage": "Systems Design", "skill": "/review-all-gdds", "after": ("gdds",),
        "check": {"glob": "design/gdd/gdd-cross-review-*.md", "min": 1},
        "steps": ("review-all-gdds",),
    },
    {
        "id": "architecture",
        "artifact": "docs/architecture/architecture.md",
        "stage": "Technical Setup", "skill": "/create-architecture", "after": ("gdds",),
        "check": {"paths": ("docs/architecture/architecture.md",)},
        "steps": ("create-architecture",),
    },
    {
        "id": "adrs",
        "artifact": "docs/architecture/adr-*.md",
        "stage": "Technical Setup", "skill": "/architecture-decision", "after": ("architecture",),
        "check": {"glob": "docs/architecture/adr-*.md", "min": 1},
        "steps": ("architecture-decision",),
    },
    {
        "id": "architecture-review",
        "artifact": "docs/architecture/architecture-review-*.md",
        "stage": "Technical Setup", "skill": "/architecture-review", "after": ("architecture",),
        "check": {"glob": "docs/architecture/architecture-review-*.md", "min": 1},
        "steps": ("architecture-review",),
    },
    {
        "id": "control-manifest",
        "artifact": "docs/architecture/control-manifest.md",
        "stage": "Technical Setup", "skill": "/create-control-manifest",
        "after": ("architecture", "adrs"),
        "check": {"paths": ("docs/architecture/control-manifest.md",)},
        "steps": ("control-manifest",),
    },
    {
        "id": "accessibility",
        "artifact": "design/accessibility-requirements.md",
        "stage": "Technical Setup", "skill": "/ux-design", "after": ("gdds",),
        "check": {"paths": ("design/accessibility-requirements.md",)},
        "steps": ("accessibility-doc",),
    },
    {
        "id": "interaction-patterns",
        "artifact": "design/ux/interaction-patterns.md",
        "stage": "Technical Setup", "skill": "/ux-design", "after": ("gdds",),
        "check": {"paths": ("design/ux/interaction-patterns.md",)},
        "steps": ("interaction-patterns",),
    },
    {
        "id": "tests",
        "artifact": "tests/ (or .github/workflows/tests.yml)",
        "stage": "Technical Setup", "skill": "/test-setup", "after": ("architecture",),
        "check": {"paths": (".github/workflows/tests.yml",), "dir": "tests"},
        "steps": ("test-setup",),
    },
    {
        "id": "ux-specs",
        "artifact": "design/ux/*.md (3 key screens)",
        "stage": "Pre-Production", "skill": "/ux-design", "after": ("interaction-patterns",),
        "check": {"glob": "design/ux/*.md", "min": 3},
        "steps": ("ux-design",),
    },
    {
        "id": "epics",
        "artifact": "production/epics/*/EPIC.md",
        "stage": "Pre-Production", "skill": "/create-epics", "after": ("control-manifest",),
        "check": {"glob": "production/epics/*/EPIC.md", "min": 1},
        "steps": ("create-epics",),
    },
    {
        "id": "stories",
        "artifact": "production/epics/**/story-*.md",
        "stage": "Pre-Production", "skill": "/create-stories", "after": ("epics",),
        "check": {"glob": "production/epics/**/story-*.md", "min": 1},
        "steps": ("create-stories",),
    },
    {
        "id": "sprint",
        "artifact": "production/sprints/sprint-*.md",
        "stage": "Pre-Production", "skill": "/sprint-plan", "after": ("stories",),
        "check": {"glob": "production/sprints/sprint-*.md", "min": 1},
        "steps": ("sprint-plan",),
    },
    {
        "id": "implementation",
        "artifact": "10+ source files under the code root",
        "stage": "Production", "skill": "/dev-story", "after": ("stories",),
        "check": {"sources": True},
        "steps": ("implement",),
    },
    {
        "id": "smoke",
        "artifact": "production/qa/smoke-*.md",
        "stage": "Production", "skill": "/smoke-check", "after": ("tests", "implementation"),
        "check": {"glob": "production/qa/smoke-*.md", "min": 1},
        "steps": (),
    },
    {
        "id": "playtests",
        "artifact": "production/qa/playtests/*.md",
        "stage": "Polish", "skill": "/playtest-report", "after": ("smoke",),
        "check": {"glob": "production/qa/playtests/*.md", "min": 3},
        "steps": ("playtest-polish",),
    },
    {
        "id": "security-audit",
        "artifact": "production/security/security-audit-*.md",
        "stage": "Polish", "skill": "/security-audit", "after": ("playtests",),
        "check": {"glob": "production/security/security-audit-*.md", "min": 1},
        "steps": ("security-audit",),
    },
    {
        "id": "release-checklist",
        "artifact": "production/releases/release-checklist-*.md",
        "stage": "Polish", "skill": "/release-checklist", "after": ("security-audit",),
        "check": {"glob": "production/releases/release-checklist-*.md", "min": 1},
        "steps": ("release-checklist",),
    },
    {
        "id": "launch-checklist",
        "artifact": "production/releases/launch-checklist-*.md",
        "stage": "Release", "skill": "/launch-checklist", "after": ("release-checklist",),
        "check": {"glob": "production/releases/launch-checklist-*.md", "min": 1},
        "steps": ("launch-checklist",),
    },
)


def stage_index(name: str) -> int:
    return STAGES.index(name)


def glob_paths(root: Path, pattern: str) -> list[Path]:
    """Files matching a glob, [] when the tree has none (never raises)."""
    try:
        return sorted(path for path in root.glob(pattern) if path.is_file())
    except OSError:
        return []


def engine_configured(root: Path) -> bool:
    """The catalog's engine-setup pattern: project.yaml engine.name, or the legacy line."""
    project = root / "project.yaml"
    if project.is_file():
        text = project.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\s*name:\s*[\"']?(Godot|Unity|Unreal|Web)\b", text, re.MULTILINE):
            return True
    legacy = root / ".claude/docs/technical-preferences.md"
    if legacy.is_file():
        text = legacy.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\s*[-*]?\s*\*{0,2}Engine\*{0,2}\s*:\s*[^\[\s]", text, re.MULTILINE):
            return True
    return False


def system_gdd_count(root: Path) -> int:
    return sum(
        1
        for path in glob_paths(root, "design/gdd/*.md")
        if not NON_SYSTEM_GDD.match(path.name)
    )


def source_count(root: Path) -> int:
    """Source files under the one code root the tree shows (or the root itself)."""
    base = root
    for name in ("src", "Assets", "Source"):
        if (root / name).is_dir():
            base = root / name
            break
    total = 0
    for _dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [
            name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".")
        ]
        total += sum(1 for name in filenames if Path(name).suffix in SOURCE_EXTENSIONS)
    return total


def direct_status(root: Path, spec: dict) -> tuple[bool, str, str]:
    """(exists, status, detail) from the files alone."""
    check = spec["check"]
    if check.get("engine"):
        if engine_configured(root):
            return True, "PRESENT", ""
        return False, "ABSENT", ""
    if check.get("gdd"):
        count = system_gdd_count(root)
        need = check.get("min", 1)
        return count >= need, "PRESENT" if count >= need else ("SHORT" if count else "ABSENT"), f"{count} found, {need} required"
    if check.get("sources"):
        count = source_count(root)
        return count >= SOURCE_MIN, "PRESENT" if count >= SOURCE_MIN else "ABSENT", f"{count} found, {SOURCE_MIN} required"
    for path in check.get("paths", ()):
        if (root / path).is_file():
            return True, "PRESENT", ""
    if check.get("dir"):
        hits = glob_paths(root, f"{check['dir']}/**/*")
        if hits:
            return True, "PRESENT", f"{len(hits)} file(s)"
    if check.get("glob"):
        hits = glob_paths(root, check["glob"])
        need = check.get("min", 1)
        if len(hits) >= need:
            return True, "PRESENT", (f"{len(hits)} found" if need > 1 else "")
        return False, ("SHORT" if hits else "ABSENT"), f"{len(hits)} found, {need} required"
    return False, "ABSENT", ""


def run_artifact_check(root: Path) -> dict | None:
    """artifact-check.sh STEP rows as {step id: fields}, or None when unavailable."""
    script = root / ".claude/scripts/artifact-check.sh"
    if not script.is_file() or shutil.which("bash") is None:
        return None
    try:
        result = subprocess.run(
            ["bash", str(script), str(root)],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    steps: dict[str, dict] = {}
    for line in result.stdout.splitlines():
        fields = line.strip().split()
        if len(fields) < 2 or fields[0] != "STEP:":
            continue
        row: dict[str, str] = {}
        for field in fields[2:]:
            key, _, value = field.partition("=")
            row[key] = value
        steps[fields[1]] = row
    return steps


def load_record(root: Path) -> dict | None:
    """The stage record: project-stage.json when valid, else stage-record.py's output."""
    path = root / RECORD
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict) and data.get("stage") in STAGES:
            return data
    candidates = (
        root / ".claude/scripts/stage-record.py",
        Path(__file__).resolve().parent / "stage-record.py",
    )
    script = next((candidate for candidate in candidates if candidate.is_file()), None)
    if script is None:
        return None
    try:
        result = subprocess.run(
            [sys.executable, str(script), "--root", str(root), "--json"],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("stage") not in STAGES:
        return None
    return data


def normalize_target(value: str) -> str:
    key = re.sub(r"[\s_]+", "-", value.strip().lower())
    if key not in TARGETS:
        raise SystemExit(
            f"stage-path: unknown target {value!r}; use one of " + ", ".join(TARGETS)
        )
    return key


def order_missing(missing: list[dict]) -> list[dict]:
    """Dependency order over the missing rows; present dependencies are satisfied."""
    missing_ids = {entry["id"] for entry in missing}
    done: set[str] = set()
    ordered: list[dict] = []
    pending = list(missing)
    while pending:
        for entry in pending:
            waiting = [
                dependency
                for dependency in entry["after"]
                if dependency in missing_ids and dependency not in done
            ]
            if waiting:
                continue
            ordered.append(entry)
            done.add(entry["id"])
            pending.remove(entry)
            break
        else:
            # A dependency cycle in the table: keep the rest rather than drop it.
            ordered.extend(pending)
            break
    return ordered


def plan(root: Path, target_id: str, current_stage: str, current_detected: bool) -> dict:
    target_stage = TARGETS[target_id]
    result = {
        "schema": 1,
        "date": date.today().isoformat(),
        "current_stage": current_stage,
        "current_detected": current_detected,
        "target": target_id,
        "target_stage": target_stage,
    }
    if stage_index(target_stage) < stage_index(current_stage):
        result.update(
            status="ALREADY PAST",
            readiness=f"already past {current_stage}",
            missing=[],
            path=[],
        )
        return result

    entries: list[tuple[dict, dict]] = []
    for spec in PLAN:
        if stage_index(spec["stage"]) > stage_index(target_stage):
            continue
        exists, status, detail = direct_status(root, spec)
        entry = {
            "id": spec["id"],
            "artifact": spec["artifact"],
            "stage": spec["stage"],
            "skill": spec["skill"],
            "after": list(spec["after"]),
            "exists": exists,
            "status": status,
        }
        if detail:
            entry["detail"] = detail
        entries.append((spec, entry))

    steps = run_artifact_check(root)
    source = "stage-table"
    if steps is not None:
        source = "artifact-check"
        for spec, entry in entries:
            for step in spec["steps"]:
                row = steps.get(step)
                if row is None:
                    continue
                status = row.get("status", "")
                if status in ("NO_CHECK", "UNKNOWN"):
                    continue
                entry["status"] = status
                entry["exists"] = status == "PRESENT"
                details = []
                if row.get("count"):
                    details.append(f"{row['count']} found")
                if row.get("min"):
                    details.append(f"{row['min']} required")
                if row.get("match"):
                    details.append(f"matched {row['match']}")
                entry["detail"] = ", ".join(details)
                if not entry["detail"]:
                    entry.pop("detail")
                break

    missing = [entry for _spec, entry in entries if entry["status"] != "PRESENT"]
    ordered = order_missing(missing)
    for number, entry in enumerate(ordered, 1):
        entry["order"] = number
    count = len(ordered)
    result.update(
        status="READY" if not count else "BLOCKED",
        readiness="READY" if not count else f"BLOCKED by {count} artifact{'s' if count != 1 else ''}",
        source=source,
        missing=ordered,
        path=[
            f"{entry['order']}. {entry['skill']} → {entry['artifact']}"
            + (f" ({entry['detail']})" if entry.get("detail") else "")
            for entry in ordered
        ],
    )
    return result


def render(result: dict) -> str:
    current = result["current_stage"]
    if not result.get("current_detected", True):
        current += " (assumed)"
    lines = [f"Target: {result['target_stage']} (current: {current})"]
    lines.append(f"Readiness: {result['readiness']}")
    if result.get("missing"):
        lines.append(f"Source: {result['source']}")
        lines.append("Path:")
        for entry in result["missing"]:
            detail = f" ({entry['detail']})" if entry.get("detail") else ""
            lines.append(f"  {entry['order']}. {entry['skill']} → {entry['artifact']}{detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan the path from the current stage to a target.")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--target", help="one of: " + ", ".join(TARGETS))
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"stage-path: cannot read root {root}")

    record = load_record(root)
    current_stage = record["stage"] if record else "Concept"
    current_detected = record is not None

    if args.target:
        target_id = normalize_target(args.target)
    else:
        next_stage = (record or {}).get("next_stage")
        target_id = STAGE_TO_TARGET.get(next_stage or "") or STAGE_TO_TARGET.get(current_stage)
        if target_id is None:
            raise SystemExit(
                "stage-path: cannot auto-detect the stage; pass --target "
                + "|".join(TARGETS)
            )

    result = plan(root, target_id, current_stage, current_detected)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
