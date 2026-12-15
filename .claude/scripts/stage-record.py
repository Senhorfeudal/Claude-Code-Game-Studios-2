#!/usr/bin/env python3
"""Machine-readable stage record for /project-stage-detect.

/project-stage-detect scans the tree and decides which of the seven stages a
project is at. This script makes that decision a record other skills can read
(/gate-check and /start may reuse it instead of re-detecting): the stage, the
evidence row by row, contradictions, a confidence and what is missing to reach
the next stage. It writes production/session-state/project-stage.json and never
edits project.yaml.

Stage heuristics (the skill's stage table, applied from the most advanced stage
backward):
    Production        the code root has 10+ source files
    Pre-Production    an engine is configured (and the code root has < 10)
    Technical Setup   the systems index exists with at least one system GDD
    Systems Design    a game concept document exists
    Concept           otherwise (brainstorming, nothing written yet)
    Polish, Release   explicit only: project.stage or production/stage.txt

The configured stage is authoritative for `stage`, but it is not evidence:
`observed_stage` is what the artifacts say, and a disagreement lowers
`confidence` instead of being hidden.

Record (production/session-state/project-stage.json):
    {
      "schema": 1,
      "date": "2026-12-15",
      "stage": "Concept",             # configured when valid, else observed
      "observed_stage": "Concept",    # artifacts only, never Polish/Release
      "next_stage": "Systems Design", # null at Release
      "configured": {"stage": "Concept", "source": "project.yaml", "agrees": true},
      "confidence": "high",           # high | medium | low
      "evidence": [
        {"artifact": "design/gdd/*.md (system GDDs)", "exists": false,
         "supports_stage": "Systems Design", "count": 0}
      ],
      "contradictions": [
        {"artifact": "production/epics/**/story-*.md", "stage": "Pre-Production",
         "missing_stage": "Systems Design", "missing": ["design/gdd/systems-index.md"]}
      ],
      "gaps_to_next": ["design/gdd/systems-index.md"]
    }

`exists` is true/false, or null when the check could not run (an unresolved
code root: unknown is not zero). `configured` is null when no valid stage is
recorded. `count` appears on counted rows.

Facts are read directly from the tree; when .claude/scripts/project-state.sh
is in the project its rows overlay them, else artifact-check.sh's step
statuses do. A helper that fails never stops the record.

Usage:
    python3 .claude/scripts/stage-record.py --root .
    python3 .claude/scripts/stage-record.py --write
    python3 .claude/scripts/stage-record.py --json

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
RECORD = "production/session-state/project-stage.json"
SOURCE_MIN = 10
SOURCE_EXTENSIONS = {
    ".gd", ".cs", ".cpp", ".c", ".h", ".hpp", ".rs", ".py", ".js", ".ts",
    ".tsx", ".jsx", ".mjs", ".lua", ".go", ".java", ".kt", ".swift",
}
# The folders project-state.sh prunes when the code root is the project root.
SKIP_DIRS = {
    ".claude", ".git", "production", "design", "docs", "tests", "studio-tests",
    "prototypes", "tools", "node_modules", "dist",
}
STAGE_DIRS = ("src", "Assets", "Source")
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)

# One row per artifact the skill scans. `stage` is the stage the artifact
# supports: a marker is filed where its presence would put the project (a
# concept doc means "past Concept"), a supporting artifact in its own stage.
# `required` feeds contradictions and gaps; `fact` names the observation.
ARTIFACTS = (
    {
        "artifact": "design/gdd/game-concept.md (or design/game-brief.md)",
        "stage": "Concept", "required": True, "fact": "concept",
    },
    {
        "artifact": "design/gdd/game-pillars.md",
        "stage": "Concept", "required": False, "fact": "pillars",
    },
    {
        "artifact": "design/gdd/systems-index.md",
        "stage": "Systems Design", "required": True, "fact": "systems_index",
    },
    {
        "artifact": "design/gdd/*.md (system GDDs)",
        "stage": "Systems Design", "required": True, "fact": "gdd_count", "min": 1,
    },
    {
        "artifact": "project.yaml engine.name",
        "stage": "Technical Setup", "required": True, "fact": "engine", "kind": "engine",
    },
    {
        "artifact": "docs/architecture/architecture.md",
        "stage": "Technical Setup", "required": False, "fact": "architecture",
    },
    {
        "artifact": "docs/architecture/adr-*.md",
        "stage": "Technical Setup", "required": False, "fact": "adr_count", "min": 1,
    },
    {
        "artifact": "docs/architecture/control-manifest.md",
        "stage": "Technical Setup", "required": False, "fact": "control_manifest",
    },
    {
        "artifact": "production/epics/*/EPIC.md",
        "stage": "Pre-Production", "required": False, "fact": "epic_count", "min": 1,
    },
    {
        "artifact": "production/epics/**/story-*.md",
        "stage": "Pre-Production", "required": False, "fact": "story_count", "min": 1,
    },
    {
        "artifact": "production/sprints/sprint-*.md",
        "stage": "Pre-Production", "required": False, "fact": "sprint_count", "min": 1,
    },
    {
        "artifact": "design/ux/*.md",
        "stage": "Pre-Production", "required": False, "fact": "ux_count", "min": 1,
    },
    {
        "artifact": "prototypes/*/",
        "stage": "Pre-Production", "required": False, "fact": "prototype_count", "min": 1,
    },
    {
        "artifact": "10+ source files under the code root",
        "stage": "Production", "required": True, "fact": "source_files", "kind": "sources",
    },
    {
        "artifact": "tests/",
        "stage": "Production", "required": False, "fact": "test_files", "min": 1,
    },
)

# What a project needs before the next stage is detectable from artifacts.
ENTRY = {
    "Systems Design": ("concept",),
    "Technical Setup": ("systems_index", "gdd_count"),
    "Pre-Production": ("engine",),
    "Production": ("source_files",),
    "Polish": (),
    "Release": (),
}

# artifact-check.sh step id -> fact, for projects without project-state.sh.
STEP_FACTS = {
    "game-concept": "concept",
    "map-systems": "systems_index",
    "engine-setup": "engine",
    "create-architecture": "architecture",
    "architecture-decision": "adr_count",
    "control-manifest": "control_manifest",
    "create-epics": "epic_count",
    "create-stories": "story_count",
    "sprint-plan": "sprint_count",
    "ux-design": "ux_count",
    "prototype": "prototype_count",
}


def empty_facts() -> dict:
    """Every observation the rows read, with the "nothing found" value."""
    return {
        "engine": "",
        "code_root": "",
        "source_files": None,
        "concept": False,
        "pillars": False,
        "systems_index": False,
        "gdd_count": 0,
        "architecture": False,
        "adr_count": 0,
        "control_manifest": False,
        "epic_count": 0,
        "story_count": 0,
        "sprint_count": 0,
        "ux_count": 0,
        "prototype_count": 0,
        "test_files": 0,
        "stage_yaml": "",
        "stage_txt": "",
    }


def stage_index(name: str) -> int:
    return STAGES.index(name)


def glob_paths(root: Path, pattern: str) -> list[Path]:
    """Files matching a glob, [] when the tree has none (never raises)."""
    try:
        return sorted(path for path in root.glob(pattern) if path.is_file())
    except OSError:
        return []


def glob_dirs(root: Path, pattern: str) -> list[Path]:
    try:
        return sorted(path for path in root.glob(pattern) if path.is_dir())
    except OSError:
        return []


def yaml_get(path: Path, dotted: str) -> str:
    """The scalar at a dotted key path in a simple YAML file, or "".

    A small indentation walk: PyYAML is not a dependency of the framework, and
    project.yaml only holds plain nested mappings. It reads the same shape
    project-state.sh reads with yaml-get.awk.
    """
    if not path.is_file():
        return ""
    stack: list[tuple[int, str]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.rstrip()
        text = line.strip()
        if not text or text.startswith("#") or ":" not in text:
            continue
        if text.startswith("- "):
            text = text[2:].strip()
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = text.partition(":")
        key = key.strip().strip("\"'")
        value = value.strip()
        if value and value[0] in "\"'":
            quote = value[0]
            end = value.find(quote, 1)
            value = value[1:end] if end > 0 else value[1:]
        else:
            value = value.split(" #", 1)[0].strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if ".".join(item[1] for item in stack) == dotted and value:
            return value
    return ""


def legacy_engine(root: Path) -> str:
    """The legacy `Engine:` line of technical-preferences.md, as project-state reads it."""
    path = root / ".claude/docs/technical-preferences.md"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^[ \t]*[-*]?[ \t]*\*{0,2}Engine\*{0,2}[ \t]*:", line, re.IGNORECASE)
        if not match:
            continue
        value = line[match.end():].strip().replace("*", "")
        word = value.split()[0] if value.split() else ""
        if not word or word.startswith("[") or "TO BE CONFIGURED" in value:
            return ""
        return word
    return ""


def count_sources(root: Path, code_root: str) -> int:
    """Source files under the code root, skipping framework folders."""
    base = root if code_root in ("", ".") else root / code_root
    if not base.is_dir():
        return 0
    total = 0
    for _dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [
            name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".")
        ]
        total += sum(1 for name in filenames if Path(name).suffix in SOURCE_EXTENSIONS)
    return total


def direct_facts(root: Path) -> dict:
    """The observations read straight from the tree, no helper needed."""
    facts = empty_facts()
    facts["engine"] = yaml_get(root / "project.yaml", "engine.name") or legacy_engine(root)
    override = yaml_get(root / "project.yaml", "engine.code_root")
    candidates = [name for name in STAGE_DIRS if (root / name).is_dir()]
    if override and not override.startswith(".") and (root / override).is_dir():
        facts["code_root"] = override.rstrip("/")
    elif len(candidates) == 1:
        facts["code_root"] = candidates[0]
    if facts["code_root"]:
        facts["source_files"] = count_sources(root, facts["code_root"])

    facts["concept"] = (
        (root / "design/gdd/game-concept.md").is_file()
        or (root / "design/game-brief.md").is_file()
    )
    facts["pillars"] = (root / "design/gdd/game-pillars.md").is_file()
    facts["systems_index"] = (root / "design/gdd/systems-index.md").is_file()
    facts["gdd_count"] = sum(
        1
        for path in glob_paths(root, "design/gdd/*.md")
        if not NON_SYSTEM_GDD.match(path.name)
    )
    facts["architecture"] = (root / "docs/architecture/architecture.md").is_file()
    facts["adr_count"] = len(glob_paths(root, "docs/architecture/adr-*.md"))
    facts["control_manifest"] = (root / "docs/architecture/control-manifest.md").is_file()
    facts["epic_count"] = len(glob_paths(root, "production/epics/*/EPIC.md"))
    facts["story_count"] = len(glob_paths(root, "production/epics/**/story-*.md"))
    facts["sprint_count"] = len(glob_paths(root, "production/sprints/sprint-*.md"))
    facts["ux_count"] = len(glob_paths(root, "design/ux/*.md"))
    facts["prototype_count"] = len(glob_dirs(root, "prototypes/*"))
    facts["test_files"] = len(glob_paths(root, "tests/**/*"))
    facts["stage_yaml"] = yaml_get(root / "project.yaml", "project.stage")
    stage_txt = root / "production/stage.txt"
    if stage_txt.is_file():
        for line in stage_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                facts["stage_txt"] = line.strip()
                break
    return facts


def run_project_state(root: Path) -> dict | None:
    """The TSV rows of project-state.sh, or None when it is absent or fails."""
    script = root / ".claude/scripts/project-state.sh"
    if not script.is_file() or shutil.which("bash") is None:
        return None
    try:
        result = subprocess.run(
            ["bash", str(script), "--root", str(root)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    rows: dict[str, str] = {}
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) >= 2:
            rows[fields[0]] = fields[1]
    return rows


def merge_project_state(facts: dict, rows: dict) -> None:
    """Overlay the helper's rows; `-` and `unknown` keep their honest meaning."""
    engine = rows.get("engine", "-")
    if engine not in ("-", ""):
        facts["engine"] = engine
    code_root = rows.get("code_root", "-")
    if code_root not in ("-", ""):
        facts["code_root"] = code_root
    files = rows.get("source_files", "unknown")
    if files == "unknown":
        facts["source_files"] = None
    else:
        try:
            facts["source_files"] = int(files)
        except ValueError:
            facts["source_files"] = None
    facts["concept"] = rows.get("concept", "-") not in ("-", "")
    facts["systems_index"] = rows.get("systems_index", "-") not in ("-", "")
    for key, row in (
        ("gdd_count", "gdd_files"),
        ("adr_count", "adr"),
        ("story_count", "story"),
        ("prototype_count", "prototype"),
        ("sprint_count", "sprint"),
    ):
        try:
            facts[key] = int(rows.get(row, "0"))
        except ValueError:
            continue
    facts["stage_yaml"] = "" if rows.get("stage_yaml", "-") == "-" else rows["stage_yaml"]
    facts["stage_txt"] = "" if rows.get("stage_txt", "-") == "-" else rows["stage_txt"]


