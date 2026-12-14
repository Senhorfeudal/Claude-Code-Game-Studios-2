#!/usr/bin/env python3
"""Batch triage for /story-readiness: which stories can start now.

The readiness check answers "is this story ready"; a developer about to start
work needs the next question: "which stories can I start now, and what holds
the rest". This script joins the sources /story-readiness reads into three
queues with reasons, instead of hand-scanning the sprint.

Sources, all optional except the stories themselves:
- story files under production/epics: header Status, Type, Estimate, the ADR
  field and the Dependencies section;
- the newest production/sprints/*.md plan (--scope sprint): the stories it
  lists and the Must Have / Should Have / Nice to Have section they sit under;
- production/sprint-status.yaml: `- file:/status:/priority:` entries or
  `story: status` mappings, the machine status that can be ahead of a header;
- production/story-readiness/<story-stem>.json ledgers, when a story was
  checked before: a failing ADR-status item decides the ADR block instead of
  the story's own ADR field;
- production/session-state/story-triage.json, the previous run: a story that
  was blocked and is startable now is reported as newly ready, naming the
  dependency that became Complete.

Queues:
- START NOW: status Ready/Not Started, no dependency unfinished, no blocked
  ADR. Must Have and Should Have first.
- WAIT: blocked by a named dependency or ADR, with the action that unblocks it.
- DONE/IN REVIEW: excluded and counted, never queued. In Progress stories are
  excluded and counted separately.

Usage:
    python3 .claude/scripts/story-triage.py --root . --scope sprint
    python3 .claude/scripts/story-triage.py --root . --scope all --json
    python3 .claude/scripts/story-triage.py --root . --scope production/epics/core/story-001-hitbox.md

Exit codes: 0 triaged (an empty scope prints its message and writes no state),
2 usage error, 3 no path scope entry named a story.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

STATE = "production/session-state/story-triage.json"
LEDGER_DIR = "production/story-readiness"
PLAN_REF = re.compile(
    r"production/epics/[^\s|`'\"()\[\]]+/story-[^\s|`'\"()\[\]]+\.md"
)
STORY_TOKEN = re.compile(r"[\w./-]*story-[\w.-]+\.md")
STORY_NUMBER = re.compile(r"\bStory\s+(\d{1,3})\b", re.IGNORECASE)
ADR_ID = re.compile(r"\bADR[-_ ]?(\d{3,4})\b", re.IGNORECASE)
HEADER = re.compile(r"^##\s+(.+?)\s*$")
DEPENDS = re.compile(r"^\s*[-*]?\s*Depends on\s*:\s*(.*)$", re.IGNORECASE)
FINISHED = {"complete"}
STATUS_LABELS = {
    "complete": "Complete",
    "in_review": "In Review",
    "in_progress": "In Progress",
    "blocked": "Blocked",
    "ready": "Ready",
    "not_started": "Not Started",
    "draft": "Draft",
    "unknown": "unknown",
}
YAML_STATUS = {
    "backlog": "not_started",
    "ready-for-dev": "ready",
    "in-progress": "in_progress",
    "review": "in_review",
    "done": "complete",
    "blocked": "blocked",
}
STATUS_ALIASES = (
    ("in review", "in_review"),
    ("in progress", "in_progress"),
    ("not started", "not_started"),
    ("ready-for-dev", "ready"),
    ("backlog", "not_started"),
    ("complete", "complete"),
    ("review", "in_review"),
    ("blocked", "blocked"),
    ("draft", "draft"),
    ("ready", "ready"),
    ("done", "complete"),
)
PRIORITIES = (
    ("must have", "must-have"),
    ("should have", "should-have"),
    ("nice to have", "nice-to-have"),
)
PRIORITY_RANK = {"must-have": 3, "should-have": 2, "nice-to-have": 1, "": 0}
TOP_LEVEL = {"sprint", "goal", "start", "end", "generated", "updated", "stories"}
ENTRY_FIELDS = {
    "id", "name", "file", "priority", "status", "owner",
    "estimate_days", "blocker", "completed",
}


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def clean(value: str) -> str:
    text = re.sub(r"\s+#.*$", "", value).strip()
    return text.strip("\"'").strip()


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return norm_path(path)


def story_index(root: Path) -> list[Path]:
    return sorted((root / "production/epics").rglob("story-*.md"))


def canonical_status(value: str) -> str:
    text = normalize(value)
    if not text:
        return "unknown"
    for alias, canonical in STATUS_ALIASES:
        if text == alias or text.startswith(alias):
            return canonical
    return "unknown"


def status_label(canonical: str) -> str:
    return STATUS_LABELS.get(canonical, canonical or "-")


# --- story files ------------------------------------------------------------


def first_heading(lines: list[str]) -> int:
    for number, line in enumerate(lines):
        if HEADER.match(line):
            return number
    return len(lines)


def header_value(lines: list[str], names: tuple[str, ...]) -> str:
    pattern = re.compile(
        r"^\s*>?\s*\**\s*(?:"
        + "|".join(re.escape(name) for name in names)
        + r")\s*\**\s*:\s*(.*)$",
        re.IGNORECASE,
    )
    for line in lines[: first_heading(lines)]:
        match = pattern.match(line)
        if match:
            return match.group(1).strip()
    return ""


def story_title(lines: list[str]) -> str:
    for line in lines:
        match = re.match(r"^#\s+(.*)$", line)
        if match:
            return match.group(1).strip()
    return ""


def section_bounds(lines: list[str], name: str) -> tuple[int, int]:
    """1-based (heading line, last line) of a ## section; (0, 0) when absent."""
    start = 0
    for number, line in enumerate(lines, 1):
        match = HEADER.match(line)
        if not match:
            continue
        if start:
            return start, number - 1
        if normalize(match.group(1)) == normalize(name):
            start = number
    return (start, len(lines)) if start else (0, 0)


