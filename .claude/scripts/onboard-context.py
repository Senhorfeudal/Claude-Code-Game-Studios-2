#!/usr/bin/env python3
"""Draft an onboarding document from the real project.

/onboard's template had every section empty, so a new contributor or agent
started from a blank page even when the project already answered half of it.
This collector gathers the facts deterministically and fills the skeleton:
stage, engine and stack, the key documents that exist, a directory map, the
agents and skills relevant to a role, the test/build/smoke commands and the
recent git activity. Anything absent is an explicit NOT FOUND row, never a
silently omitted section.

It never writes the final onboarding document: /onboard saves that after
review. --out is for the draft only and is restricted to /tmp/opencode.

Usage:
    python3 .claude/scripts/onboard-context.py
    python3 .claude/scripts/onboard-context.py --role gameplay-programmer
    python3 .claude/scripts/onboard-context.py --role "level designer" --json
    python3 .claude/scripts/onboard-context.py --role programmer --out /tmp/opencode/onboard-draft.md

Exit codes: 0 done, 1 the root is missing or unreadable, or --out is outside
/tmp/opencode (argparse uses 2 for a usage error).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

DRAFT_ROOT = Path("/tmp/opencode")
STAGE_RECORD = "production/session-state/project-stage.json"
ENGINE_TABLE = ".claude/engines/engines.tsv"
LEGACY_PREFERENCES = ".claude/docs/technical-preferences.md"
MAX_COMMITS = 10
COMMAND_KEYS = ("test", "build", "smoke", "run")
SKIP_DIRS = {"node_modules", "dist", "build", "venv", ".venv", "__pycache__", "test-results"}
STOPWORDS = {"a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with"}

KEY_DOCS = (
    {"path": "AGENTS.md", "purpose": "Project instructions for agents (OpenCode)", "priority": "first"},
    {"path": "CLAUDE.md", "purpose": "Project overview, rules and standards", "priority": "first"},
    {"path": "design/gdd/systems-index.md", "purpose": "GDD systems index", "priority": "design"},
    {"path": "docs/architecture", "purpose": "Architecture decisions (ADRs) and manifest", "priority": "programmers"},
    {"path": "docs/architecture/control-manifest.md", "purpose": "Control manifest: do/don't rules per system", "priority": "programmers"},
    {"path": "production/sprints", "purpose": "Sprint plans", "priority": "production"},
    {"path": "README.md", "purpose": "Repository readme", "priority": "first"},
)


def strip_comment(line: str) -> str:
    """Drop a YAML comment, keeping '#' inside quoted scalars."""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index].rstrip()
    return line.rstrip()


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def read_yaml_subset(path: Path) -> dict[str, str]:
    """Read the flat `section.key: scalar` shape of project.yaml without PyYAML."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    section = ""
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = strip_comment(raw)
        if not line.strip() or line.lstrip().startswith("-"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        match = re.match(r"^([A-Za-z0-9_.-]+):\s*(.*)$", line.strip())
        if not match:
            continue
        key, value = match.group(1), unquote(match.group(2))
        if indent == 0:
            section = key
            if value:
                values[key] = value
        elif section:
            values[f"{section}.{key}"] = value
    return values


def first_heading(text: str) -> str:
    for line in text.splitlines():
        match = re.match(r"^#\s+(.+)$", line.strip())
        if match:
            return match.group(1).strip()
    return ""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def gather_stage(root: Path, config: dict[str, str]) -> dict:
    yaml_stage = config.get("project.stage") or None
    stage_txt = None
    txt_path = root / "production/stage.txt"
    if txt_path.is_file():
        for line in read_text(txt_path).splitlines():
            if line.strip():
                stage_txt = line.strip()
                break
    record: dict = {}
    record_error = None
    record_path = root / STAGE_RECORD
    if record_path.is_file():
        try:
            loaded = json.loads(read_text(record_path))
            if isinstance(loaded, dict):
                record = loaded
            else:
                record_error = "not a JSON object"
        except (json.JSONDecodeError, OSError) as error:
            record_error = str(error)
    record_stage = record.get("stage") if isinstance(record.get("stage"), str) else None
    observed = record.get("observed_stage") if isinstance(record.get("observed_stage"), str) else None
    sources: dict[str, str] = {}
    for label, value in (
        ("project.yaml", yaml_stage),
        ("production/stage.txt", stage_txt),
        (STAGE_RECORD, record_stage),
        (f"{STAGE_RECORD} (observed)", observed),
    ):
        if value:
            sources[label] = value
    disagreements = []
    if len({value.lower() for value in sources.values()}) > 1:
        disagreements = [f"{label} says `{value}`" for label, value in sources.items()]
    if yaml_stage:
        stage, source = yaml_stage, "project.yaml"
    elif stage_txt:
        stage, source = stage_txt, "production/stage.txt"
    elif record_stage:
        stage, source = record_stage, STAGE_RECORD
    else:
        stage, source = None, None
    return {
        "stage": stage,
        "source": source,
        "project_yaml": yaml_stage,
        "stage_txt": stage_txt,
        "stage_record": record_stage,
        "observed_stage": observed,
        "record_confidence": record.get("confidence") if isinstance(record.get("confidence"), str) else None,
        "record_error": record_error,
        "sources": sources,
        "disagreements": disagreements,
    }


def engine_rows(root: Path) -> dict[str, dict[str, str]]:
    path = root / ENGINE_TABLE
    rows: dict[str, dict[str, str]] = {}
    if not path.is_file():
        return rows
    lines = [line for line in read_text(path).splitlines() if line.strip()]
    if not lines:
        return rows
    header = [value.strip() for value in lines[0].split("\t")]
    for line in lines[1:]:
        values = [value.strip() for value in line.split("\t")]
        row = dict(zip(header, values, strict=False))
        name = row.get("engine", "").lower()
        if name:
            rows[name] = row
    return rows


def gather_engine(root: Path, config: dict[str, str]) -> dict:
    name = config.get("engine.name")
    version = config.get("engine.version")
    language = config.get("engine.language")
    rendering = config.get("engine.rendering")
    physics = config.get("engine.physics")
    name_source = "project.yaml" if name else None
    language_source = "project.yaml" if language else None
    if not name or not language:
        legacy = root / LEGACY_PREFERENCES
        if legacy.is_file():
            text = read_text(legacy)
            if not name:
                match = re.search(r"^\s*-\s*\*\*Engine\*\*:\s*(.+)$", text, re.MULTILINE)
                value = unquote(match.group(1)) if match else ""
                if value and "TO BE CONFIGURED" not in value.upper():
                    name, name_source = value, LEGACY_PREFERENCES
            if not language:
                match = re.search(r"^\s*-\s*\*\*Language\*\*:\s*(.+)$", text, re.MULTILINE)
                value = unquote(match.group(1)) if match else ""
                if value and "TO BE CONFIGURED" not in value.upper():
                    language, language_source = value, LEGACY_PREFERENCES
    row = engine_rows(root).get((name or "").split()[0].lower(), {}) if name else {}

    def pick(configured: str | None, key: str) -> tuple[str | None, str | None]:
        if configured:
            return configured, "project.yaml"
        value = row.get(key)
        if value in (None, "", "-"):
            return None, None
        return value, ENGINE_TABLE

    code_root, code_source = pick(config.get("engine.code_root"), "code_root")
    test_root, test_source = pick(config.get("engine.test_root"), "test_root")
    asset_root, asset_source = pick(config.get("engine.asset_root"), "asset_root")
    return {
        "name": name,
        "version": version,
        "language": language,
        "rendering": rendering,
        "physics": physics,
        "code_root": code_root,
        "test_root": test_root,
        "asset_root": asset_root,
        "source": name_source,
        "sources": {
            "name": name_source,
            "version": "project.yaml" if version else None,
            "language": language_source,
            "rendering": "project.yaml" if rendering else None,
            "physics": "project.yaml" if physics else None,
            "code_root": code_source,
            "test_root": test_source,
            "asset_root": asset_source,
        },
    }


def gather_commands(root: Path, config: dict[str, str], engine: dict) -> dict:
    row = engine_rows(root).get((engine["name"] or "").split()[0].lower(), {}) if engine["name"] else {}
    commands = {}
    for key in COMMAND_KEYS:
        default = row.get(key)
        if default in (None, "", "-"):
            default = None
        commands[key] = {"configured": config.get(f"commands.{key}"), "engine_default": default}
    return commands


def project_name(root: Path, config: dict[str, str]) -> tuple[str | None, str | None]:
    if config.get("project.name"):
        return config["project.name"], "project.yaml"
    for candidate in ("design/game-brief.md", "design/gdd/game-concept.md", "README.md"):
        path = root / candidate
        if path.is_file():
            title = first_heading(read_text(path))
            if title:
                return title, candidate
    return None, None


def gather_docs(root: Path) -> list[dict]:
    docs = []
    for entry in KEY_DOCS:
        path = root / entry["path"]
        item = dict(entry)
        item["status"] = "NOT FOUND"
        item["detail"] = ""
        if path.is_dir():
            files = [file for file in path.rglob("*") if file.is_file()]
            item["status"] = "FOUND"
            item["detail"] = f"directory, {len(files)} file(s)"
            if entry["path"] == "docs/architecture":
                adrs = [
                    file for file in path.rglob("*.md")
                    if re.search(r"ADR[-_ ]?\d", file.name, re.IGNORECASE)
                ]
                item["detail"] = f"directory, {len(files)} file(s), {len(adrs)} ADR(s)"
        elif path.is_file():
            item["status"] = "FOUND"
            item["detail"] = f"file, {path.stat().st_size} byte(s)"
        elif entry["path"] == "design/gdd/systems-index.md":
            directory = root / "design/gdd"
            if directory.is_dir():
                count = len(list(directory.glob("*.md")))
                item["detail"] = f"design/gdd/ has {count} document(s) but no systems-index.md"
            else:
                item["detail"] = "no design/gdd/ directory"
        elif entry["path"] == "production/sprints":
            status = root / "production/sprint-status.yaml"
            item["detail"] = (
                "production/sprints/ is absent; production/sprint-status.yaml exists"
                if status.is_file()
                else "no production/sprints/ directory"
            )
        else:
            item["detail"] = "path does not exist"
        docs.append(item)
    return docs


def claude_md_purpose(path: Path) -> str:
    text = read_text(path)
    heading = first_heading(text)
    prose = ""
    in_frontmatter = False
    for index, line in enumerate(text.splitlines()):
        stripped = line.strip()
        if index == 0 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue
        if not stripped or stripped.startswith(("#", ">", "<!--", "|", "-", "*")):
            continue
        prose = re.sub(r"\s+", " ", stripped)
        break
    if heading and prose and prose.lower() not in heading.lower():
        return f"{heading} — {prose}"[:200]
    return (heading or prose)[:200]


def gather_directories(root: Path) -> list[dict]:
    entries = []
    for path in sorted(root.iterdir()):
        if not path.is_dir() or path.name.startswith(".") or path.name in SKIP_DIRS:
            continue
        claude_md = path / "CLAUDE.md"
        entries.append(
            {
                "directory": path.name,
                "claude_md": claude_md.is_file(),
                "purpose": claude_md_purpose(claude_md) if claude_md.is_file() else None,
            }
        )
    return entries


def frontmatter_description(path: Path) -> str:
    match = re.search(r"^description:\s*(.+)$", read_text(path), re.MULTILINE)
    return unquote(match.group(1)) if match else ""


def token_variants(token: str) -> set[str]:
    forms = {token}
    if token.endswith("er") and len(token) > 4:
        forms.add(token[:-2])
    if token.endswith("ing") and len(token) > 5:
        forms.add(token[:-3])
    if token.endswith("s") and len(token) > 4:
        forms.add(token[:-1])
    return forms


def name_score(tokens: list[str], name_tokens: set[str]) -> int:
    score = 0
    for token in tokens:
        if token_variants(token) & name_tokens:
            score += 3
    if tokens and set(tokens) == name_tokens:
        score += 5
    return score


def description_score(tokens: list[str], description: str) -> int:
    lower = description.lower()
    return sum(
        1 for token in tokens
        if any(form in lower for form in token_variants(token))
    )


def gather_people(root: Path, role: str | None) -> dict:
    tokens = [
        token for token in re.findall(r"[a-z0-9]+", (role or "").lower())
        if token not in STOPWORDS
    ]
    result = {}
    for kind, directory, pattern in (
        ("agents", root / ".claude/agents", "*.md"),
        ("skills", root / ".claude/skills", "*/SKILL.md"),
    ):
        candidates = []
        total = 0
        if directory.is_dir():
            paths = sorted(directory.glob(pattern))
            total = len(paths)
            for path in paths:
                identifier = path.parent.name if kind == "skills" else path.stem
                name_tokens = set(re.split(r"[-_]", identifier.lower()))
                description = frontmatter_description(path)
                by_name = name_score(tokens, name_tokens) if tokens else 0
                by_description = description_score(tokens, description) if tokens else 0
                candidates.append(
                    {
                        "id": identifier,
                        "file": path.relative_to(root).as_posix(),
                        "description": description,
                        "name_score": by_name,
                        "description_score": by_description,
                    }
                )
        # A role word in the id ("designer") beats the same word buried in a
        # description ("design de API"): when anything matches by name, the
        # description-only matches are noise and are dropped.
        named = [item for item in candidates if item["name_score"] > 0]
        if tokens and named:
            entries = named
        elif tokens:
            entries = [item for item in candidates if item["description_score"] > 0]
        else:
            entries = candidates
        matched = [
            {
                "id": item["id"],
                "file": item["file"],
                "description": item["description"],
                "score": item["name_score"] * 2 + item["description_score"],
            }
            for item in entries
        ]
        matched.sort(key=lambda item: (-item["score"], item["id"]))
        result[kind] = {"directory": directory.is_dir(), "total": total, "matched": matched}
    return result


def gather_state(root: Path) -> dict:
    gdd_dir = root / "design/gdd"
    gdd_count = len(list(gdd_dir.glob("*.md"))) if gdd_dir.is_dir() else 0
    arch_dir = root / "docs/architecture"
    adr_count = (
        len([path for path in arch_dir.rglob("*.md") if re.search(r"ADR[-_ ]?\d", path.name, re.IGNORECASE)])
        if arch_dir.is_dir()
        else 0
    )
    epic_dir = root / "production/epics"
    story_count = len(list(epic_dir.rglob("story-*.md"))) if epic_dir.is_dir() else 0
    sprint_dir = root / "production/sprints"
    sprint_plans = sorted(sprint_dir.glob("sprint-*.md")) if sprint_dir.is_dir() else []
    status = root / "production/sprint-status.yaml"
    manifest = root / "docs/architecture/control-manifest.md"
    return {
        "gdd_count": gdd_count,
        "adr_count": adr_count,
        "story_count": story_count,
        "sprint_count": len(sprint_plans),
        "sprint_plan": sprint_plans[-1].relative_to(root).as_posix() if sprint_plans else None,
        "sprint_status": "production/sprint-status.yaml" if status.is_file() else None,
        "control_manifest": "docs/architecture/control-manifest.md" if manifest.is_file() else None,
    }


def gather_pitfalls(stage: dict, engine: dict, commands: dict, state: dict) -> list[str]:
    pitfalls = []
    if stage["disagreements"]:
        pitfalls.append("The stage sources disagree: confirm the stage before planning work.")
    if not stage["stage"]:
        pitfalls.append("No stage is recorded: do not assume where the project is.")
    if not engine["name"]:
        pitfalls.append("No engine is configured: do not assume one; run /setup-engine.")
    if not commands["test"]["configured"]:
        pitfalls.append("No commands.test: do not write a test runner line from memory; ask.")
    if not state["control_manifest"]:
        pitfalls.append("No control manifest: read the ADRs before inventing code rules.")
    return pitfalls


def recent_commits(root: Path, limit: int = MAX_COMMITS) -> dict:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", f"-{limit}", "--format=%s"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"commits": [], "error": str(error)}
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        return {"commits": [], "error": lines[-1] if lines else f"git log exited {result.returncode}"}
    commits = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return {"commits": commits[:limit], "error": None}


def collect(root: Path, role: str | None) -> dict:
    config = read_yaml_subset(root / "project.yaml")
    engine = gather_engine(root, config)
    name, name_source = project_name(root, config)
    rules_dir = root / ".claude/rules"
    stage = gather_stage(root, config)
    people = gather_people(root, role)
    commands = gather_commands(root, config, engine)
    state = gather_state(root)
    return {
        "root": str(root),
        "role": role,
        "project": {"name": name, "name_source": name_source},
        "stage": stage,
        "engine": engine,
        "docs": gather_docs(root),
        "directories": gather_directories(root),
        "people": people,
        "rules": sorted(path.name for path in rules_dir.glob("*.md")) if rules_dir.is_dir() else [],
        "commands": commands,
        "state": state,
        "dependencies": {
            "team_skills": [
                skill["id"] for skill in people["skills"]["matched"]
                if skill["id"].startswith("team-")
            ],
            "specialists": {
                key.split(".", 1)[1]: value
                for key, value in config.items() if key.startswith("specialists.")
            },
        },
        "pitfalls": gather_pitfalls(stage, engine, commands, state),
        "activity": recent_commits(root),
    }


def cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def found(value: object) -> str:
    return cell(value) if value else "NOT FOUND"


def render_markdown(data: dict) -> str:
    lines: list[str] = []
    role = data["role"]
    lines.append(f"# Onboarding draft: {role if role else 'general orientation'}")
    lines.append("")
    lines.append(f"> Draft generated by `.claude/scripts/onboard-context.py` from `{data['root']}`.")
    lines.append("> Enrich it for the role, keep every `NOT FOUND` you cannot answer, then")
    lines.append("> let `/onboard` save the final document to `production/onboarding/`.")
    lines.append("")

    project = data["project"]
    stage = data["stage"]
    engine = data["engine"]
    sources = engine["sources"]

    lines.append("## Project Summary")
    lines.append("")
    lines.append("| Fact | Value | Source |")
    lines.append("|------|-------|--------|")
    lines.append(
        f"| Project | {found(project['name'])} | "
        f"{found(project['name_source'] or 'no project.name, design brief or README title')} |"
    )
    lines.append(
        f"| Stage | {found(stage['stage'])} | "
        f"{found(stage['source'] or 'no project.yaml stage, production/stage.txt or stage record')} |"
    )
    engine_value = " ".join(part for part in (engine["name"], engine["version"]) if part)
    lines.append(
        f"| Engine | {found(engine_value)} | "
        f"{found(engine['source'] or 'no engine.name in project.yaml or technical-preferences.md')} |"
    )
    for label, key in (("Language", "language"), ("Rendering", "rendering"), ("Physics", "physics")):
        lines.append(f"| {label} | {found(engine[key])} | {found(sources[key])} |")
    for label, key in (("Code root", "code_root"), ("Test root", "test_root"), ("Asset root", "asset_root")):
        lines.append(f"| {label} | {found(engine[key])} | {found(sources[key])} |")
    lines.append("")
    if stage["sources"]:
        evidence = " · ".join(f"{label} `{value}`" for label, value in stage["sources"].items())
        lines.append(f"Stage evidence: {evidence}.")
    else:
        lines.append("Stage evidence: NOT FOUND (no `project.stage`, no `production/stage.txt`, no stage record).")
    if stage["record_confidence"]:
        lines.append(f"Stage record confidence: `{stage['record_confidence']}`.")
    if stage["record_error"]:
        lines.append(f"Stage record unreadable: {stage['record_error']}.")
    if stage["disagreements"]:
        lines.append("")
        lines.append("Stage disagreement: " + "; ".join(stage["disagreements"]) + ". Resolve it before trusting the stage.")
    lines.append("")

    lines.append("## Your Role")
    lines.append("")
    people = data["people"]
    if role:
        lines.append(f"ROLE: `{role}`")
    else:
        lines.append("ROLE: not given (general orientation). Re-run with `--role <role>` to focus this draft.")
    lines.append("")
    agents = people["agents"]
    if agents["matched"]:
        if role:
            lines.append(f"Agent definitions matching the role ({len(agents['matched'])} of {agents['total']}):")
            for agent in agents["matched"]:
                description = f" — {agent['description']}" if agent["description"] else ""
                lines.append(f"- `{agent['id']}` (`{agent['file']}`){description}")
        else:
            lines.append(
                f"Agents available ({agents['total']}): "
                + ", ".join(f"`{item['id']}`" for item in agents["matched"])
            )
    elif not agents["directory"]:
        lines.append("Agent definitions: NOT FOUND (no `.claude/agents/` directory).")
    else:
        lines.append(f"Agent definitions: NOT FOUND (no agent matches `{role}`).")
    lines.append("")
    skills = people["skills"]
    if skills["matched"]:
        if role:
            lines.append(f"Skills matching the role ({len(skills['matched'])} of {skills['total']}):")
            for skill in skills["matched"]:
                description = f" — {skill['description']}" if skill["description"] else ""
                lines.append(f"- `{skill['id']}`{description}")
        else:
            lines.append(
                f"Skills available ({skills['total']}): "
                + ", ".join(f"`{item['id']}`" for item in skills["matched"])
            )
    elif not skills["directory"]:
        lines.append("Skills: NOT FOUND (no `.claude/skills/` directory).")
    else:
        lines.append(f"Skills: NOT FOUND (no skill matches `{role}`).")
    lines.append("")

    lines.append("## Project Architecture")
    lines.append("")
    lines.append("### Key Directories")
    lines.append("")
    lines.append("| Directory | Purpose (from its CLAUDE.md) |")
    lines.append("|-----------|------------------------------|")
    if data["directories"]:
        for entry in data["directories"]:
            purpose = cell(entry["purpose"]) if entry["purpose"] else "NOT FOUND (no CLAUDE.md)"
            lines.append(f"| `{entry['directory']}/` | {purpose} |")
    else:
        lines.append("| NOT FOUND | no top-level directories |")
    lines.append("")
    lines.append("### Key Files")
    lines.append("")
    lines.append("| File | Purpose | Read Priority | Status |")
    lines.append("|------|---------|---------------|--------|")
    for doc in data["docs"]:
        status = doc["status"] if doc["status"] == "FOUND" else f"NOT FOUND ({doc['detail']})"
        lines.append(f"| `{doc['path']}` | {cell(doc['purpose'])} | {doc['priority']} | {cell(status)} |")
    lines.append("")

    lines.append("## Current Standards and Conventions")
    lines.append("")
    statuses = {doc["path"]: doc["status"] for doc in data["docs"]}
    for name in ("CLAUDE.md", "AGENTS.md"):
        lines.append(f"- `{name}`: {statuses.get(name, 'NOT FOUND')}")
    if data["rules"]:
        lines.append("- Rules in `.claude/rules/`: " + ", ".join(f"`{name}`" for name in data["rules"]))
    else:
        lines.append("- Rules in `.claude/rules/`: NOT FOUND (no `.claude/rules/*.md`)")
    lines.append("")

    lines.append("## Current State of Your Area")
    lines.append("")
    state = data["state"]
    lines.append("| Area | Found | Status |")
    lines.append("|------|-------|--------|")
    for label, value in (
        ("GDD documents (`design/gdd/*.md`)", state["gdd_count"]),
        ("Architecture decisions (`docs/architecture` ADRs)", state["adr_count"]),
        ("Stories (`production/epics/**/story-*.md`)", state["story_count"]),
        ("Sprint plans (`production/sprints/sprint-*.md`)", state["sprint_count"]),
    ):
        lines.append(f"| {label} | {value} | {'FOUND' if value else 'NOT FOUND'} |")
    lines.append(
        f"| Control manifest | - | "
        f"{'FOUND (`' + state['control_manifest'] + '`)' if state['control_manifest'] else 'NOT FOUND'} |"
    )
    lines.append(
        f"| Sprint status | - | "
        f"{'FOUND (`' + state['sprint_status'] + '`)' if state['sprint_status'] else 'NOT FOUND'} |"
    )
    lines.append("")

    lines.append("## Current Sprint Context")
    lines.append("")
    if state["sprint_plan"]:
        lines.append(f"Latest sprint plan: `{state['sprint_plan']}`")
    else:
        lines.append("Latest sprint plan: NOT FOUND (no `production/sprints/sprint-*.md`)")
    if state["sprint_status"]:
        lines.append(f"Sprint status: `{state['sprint_status']}`")
    else:
        lines.append("Sprint status: NOT FOUND (no `production/sprint-status.yaml`)")
    lines.append("")

    lines.append("## Key Dependencies")
    lines.append("")
    dependencies = data["dependencies"]
    if dependencies["team_skills"]:
        lines.append(
            "Team pipelines that include this role: "
            + ", ".join(f"`{name}`" for name in dependencies["team_skills"])
            + " (read their roster for collaborators)."
        )
    if dependencies["specialists"]:
        lines.append(
            "Engine specialists from `project.yaml`: "
            + ", ".join(f"{key}=`{value}`" for key, value in dependencies["specialists"].items())
        )
    if not dependencies["team_skills"] and not dependencies["specialists"]:
        lines.append(
            "NOT FOUND (no `team-*` skill matched the role and project.yaml has no `specialists:` block)."
        )
    lines.append("")

    lines.append("## Common Pitfalls")
    lines.append("")
    if data["pitfalls"]:
        for pitfall in data["pitfalls"]:
            lines.append(f"- {pitfall}")
    else:
        lines.append(
            "NOT FOUND (no stage disagreement, missing engine, test command or control manifest to flag)."
        )
    lines.append("")

    lines.append("## Commands")
    lines.append("")
    lines.append("| Command | Value | Source |")
    lines.append("|---------|-------|--------|")
    for key in COMMAND_KEYS:
        command = data["commands"][key]
        if command["configured"]:
            lines.append(f"| {key} | `{cell(command['configured'])}` | project.yaml |")
        elif command["engine_default"]:
            lines.append(
                f"| {key} | NOT FOUND | project.yaml has no `commands.{key}`; "
                f"engine table default: `{cell(command['engine_default'])}` |"
            )
        else:
            lines.append(
                f"| {key} | NOT FOUND | project.yaml has no `commands.{key}` "
                "and the engine table has no default |"
            )
    lines.append("")

    lines.append("## Recent Activity")
    lines.append("")
    activity = data["activity"]
    if activity["commits"]:
        lines.append(f"Recent commits (last {len(activity['commits'])}, subjects only):")
        lines.append("")
        for subject in activity["commits"]:
            lines.append(f"- {subject}")
    else:
        reason = activity["error"] or "no commits in this repository"
        lines.append(f"Recent commits: NOT FOUND ({reason})")
    lines.append("")

    lines.append("## First Tasks")
    lines.append("")
    tasks = []
    first = [doc["path"] for doc in data["docs"] if doc["status"] == "FOUND" and doc["priority"] == "first"]
    if first:
        tasks.append("Read " + ", ".join(f"`{path}`" for path in first) + ".")
    if role and agents["matched"]:
        tasks.append(f"Read the role's agent definition: `{agents['matched'][0]['file']}`.")
    elif not role:
        tasks.append("Pick a role (`/onboard <role>`) or read `.claude/docs/agent-roster.md` to choose one.")
    if state["control_manifest"]:
        tasks.append("Read `docs/architecture/control-manifest.md` before writing any code.")
    if data["commands"]["test"]["configured"]:
        tasks.append(f"Run the tests: `{data['commands']['test']['configured']}`.")
    else:
        tasks.append("No `commands.test`: ask how the tests are run before writing any.")
    if state["sprint_plan"]:
        tasks.append(f"Read the current sprint: `{state['sprint_plan']}`.")
    else:
        tasks.append("No sprint plan: ask the producer what to work on first.")
    tasks.append("Answer the open questions below with the team before changing files.")
    for index, task in enumerate(tasks, 1):
        lines.append(f"{index}. {task}")
    lines.append("")

    lines.append("## Questions to Ask")
    lines.append("")
    questions = []
    if not stage["stage"]:
        questions.append("No project stage is recorded: which stage is the project in?")
    elif stage["disagreements"]:
        questions.append("The stage sources disagree: which value is right?")
    if not engine["name"]:
        questions.append("No engine is configured: which engine and version should I use?")
    if not engine["language"]:
        questions.append("No language is recorded: which language do I write in?")
    if statuses.get("design/gdd/systems-index.md") != "FOUND":
        questions.append("No GDD systems index: where are the system designs documented?")
    if not state["control_manifest"]:
        questions.append("No control manifest: which coding rules should I follow?")
    if not state["sprint_plan"]:
        questions.append("No sprint plan: what should I work on first?")
    if not data["commands"]["test"]["configured"]:
        questions.append("No `commands.test`: how do I run the tests?")
    if not data["commands"]["build"]["configured"]:
        questions.append("No `commands.build`: how is the game built?")
    if not activity["commits"]:
        questions.append("Recent activity is unavailable: what changed most recently?")
    if not questions:
        questions.append("None: every section the collector reads is present.")
    for question in questions:
        lines.append(f"- {question}")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def draft_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    if not path.is_relative_to(DRAFT_ROOT.resolve()):
        raise SystemExit(
            f"onboard-context: --out must be under {DRAFT_ROOT} (got {path}). "
            "The final onboarding document is /onboard's to write."
        )
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draft an onboarding document from the real project.")
    parser.add_argument("--role", help="role or area to focus the draft, e.g. gameplay-programmer")
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument("--json", action="store_true", help="print the gathered facts as JSON")
    parser.add_argument("--out", help=f"write the draft to a file under {DRAFT_ROOT}")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"onboard-context: root is not a directory: {args.root}")
    destination = draft_path(args.out) if args.out else None

    data = collect(root, args.role)
    rendered = json.dumps(data, indent=2, ensure_ascii=False) if args.json else render_markdown(data)
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote draft: {destination}")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