def run_artifact_check(root: Path) -> dict | None:
    """The STEP rows of artifact-check.sh, or None when it is absent or fails."""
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


def merge_artifact_check(facts: dict, steps: dict) -> None:
    """Overlay the catalog's statuses on the facts they can observe."""
    for step, fact in STEP_FACTS.items():
        row = steps.get(step)
        if row is None:
            continue
        status = row.get("status", "")
        present = status == "PRESENT"
        if fact == "engine":
            if present and not facts["engine"]:
                facts["engine"] = "configured"
        elif fact in ("concept", "systems_index", "architecture", "control_manifest"):
            facts[fact] = present
        else:
            try:
                facts[fact] = int(row.get("count", "1" if present else "0"))
            except ValueError:
                continue


def detect(facts: dict) -> str:
    """The skill's stage table applied from the most advanced stage backward."""
    if facts["source_files"] is not None and facts["source_files"] >= SOURCE_MIN:
        return "Production"
    if facts["engine"]:
        return "Pre-Production"
    if facts["systems_index"] and facts["gdd_count"] >= 1:
        return "Technical Setup"
    if facts["concept"]:
        return "Systems Design"
    return "Concept"


def configured_stage(facts: dict) -> tuple[str, str]:
    """(stage, source) as project-state.sh resolves it, ("", "") when unset."""
    for source, value in (
        ("project.yaml", facts["stage_yaml"]),
        ("production/stage.txt", facts["stage_txt"]),
    ):
        if value in STAGES:
            return value, source
    return "", ""


