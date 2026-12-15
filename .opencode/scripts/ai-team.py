#!/usr/bin/env python3
"""AI TEAM: inline sector orchestration in the main chat, two teams at a time.

There are no sector sessions. The president loads each selected team skill
inline in the main chat, the team skill delegates its specialist passes to
subagents, and results are written to production/ai-team/results/. The president
asks the user between batches at every rigor and relays answers forward.

All rigor modes are supported; a missing project.yaml falls back to minimal
defaults and the packaged sector map. Pass `--root <project>` when the runner is
invoked from the installed copy, so prototypes and results land in the project
and not beside the script. With no `--root`, the project is taken from
`CCGS_PROJECT_DIR` or the nearest project directory containing the command.

The decision log in `production/ai-team/decisions.json` keeps every user
decision as `D-NNN` (question, choice, optional feeding skill, status). A
repeated question+choice merges instead of duplicating, a new choice for the
same question supersedes the old entry, and `decisions --open` lists only the
current ones.

The digest reads `production/ai-team/results/*.md` plus the profile and reports
each sector's verdict, open questions, next actions and one-line summary. It
flags results with no verdict (shown as NOT ASSESSED), empty or placeholder-only
results, duplicate sectors and results older than the plan/profile. `--write`
saves `production/ai-team/digest.md`; only pass it after the user approved the
write.

Commands:

    python3 .opencode/scripts/ai-team.py --root . detect
    python3 .opencode/scripts/ai-team.py phase
    python3 .opencode/scripts/ai-team.py profile --kind game --idea "..." --orientation both --type "..." --style "..." --genre "..." --platform "..." --engine "..."
    python3 .opencode/scripts/ai-team.py prototype --kind game --idea "..."
    python3 .opencode/scripts/ai-team.py prototype-verdict PROCEED
    python3 .opencode/scripts/ai-team.py prototype-status
    python3 .opencode/scripts/ai-team.py decision --add "question" --choice "option" [--feeds <skill>] [--supersede D-NNN]
    python3 .opencode/scripts/ai-team.py decisions [--json] [--open]
    python3 .opencode/scripts/ai-team.py digest [--json] [--write]
    python3 .opencode/scripts/ai-team.py plan --kind game --brief @design/game-brief.md
    python3 .opencode/scripts/ai-team.py status
    python3 .opencode/scripts/ai-team.py batch
    python3 .opencode/scripts/ai-team.py mark --sector qa --status COMPLETE
    python3 .opencode/scripts/ai-team.py report
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

import yaml

SCRIPT_PATH = Path(__file__).resolve()
PACKAGE_ROOT = SCRIPT_PATH.parents[2]
SYSTEM_ROOT = Path("/etc/opencode")


def resolve_root(explicit: str | None = None) -> Path:
    """Find the *project* workspace, never the script's installation directory.

    Order: explicit ``--root``, ``CCGS_PROJECT_DIR``, the nearest ancestor of the
    current directory with a ``project.yaml`` or the AI TEAM sector config, then
    the packaged root. ``/etc/opencode`` (and its ``/etc`` parent) are excluded:
    they hold this runner's system copy, not a user project.
    """
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("CCGS_PROJECT_DIR")
    if env:
        return Path(env).expanduser().resolve()
    cwd = Path.cwd().resolve()
    excluded = {SYSTEM_ROOT, SYSTEM_ROOT.parent}
    for candidate in (cwd, *cwd.parents):
        if candidate in excluded:
            continue
        if ((candidate / "project.yaml").is_file()
                or (candidate / ".opencode/config/ai-team-sectors.json").is_file()):
            return candidate
    if PACKAGE_ROOT not in excluded:
        return PACKAGE_ROOT
    return cwd


def apply_root(root: Path) -> None:
    """Recompute every path global after the root has been resolved."""
    global ROOT, WORK, PLAN, STATE, BRIEF, PROFILE_MD, PROFILE_JSON
    global IMPROVEMENTS, PROTOTYPES_DIR, PROTOTYPE_STATE, SECTORS, DECISIONS
    global RESULTS_DIR, DIGEST, CONFIG_CANDIDATES, WORK_MAP_CANDIDATES
    ROOT = root.resolve()
    WORK = ROOT / "production/ai-team"
    PLAN = WORK / "plan.json"
    STATE = WORK / "state.json"
    BRIEF = WORK / "brief.md"
    PROFILE_MD = WORK / "profile.md"
    PROFILE_JSON = WORK / "profile.json"
    IMPROVEMENTS = WORK / "improvements.md"
    PROTOTYPES_DIR = WORK / "prototypes"
    PROTOTYPE_STATE = WORK / "prototype-state.json"
    DECISIONS = WORK / "decisions.json"
    RESULTS_DIR = WORK / "results"
    DIGEST = WORK / "digest.md"
    SECTORS = ROOT / ".opencode/config/ai-team-sectors.json"
    CONFIG_CANDIDATES = (
        SECTORS,
        PACKAGE_ROOT / ".opencode/config/ai-team-sectors.json",
        PACKAGE_ROOT / "config/ai-team-sectors.json",
        SYSTEM_ROOT / "config/ai-team-sectors.json",
    )
    WORK_MAP_CANDIDATES = (
        ROOT / ".opencode/config/ai-team-work-map.json",
        PACKAGE_ROOT / ".opencode/config/ai-team-work-map.json",
        PACKAGE_ROOT / "config/ai-team-work-map.json",
        SYSTEM_ROOT / "config/ai-team-work-map.json",
    )


apply_root(resolve_root())


def rigor() -> str:
    path = ROOT / "project.yaml"
    if not path.is_file():
        return "minimal"
    project = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str((project.get("modes") or {}).get("rigor", "minimal"))


def config_path() -> Path:
    return next((path for path in CONFIG_CANDIDATES if path.is_file()), CONFIG_CANDIDATES[-1])


def setup_note() -> str:
    missing = []
    if not (ROOT / "project.yaml").is_file():
        missing.append("project.yaml (defaults: modes.rigor=minimal, automation=collaborative)")
    if not SECTORS.is_file():
        missing.append(f"{SECTORS.relative_to(ROOT)} (using {config_path()})")
    return "Workspace defaults applied: " + "; ".join(missing) if missing else ""


def sector_map() -> dict[str, Any]:
    return json.loads(config_path().read_text(encoding="utf-8"))


def work_map() -> dict[str, Any]:
    source = next((path for path in WORK_MAP_CANDIDATES if path.is_file()), None)
    if source is None:
        return {"phases": [], "team_skills": {}, "choice_rules": []}
    return json.loads(source.read_text(encoding="utf-8"))


def detect_phase() -> str:
    config = ROOT / "project.yaml"
    if config.is_file():
        data = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
        stage = str((data.get("project") or {}).get("stage") or "").strip().lower()
        if stage in {p["id"] for p in work_map()["phases"]}:
            return stage

    if any(ROOT.glob("docs/release/**/*.md")) or any(ROOT.glob("production/releases/**/*.md")):
        return "release"
    if any(ROOT.glob("production/qa/evidence/**/*")) or any(ROOT.glob("docs/perf-profile/**/*.md")):
        return "polish"

    code_root = "src"
    if config.is_file():
        data = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
        code_root = str((data.get("engine") or {}).get("code_root") or "src")
    suffixes = {".gd", ".cs", ".ts", ".tsx", ".js", ".jsx", ".cpp", ".h", ".java", ".kt", ".py"}
    source_dir = ROOT / code_root
    if source_dir.is_dir():
        count = sum(1 for p in source_dir.rglob("*") if p.is_file() and p.suffix in suffixes)
        if count >= 10:
            return "production"

    if any(ROOT.glob("production/epics/*/story-*.md")):
        return "pre-production"
    if any(ROOT.glob("docs/architecture/adr-*.md")):
        return "technical-setup"
    if (ROOT / "design/gdd/systems-index.md").is_file():
        return "systems-design"
    for rel in ("design/gdd/game-concept.md", "design/game-brief.md", "design/software-brief.md"):
        if (ROOT / rel).is_file():
            return "concept"
    return "concept"


def phase_goals(phase: str) -> dict[str, Any]:
    return next((p for p in work_map()["phases"] if p["id"] == phase), {})


def phase_warnings(phase: str, sectors: list[dict[str, Any]]) -> list[str]:
    skills = work_map()["team_skills"]
    warnings = []
    for sector in sectors:
        team_skill = sector.get("team_skill")
        if not team_skill:
            continue
        allowed = set(skills.get(team_skill, {}).get("phases", []))
        if allowed and phase not in allowed:
            warnings.append(
                f"{sector['id']} uses /{team_skill}, which belongs to "
                f"{', '.join(sorted(allowed))}; current phase is {phase}"
            )
    return warnings


def cmd_phase(_: argparse.Namespace) -> None:
    mapping = work_map()
    phase = detect_phase()
    goal = phase_goals(phase)
    print(f"PHASE {phase} — {goal.get('label', phase)}")
    print(f"GOAL {goal.get('goal', 'UNVERIFIED')}")
    print(f"TEAM {', '.join(goal.get('team_skills', [])) or 'none'}")
    print(f"SUBAGENT {', '.join(goal.get('subagents', [])) or 'none'}")
    print(f"AVOID {', '.join(goal.get('avoid', [])) or 'none'}")
    for rule in mapping.get("choice_rules", []):
        print(f"RULE {rule}")


def definition_exists(relative: str) -> bool:
    """A skill/agent may use the repo layout or the native system layout."""
    native = relative.split("/", 1)[1] if relative.startswith(".opencode/") else relative
    bases = (ROOT, PACKAGE_ROOT, Path("/etc/opencode"))
    return any(
        (base / candidate).is_file()
        for base in bases
        for candidate in (relative, native)
    )


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"missing {path.relative_to(ROOT)} — run the plan command first")
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_brief(raw: str | None) -> str:
    if raw and raw.startswith("@"):
        path = Path(raw[1:])
        if not path.is_absolute():
            path = ROOT / path
        return path.read_text(encoding="utf-8")
    if raw:
        return raw
    for candidate in ("design/game-brief.md", "design/software-brief.md"):
        path = ROOT / candidate
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return "No written brief found. Work from the project files and mark assumptions UNVERIFIED."


def load_profile() -> dict[str, str]:
    if not PROFILE_JSON.is_file():
        return {}
    data = json.loads(PROFILE_JSON.read_text(encoding="utf-8"))
    return {str(key): str(value) for key, value in data.items() if key != "collectedAt"}


def profile_text(profile: dict[str, str]) -> str:
    if not profile:
        return ""
    kind = profile.get("kind", "project")
    description = f"Description: {profile.get('idea', 'UNVERIFIED')}"
    if kind == "game":
        return "\n".join([
            description,
            f"Orientation: {profile.get('orientation', 'UNVERIFIED')}",
            f"Game type: {profile.get('type', 'UNVERIFIED')}",
            f"Genre: {profile.get('genre', 'UNVERIFIED')}",
            f"Style: {profile.get('style', 'UNVERIFIED')}",
            f"Platform: {profile.get('platform', 'UNVERIFIED')}",
            f"Engine: {profile.get('engine', 'UNVERIFIED')}",
        ])
    return "\n".join([
        description,
        f"Orientation: {profile.get('orientation', 'UNVERIFIED')}",
        f"App/tool type: {profile.get('type', 'UNVERIFIED')}",
        f"Domain: {profile.get('genre', 'UNVERIFIED')}",
        f"UI style: {profile.get('style', 'UNVERIFIED')}",
        f"Platform: {profile.get('platform', 'UNVERIFIED')}",
        f"Stack: {profile.get('engine', 'UNVERIFIED')}",
    ])


def cmd_profile(args: argparse.Namespace) -> None:
    profile = {
        "kind": args.kind,
        "idea": args.idea,
        "orientation": args.orientation,
        "type": args.type,
        "style": args.style,
        "genre": args.genre,
        "platform": args.platform,
        "engine": args.engine,
        "collectedAt": datetime.now(UTC).isoformat(),
    }
    WORK.mkdir(parents=True, exist_ok=True)
    write_json(PROFILE_JSON, profile)
    PROFILE_MD.write_text(
        f"# AI TEAM profile — {args.kind}\n\n{profile_text(profile)}\n",
        encoding="utf-8",
    )
    print(f"PROFILE {PROFILE_MD.relative_to(ROOT)}")
    print(profile_text(profile))


SOURCE_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".jsx", ".cpp", ".h", ".java", ".kt", ".py"}


def detect_signals() -> list[str]:
    """Artifacts that show the project is already in development."""
    signals: list[str] = []
    active = ROOT / "production/session-state/active.md"
    if active.is_file():
        text = active.read_text(encoding="utf-8")
        if re.search(r"<!--\s*/?\s*STATUS", text) or "Next step:" in text or "In progress" in text:
            signals.append(f"active.md — {active.relative_to(ROOT)}")
    for rel in (
        "design/game-brief.md",
        "design/gdd/game-concept.md",
        "design/software-brief.md",
    ):
        path = ROOT / rel
        if path.is_file():
            signals.append(f"design — {rel}")

    code_root = "src"
    config = ROOT / "project.yaml"
    if config.is_file():
        data = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
        code_root = str((data.get("engine") or {}).get("code_root") or "src")
    source_dir = ROOT / code_root
    if source_dir.is_dir():
        count = sum(1 for p in source_dir.rglob("*") if p.is_file() and p.suffix in SOURCE_SUFFIXES)
        if count >= 2:
            signals.append(f"code — {count} source files in {code_root}/")
    prototypes = ROOT / "prototypes"
    if prototypes.is_dir():
        for path in sorted(prototypes.glob("*/index.html")):
            signals.append(f"prototype — {path.relative_to(ROOT)}")
    return signals


def cmd_detect(_: argparse.Namespace) -> None:
    signals = detect_signals()
    if not signals:
        print("NO_EXISTING_PROJECT — no design doc, active checkpoint, code or prototype found")
        return
    print("EXISTING_PROJECT — report these signals to the user before any new-project question")
    for signal in signals:
        print(f"  {signal}")


def load_prototype_state() -> dict[str, Any]:
    if not PROTOTYPE_STATE.is_file():
        return {}
    return json.loads(PROTOTYPE_STATE.read_text(encoding="utf-8"))


def write_prototype_state(state: dict[str, Any]) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    PROTOTYPE_STATE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def current_prototype() -> dict[str, Any] | None:
    state = load_prototype_state()
    if not state:
        return None
    version_dir = PROTOTYPES_DIR / f"v{state.get('version', 0)}"
    if not (version_dir / "index.html").is_file() and not any(
        version_dir.iterdir()
    ):
        return None
    return {"version": state.get("version", 0), "state": state, "dir": version_dir}


def archive_current_prototype() -> int | None:
    current = current_prototype()
    if not current:
        return None
    version = current["version"]
    version_dir = PROTOTYPES_DIR / f"v{version}"
    if version_dir.is_dir():
        return version
    return None


def cmd_prototype(args: argparse.Namespace) -> None:
    """Create or report the current prototype gate state.

    Usage:
        python3 .opencode/scripts/ai-team.py prototype --kind game --idea "..."
        python3 .opencode/scripts/ai-team.py prototype-verdict PROCEED
        python3 .opencode/scripts/ai-team.py prototype-status
    """
    kind = args.kind
    idea = args.idea or resolve_brief(args.brief)[:200]
    WORK.mkdir(parents=True, exist_ok=True)
    PROTOTYPES_DIR.mkdir(parents=True, exist_ok=True)

    current = current_prototype()
    if current and current["state"].get("verdict") == "PROCEED":
        print(
            f"PROTOTYPE_ALREADY_APPROVED — v{current['version']} at "
            f"{current['dir'].relative_to(ROOT)}"
        )
        return

    version = (current["version"] + 1) if current else 1
    version_dir = PROTOTYPES_DIR / f"v{version}"
    version_dir.mkdir(parents=True, exist_ok=True)

    # Write a minimal, runnable prototype marker + instructions. The actual
    # playable file is produced by /prototype in the main chat; this records
    # the intent and the expected open target.
    index = version_dir / "index.html"
    if not index.is_file():
        index.write_text(
            f"<!doctype html><html><body><h1>AI TEAM prototype v{version}</h1>"
            f"<p>{idea}</p></body></html>",
            encoding="utf-8",
        )

    state = {
        "version": version,
        "kind": kind,
        "idea": idea,
        "verdict": None,
        "dir": str(version_dir.relative_to(ROOT)),
        "createdAt": datetime.now(UTC).isoformat(),
    }
    write_prototype_state(state)
    print(
        f"PROTOTYPE_CREATED — v{version} at {version_dir.relative_to(ROOT)}. "
        f"Run /prototype to build it, then use prototype-verdict PROCEED/PIVOT/KILL."
    )


def cmd_prototype_verdict(args: argparse.Namespace) -> None:
    verdict = args.verdict.upper()
    if verdict not in ("PROCEED", "PIVOT", "KILL"):
        raise SystemExit("verdict must be PROCEED, PIVOT or KILL")
    current = current_prototype()
    if not current:
        raise SystemExit("no prototype state found — run prototype first")
    state = current["state"]
    state["verdict"] = verdict
    state["verdictAt"] = datetime.now(UTC).isoformat()
    write_prototype_state(state)
    print(f"PROTOTYPE_VERDICT — v{current['version']}: {verdict}")
    if verdict == "PIVOT":
        next_version = current["version"] + 1
        print(f"Next prototype version will be v{next_version} — run prototype again.")
    if verdict == "KILL":
        print("Prototype killed — AI TEAM run aborted.")


def cmd_prototype_status(_: argparse.Namespace) -> None:
    current = current_prototype()
    if not current:
        print("PROTOTYPE_NONE — no prototype created yet")
        return
    state = current["state"]
    print(
        f"PROTOTYPE v{current['version']} — verdict: "
        f"{state.get('verdict') or 'PENDING'} — {current['dir'].relative_to(ROOT)}"
    )
    print(f"idea: {state.get('idea', '')}")
    if state.get("verdict") == "PROCEED":
        print("Ready to proceed to AI TEAM team orchestration.")


def load_decisions() -> dict[str, Any]:
    if not DECISIONS.is_file():
        return {"decisions": []}
    data = json.loads(DECISIONS.read_text(encoding="utf-8"))
    data.setdefault("decisions", [])
    return data


def decision_key(text: str) -> str:
    """Case- and whitespace-insensitive identity for a question or choice."""
    return " ".join(text.split()).casefold()


def next_decision_id(entries: list[dict[str, Any]]) -> str:
    numbers = [
        int(match.group(1))
        for entry in entries
        if (match := re.fullmatch(r"D-(\d+)", str(entry.get("id", ""))))
    ]
    return f"D-{max(numbers, default=0) + 1:03d}"


def cmd_decision(args: argparse.Namespace) -> None:
    data = load_decisions()
    entries = data["decisions"]
    question = " ".join(args.add.split())
    choice = " ".join(args.choice.split())
    if not question or not choice:
        raise SystemExit("--add and --choice must not be empty")

    target = None
    if args.supersede:
        target = next((e for e in entries if e.get("id") == args.supersede), None)
        if target is None:
            known = ", ".join(str(e.get("id", "?")) for e in entries) or "none"
            raise SystemExit(f"unknown decision {args.supersede}; known: {known}")

    key = decision_key(question)
    entry = next(
        (
            e for e in entries
            if e.get("status") == "open"
            and decision_key(str(e.get("question", ""))) == key
            and decision_key(str(e.get("choice", ""))) == decision_key(choice)
        ),
        None,
    )
    merged = entry is not None
    if entry is None:
        entry = {
            "id": next_decision_id(entries),
            "date": datetime.now(UTC).isoformat(),
            "question": question,
            "choice": choice,
            "feeds": args.feeds,
            "status": "open",
        }
        entries.append(entry)
    elif args.feeds:
        entry["feeds"] = args.feeds

    superseded: list[str] = []
    for old in entries:
        if old is entry or old.get("status") != "open":
            continue
        if decision_key(str(old.get("question", ""))) == key:
            old["status"] = "superseded"
            old["supersededBy"] = entry["id"]
            superseded.append(str(old["id"]))
    if target is not None and target is not entry and target.get("status") != "superseded":
        target["status"] = "superseded"
        target["supersededBy"] = entry["id"]
        superseded.append(str(target["id"]))

    write_json(DECISIONS, data)
    action = "merged" if merged else "added"
    feeds = f" -> {entry['feeds']}" if entry.get("feeds") else ""
    print(f"DECISION {entry['id']} {action}: {entry['question']} => {entry['choice']}{feeds}")
    for old_id in superseded:
        print(f"SUPERSEDED {old_id} by {entry['id']}")


def cmd_decisions(args: argparse.Namespace) -> None:
    entries = load_decisions()["decisions"]
    if args.open:
        entries = [e for e in entries if e.get("status") == "open"]
    if args.json:
        print(json.dumps({"decisions": entries}, ensure_ascii=False, indent=2))
        return
    if not entries:
        print("NO_DECISIONS" + (" open" if args.open else ""))
        return
    for entry in entries:
        feeds = f" -> {entry['feeds']}" if entry.get("feeds") else ""
        date = str(entry.get("date", ""))[:10]
        print(
            f"{entry.get('id', '?')} [{entry.get('status', 'open')}] {date} "
            f"{entry.get('question', '')} => {entry.get('choice', '')}{feeds}"
        )
        if entry.get("supersededBy"):
            print(f"  superseded by {entry['supersededBy']}")


VERDICT_RE = re.compile(r"\b(NOT ASSESSED|PASS|CONCERNS|FAIL|READY|BLOCKED)\b", re.IGNORECASE)
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
PLACEHOLDER_RE = re.compile(
    r"^(?:tbd|todo|n/?a|none|nothing|placeholder|pending|\.\.\.|…|-+|--|<[^>]+>)$",
    re.IGNORECASE,
)
GENERIC_SECTORS = {"result", "results", "report", "summary", "index", "output", "final", "digest"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def clean_line(line: str) -> str:
    """Strip list markers and surrounding markdown emphasis from a line."""
    text = BULLET_RE.sub("", line.strip())
    return text.strip("*_` ")


def unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered = []
    for item in items:
        key = " ".join(item.split()).casefold()
        if key and key not in seen:
            seen.add(key)
            ordered.append(item)
    return ordered


def section_bodies(lines: list[str]) -> list[tuple[str, list[str]]]:
    """(lowercase heading, body lines) per heading, in document order."""
    sections: list[tuple[str, list[str]]] = []
    open_bodies: list[tuple[int, list[str]]] = []
    for line in lines:
        match = HEADING_RE.match(line)
        if match:
            level = len(match.group(1))
            open_bodies = [(lvl, body) for lvl, body in open_bodies if lvl < level]
            body: list[str] = []
            sections.append((match.group(2).strip().lower(), body))
            open_bodies.append((level, body))
            continue
        for _, body in open_bodies:
            body.append(line)
    return sections


def matching_section_lines(
    sections: list[tuple[str, list[str]]], pattern: str
) -> list[str]:
    lines: list[str] = []
    for title, body in sections:
        if re.search(pattern, title):
            lines.extend(body)
    return lines


def extract_verdict(lines: list[str]) -> str | None:
    """Find the verdict tolerantly: a verdict line first, then a bare keyword line."""
    for line in lines:
        if "verdict" not in line.lower():
            continue
        match = VERDICT_RE.search(line)
        if match:
            return " ".join(match.group(1).upper().split())
    for line in lines:
        if HEADING_RE.match(line):
            continue
        text = clean_line(line).rstrip(".:!")
        if VERDICT_RE.fullmatch(text):
            return " ".join(text.upper().split())
    return None


def extract_questions(lines: list[str], sections: list[tuple[str, list[str]]]) -> list[str]:
    found = [
        clean_line(line)
        for line in matching_section_lines(sections, r"open questions?|^questions?$")
        if not HEADING_RE.match(line)
    ]
    found.extend(
        clean_line(line)
        for line in lines
        if not HEADING_RE.match(line) and clean_line(line).endswith("?")
    )
    return [text for text in unique(found) if text and not PLACEHOLDER_RE.match(text)]


def extract_next_actions(lines: list[str], sections: list[tuple[str, list[str]]]) -> list[str]:
    found = [
        clean_line(line)
        for line in matching_section_lines(sections, r"next (?:steps?|actions?)")
        if not HEADING_RE.match(line)
    ]
    for line in lines:
        match = re.match(
            r"^\s*(?:next (?:step|action)|action)\s*[:\-]\s*(.+)$", line, re.IGNORECASE
        )
        if match:
            found.append(clean_line(match.group(1)))
    return [text for text in unique(found) if text and not PLACEHOLDER_RE.match(text)]


def extract_summary(lines: list[str], sections: list[tuple[str, list[str]]]) -> str:
    candidates = [
        clean_line(line)
        for line in matching_section_lines(sections, r"summary|overview")
        if not HEADING_RE.match(line)
    ]
    candidates.extend(
        clean_line(line)
        for line in lines
        if not HEADING_RE.match(line)
    )
    for text in candidates:
        text = re.sub(r"^(?:summary|overview)\s*[:\-]\s*", "", text, flags=re.IGNORECASE)
        if not text or text.endswith("?") or text.startswith("|"):
            continue
        if PLACEHOLDER_RE.match(text):
            continue
        if re.match(
            r"^(?:verdict|status|sector|result|kind|date|owner|profile)\b",
            text,
            re.IGNORECASE,
        ):
            continue
        if VERDICT_RE.fullmatch(text.rstrip(".:! ")):
            continue
        return text if len(text) <= 140 else text[:137].rstrip() + "..."
    return ""


def placeholder_only(lines: list[str]) -> bool:
    """True when a result has only headings, blanks and placeholder tokens."""
    for line in lines:
        if HEADING_RE.match(line):
            continue
        text = clean_line(line)
        if not text or PLACEHOLDER_RE.match(text):
            continue
        return False
    return True


def sector_for(path: Path, lines: list[str]) -> str:
    """Sector id from the file name, falling back to the first heading."""
    stem = slug(path.stem)
    stem = re.sub(r"^\d+-", "", stem)
    stem = re.sub(r"^(?:results?|sector)-", "", stem)
    stem = re.sub(r"-(?:results?|reports?|summary|output|final|digest)$", "", stem)
    if stem and stem not in GENERIC_SECTORS:
        return stem
    for line in lines:
        match = HEADING_RE.match(line)
        if not match:
            continue
        heading = re.sub(
            r"-(?:results?|reports?|summary|output|final|digest)$",
            "",
            slug(match.group(2)),
        )
        if heading and heading not in GENERIC_SECTORS:
            return heading
    return stem or slug(path.stem) or path.stem.lower()


def result_reference_mtime() -> tuple[float, Path] | None:
    """Newest plan/profile timestamp; older results are stale."""
    candidates = [
        (path.stat().st_mtime, path)
        for path in (PLAN, PROFILE_JSON, PROFILE_MD)
        if path.is_file()
    ]
    return max(candidates) if candidates else None


def collect_result(
    path: Path,
    lines: list[str],
    sector: str,
    reference: tuple[float, Path] | None,
    by_sector: dict[str, list[Path]],
) -> dict[str, Any]:
    verdict = extract_verdict(lines)
    sections = section_bodies(lines)
    mtime = path.stat().st_mtime
    flags: list[str] = []
    if verdict is None:
        flags.append("no verdict line")
    if placeholder_only(lines):
        flags.append("empty or placeholder-only result")
    if reference is not None and mtime < reference[0]:
        flags.append(f"older than {reference[1].relative_to(ROOT)}")
    siblings = sorted(p.name for p in by_sector.get(sector, []) if p != path)
    if siblings:
        flags.append(f"duplicate sector (also {', '.join(siblings)})")
    return {
        "file": str(path.relative_to(ROOT)),
        "sector": sector,
        "verdict": verdict or "NOT ASSESSED",
        "verdictFound": verdict is not None,
        "openQuestions": extract_questions(lines, sections),
        "nextActions": extract_next_actions(lines, sections),
        "summary": extract_summary(lines, sections),
        "modifiedAt": datetime.fromtimestamp(mtime, UTC).isoformat(),
        "flags": flags,
    }


def build_digest() -> dict[str, Any]:
    paths = sorted(RESULTS_DIR.glob("*.md")) if RESULTS_DIR.is_dir() else []
    parsed = []
    for path in paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        parsed.append((path, lines, sector_for(path, lines)))
    by_sector: dict[str, list[Path]] = {}
    for path, _, sector in parsed:
        by_sector.setdefault(sector, []).append(path)
    reference = result_reference_mtime()
    entries = [
        collect_result(path, lines, sector, reference, by_sector)
        for path, lines, sector in parsed
    ]
    entries.sort(key=lambda entry: (entry["sector"], entry["file"]))
    not_assessed = sorted(
        {entry["sector"] for entry in entries if entry["verdict"] == "NOT ASSESSED"}
    )
    verdicts: dict[str, int] = {}
    for entry in entries:
        verdicts[entry["verdict"]] = verdicts.get(entry["verdict"], 0) + 1
    return {
        "generatedAt": datetime.now(UTC).isoformat(),
        "profile": load_profile(),
        "reference": str(reference[1].relative_to(ROOT)) if reference else None,
        "summary": {
            "results": len(entries),
            "sectors": len(by_sector),
            "verdicts": verdicts,
        },
        "notAssessed": not_assessed,
        "results": entries,
    }


def digest_rows(entries: list[dict[str, Any]]) -> list[tuple[str, str, str, str]]:
    rows = []
    for entry in entries:
        action = entry["nextActions"][0] if entry["nextActions"] else "-"
        if len(action) > 60:
            action = action[:57].rstrip() + "..."
        rows.append((entry["sector"], entry["verdict"], str(len(entry["openQuestions"])), action))
    return rows


def format_table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    widths = [
        max([len(headers[index])] + [len(row[index]) for row in rows])
        for index in range(len(headers))
    ]

    def render(cells: tuple[str, ...]) -> str:
        return "  ".join(
            cell.ljust(widths[index]) for index, cell in enumerate(cells)
        ).rstrip()

    separator = tuple("-" * width for width in widths)
    return [render(headers), render(separator)] + [render(row) for row in rows]


def markdown_table(rows: list[tuple[str, str, str, str]]) -> list[str]:
    def cell(text: str) -> str:
        return text.replace("|", "\\|")

    lines = ["| Sector | Verdict | Open questions | Next action |", "|---|---|---|---|"]
    lines.extend(f"| {cell(a)} | {cell(b)} | {cell(c)} | {cell(d)} |" for a, b, c, d in rows)
    return lines


def print_digest(digest: dict[str, Any]) -> None:
    entries = digest["results"]
    if not entries:
        print("NO_RESULTS — production/ai-team/results/ has no *.md files")
        return
    summary = digest["summary"]
    print(f"DIGEST {summary['results']} result(s) — {summary['sectors']} sector(s)")
    profile = digest["profile"]
    if profile:
        print(f"PROFILE {profile.get('kind', 'project')}: {profile.get('idea', 'UNVERIFIED')}")
    if digest["reference"]:
        print(f"REFERENCE {digest['reference']}")
    headers = ("Sector", "Verdict", "Open questions", "Next action")
    for line in format_table(headers, digest_rows(entries)):
        print(line)
    if digest["notAssessed"]:
        print(f"NOT ASSESSED: {', '.join(digest['notAssessed'])}")
    flagged = [(entry["file"], flag) for entry in entries for flag in entry["flags"]]
    if flagged:
        print("FLAGS")
        for file, flag in flagged:
            print(f"- {file}: {flag}")
    questions = [
        (entry["sector"], question)
        for entry in entries
        for question in entry["openQuestions"]
    ]
    if questions:
        print("OPEN QUESTIONS")
        for sector, question in questions:
            print(f"- {sector}: {question}")


def write_digest(digest: dict[str, Any]) -> None:
    entries = digest["results"]
    lines = [
        "# AI TEAM digest",
        "",
        f"Generated: {digest['generatedAt']}",
    ]
    profile = digest["profile"]
    if profile:
        lines.append(
            f"Profile: {profile.get('kind', 'project')} — {profile.get('idea', 'UNVERIFIED')}"
        )
    if digest["reference"]:
        lines.append(f"Reference: {digest['reference']}")
    lines.extend(["", *markdown_table(digest_rows(entries)), ""])
    if digest["notAssessed"]:
        lines.extend(["## NOT ASSESSED", ""])
        lines.extend(f"- {sector}" for sector in digest["notAssessed"])
        lines.append("")
    flagged = [(entry["file"], flag) for entry in entries for flag in entry["flags"]]
    if flagged:
        lines.extend(["## Flags", ""])
        lines.extend(f"- `{file}`: {flag}" for file, flag in flagged)
        lines.append("")
    questions = [
        (entry["sector"], question)
        for entry in entries
        for question in entry["openQuestions"]
    ]
    if questions:
        lines.extend(["## Open questions", ""])
        lines.extend(f"- **{sector}**: {question}" for sector, question in questions)
        lines.append("")
    DIGEST.parent.mkdir(parents=True, exist_ok=True)
    DIGEST.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def cmd_digest(args: argparse.Namespace) -> None:
    digest = build_digest()
    if args.write:
        write_digest(digest)
    if args.json:
        print(json.dumps(digest, ensure_ascii=False, indent=2))
        return
    if args.write:
        print(f"DIGEST_WRITTEN {DIGEST.relative_to(ROOT)}")
    print_digest(digest)


def select_sectors(
    mapping: dict[str, Any], kind: str, brief: str, requested: str | None, limit: int
) -> tuple[list[str], dict[str, Any], dict[str, dict[str, Any]]]:
    """Choose sectors; no team-skill keyword means a direct subagent may own it."""
    rules = mapping["selection"]
    available = mapping["kinds"][kind]
    definitions: dict[str, dict[str, Any]] = {
        sid: {"id": sid, **data} for sid, data in available.items()
    }
    fallback_ids: list[str] = []
    for key, data in mapping.get("fallback_agents", {}).items():
        sid = f"sa-{key}"
        if sid in definitions:
            continue
        definitions[sid] = {
            "id": sid,
            "mode": "subagent",
            "team_skill": None,
            "lead_agent": data["agent"],
            "focus": data["focus"],
        }
        fallback_ids.append(sid)
    all_ids = list(available) + fallback_ids

    reasons: dict[str, str] = {}
    explicit = requested and requested != "auto"
    if explicit:
        wanted = [s.strip() for s in requested.split(",") if s.strip()]
        if requested == "all":
            wanted = list(all_ids)
        unknown = [s for s in wanted if s not in all_ids]
        if unknown:
            raise SystemExit(f"unknown sectors: {unknown}; available: {all_ids}")
        for sector in wanted:
            reasons[sector] = "explicit"
        mode = "explicit"
    else:
        wanted = []
        for sector in rules[kind]["always"]:
            if sector in available and sector not in wanted:
                wanted.append(sector)
                reasons[sector] = "always required"
        for sector in rules[kind]["default_core"]:
            if sector in available and sector not in wanted:
                wanted.append(sector)
                reasons[sector] = "default core"
        lowered = brief.lower()
        for sector, words in rules[kind]["keywords"].items():
            if sector in wanted:
                continue
            matched = []
            for word in words:
                if re.search(rf"\b(?:no|not|without)\s+{re.escape(word)}\b", lowered):
                    continue
                if word in lowered:
                    matched.append(word)
            if matched:
                reasons[sector] = f"brief keyword: {matched[0]}"
                if len(wanted) < limit:
                    wanted.append(sector)
                else:
                    reasons[sector] = "brief keyword, skipped by device cap"
        for sid in fallback_ids:
            words = mapping["fallback_agents"][sid[3:]]["keywords"]
            matched = []
            for word in words:
                if re.search(rf"\b(?:no|not|without)\s+{re.escape(word)}\b", lowered):
                    continue
                if word in lowered:
                    matched.append(word)
            if matched:
                reasons[sid] = f"fallback subagent: {matched[0]}"
                if len(wanted) < limit:
                    wanted.append(sid)
                else:
                    reasons[sid] = "fallback subagent, skipped by device cap"
        mode = "auto"

    if len(wanted) > limit:
        for sector in wanted[limit:]:
            reasons[sector] = "skipped by device cap"
        wanted = wanted[:limit]

    skipped = [
        {"id": sector, "reason": reasons.get(sector, "not selected")}
        for sector in all_ids
        if sector not in wanted
    ]
    selection = {
        "mode": mode,
        "maxSectors": limit,
        "selectedReasons": {sector: reasons.get(sector, "selected") for sector in wanted},
        "skipped": skipped,
        "fallbackAgents": fallback_ids,
    }
    return wanted, selection, definitions


def make_batches(sectors: list[str], size: int) -> list[list[str]]:
    return [sectors[i:i + size] for i in range(0, len(sectors), size)]


def _require_prototype_approved(skip_prototype: bool) -> None:
    """Prototype must be approved before team orchestration starts.

    For a game this is a playable browser prototype; for software it is a
    minimal spike. The veredict is stored in production/ai-team/prototype-state.json.
    """
    if skip_prototype:
        return
    current = current_prototype()
    if not current or current["state"].get("verdict") != "PROCEED":
        raise SystemExit(
            "PROTOTYPE_REQUIRED — no approved prototype. "
            "Run prototype first (build it, test it), then "
            "prototype-verdict PROCEED. Use --skip-prototype only to override."
        )


def cmd_plan(args: argparse.Namespace) -> None:
    mapping = sector_map()
    if args.kind not in mapping["kinds"]:
        raise SystemExit(f"unknown kind {args.kind!r}; use game or software")
    _require_prototype_approved(args.skip_prototype)
    brief = resolve_brief(args.brief)
    profile = load_profile()
    if profile and profile.get("kind") != args.kind:
        print(f"NOTE profile kind {profile.get('kind')!r} ignored for {args.kind!r}")
        profile = {}
    profile_block = profile_text(profile)
    if profile_block:
        brief = brief.rstrip() + "\n\n## AI TEAM profile\n" + profile_block + "\n"
    limit = args.max_sectors or int(mapping["selection"]["max_sectors"])
    batch_size = args.batch_size or int(mapping["selection"]["batch_size"])
    if limit < 1 or batch_size < 1:
        raise SystemExit("--max-sectors and --batch-size must be at least 1")
    wanted, selection, definitions = select_sectors(mapping, args.kind, brief, args.sectors, limit)
    phase = args.phase or detect_phase()
    sector_definitions = [definitions[s] for s in wanted]
    warnings = phase_warnings(phase, sector_definitions)
    for sector in wanted:
        definition = definitions[sector]
        skill = definition.get("team_skill")
        agent = definition["lead_agent"]
        if skill and not definition_exists(f".opencode/commands/{skill}.md"):
            raise SystemExit(f"sector {sector}: missing command {skill}")
        if not definition_exists(f".opencode/agents/{agent}.md"):
            raise SystemExit(f"sector {sector}: missing agent {agent}")

    batches = make_batches(wanted, batch_size)
    plan = {
        "runID": datetime.now(UTC).strftime("ai-team-%Y%m%dT%H%M%SZ"),
        "kind": args.kind,
        "rigor": rigor(),
        "phase": phase,
        "phaseGoal": phase_goals(phase).get("goal", "UNVERIFIED"),
        "phaseWarnings": warnings,
        "mode": "inline-main-chat",
        "projectDirectory": str(ROOT),
        "mainSessionID": os.environ.get("OPENCODE_SESSION_ID"),
        "selection": selection,
        "profile": profile,
        "batchSize": batch_size,
        "batches": [
            {"index": index, "sectors": batch, "status": "PENDING"}
            for index, batch in enumerate(batches, 1)
        ],
        "sectors": [definitions[s] for s in wanted],
        "createdAt": datetime.now(UTC).isoformat(),
    }
    state = {
        "runID": plan["runID"],
        "mainSessionID": plan["mainSessionID"],
        "mode": "inline-main-chat",
        "batches": [
            {"index": index, "sectors": batch, "status": "PENDING"}
            for index, batch in enumerate(batches, 1)
        ],
        "sectors": {sector: {"status": "PENDING", "result": None} for sector in wanted},
    }
    WORK.mkdir(parents=True, exist_ok=True)
    BRIEF.write_text(brief, encoding="utf-8")
    write_json(PLAN, plan)
    write_json(STATE, state)
    print(
        f"PLAN {plan['runID']} — {args.kind}, {len(wanted)} sectors "
        f"(mode {selection['mode']}, cap {limit}, rigor {plan['rigor']}, "
        f"batch size {batch_size})"
    )
    note = setup_note()
    if note:
        print(f"NOTE {note}")
    print(f"PHASE {phase} — {plan['phaseGoal']}")
    for warning in warnings:
        print(f"PHASE-WARN {warning}")
    if profile_block:
        print("profile:")
        for line in profile_block.splitlines():
            print(f"  {line}")
    for batch in plan["batches"]:
        print(f"  batch {batch['index']}: {', '.join(batch['sectors'])}")
    for sector in plan["sectors"]:
        reason = selection["selectedReasons"][sector["id"]]
        owner = (
            f"/{sector['team_skill']}" if sector.get("team_skill")
            else f"subagent:{sector['lead_agent']}"
        )
        print(
            f"    {sector['id']}: {owner} "
            f"(lead {sector['lead_agent']}, {reason})"
        )
    if selection["skipped"]:
        print("skipped:")
        for item in selection["skipped"]:
            print(f"  {item['id']}: {item['reason']}")
    print(f"brief: {BRIEF.relative_to(ROOT)}")


def find_batch(state: dict[str, Any], number: int | None) -> dict[str, Any]:
    batches = state["batches"]
    if number is not None:
        match = next((b for b in batches if b["index"] == number), None)
        if not match:
            raise SystemExit(f"no batch {number}; available: {[b['index'] for b in batches]}")
        return match
    match = next((b for b in batches if b["status"] in ("PENDING", "IN_PROGRESS")), None)
    if not match:
        raise SystemExit("no pending batch — run report")
    return match


def sector_instruction(plan: dict[str, Any], sector: dict[str, Any], index: int) -> str:
    skill = sector.get("team_skill")
    if skill:
        ownership = (
            f"Load the `{skill}` skill **inline here** with the `skill` tool "
            "(or read its SKILL.md). Never call `subagent` with a `/team-*` id: the team "
            "skill is an orchestrator, not a subagent.\n"
            "Inside that skill, delegate each named specialist pass to the matching "
            "subagent with `subagent`, collect each return, and use them as evidence. "
        )
    else:
        ownership = (
            f"No team skill matched this need. The president orchestrates the "
            f"`{sector['lead_agent']}` subagent directly: read its agent file, brief it "
            "with the profile below, collect its return and use it as evidence. "
            "Do not invent a `/team-*` skill for this sector.\n"
        )
    return (
        f"AI TEAM batch {index}, sector `{sector['id']}`, in the main chat.\n"
        + ownership
        + "Return decisions, conflicts and open questions to the president; do not "
        "call the question tool here.\n"
        f"Sector focus: {sector['focus']}\n"
        f"Project phase: {plan.get('phase', 'UNVERIFIED')} — {plan.get('phaseGoal', 'UNVERIFIED')}\n"
        f"Owner objective: {work_map()['team_skills'].get(skill, {}).get('objective', sector['focus'])}\n"
        "Project profile:\n" + (profile_text(plan.get("profile", {})) or "UNVERIFIED") + "\n"
        "After the skill's report, ask for approval before writing "
        f"`production/ai-team/results/{sector['id']}.md`, then call "
        f"`python3 $RUNNER mark --sector {sector['id']} --status COMPLETE`.\n"
    )


def cmd_batch(args: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    brief = BRIEF.read_text(encoding="utf-8") if BRIEF.is_file() else resolve_brief(None)
    batch = find_batch(state, args.number)
    print(f"BATCH {batch['index']} — {len(batch['sectors'])} team skills inline")
    for sector in plan["sectors"]:
        if sector["id"] in batch["sectors"]:
            print("-" * 60)
            print(sector_instruction(plan, sector, batch["index"]))
            print("Project brief / context:")
            print("---")
            print(brief[:12000])
            print("---")
    batch["status"] = "IN_PROGRESS"
    write_json(STATE, state)


def cmd_mark(args: argparse.Namespace) -> None:
    state = read_json(STATE)
    if args.sector not in state["sectors"]:
        raise SystemExit(f"unknown sector {args.sector!r}")
    entry = state["sectors"][args.sector]
    entry["status"] = args.status
    if args.result:
        entry["result"] = args.result
    for batch in state["batches"]:
        if args.sector not in batch["sectors"]:
            continue
        statuses = [state["sectors"][sid]["status"] for sid in batch["sectors"]]
        if all(value in ("COMPLETE", "FAIL") for value in statuses):
            batch["status"] = "COMPLETE" if "FAIL" not in statuses else "FAIL"
    write_json(STATE, state)
    print(f"MARK {args.sector}: {args.status} — {entry.get('result') or 'no result path'}")


def cmd_status(_: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    print(f"{plan['runID']} — {plan['kind']} — {plan['mode']} — main {state.get('mainSessionID') or 'UNKNOWN'}")
    for batch in state["batches"]:
        print(f"batch {batch['index']}: {batch['status']:12} {', '.join(batch['sectors'])}")
        for sector in batch["sectors"]:
            entry = state["sectors"][sector]
            print(f"  {sector:16} {entry['status']:12} {entry.get('result') or '-'}")


def cmd_report(_: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    lines = [
        f"# AI TEAM consolidated result — {plan['runID']}",
        "",
        (
            f"Kind: {plan['kind']} · Rigor: {plan['rigor']} · Mode: {plan['mode']} · "
            f"Main session: `{state.get('mainSessionID') or 'UNKNOWN'}`"
        ),
        "",
        f"Phase: {plan.get('phase', 'UNVERIFIED')} — {plan.get('phaseGoal', 'UNVERIFIED')}",
        "",
        profile_text(plan.get("profile", {})) or "Profile: UNVERIFIED",
        "",
        "Phase warnings: " + ("; ".join(plan.get("phaseWarnings", [])) or "none"),
        "",
        (
            f"Batches: {len(plan['batches'])} · Batch size: {plan['batchSize']} · "
            f"Sectors: {len(plan['sectors'])}"
        ),
        "",
        "| Batch | Sector | Team skill | Status | Result |",
        "|---|---|---|---|---|",
    ]
    owner_by_id = {
        s["id"]: (f"/{s['team_skill']}" if s.get("team_skill") else f"subagent:{s['lead_agent']}")
        for s in plan["sectors"]
    }
    for batch in state["batches"]:
        for sector in batch["sectors"]:
            entry = state["sectors"][sector]
            lines.append(
                f"| {batch['index']} | {sector} | {owner_by_id[sector]} | "
                f"{entry['status']} | `{entry.get('result') or 'NOT ASSESSED'}` |"
            )
    skipped = plan.get("selection", {}).get("skipped", [])
    if skipped:
        lines.extend(["", "Skipped sectors (not orchestrated):", ""])
        for item in skipped:
            lines.append(f"- `{item['id']}` — {item['reason']}")
    lines.extend(["", "The president consolidates these results in the main chat.", ""])
    print("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", default=None,
        help="project workspace root (default: CCGS_PROJECT_DIR or nearest project directory)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan")
    plan.add_argument("--kind", choices=("game", "software"), required=True)
    plan.add_argument("--brief", help="brief text or @path; defaults to existing design brief")
    plan.add_argument("--sectors", default="auto", help="auto (default), 'all', or comma-separated ids")
    plan.add_argument("--max-sectors", type=int, help="cap; default from sector config")
    plan.add_argument("--batch-size", type=int, help="team skills per batch; default 2")
    plan.add_argument("--phase", help="override the detected project phase")
    plan.add_argument(
        "--skip-prototype", action="store_true",
        help="override the prototype gate (not recommended)",
    )
    plan.set_defaults(func=cmd_plan)

    phase_cmd = sub.add_parser("phase")
    phase_cmd.set_defaults(func=cmd_phase)

    profile = sub.add_parser("profile")
    profile.add_argument("--kind", choices=("game", "software"), required=True)
    profile.add_argument("--idea", required=True, help="one-sentence description of the project")
    profile.add_argument(
        "--orientation", required=True, choices=("horizontal", "vertical", "both"),
        help="breadth vs depth of the project",
    )
    profile.add_argument("--type", required=True, help="game type or app/tool type")
    profile.add_argument("--style", required=True, help="visual or UI style")
    profile.add_argument("--genre", required=True, help="game genre or app domain")
    profile.add_argument("--platform", required=True)
    profile.add_argument("--engine", required=True, help="engine or stack")
    profile.set_defaults(func=cmd_profile)

    prototype = sub.add_parser("prototype")
    prototype.add_argument("--kind", choices=("game", "software"), required=True)
    prototype.add_argument("--idea", required=True, help="one-sentence description of the project")
    prototype.set_defaults(func=cmd_prototype)

    verdict = sub.add_parser("prototype-verdict")
    verdict.add_argument("verdict", choices=("PROCEED", "PIVOT", "KILL"))
    verdict.set_defaults(func=cmd_prototype_verdict)

    prototype_status = sub.add_parser("prototype-status")
    prototype_status.set_defaults(func=cmd_prototype_status)

    decision = sub.add_parser("decision")
    decision.add_argument(
        "--add", required=True, metavar="QUESTION",
        help="the question the user answered",
    )
    decision.add_argument("--choice", required=True, help="the user's chosen option")
    decision.add_argument("--feeds", help="skill or sector that consumes this decision")
    decision.add_argument(
        "--supersede", metavar="D-NNN",
        help="mark this older decision superseded by the new one",
    )
    decision.set_defaults(func=cmd_decision)

    decisions = sub.add_parser("decisions")
    decisions.add_argument("--json", action="store_true", help="print the decision log as JSON")
    decisions.add_argument("--open", action="store_true", help="list only current (open) decisions")
    decisions.set_defaults(func=cmd_decisions)

    digest = sub.add_parser("digest")
    digest.add_argument("--json", action="store_true", help="print the digest as JSON")
    digest.add_argument(
        "--write", action="store_true",
        help="save production/ai-team/digest.md (only after the user approved the write)",
    )
    digest.set_defaults(func=cmd_digest)

    detect = sub.add_parser("detect")
    detect.set_defaults(func=cmd_detect)

    for name in ("batch", "run"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--number", type=int, help="batch number; default: next pending")
        cmd.set_defaults(func=cmd_batch)

    mark = sub.add_parser("mark")
    mark.add_argument("--sector", required=True)
    mark.add_argument("--status", choices=("COMPLETE", "FAIL", "IN_PROGRESS"), required=True)
    mark.add_argument("--result", help="relative result path")
    mark.set_defaults(func=cmd_mark)

    for name, func in (("status", cmd_status), ("report", cmd_report)):
        cmd = sub.add_parser(name)
        cmd.set_defaults(func=func)

    # Accept --root both before and after the subcommand. The top-level value is
    # the default; a subparser value (same dest) overrides it.
    for cmd in sub.choices.values():
        cmd.add_argument(
            "--root", dest="root", default=argparse.SUPPRESS,
            help="project workspace root for this command",
        )

    args = parser.parse_args()
    apply_root(resolve_root(args.root))
    args.func(args)


if __name__ == "__main__":
    main()