def dependency_text(lines: list[str]) -> str:
    start, end = section_bounds(lines, "Dependencies")
    if not start:
        return ""
    values = []
    for line in lines[start:end]:
        match = DEPENDS.match(line)
        if match:
            values.append(match.group(1).strip())
    if values:
        return " ".join(values)
    return " ".join(line.strip() for line in lines[start:end] if line.strip())


def resolve_story(root: Path, ref: str, parent: Path) -> str:
    text = norm_path(ref).strip("`'\"")
    if not text:
        return ""
    candidate = root / text
    if candidate.is_file():
        return rel(root, candidate)
    if text.lower().startswith("story-"):
        candidate = parent / text
        if candidate.is_file():
            return rel(root, candidate)
    stem = Path(text).stem.lower()
    if stem:
        for path in story_index(root):
            if path.stem.lower() == stem:
                return rel(root, path)
    return ""


def dependency_refs(text: str, parent: Path, root: Path) -> list[str]:
    refs: list[str] = []
    for match in STORY_TOKEN.finditer(text):
        token = match.group(0).strip("./`'\"")
        if token and token not in refs:
            refs.append(token)
    for number in STORY_NUMBER.findall(text):
        wanted = f"story-{int(number):03d}"
        found = next(
            (path for path in sorted(parent.glob("story-*.md"))
             if path.stem.startswith(wanted)),
            None,
        )
        if found is None:
            found = next(
                (path for path in story_index(root) if path.stem.startswith(wanted)),
                None,
            )
        token = rel(root, found) if found else wanted
        if token not in refs:
            refs.append(token)
    return refs


def story_status(root: Path, story: str) -> tuple[str, str]:
    lines = read_text(root / story).splitlines()
    raw = header_value(lines, ("Status",))
    return raw, canonical_status(raw)


def story_adr_ids(lines: list[str]) -> list[str]:
    """The ADR ids on the story's ADR field, wherever the header or Context puts it."""
    field = re.compile(
        r"^\s*>?\s*\**\s*(?:ADR Governing Implementation|Governing ADRs?|ADR)"
        r"\s*\**\s*:\s*(.*)$",
        re.IGNORECASE,
    )
    ids: list[str] = []
    for line in lines:
        match = field.match(line)
        if not match:
            continue
        value = match.group(1)
        if re.search(r"\bN/A\b", value, re.IGNORECASE):
            continue
        for number in ADR_ID.findall(value):
            adr = f"ADR-{int(number):04d}"
            if adr not in ids:
                ids.append(adr)
    return ids


# --- ADRs -------------------------------------------------------------------


