#!/usr/bin/env python3
"""Resume pack for a /dev-story story in a fresh session.

After a compaction, a crash or a new session the story, the checkpoint and the
implementation ledger each hold part of where the work stopped. This script
joins the three into one compact brief: what was done, what remains, what warns,
and the exact next command. It only reads:

    the story        Status, Type, ## Files, Acceptance Criteria, ## Test
                     Evidence and ## Completion Notes
    the checkpoint   production/session-state/active.md, and only when its
                     Current task line names this story
    the ledger       production/dev-story/<story-stem>.json, when it exists

The checkpoint is called stale when its Updated date is older than the story's
last commit (the file mtime when git cannot answer). A ledger whose status
disagrees with the story's Status, a checkpoint that does not match, and own
calls still pending are warned about rather than silently dropped.

--out writes the brief itself to a file under /tmp/opencode (nothing else is
ever written). --json prints the same data as one JSON object.

Usage:
    python3 .claude/scripts/dev-story-resume.py --story production/epics/core/story-001.md
    python3 .claude/scripts/dev-story-resume.py --story PATH --root . --json
    python3 .claude/scripts/dev-story-resume.py --story PATH --out /tmp/opencode/resume.md

Exit codes: 0 the brief was produced, 1 the story is missing or --out is outside
/tmp/opencode.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CHECKPOINT = "production/session-state/active.md"
LEDGER_DIR = "production/dev-story"
OUT_ROOT = Path("/tmp/opencode")
TEST_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".mjs", ".cpp", ".h"}
HEADING = re.compile(r"^(#+)\s+(.*)$")
FIELD = re.compile(r"\*{0,2}([A-Za-z][A-Za-z /-]*?)\*{0,2}:\s*(.*)$")
CHECKBOX = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s*(.*)$")
PATH_TOKEN = re.compile(r"[\w./<>-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|py|lua)\b")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BLOCKED = re.compile(r"(?:BLOCKED:|Blocked\s*[-\u2014])\s*(.+)", re.IGNORECASE)


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def display_path(path: Path, root: Path) -> str:
    try:
        return norm_path(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return norm_path(path)


def section(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading whose text starts with name, same level."""
    start = level = None
    for number, line in enumerate(lines):
        match = HEADING.match(line)
        if not match:
            continue
        if start is None:
            normalized = normalize(re.sub(r"[^A-Za-z0-9 ]+", " ", match.group(2)))
            if normalized.startswith(normalize(name)):
                start, level = number + 1, len(match.group(1))
            continue
        if len(match.group(1)) <= level:
            return lines[start:number]
    return lines[start:] if start is not None else None


