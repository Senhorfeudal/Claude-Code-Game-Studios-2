#!/usr/bin/env python3
"""Plan every edit the /story-done close makes, before anything is written.

The close is the one /story-done step that writes: the story's Status and Last
Updated, a whole ## Completion Notes block, its production/sprint-status.yaml
entry, its row in the epic's EPIC.md Stories table, and at minimal the brief's
Features line. Done by hand the list drifts: a field is forgotten, a file the
close changed is left out of the commit, or `git add -A` sweeps unrelated work
in. This script reads the same files the close will edit and prints the plan.

Planned edits, each as file, field, before -> after:
    story            Status -> Complete, Last Updated -> today
    story            ## Completion Notes (the full block with its values)
    sprint-status    this story's status -> done, completed -> today, and the
                     top-level updated -> today (only when the file exists)
    EPIC.md          this story's Status cell in the ## Stories table -> Complete
                     (only when the table lists the story)
    brief            at workflow minimal, the Features line of the story's
                     `Brief MVP feature N`, ticked only when it is the last
                     story for N that is not Complete

It also prints the exact `git add -- ...` list: the story's ## Files paths, the
story path, and every other file the close changes. It never prints -A or `git
add .`.

It writes nothing. The skill performs the edits, one by one, after approval.

Closing verdicts are COMPLETE and COMPLETE WITH NOTES. A non-closing verdict, an
empty --test-evidence (the close would write Status: Complete with no evidence)
and a malformed --criteria are refused with exit 2.

Usage:
    python3 .claude/scripts/story-close.py --story production/epics/core/story-001.md \\
        --verdict COMPLETE --criteria 3/3 --test-evidence tests/unit/core/hit_test.py \\
        --reviewed-by "self, no independent review"
    python3 .claude/scripts/story-close.py --story production/epics/core/story-001.md \\
        --verdict "COMPLETE WITH NOTES" --criteria 3/4 --test-evidence "waived at qa.level minimal" \\
        --reviewed-by lead-programmer --same-seed SAME --own-calls /tmp/opencode/calls.md \\
        --deviations "ADVISORY: hud offset" --code-review "LP-CODE-REVIEW: PASS" --json

--deviations and --code-review fill the two Completion Notes lines the report
already carries; they default to None and skipped. --same-seed defaults to the
same-seed observation story-evidence.py makes: N/A (no grow evidence) when there
is none, NOT ASSESSED when grow evidence exists but no line was given.

Exit codes: 0 a plan was printed, 2 usage error, a refused verdict or evidence,
or an unreadable story/--own-calls file. It never writes.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from datetime import date
from pathlib import Path

CLOSING_VERDICTS = ("COMPLETE", "COMPLETE WITH NOTES")
LEVELS = ("minimal", "standard", "full")
HEADING = re.compile(r"^(#+)\s+(.*)$")
ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
CHECKBOX = re.compile(r"^(\s*[-*]\s+)\[([ xX])\](\s*.*)$")
TITLE = re.compile(r"^#\s+(?:Story\s+\d+\s*:\s*)?(.*)$")
STORY_NUMBER = re.compile(r"story-(\d+)")
REQUIREMENT = re.compile(r"Brief MVP feature\s+(\d+)", re.IGNORECASE)
STATUS_DONE = re.compile(r"^(complete|done)(?![a-z])", re.IGNORECASE)
CRITERIA = re.compile(r"^\d+/\d+$")
SEPARATOR_CELL = re.compile(r"^:?-{2,}:?$")
SPRINT_ENTRY = re.compile(r"^(\s*)-\s+([A-Za-z0-9_.-]+)\s*:\s*(.*)$")
SPRINT_KEY = re.compile(r"^(\s*)([A-Za-z0-9_.-]+)\s*:\s*(.*)$")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip()


def rel(path: Path, root: Path) -> str:
    try:
        return norm_path(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return norm_path(path)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def first_heading(lines: list[str]) -> int:
    for number, line in enumerate(lines):
        if line.startswith("## "):
            return number
    return len(lines)


def section_range(lines: list[str], name: str) -> tuple[int, int] | None:
    """Start and end line of the first heading whose text starts with name."""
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
            return start, number
    return (start, len(lines)) if start is not None else None


def field_value(
    lines: list[str], name: str, start: int = 0, end: int | None = None
) -> tuple[int | None, str]:
    """The first `Status:`, `**Status:**`, `> **Status**:` or `- **Status**:` line."""
    pattern = re.compile(
        rf"^\s*(?:>\s*)?(?:[-*]\s+)?\*{{0,2}}{re.escape(name)}\*{{0,2}}\s*:\s*(.*?)\s*$",
        re.IGNORECASE,
    )
    for number in range(start, end if end is not None else len(lines)):
        match = pattern.match(lines[number])
        if match:
            return number, match.group(1)
    return None, ""


def story_title(lines: list[str]) -> str:
    for line in lines[:5]:
        match = TITLE.match(line)
        if match:
            return match.group(1).strip()
    return ""


def story_files(lines: list[str]) -> list[str] | None:
    span = section_range(lines, "Files")
    if span is None:
        return None
    items: list[str] = []
    for number in range(*span):
        match = ITEM.match(lines[number])
        if not match:
            continue
        text = match.group(1)
        quoted = re.findall(r"`([^`]+)`", text)
        candidate = quoted[0] if quoted else text
        for token in re.split(r"[\s,;]+", candidate.strip()):
            token = token.strip("`'\"()[]{}.,;:")
            if "/" in token or "." in token:
                token = norm_path(token)
                if token and token not in items:
                    items.append(token)
                break
    return items


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path from the small YAML subset project.yaml uses."""
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if tuple(item for _, item in stack) == keys and value:
            return value.strip().strip("'\"")
    return ""