def adr_path(root: Path, adr: str) -> Path | None:
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return None
    number = int(adr.split("-")[-1])
    pattern = re.compile(rf"adr[-_ ]?0*{number}(?!\d)", re.IGNORECASE)
    for path in sorted(directory.rglob("*.md")):
        if pattern.search(path.name):
            return path
    return None


def adr_status(path: Path | None) -> str:
    if path is None or not path.is_file():
        return "missing"
    lines = read_text(path).splitlines()
    start, end = section_bounds(lines, "Status")
    if not start:
        return "unreadable"
    for line in lines[start:end]:
        text = line.strip().strip("*").strip()
        if not text or text.startswith("#"):
            continue
        word = re.split(r"[\s:—-]", text.strip("[]"), maxsplit=1)[0]
        return word or "unreadable"
    return "unreadable"


def adr_blockers(root: Path, adrs: list[str]) -> list[dict]:
    blockers: list[dict] = []
    for adr in adrs:
        status = adr_status(adr_path(root, adr))
        key = normalize(status)
        if key == "accepted":
            continue
        if key == "proposed":
            blockers.append(
                {
                    "kind": "adr",
                    "adr": adr,
                    "detail": f"{adr} (Proposed)",
                    "unblock": f"/architecture-decision accept {adr} once decided",
                }
            )
        elif key in ("deprecated", "superseded"):
            blockers.append(
                {
                    "kind": "adr",
                    "adr": adr,
                    "detail": f"{adr} ({status})",
                    "unblock": (
                        "point the story at the current ADR (edit its ADR field; "
                        "/create-stories never rewrites an existing story)"
                    ),
                }
            )
        elif key == "missing":
            blockers.append(
                {
                    "kind": "adr",
                    "adr": adr,
                    "detail": f"{adr} (no ADR file)",
                    "unblock": (
                        "create it with /architecture-decision, or fix the ADR id "
                        "in the story"
                    ),
                }
            )
        else:
            blockers.append(
                {
                    "kind": "adr",
                    "adr": adr,
                    "detail": f"{adr} (no readable Status)",
                    "unblock": f"/architecture-decision retrofit {adr}",
                }
            )
    return blockers


# --- readiness ledgers ------------------------------------------------------


def load_ledgers(root: Path) -> dict[str, dict]:
    ledgers: dict[str, dict] = {}
    directory = root / LEDGER_DIR
    if not directory.is_dir():
        return ledgers
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(read_text(path))
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        ledgers.setdefault(path.stem, data)
        story = norm_path(data.get("story", ""))
        if story:
            ledgers.setdefault(Path(story).stem, data)
    return ledgers


def ledger_adr_verdict(ledger: dict | None) -> tuple[bool, dict | None]:
    """(ledger checked the ADR item, its blocker). A passing item clears the block."""
    if not isinstance(ledger, dict):
        return False, None
    seen = False
    for item in ledger.get("items", []):
        if not isinstance(item, dict):
            continue
        check = normalize(item.get("check", ""))
        group = normalize(item.get("group", ""))
        if "adr" not in check and "adr" not in group:
            continue
        seen = True
        if normalize(item.get("status", "")) != "fail":
            continue
        fix = str(item.get("fix", "")).strip()
        detail = re.sub(r"^BLOCKED:\s*", "", fix, flags=re.IGNORECASE)
        match = ADR_ID.search(f"{check} {fix}")
        adr = f"ADR-{int(match.group(1)):04d}" if match else ""
        if not detail:
            detail = "the readiness ledger marks the ADR status as failing"
        unblock = detail
        if adr and ("accept" in detail.lower() or "proposed" in detail.lower()):
            unblock = f"/architecture-decision accept {adr} once decided"
        return True, {
            "kind": "adr",
            "adr": adr,
            "detail": detail,
            "unblock": unblock,
        }
    return seen, None


# --- sprint plan and sprint-status ------------------------------------------


def newest_plan(root: Path) -> Path | None:
    files = sorted(
        (root / "production/sprints").glob("*.md"),
        key=lambda path: (path.stat().st_mtime, path.name),
    )
    return files[-1] if files else None


def story_aliases(root: Path) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for path in story_index(root):
        target = rel(root, path)
        lines = read_text(path).splitlines()
        aliases[path.stem.lower()] = target
        number = re.match(r"story-(\d+)", path.stem)
        if number:
            aliases[f"story-{number.group(1)}"] = target
        title = story_title(lines)
        if title:
            aliases[normalize(title)] = target
            aliases[
                normalize(re.sub(r"^story\s*\d*\s*[:.-]\s*", "", title, flags=re.IGNORECASE))
            ] = target
    return {alias: target for alias, target in aliases.items() if len(alias) >= 4}