def build_evidence(root: Path, facts: dict) -> list[dict]:
    """One row per catalogued artifact: what was checked and what it supports."""
    rows = []
    for spec in ARTIFACTS:
        value = facts[spec["fact"]]
        kind = spec.get("kind", "count")
        row = {"artifact": spec["artifact"], "exists": False, "supports_stage": spec["stage"]}
        if kind == "engine":
            row["exists"] = bool(value)
        elif kind == "sources":
            if value is None:
                # Unknown is not zero: only call it absent when there is
                # nothing unresolved (no engine, no candidate code root).
                ambiguous = bool(facts["engine"]) or any(
                    (root / name).is_dir() for name in STAGE_DIRS
                )
                row["exists"] = None if ambiguous else False
            else:
                row["exists"] = value >= SOURCE_MIN
                row["count"] = value
        elif isinstance(value, bool):
            row["exists"] = value
        else:
            row["exists"] = value >= spec.get("min", 1)
            row["count"] = value
        rows.append(row)
    return rows


def build_contradictions(rows: list[dict]) -> list[dict]:
    """A later artifact present while an earlier required one is missing."""
    contradictions = []
    for row in rows:
        if row["exists"] is not True:
            continue
        later = stage_index(row["supports_stage"])
        by_stage: dict[str, list[str]] = {}
        for required_spec, required_row in zip(ARTIFACTS, rows, strict=True):
            if not required_spec["required"] or required_row["exists"] is not False:
                continue
            if stage_index(required_row["supports_stage"]) >= later:
                continue
            by_stage.setdefault(required_row["supports_stage"], []).append(
                required_row["artifact"]
            )
        for missing_stage, missing in sorted(by_stage.items(), key=lambda item: stage_index(item[0])):
            contradictions.append(
                {
                    "artifact": row["artifact"],
                    "stage": row["supports_stage"],
                    "missing_stage": missing_stage,
                    "missing": missing,
                }
            )
    return contradictions