def fields_of(lines: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in lines:
        match = FIELD.search(line.strip().lstrip("> "))
        if not match:
            continue
        key = normalize(match.group(1)).lower()
        value = re.sub(r"^\*+\s*", "", normalize(match.group(2))).strip()
        found.setdefault(key, value)
    return found


def checkpoint_region(text: str) -> list[str] | None:
    lines = text.splitlines()
    start = end = None
    for number, line in enumerate(lines):
        stripped = line.strip()
        if stripped == "<!-- CHECKPOINT -->" and start is None:
            start = number + 1
        elif stripped == "<!-- /CHECKPOINT -->" and start is not None:
            end = number
            break
    if start is None:
        return None
    return lines[start:end if end is not None else len(lines)]


def names_story(current_task: str, story: str) -> bool:
    line = normalize(current_task).lower()
    wanted = norm_path(story).lower()
    if wanted and wanted in line:
        return True
    stem = Path(wanted).stem
    return bool(stem) and stem in line


def read_checkpoint(root: Path, story: str) -> dict:
    result: dict = {
        "path": CHECKPOINT,
        "present": False,
        "matched": False,
        "error": "",
        "updated": "",
        "current_task": "",
        "next_step": "",
        "blocked_on": "",
        "files": [],
        "run_result": "",
    }
    path = root / CHECKPOINT
    if not path.is_file():
        return result
    result["present"] = True
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        result["error"] = str(error)
        return result
    block = checkpoint_region(text)
    if block is None:
        result["error"] = "no complete CHECKPOINT block"
        return result
    data = fields_of(block)
    current = data.get("current task", "")
    if not names_story(current, story):
        return result
    result.update(
        {
            "matched": True,
            "updated": data.get("updated", ""),
            "current_task": current,
            "next_step": data.get("next step", ""),
            "blocked_on": data.get("blocked on", ""),
            "files": [
                norm_path(item)
                for item in data.get("files in progress", "").split(",")
                if item.strip() and item.strip().lower() not in ("none", "n/a")
            ],
            "run_result": data.get("run result", ""),
        }
    )
    return result


def last_change(root: Path, story: Path) -> tuple[str, str]:
    """(date, source) of the story's last change: its last commit, else mtime."""
    relative = display_path(story, root)
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%cs", "--", relative],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is not None and result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip(), "commit"
    try:
        stamp = story.stat().st_mtime
    except OSError:
        return "", ""
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d"), "mtime"


def evidence_paths(text: str) -> list[str]:
    """Concrete test paths in Test Evidence; template brackets are skipped."""
    paths: list[str] = []

    def add(token: str) -> None:
        token = norm_path(token)
        if not token or any(char in token for char in "[]<>"):
            return
        if Path(token).suffix.lower() in TEST_SUFFIXES and token not in paths:
            paths.append(token)

    for span in re.findall(r"`([^`]+)`", text):
        if " " not in span:
            add(span)
    if paths:
        return paths
    for token in PATH_TOKEN.findall(text):
        add(token)
    return paths


def parse_story(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    status_raw = ""
    type_raw = ""
    for line in lines[:40]:
        match = FIELD.search(line.strip().lstrip("> "))
        if not match:
            continue
        key = normalize(match.group(1)).lower()
        if key == "status" and not status_raw:
            status_raw = match.group(2)
        elif key == "type" and not type_raw:
            type_raw = match.group(2)
    status_match = re.match(r"[A-Za-z][A-Za-z/ -]*", status_raw)
    type_match = re.match(r"[A-Za-z][A-Za-z/ -]*", type_raw)
    status = normalize(status_match.group(0)) if status_match else ""
    story_type = normalize(type_match.group(0)) if type_match else ""
    blocked = BLOCKED.search(status_raw)
    blocked_reason = re.sub(r"^BLOCKED:\s*", "", blocked.group(1).strip(), flags=re.I) if blocked else ""
    criteria: list[dict] = []
    for line in section(lines, "Acceptance Criteria") or []:
        match = CHECKBOX.match(line)
        if match and match.group(2).strip():
            criteria.append({"text": normalize(match.group(2)), "done": match.group(1).lower() == "x"})
    files: list[str] = []
    for line in section(lines, "Files") or []:
        for token in PATH_TOKEN.findall(line):
            token = norm_path(token)
            if token not in files:
                files.append(token)
    evidence = "\n".join(section(lines, "Test Evidence") or [])
    notes = fields_of(section(lines, "Completion Notes") or [])
    title = ""
    for line in lines:
        match = re.match(r"^#\s+(.*)$", line)
        if match:
            title = match.group(1).strip()
            break
    return {
        "title": title,
        "status": status,
        "status_raw": normalize(status_raw),
        "blocked_reason": normalize(blocked_reason),
        "type": story_type,
        "criteria": criteria,
        "files": files,
        "test_paths": evidence_paths(evidence),
        "notes": notes,
    }


def run_result_text(value: object) -> str:
    if isinstance(value, dict):
        kind = str(value.get("kind", "")).strip()
        text = str(value.get("text", "")).strip()
        if kind and text:
            return f"{kind} \u2014 {text}"
        return kind or text
    return normalize(value)


def read_ledger(root: Path, story: Path) -> dict:
    path = root / LEDGER_DIR / (story.stem + ".json")
    result: dict = {
        "path": norm_path(path.relative_to(root)) if path.is_relative_to(root) else norm_path(path),
        "present": False,
        "error": "",
        "status": "",
        "date": "",
        "runs_open": 0,
        "files": [],
        "test_evidence": "",
        "run_result": "",
        "blockers": [],
        "own_calls_pending": [],
    }
    if not path.is_file():
        return result
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        result["error"] = f"unreadable ledger: {error}"
        return result
    if not isinstance(data, dict):
        result["error"] = "the ledger is not a JSON object"
        return result
    result.update(
        {
            "present": True,
            "status": normalize(data.get("status", "")),
            "date": normalize(data.get("date", "")),
            "runs_open": int(data.get("runs_open", 0) or 0),
            "files": [norm_path(item) for item in data.get("files", []) or []],
            "test_evidence": norm_path(data.get("test_evidence", "")),
            "run_result": run_result_text(data.get("run_result")),
            "blockers": [normalize(item) for item in data.get("blockers", []) or [] if normalize(item)],
            "own_calls_pending": [
                {
                    "call": normalize(call.get("call", "")),
                    "location": norm_path(call.get("location", "")),
                    "runs_open": int(call.get("runs_open", 0) or 0),
                }
                for call in data.get("own_calls", []) or []
                if isinstance(call, dict)
                and normalize(call.get("decision", "pending")).lower() == "pending"
            ],
        }
    )
    return result


def mismatch(story_status: str, ledger_status: str) -> str:
    story = story_status.strip().lower()
    ledger = ledger_status.strip().lower()
    if not ledger:
        return ""
    if story.startswith("complete") and ledger != "implemented":
        return f"the story is Complete but the ledger says {ledger_status}"
    if ledger == "implemented" and story.startswith("blocked"):
        return "the ledger says Implemented but the story is Blocked"
    if ledger == "blocked" and not story.startswith("blocked"):
        return f"the ledger says BLOCKED but the story is {story_status or 'open'}"
    if ledger == "incomplete" and story.startswith("complete"):
        return "the ledger says INCOMPLETE but the story is Complete"
    return ""


def not_nothing(value: str) -> bool:
    return value.strip().lower() not in ("", "none", "nothing", "n/a", "-")


def build(root: Path, story_path: Path) -> dict:
    story_display = display_path(story_path, root)
    story = parse_story(story_path)
    checkpoint = read_checkpoint(root, story_display)
    ledger = read_ledger(root, story_path)
    last_date, last_source = last_change(root, story_path)
    warnings: list[str] = []

    if checkpoint["error"]:
        warnings.append(f"CHECKPOINT UNREADABLE: {checkpoint['error']}")
    stale = False
    if checkpoint["matched"] and DATE.match(checkpoint["updated"]) and DATE.match(last_date):
        if checkpoint["updated"] < last_date:
            stale = True
            warnings.append(
                f"STALE CHECKPOINT: updated {checkpoint['updated']}, older than the "
                f"story's last change {last_date} ({last_source})"
            )
    if ledger["error"]:
        warnings.append(f"LEDGER UNREADABLE: {ledger['error']}")
    if ledger["present"]:
        disagreement = mismatch(story["status"], ledger["status"])
        if disagreement:
            warnings.append(f"LEDGER/STORY MISMATCH: {disagreement}")
        for call in ledger["own_calls_pending"]:
            warnings.append(
                f"PENDING OWN CALL: {call['call'] or '(unnamed)'} at "
                f"{call['location'] or '-'} (open {call['runs_open']} run(s))"
            )

    marked = sum(1 for criterion in story["criteria"] if criterion["done"])
    total = len(story["criteria"])
    done_files = ledger["files"] or story["files"] or checkpoint["files"]
    last_run = ledger["run_result"] or checkpoint["run_result"]
    test_paths = story["test_paths"] or ([ledger["test_evidence"]] if ledger["test_evidence"] else [])
    missing = [path for path in test_paths if not (root / path).is_file()]

    blockers: list[str] = []
    if story["blocked_reason"]:
        blockers.append(story["blocked_reason"])
    if checkpoint["matched"] and not_nothing(checkpoint["blocked_on"]):
        blockers.append(checkpoint["blocked_on"])
    blockers += ledger["blockers"]
    blockers = list(dict.fromkeys(item for item in blockers if item))

    ledger_status = ledger["status"].lower()
    reason = ""
    if ledger_status in ("incomplete", "blocked"):
        reason = ledger["status"].upper()
        if ledger["blockers"]:
            reason += ": " + "; ".join(ledger["blockers"])
    elif story["status"].lower().startswith("blocked"):
        reason = "BLOCKED: " + (story["blocked_reason"] or "the story is Blocked")
    elif blockers:
        reason = "BLOCKED: " + blockers[0]
    elif story["notes"].get("criteria"):
        reason = f"Completion Notes: {story['notes']['criteria']}"

    resume = f"/dev-story {story_display}"
    blocked_state = (
        story["status"].lower().startswith("blocked")
        or ledger_status == "blocked"
        or (checkpoint["matched"] and not_nothing(checkpoint["blocked_on"]))
    )
    if story["status"].lower().startswith("complete"):
        next_command = "none: the story is Complete"
        resume = "/next-step"
    elif blocked_state:
        next_command = f"Unblock first: {blockers[0] if blockers else 'the blocker in the ledger'}"
    else:
        next_command = resume

    return {
        "story": story_display,
        "title": story["title"],
        "status": story["status"],
        "type": story["type"],
        "checkpoint": {**checkpoint, "stale": stale, "last_change": last_date, "last_change_source": last_source},
        "ledger": ledger,
        "done": {
            "files": done_files,
            "criteria_marked": marked,
            "criteria_total": total,
            "last_run": last_run,
        },
        "remaining": {
            "criteria_unmarked": total - marked,
            "missing_test_files": missing,
            "reason": reason,
        },
        "warnings": warnings,
        "next_command": next_command,
        "resume_command": resume,
    }


def render_text(pack: dict) -> str:
    lines = [
        f"Resume pack: {pack['story']} ({pack['title'] or 'untitled'})",
        f"Status: {pack['status'] or '?'} \u00b7 Type: {pack['type'] or '?'}",
    ]
    checkpoint = pack["checkpoint"]
    if checkpoint["matched"]:
        lines.append(
            f"Checkpoint: updated {checkpoint['updated'] or '?'} \u00b7 "
            f"{checkpoint['current_task']}"
        )
    ledger = pack["ledger"]
    if ledger["present"]:
        lines.append(
            f"Ledger: {ledger['status'] or '?'} \u00b7 {ledger['date'] or '?'} \u00b7 "
            f"open {ledger['runs_open']} run(s)"
        )
    lines += [
        "",
        "Done:",
        f"- files: {', '.join(pack['done']['files']) or 'none'}",
        f"- criteria marked: {pack['done']['criteria_marked']}/{pack['done']['criteria_total']}",
        f"- last run: {pack['done']['last_run'] or 'none recorded'}",
        "",
        "Remains:",
        f"- criteria unmarked: {pack['remaining']['criteria_unmarked']}",
    ]
    if pack["remaining"]["missing_test_files"]:
        lines.append(f"- test file missing: {', '.join(pack['remaining']['missing_test_files'])}")
    if pack["remaining"]["reason"]:
        lines.append(f"- reason: {pack['remaining']['reason']}")
    lines += ["", "Warnings:"]
    lines += [f"- {warning}" for warning in pack["warnings"]] or ["- none"]
    lines += ["", f"Next: {pack['next_command']}"]
    if pack["next_command"] != pack["resume_command"]:
        lines.append(f"Then: {pack['resume_command']}")
    return "\n".join(lines) + "\n"


def fail(message: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"error": message}, indent=2))
    print(f"dev-story-resume: {message}", file=sys.stderr)
    raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resume pack for a /dev-story story.")
    parser.add_argument("--story", required=True, help="story file")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the brief to a file under /tmp/opencode")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    story_path = Path(args.story)
    if not story_path.is_file():
        fail(f"story not found: {args.story}", args.json)
    out: Path | None = None
    if args.out:
        out = Path(args.out).resolve()
        if not out.is_relative_to(OUT_ROOT.resolve()):
            fail(f"--out must be under /tmp/opencode, not {args.out}", args.json)

    pack = build(root, story_path)
    brief = (
        json.dumps(pack, indent=2) + "\n" if args.json else render_text(pack)
    )
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(brief, encoding="utf-8")
    print(brief, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