def keep_priority(entries: dict[str, str], key: str, priority: str) -> None:
    current = entries.get(key, "")
    if PRIORITY_RANK.get(priority or "", 0) > PRIORITY_RANK.get(current or "", 0):
        entries[key] = priority


def read_plan(path: Path, root: Path) -> tuple[dict[str, str], list[str]]:
    entries: dict[str, str] = {}
    missing: list[str] = []
    priority = ""
    aliases = story_aliases(root)
    for line in read_text(path).splitlines():
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            label = normalize(heading.group(2))
            matched = next((value for phrase, value in PRIORITIES if phrase in label), None)
            if matched:
                priority = matched
            elif len(heading.group(1)) <= 3:
                priority = ""
            continue
        refs = PLAN_REF.findall(line)
        if refs:
            for ref in refs:
                ref = norm_path(ref)
                if (root / ref).is_file():
                    keep_priority(entries, ref, priority)
                elif ref not in missing:
                    missing.append(ref)
            continue
        text = normalize(line)
        best: tuple[int, str] | None = None
        for alias, target in aliases.items():
            if alias in text and (best is None or len(alias) > best[0]):
                best = (len(alias), target)
        if best:
            keep_priority(entries, best[1], priority)
    return entries, missing


def read_sprint_status(
    path: Path, root: Path
) -> tuple[dict[str, dict], list[str]]:
    records: list[dict] = []
    mapping: dict[str, str] = {}
    current: dict | None = None
    for line in read_text(path).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        item = re.match(r"^\s*-\s+(.*)$", line)
        if item:
            if current is not None and (current.get("file") or current.get("id")):
                records.append(current)
            current = {}
            keyval = re.match(r"^([\w-]+)\s*:\s*(.*)$", item.group(1))
            if keyval:
                current[keyval.group(1)] = clean(keyval.group(2))
            continue
        keyval = re.match(r"^\s*([\w.-]+)\s*:\s*(.*)$", line)
        if not keyval:
            continue
        key, value = keyval.group(1), clean(keyval.group(2))
        if key in TOP_LEVEL:
            if key == "stories":
                current = None
            continue
        if current is not None and indent > 0:
            current[key] = value
            continue
        if key not in ENTRY_FIELDS and normalize(value) in YAML_STATUS:
            mapping[key] = value
    if current is not None and (current.get("file") or current.get("id")):
        records.append(current)

    entries: dict[str, dict] = {}
    unresolved: list[str] = []
    for record in records:
        ref = record.get("file") or record.get("id") or record.get("name") or ""
        target = resolve_story(root, ref, root)
        if not target:
            unresolved.append(ref)
            continue
        entries[target] = {
            "status": YAML_STATUS.get(normalize(record.get("status", "")), ""),
            "priority": normalize(record.get("priority", "")).replace("_", "-"),
        }
    for ref, status in mapping.items():
        target = resolve_story(root, ref, root)
        if not target:
            unresolved.append(ref)
            continue
        entry = entries.setdefault(target, {"status": "", "priority": ""})
        if not entry["status"]:
            entry["status"] = YAML_STATUS.get(normalize(status), "")
    return entries, unresolved


# --- triage -----------------------------------------------------------------


def effective_status(header: str, machine: str) -> str:
    values = [value for value in (header, machine) if value]
    if not values:
        return "unknown"
    for wanted in (
        "complete", "in_review", "in_progress", "blocked", "draft", "ready", "not_started",
    ):
        if wanted in values:
            return wanted
    return "unknown"