def setting(root: Path, keys: tuple[str, ...]) -> str:
    for name in ("project.local.yaml", "project.yaml"):
        value = yaml_scalar(read_text(root / name), keys)
        if value:
            return value
    return ""


def workflow_level(root: Path) -> str:
    workflow = setting(root, ("modes", "workflow"))
    if workflow in LEVELS:
        return workflow
    rigor = setting(root, ("modes", "rigor"))
    return rigor if rigor in LEVELS else "minimal"


def yaml_value(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value.strip()


def same_seed_text(root: Path, given: str) -> str:
    if given.strip():
        return collapse(given)
    grows = list((root / "production/qa/evidence").glob("grow-*/replay.args"))
    return "NOT ASSESSED" if grows else "N/A (no grow evidence)"


def render_notes(
    day: str,
    criteria: str,
    deviations: str,
    evidence: str,
    code_review: str,
    reviewed_by: str,
    same_seed: str,
    calls: list[str],
) -> str:
    lines = [
        "## Completion Notes",
        f"**Completed**: {day}",
        f"**Criteria**: {criteria} passing",
        f"**Deviations**: {deviations}",
        f"**Test Evidence**: {evidence}",
        f"**Code Review**: {code_review}",
        f"**Reviewed by**: {reviewed_by}",
        f"**Same-seed run**: {same_seed}",
        "",
        "## Calls beyond the design",
    ]
    if calls:
        for call in calls:
            suffix = "" if "kept" in call.lower() else f" \u00b7 kept {day}"
            lines.append(f"- {call}{suffix}")
    else:
        lines.append("- none beyond the design")
    return "\n".join(lines)


def sprint_edits(root: Path, story_rel: str, day: str) -> tuple[list[dict], list[str]]:
    path = root / "production/sprint-status.yaml"
    if not path.is_file():
        return [], [f"{rel(path, root)} not found: no sprint entry to update"]
    lines = read_text(path).splitlines()
    entries: list[dict] = []
    current: dict | None = None
    in_stories = False
    updated: tuple[int, str] | None = None
    for number, raw in enumerate(lines):
        if raw.lstrip().startswith("#"):
            continue
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0 and re.match(r"^stories\s*:", line):
            in_stories = True
            current = None
            continue
        if indent == 0 and re.match(r"^updated\s*:", line):
            updated = (number, line.split(":", 1)[1].strip())
            continue
        if not in_stories:
            continue
        entry_match = SPRINT_ENTRY.match(line)
        if entry_match:
            dash_indent = len(entry_match.group(1))
            current = {
                "dash_indent": dash_indent,
                "id": entry_match.group(2),
                "keys": {entry_match.group(2): (number, entry_match.group(3).strip())},
                "last": number,
            }
            entries.append(current)
            continue
        if current is None:
            continue
        key_match = SPRINT_KEY.match(line)
        if key_match:
            if len(key_match.group(1)) <= current["dash_indent"]:
                current = None
                continue
            current["keys"][key_match.group(2)] = (number, key_match.group(3).strip())
            current["last"] = number

    target = None
    for entry in entries:
        raw_file = entry["keys"].get("file")
        if raw_file and norm_path(yaml_value(raw_file[1])) == story_rel:
            target = entry
            break
    if target is None:
        return [], [f"{rel(path, root)} lists no entry for {story_rel}"]

    name = yaml_value(target["keys"].get("id", (None, ""))[1]) or f"#{entries.index(target) + 1}"
    edits: list[dict] = []
    notes: list[str] = []
    for key, after in (("status", "done"), ("completed", day)):
        line_no, raw_value = target["keys"].get(key, (None, ""))
        before = yaml_value(raw_value)
        if line_no is None:
            notes.append(f"{rel(path, root)}: stories[{name}] has no {key} line: it is added after the entry")
        edits.append(
            {
                "file": rel(path, root),
                "field": f"stories[{name}].{key}",
                "before": before if line_no is not None else "(absent)",
                "after": after,
                "line": line_no + 1 if line_no is not None else None,
                "changed": before != after,
            }
        )
    if updated is not None:
        line_no, raw_value = updated
        before = yaml_value(raw_value)
        edits.append(
            {
                "file": rel(path, root),
                "field": "updated",
                "before": before,
                "after": day,
                "line": line_no + 1,
                "changed": before != day,
            }
        )
    else:
        notes.append(f"{rel(path, root)} has no top-level updated line")
    return edits, notes


def epic_edits(
    root: Path, story_rel: str, number: str, title: str
) -> tuple[list[dict], list[str]]:
    match = re.match(r"^production/epics/([^/]+)/", story_rel)
    if not match:
        return [], []
    path = root / "production/epics" / match.group(1) / "EPIC.md"
    if not path.is_file():
        return [], []
    lines = read_text(path).splitlines()
    span = section_range(lines, "Stories")
    if span is None:
        return [], [f"{rel(path, root)}: no ## Stories section"]
    header: list[str] | None = None
    status_index: int | None = None
    for line_no in range(*span):
        stripped = lines[line_no].strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and all(SEPARATOR_CELL.match(cell.replace(" ", "")) for cell in cells):
            continue
        if header is None:
            header = cells
            for index, cell in enumerate(cells):
                if normalize(cell) == "status":
                    status_index = index
            continue
        row_number = re.search(r"\d+", cells[0]) if cells else None
        matched = bool(row_number and number and int(row_number.group()) == int(number))
        if not matched and title and len(cells) > 1:
            matched = normalize(title) in normalize(cells[1])
        if not matched:
            continue
        if status_index is None or status_index >= len(cells):
            return [], [f"{rel(path, root)}: the Stories table has no Status column"]
        before = cells[status_index]
        return (
            [
                {
                    "file": rel(path, root),
                    "field": f"Stories[{cells[0]}].Status",
                    "before": before,
                    "after": "Complete",
                    "line": line_no + 1,
                    "changed": before != "Complete",
                }
            ],
            [],
        )
    return [], [f"{rel(path, root)}: no Stories row lists story {number}"]


def brief_edits(
    root: Path, story_path: Path, story_lines: list[str], workflow: str
) -> tuple[list[dict], list[str]]:
    if workflow != "minimal":
        return [], []
    context = section_range(story_lines, "Context")
    _, requirement = field_value(story_lines, "Requirement", *(context or (0, len(story_lines))))
    match = REQUIREMENT.search(requirement)
    if not match:
        return [], []
    feature = int(match.group(1))

    open_stories: list[str] = []
    for path in sorted((root / "production/epics").glob("*/story-*.md")):
        if path.resolve() == story_path.resolve():
            continue
        lines = read_text(path).splitlines()
        span = section_range(lines, "Context") or (0, len(lines))
        _, other_requirement = field_value(lines, "Requirement", *span)
        other = REQUIREMENT.search(other_requirement)
        if not other or int(other.group(1)) != feature:
            continue
        _, status = field_value(lines, "Status", 0, first_heading(lines))
        if not STATUS_DONE.match(status.strip()):
            open_stories.append(rel(path, root))
    if open_stories:
        return [], [
            f"brief: feature {feature} still has open stories: {', '.join(open_stories)}"
        ]

    path = root / "design/game-brief.md"
    if not path.is_file():
        return [], [f"{rel(path, root)} not found: no Features line to tick"]
    lines = read_text(path).splitlines()
    span = section_range(lines, "Features")
    if span is None:
        return [], [f"{rel(path, root)}: no ## Features section"]
    items: list[tuple[int, re.Match]] = []
    for line_no in range(*span):
        checkbox = CHECKBOX.match(lines[line_no])
        if checkbox:
            items.append((line_no, checkbox))
    if feature > len(items):
        return [], [
            f"{rel(path, root)}: Features has {len(items)} item(s), no item {feature}"
        ]
    line_no, checkbox = items[feature - 1]
    before = lines[line_no]
    after = f"{checkbox.group(1)}[x]{checkbox.group(3)}"
    return (
        [
            {
                "file": rel(path, root),
                "field": f"Features[{feature}]",
                "before": before,
                "after": after,
                "line": line_no + 1,
                "changed": before != after,
            }
        ],
        [],
    )


def render_text(data: dict) -> str:
    lines = [
        f"Close plan: {data['story']}",
        f"Verdict: {data['verdict']} \u00b7 Criteria: {data['criteria']} \u00b7 Date: {data['date']}",
        "",
    ]
    files: list[str] = []
    for edit in data["edits"]:
        if edit["file"] not in files:
            files.append(edit["file"])
    for file in files:
        lines.append(file)
        group = [item for item in data["edits"] if item["file"] == file]
        group.sort(key=lambda item: (item["line"] is None, item["line"] or 0))
        for edit in group:
            if edit["line"]:
                where = f"line {edit['line']}"
            else:
                where = "append" if edit["field"] == "Completion Notes" else "add"
            before = edit["before"] if edit["before"] else "(empty)"
            if edit["field"] == "Completion Notes":
                lines.append(f"  {where}  {edit['field']}  {before}:")
                lines.extend(
                    f"    {block_line}" if block_line else ""
                    for block_line in edit["after"].splitlines()
                )
                continue
            marker = "" if edit["changed"] else "  (no change)"
            lines.append(f"  {where}  {edit['field']}  {before} \u2192 {edit['after']}{marker}")
        lines.append("")
    lines.append(data["git_add_command"])
    if data["notes"]:
        lines.extend(["", "Notes:"])
        lines.extend(f"- {note}" for note in data["notes"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan the /story-done close edits (read-only)."
    )
    parser.add_argument("--story", required=True, help="story file")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--verdict", required=True, help="COMPLETE or COMPLETE WITH NOTES")
    parser.add_argument("--criteria", required=True, help="X/Y acceptance criteria passing")
    parser.add_argument("--test-evidence", default="", help="the Completion Notes Test Evidence value")
    parser.add_argument("--reviewed-by", default="self, no independent review")
    parser.add_argument("--same-seed", default="", help="the Same-seed run line (grown game)")
    parser.add_argument("--own-calls", help="file with one kept own call per line")
    parser.add_argument("--deviations", default="None", help="the Deviations value")
    parser.add_argument("--code-review", default="skipped", help="the Code Review value")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    verdict = collapse(args.verdict).upper()
    if verdict not in CLOSING_VERDICTS:
        print(
            f"story-close: refusing verdict {args.verdict!r}: only a closing verdict "
            f"({', '.join(CLOSING_VERDICTS)}) writes Status: Complete",
            file=sys.stderr,
        )
        return 2
    evidence = collapse(args.test_evidence)
    if not evidence:
        print(
            "story-close: refusing to plan Status: Complete with an empty Test Evidence: "
            'pass --test-evidence (a path, "waived at qa.level minimal", or "none required")',
            file=sys.stderr,
        )
        return 2
    criteria = re.sub(r"\s+", "", args.criteria)
    if not CRITERIA.match(criteria):
        print(f"story-close: --criteria takes X/Y, not {args.criteria!r}", file=sys.stderr)
        return 2

    root = Path(args.root).resolve()
    story_path = Path(args.story)
    if not story_path.is_absolute() and not story_path.is_file():
        story_path = root / story_path
    if not story_path.is_file():
        print(f"story-close: story not found: {args.story}", file=sys.stderr)
        return 2

    calls: list[str] = []
    if args.own_calls:
        calls_path = Path(args.own_calls)
        if not calls_path.is_absolute():
            calls_path = root / calls_path
        if not calls_path.is_file():
            print(f"story-close: --own-calls file not found: {args.own_calls}", file=sys.stderr)
            return 2
        calls = [line.strip() for line in read_text(calls_path).splitlines() if line.strip()]

    lines = read_text(story_path).splitlines()
    story_rel = rel(story_path, root)
    day = date.today().isoformat()
    notes: list[str] = []
    edits: list[dict] = []
    header_end = first_heading(lines)

    status_line, status_before = field_value(lines, "Status", 0, header_end)
    edits.append(
        {
            "file": story_rel,
            "field": "Status",
            "before": status_before if status_line is not None else "(absent)",
            "after": "Complete",
            "line": status_line + 1 if status_line is not None else None,
            "changed": status_before != "Complete",
        }
    )

    updated_line, updated_before = field_value(lines, "Last Updated", 0, header_end)
    edits.append(
        {
            "file": story_rel,
            "field": "Last Updated",
            "before": updated_before if updated_line is not None else "(absent)",
            "after": day,
            "line": updated_line + 1 if updated_line is not None else None,
            "changed": updated_before != day,
        }
    )

    existing_notes = section_range(lines, "Completion Notes")
    block = render_notes(
        day,
        criteria,
        collapse(args.deviations) or "None",
        evidence,
        collapse(args.code_review) or "skipped",
        collapse(args.reviewed_by) or "self, no independent review",
        same_seed_text(root, args.same_seed),
        calls,
    )
    edits.append(
        {
            "file": story_rel,
            "field": "Completion Notes",
            "before": "(existing section)" if existing_notes else "(absent)",
            "after": block,
            "line": None,
            "changed": True,
        }
    )
    if existing_notes:
        notes.append(
            "the story already has ## Completion Notes: the close replaces it "
            "(and ## Calls beyond the design when present)"
        )

    number_match = STORY_NUMBER.search(story_path.stem)
    number = number_match.group(1) if number_match else ""

    for edits_part, notes_part in (
        sprint_edits(root, story_rel, day),
        epic_edits(root, story_rel, number, story_title(lines)),
        brief_edits(root, story_path, lines, workflow_level(root)),
    ):
        edits.extend(edits_part)
        notes.extend(notes_part)

    files = story_files(lines)
    if files is None:
        notes.append("no ## Files section: only the story and the close's files are staged")

    git_paths: list[str] = []

    def add_path(value: str) -> None:
        value = norm_path(value)
        if not value:
            return
        path = Path(value)
        if path.is_absolute():
            try:
                value = norm_path(path.resolve().relative_to(root))
            except ValueError:
                notes.append(f"{value} is outside the repository: left out of git add")
                return
        if value not in git_paths:
            git_paths.append(value)

    for value in files or []:
        add_path(value)
    add_path(story_rel)
    for edit in edits:
        add_path(edit["file"])

    data = {
        "story": story_rel,
        "root": str(root),
        "date": day,
        "verdict": verdict,
        "criteria": criteria,
        "completion_notes": block,
        "edits": edits,
        "git_add": git_paths,
        "git_add_command": "git add -- " + " ".join(shlex.quote(path) for path in git_paths),
        "notes": notes,
    }

    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_text(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