def confidence_of(rows: list[dict], stage: str, observed: str) -> str:
    """high/medium/low from how many evidence rows fit the stage."""
    ahead = sum(
        1
        for row in rows
        if row["exists"] is True and stage_index(row["supports_stage"]) > stage_index(stage)
    )
    unassessed = sum(1 for row in rows if row["exists"] is None)
    if ahead >= 2 or unassessed >= 2:
        confidence = "low"
    elif ahead or unassessed:
        confidence = "medium"
    else:
        confidence = "high"
    if stage != observed:
        distance = abs(stage_index(stage) - stage_index(observed))
        if distance >= 2:
            confidence = "low"
        elif confidence == "high":
            confidence = "medium"
    return confidence


def build_gaps(rows: list[dict], stage: str, next_stage: str | None) -> list[str]:
    """Missing artifacts between this stage and the next one."""
    if next_stage is None:
        return []
    wanted = list(ENTRY.get(next_stage, ()))
    for spec in ARTIFACTS:
        if spec["required"] and spec["stage"] == stage:
            wanted.append(spec["fact"])
    gaps = []
    seen = set()
    for fact in wanted:
        for spec, row in zip(ARTIFACTS, rows, strict=True):
            if spec["fact"] != fact or row["artifact"] in seen or row["exists"] is True:
                continue
            seen.add(row["artifact"])
            if row["exists"] is None:
                gaps.append(f"{row['artifact']} (NOT ASSESSED: code root unresolved)")
            elif spec.get("kind") == "sources":
                gaps.append(f"{row['artifact']} ({row['count']} present)")
            else:
                gaps.append(row["artifact"])
    if next_stage in ("Polish", "Release"):
        gaps.append(f"explicit stage gate: /gate-check {stage} → {next_stage} PASS, then set-stage.sh")
    return gaps