def dependency_blockers(root: Path, lines: list[str], story: str) -> tuple[list[dict], list[dict]]:
    blockers: list[dict] = []
    dependencies: list[dict] = []
    parent = (root / story).parent
    for ref in dependency_refs(dependency_text(lines), parent, root):
        resolved = resolve_story(root, ref, parent)
        if resolved:
            _raw, status = story_status(root, resolved)
        else:
            status = "missing"
        dependencies.append(
            {
                "ref": ref,
                "story": resolved or ref,
                "status": status,
                "status_label": status_label(status) if status != "missing" else "missing",
            }
        )
        if status in FINISHED:
            continue
        if status == "missing":
            detail = f"dependency {resolved or ref} (missing)"
            unblock = "create it, or fix the Depends on: line"
        elif status == "draft":
            detail = f"dependency {resolved} (Draft)"
            unblock = f"finish it with /create-stories: {resolved}"
        else:
            detail = f"dependency {resolved} ({status_label(status)})"
            unblock = f"finish {resolved}"
        blockers.append({"kind": "dependency", "detail": detail, "unblock": unblock})
    return dependencies, blockers


def status_blocker(status: str) -> dict:
    if status == "blocked":
        return {
            "kind": "status",
            "detail": "status Blocked",
            "unblock": "clear the blocker named in the story, then rerun /story-readiness",
        }
    if status == "draft":
        return {
            "kind": "status",
            "detail": "status Draft",
            "unblock": "finish the story design with /create-stories",
        }
    return {
        "kind": "status",
        "detail": "no readable Status line",
        "unblock": "add Status: Ready or Not Started to the story header",
    }


def entry_reason(entry: dict, bucket: str) -> str:
    if bucket == "start_now":
        if entry["dependencies"]:
            return "every dependency is Complete; no blocked ADR"
        return "no unfinished dependencies; no blocked ADR"
    if bucket == "wait":
        return "; ".join(f"blocked by {blocker['detail']}" for blocker in entry["blockers"])
    return status_label(entry["effective_status"])


def triage_story(
    root: Path,
    story: str,
    plan_priority: str,
    machine: dict,
    ledgers: dict[str, dict],
) -> dict:
    path = root / story
    lines = read_text(path).splitlines()
    raw_status = header_value(lines, ("Status",))
    header = canonical_status(raw_status)
    machine_status = machine.get("status", "")
    effective = effective_status(header, machine_status)
    priority = max(
        (plan_priority or "", machine.get("priority", "") or ""),
        key=lambda value: PRIORITY_RANK.get(value, 0),
    )
    ledger = ledgers.get(path.stem)
    dependencies, blockers = dependency_blockers(root, lines, story)
    ledger_checked, adr_block = ledger_adr_verdict(ledger)
    if adr_block:
        blockers.append(adr_block)
    elif not ledger_checked:
        blockers.extend(adr_blockers(root, story_adr_ids(lines)))

    if effective in ("complete", "in_review"):
        bucket = "done_in_review"
    elif effective == "in_progress":
        bucket = "in_progress"
    elif not blockers and effective in ("ready", "not_started"):
        bucket = "start_now"
    else:
        bucket = "wait"
        if not blockers:
            blockers.append(status_blocker(effective))

    entry = {
        "story": story,
        "title": story_title(lines),
        "status": raw_status or status_label(machine_status),
        "effective_status": effective,
        "type": header_value(lines, ("Type",)),
        "estimate": header_value(lines, ("Estimate",)),
        "priority": priority,
        "readiness": str(ledger.get("verdict", "")).strip() if isinstance(ledger, dict) else "",
        "adrs": story_adr_ids(lines),
        "dependencies": dependencies,
        "blockers": blockers,
        "bucket": bucket,
    }
    entry["reason"] = entry_reason(entry, bucket)
    return entry


def sort_entries(entries: list[dict]) -> list[dict]:
    status_rank = {"ready": 1, "not_started": 0}
    return sorted(
        entries,
        key=lambda entry: (
            -PRIORITY_RANK.get(entry["priority"], 0),
            -status_rank.get(entry["effective_status"], 0),
            entry["story"],
        ),
    )


def load_state(root: Path) -> dict:
    try:
        data = json.loads(read_text(root / STATE))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def newly_ready(start: list[dict], previous: dict) -> list[dict]:
    stories = previous.get("stories", {}) if isinstance(previous, dict) else {}
    if not isinstance(stories, dict):
        return []
    found: list[dict] = []
    for entry in start:
        prior = stories.get(entry["story"])
        if not isinstance(prior, dict) or prior.get("startable"):
            continue
        reasons: list[str] = []
        prior_deps = prior.get("dependencies", {})
        if not isinstance(prior_deps, dict):
            prior_deps = {}
        for dependency in entry["dependencies"]:
            before = prior_deps.get(dependency["story"], "")
            if before and before not in FINISHED and dependency["status"] in FINISHED:
                reasons.append(
                    f"dependency {dependency['story']} is now "
                    f"{status_label(dependency['status'])}"
                )
        if prior.get("adr_block") and not any(
            blocker["kind"] == "adr" for blocker in entry["blockers"]
        ):
            reasons.append("ADR block cleared")
        if not reasons:
            reasons.append("no longer blocked")
        found.append(
            {
                "story": entry["story"],
                "since": previous.get("date", ""),
                "reason": "; ".join(reasons),
            }
        )
    return found


def write_state(root: Path, scope: str, entries: list[dict]) -> str:
    stories = {
        entry["story"]: {
            "status": entry["effective_status"],
            "startable": entry["bucket"] == "start_now",
            "dependencies": {
                dependency["story"]: dependency["status"]
                for dependency in entry["dependencies"]
            },
            "adr_block": "; ".join(
                blocker["detail"]
                for blocker in entry["blockers"]
                if blocker["kind"] == "adr"
            ),
        }
        for entry in entries
    }
    path = root / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "date": datetime.date.today().isoformat(),
        "scope": scope,
        "stories": stories,
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return rel(root, path)


def empty_data(
    scope: str,
    message: str,
    issues: list[str],
    plan: str | None,
    missing_paths: bool = False,
) -> dict:
    return {
        "scope": scope,
        "plan": plan,
        "sprint_status": None,
        "empty": True,
        "message": message,
        "issues": issues,
        "start_now": [],
        "wait": [],
        "done_in_review": [],
        "in_progress": [],
        "newly_ready": [],
        "previous": None,
        "missing_paths": missing_paths,
        "counts": {
            "stories": 0,
            "start_now": 0,
            "wait": 0,
            "done": 0,
            "in_review": 0,
            "done_in_review": 0,
            "in_progress": 0,
        },
    }


def build(root: Path, scope_values: list[str]) -> dict:
    keyword = scope_values[0] if len(scope_values) == 1 else ""
    scope = keyword or " ".join(scope_values)
    plan_path = newest_plan(root) if keyword == "sprint" else None
    plan: dict[str, str] = {}
    issues: list[str] = []
    missing_paths = False

    status_path = root / "production/sprint-status.yaml"
    machine, unresolved = (
        read_sprint_status(status_path, root) if status_path.is_file() else ({}, [])
    )
    for ref in unresolved:
        issues.append(f"sprint-status names {ref}, but no story on disk matches")

    if keyword == "sprint":
        if plan_path is not None:
            plan, missing = read_plan(plan_path, root)
            for path in missing:
                issues.append(f"sprint plan lists {path}, but it is not on disk")
        paths = sorted(set(plan) | set(machine))
        if not paths:
            if plan_path is None and not status_path.is_file():
                message = (
                    "no sprint plan found in production/sprints/ and no "
                    "production/sprint-status.yaml. Run /sprint-plan to create the "
                    "sprint, or pass --scope all."
                )
            elif plan_path is not None:
                message = (
                    f"the sprint plan lists no stories: {rel(root, plan_path)}. "
                    "Add stories with /sprint-plan update, or pass --scope all."
                )
            else:
                message = (
                    "production/sprint-status.yaml lists no stories. Add stories "
                    "with /sprint-plan update, or pass --scope all."
                )
            return empty_data(scope, message, issues, rel(root, plan_path) if plan_path else None)
    elif keyword == "all":
        paths = sorted(rel(root, path) for path in story_index(root))
        if not paths:
            return empty_data(
                scope,
                "production/epics/ has no story-*.md files. Run /create-stories to "
                "add stories, or pass a story path.",
                issues,
                None,
            )
    else:
        found: set[str] = set()
        for value in scope_values:
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = root / candidate
            if candidate.is_file() and candidate.suffix == ".md":
                found.add(rel(root, candidate))
            elif candidate.is_dir():
                found.update(rel(root, path) for path in candidate.rglob("story-*.md"))
            else:
                issues.append(f"{value} is not a story file")
                missing_paths = True
        paths = sorted(found)
        if not paths:
            return empty_data(
                scope,
                "none of the paths given is a story file. Check the path, or pass "
                "--scope all.",
                issues,
                None,
                missing_paths,
            )

    ledgers = load_ledgers(root)
    entries = [
        triage_story(root, story, plan.get(story, ""), machine.get(story, {}), ledgers)
        for story in paths
    ]
    start = sort_entries([entry for entry in entries if entry["bucket"] == "start_now"])
    wait = sort_entries([entry for entry in entries if entry["bucket"] == "wait"])
    done = [entry for entry in entries if entry["bucket"] == "done_in_review"]
    progress = [entry for entry in entries if entry["bucket"] == "in_progress"]

    previous = load_state(root)
    fresh = newly_ready(start, previous)
    state = write_state(root, scope, entries)
    for entry in entries:
        del entry["bucket"]

    return {
        "scope": scope,
        "plan": rel(root, plan_path) if plan_path else None,
        "sprint_status": rel(root, status_path) if status_path.is_file() else None,
        "empty": False,
        "message": "",
        "issues": issues,
        "start_now": start,
        "wait": wait,
        "done_in_review": done,
        "in_progress": progress,
        "newly_ready": fresh,
        "previous": previous.get("date", ""),
        "state": state,
        "counts": {
            "stories": len(entries),
            "start_now": len(start),
            "wait": len(wait),
            "done": sum(1 for entry in done if entry["effective_status"] == "complete"),
            "in_review": sum(1 for entry in done if entry["effective_status"] == "in_review"),
            "done_in_review": len(done),
            "in_progress": len(progress),
        },
        "missing_paths": missing_paths,
    }