def build(root: Path) -> dict:
    """The whole record for one tree."""
    facts = direct_facts(root)
    helper = run_project_state(root)
    if helper is not None:
        merge_project_state(facts, helper)
    else:
        steps = run_artifact_check(root)
        if steps is not None:
            merge_artifact_check(facts, steps)

    observed = detect(facts)
    configured, source = configured_stage(facts)
    stage = configured or observed
    index = stage_index(stage)
    next_stage = STAGES[index + 1] if index + 1 < len(STAGES) else None
    rows = build_evidence(root, facts)
    contradictions = build_contradictions(rows)
    return {
        "schema": 1,
        "date": date.today().isoformat(),
        "stage": stage,
        "observed_stage": observed,
        "next_stage": next_stage,
        "configured": (
            {"stage": configured, "source": source, "agrees": configured == observed}
            if configured
            else None
        ),
        "confidence": confidence_of(rows, stage, observed),
        "evidence": rows,
        "contradictions": contradictions,
        "gaps_to_next": build_gaps(rows, stage, next_stage),
    }


def render(record: dict) -> str:
    """The human summary the skill shows before it asks anything."""
    lines = [
        f"Stage: {record['stage']} (next: {record['next_stage'] or 'none'})",
        f"Observed: {record['observed_stage']} · confidence: {record['confidence']}",
    ]
    configured = record["configured"]
    if configured:
        agreement = "agrees" if configured["agrees"] else "DISAGREES"
        lines.append(f"Configured: {configured['stage']} ({configured['source']}) {agreement}")

    present = [row for row in record["evidence"] if row["exists"] is True]
    lines.append("Evidence (present):")
    if present:
        for row in present:
            count = f" ({row['count']})" if "count" in row else ""
            lines.append(f"  [x] {row['artifact']}{count} → {row['supports_stage']}")
    else:
        lines.append("  (none)")

    missing = [
        row
        for row in record["evidence"]
        if row["exists"] is False
        and stage_index(row["supports_stage"]) <= stage_index(record["stage"])
    ]
    if missing:
        lines.append("Missing for this stage or earlier:")
        for row in missing:
            lines.append(f"  [ ] {row['artifact']} → {row['supports_stage']}")
    for row in record["evidence"]:
        if row["exists"] is None:
            lines.append(f"  [?] {row['artifact']} → NOT ASSESSED (code root unresolved)")

    if record["contradictions"]:
        lines.append("Contradictions:")
        for item in record["contradictions"]:
            lines.append(
                f"  - {item['artifact']} ({item['stage']}) while "
                f"{', '.join(item['missing'])} missing ({item['missing_stage']})"
            )
    if record["gaps_to_next"]:
        lines.append(f"Gaps to {record['next_stage']}:")
        for gap in record["gaps_to_next"]:
            lines.append(f"  - {gap}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record the detected project stage.")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--write", action="store_true", help=f"save {RECORD}")
    parser.add_argument("--json", action="store_true", help="print the record as JSON")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"stage-record: cannot read root {root}")

    record = build(root)
    if args.write:
        path = root / RECORD
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(record, indent=2, ensure_ascii=False))
    else:
        print(render(record))
        if args.write:
            print(f"Wrote {RECORD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