# --- output -----------------------------------------------------------------


def entry_line(entry: dict) -> str:
    bits = []
    if entry["priority"]:
        bits.append(f"[{entry['priority']}]")
    bits.append(entry["story"])
    bits.append(status_label(entry["effective_status"]))
    if entry["estimate"]:
        bits.append(entry["estimate"])
    return "- " + " · ".join(bits)


def render(data: dict) -> str:
    lines: list[str] = []
    if data["empty"]:
        lines.append(f"Story triage: no stories in scope ({data['scope']}).")
        lines.append(data["message"])
        for issue in data["issues"]:
            lines.append(f"- {issue}")
        return "\n".join(lines)

    header = f"## Story triage: {data['scope']}"
    if data["plan"]:
        header += f" ({data['plan']})"
    lines.append(header)
    counts = data["counts"]
    lines.append(
        f"{counts['stories']} stories in scope · START NOW {counts['start_now']} · "
        f"WAIT {counts['wait']} · DONE/IN REVIEW {counts['done_in_review']} · "
        f"In Progress {counts['in_progress']}"
    )
    if data["previous"]:
        if data["newly_ready"]:
            lines.append(f"Newly ready since the last triage ({data['previous']}):")
            for item in data["newly_ready"]:
                lines.append(f"- {item['story']}: {item['reason']}")
        else:
            lines.append("Newly ready since the last triage: none.")
    else:
        lines.append("Newly ready: no previous triage to compare with.")
    for issue in data["issues"]:
        lines.append(f"WARNING {issue}")

    for title, key, excluded in (
        ("START NOW", "start_now", False),
        ("WAIT", "wait", False),
        ("DONE / IN REVIEW", "done_in_review", True),
        ("In Progress", "in_progress", True),
    ):
        entries = data[key]
        lines.append("")
        suffix = ", excluded)" if excluded else ")"
        lines.append(f"### {title} ({len(entries)}{suffix}")
        if not entries:
            lines.append("- none.")
            continue
        for entry in entries:
            lines.append(entry_line(entry))
            lines.append(f"  {entry['reason']}")
            for blocker in entry["blockers"]:
                lines.append(f"  → {blocker['unblock']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch triage for /story-readiness: which stories can start now."
    )
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument(
        "--scope",
        nargs="+",
        default=["all"],
        help="sprint, all, or one or more story paths (default: all)",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="also write the output to this file (optional)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"story-triage: root is not a directory: {root}", file=sys.stderr)
        return 2

    data = build(root, args.scope)
    output = json.dumps(data, indent=2) if args.json else render(data)
    print(output)
    if args.out:
        target = Path(args.out).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(output + "\n", encoding="utf-8")
        print(f"Wrote {target}", file=sys.stderr)
    if data.get("missing_paths") and not data["counts"]["stories"]:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
