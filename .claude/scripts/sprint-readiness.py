#!/usr/bin/env python3
"""Sprint readiness matrix: plan, status files, epics, stories and ledgers.

Each source carries one piece of a story's state and none is authoritative
alone: the sprint plan can list a story that was never written, the
sprint-status yaml can say done while the story header says In Progress, a
Must Have can carry a NEEDS WORK readiness verdict. This script joins them
into one matrix and reports the disagreements instead of trusting the first
file it reads.

Sources, all optional except the stories on disk:
- the newest production/sprints/*.md plan: story paths, and story titles,
  stems or numbers, with the Must Have / Should Have / Nice to Have section
  they sit under;
- production/sprint-status.yaml: `- file:/status:/priority:` entries, or
  `story: status` mappings. An unsupported layout is reported, not guessed;
- production/epics/**/EPIC.md `## Stories` tables (`| Story | Status |`);
- production/epics/**/story-*.md headers (the first `Status:` line);
- production/story-readiness/<stem>.json ledgers (their verdict).

Usage:
    python3 .claude/scripts/sprint-readiness.py
    python3 .claude/scripts/sprint-readiness.py --json --strict

Exit codes: 0 clean (or no --strict), 1 errors with --strict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PLAN_REF = re.compile(r"production/epics/[^\s|`'\"()\[\]]+/story-[^\s|`'\"()\[\]]+\.md")
PRIORITIES = (
    ("must have", "must-have"),
    ("should have", "should-have"),
    ("nice to have", "nice-to-have"),
)
PRIORITY_RANK = {"must-have": 3, "should-have": 2, "nice-to-have": 1}
YAML_TO_STORY = {
    "backlog": "not started",
    "ready-for-dev": "ready",
    "in-progress": "in progress",
    "review": "in review",
    "done": "complete",
    "blocked": "blocked",
}
KNOWN_STATUSES = set(YAML_TO_STORY) | set(YAML_TO_STORY.values())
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


def rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return norm_path(path)


def story_status(lines: list[str]) -> str:
    for line in lines:
        text = re.sub(r"^\s*[>-]+\s*", "", line).strip()
        match = re.match(r"^\*{0,2}status\*{0,2}\s*:\s*(.*)$", text, re.IGNORECASE)
        if match:
            return match.group(1).strip().strip("*").strip()
    return ""


def story_title(lines: list[str]) -> str:
    for line in lines:
        match = re.match(r"^#\s+(.*)$", line)
        if match:
            return match.group(1).strip()
    return ""


def aliases(story: dict) -> set[str]:
    values = {story["stem"].lower()}
    if story["number"]:
        values.add(f"story-{story['number']}")
    title = normalize(story["title"])
    values.add(title)
    values.add(re.sub(r"^story\s*(?:\d+)?\s*[:.-]\s*", "", title))
    return {value for value in values if len(value) >= 4}


def read_stories(root: Path) -> dict[str, dict]:
    stories: dict[str, dict] = {}
    for path in sorted((root / "production/epics").rglob("story-*.md")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        number = re.match(r"story-(\d+)", path.stem)
        stories[rel(root, path)] = {
            "path": rel(root, path),
            "stem": path.stem,
            "number": number.group(1) if number else "",
            "title": story_title(lines),
            "status": story_status(lines),
            "dir": path.parent,
        }
    return stories


def newest_plan(root: Path) -> Path | None:
    files = sorted(
        (root / "production/sprints").glob("*.md"),
        key=lambda path: (path.stat().st_mtime, path.name),
    )
    return files[-1] if files else None


def read_plan(path: Path, stories: dict[str, dict]) -> tuple[dict, dict]:
    entries: dict[str, dict] = {}
    missing: dict[str, dict] = {}
    priority: str | None = None
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            label = normalize(heading.group(2))
            matched = next((value for phrase, value in PRIORITIES if phrase in label), None)
            if matched:
                priority = matched
            elif len(heading.group(1)) <= 3:
                priority = None
            continue
        refs = PLAN_REF.findall(line)
        for ref in refs:
            ref = norm_path(ref)
            entry = {"priority": priority, "line": number}
            if ref in stories:
                keep_priority(entries, ref, entry)
            else:
                keep_priority(missing, ref, entry)
        if refs:
            continue
        text = normalize(line)
        best: tuple[int, str] | None = None
        for story in stories.values():
            for alias in aliases(story):
                if alias in text and (best is None or len(alias) > best[0]):
                    best = (len(alias), story["path"])
        if best:
            keep_priority(entries, best[1], {"priority": priority, "line": number})
    return entries, missing


def keep_priority(target: dict, key: str, entry: dict) -> None:
    current = target.get(key)
    if current is None or PRIORITY_RANK.get(entry["priority"] or "", 0) > PRIORITY_RANK.get(
        current["priority"] or "", 0
    ):
        target[key] = entry


def read_sprint_status(
    path: Path, stories: dict[str, dict]
) -> tuple[dict[str, dict], list[str], bool]:
    records: list[dict] = []
    mapping: dict[str, str] = {}
    current: dict | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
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
        if key not in ENTRY_FIELDS and normalize(value) in KNOWN_STATUSES:
            mapping[key] = value
    if current is not None and (current.get("file") or current.get("id")):
        records.append(current)

    entries: dict[str, dict] = {}
    unresolved: list[str] = []
    for record in records:
        ref = record.get("file") or record.get("id") or record.get("name") or ""
        target = resolve_ref(ref, stories)
        if target is None:
            unresolved.append(ref)
            continue
        entries[target] = {
            "status": record.get("status", ""),
            "priority": normalize(record.get("priority", "")).replace("_", "-"),
        }
    for ref, status in mapping.items():
        target = resolve_ref(ref, stories)
        if target is None:
            unresolved.append(ref)
            continue
        entries.setdefault(target, {"status": status, "priority": ""})
    layout_ok = bool(records or mapping)
    return entries, unresolved, layout_ok


def resolve_ref(ref: str, stories: dict[str, dict]) -> str | None:
    text = norm_path(ref)
    if text in stories:
        return text
    stem = Path(text).stem.lower()
    for path, story in stories.items():
        if story["stem"].lower() == stem:
            return path
    wanted = normalize(text)
    for path, story in stories.items():
        if wanted and wanted in aliases(story):
            return path
    return None


def strip_links(cell: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cell).strip()


def match_story(cell: str, number: str, epic_dir: Path, stories: dict[str, dict]) -> str | None:
    text = strip_links(cell)
    ref = PLAN_REF.search(text)
    if ref:
        target = norm_path(ref.group(0))
        return target if target in stories else None
    candidates = [story for story in stories.values() if story["dir"] == epic_dir]
    if not candidates:
        candidates = list(stories.values())
    if number.strip().isdigit():
        wanted = f"story-{int(number):03d}"
        for story in candidates:
            if story["stem"].startswith(wanted):
                return story["path"]
    target = normalize(text)
    best: tuple[int, str] | None = None
    for story in candidates:
        for alias in aliases(story):
            if alias == target:
                return story["path"]
            if alias in target and (best is None or len(alias) > best[0]):
                best = (len(alias), story["path"])
    return best[1] if best else None


def read_epics(root: Path, stories: dict[str, dict]) -> dict[str, str]:
    values: dict[str, str] = {}
    for path in sorted((root / "production/epics").rglob("EPIC.md")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        story_index = status_index = number_index = None
        for line in lines:
            if not line.strip().startswith("|"):
                story_index = None
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if story_index is None:
                lowered = [normalize(cell) for cell in cells]
                if "story" in lowered and "status" in lowered:
                    story_index = lowered.index("story")
                    status_index = lowered.index("status")
                    number_index = lowered.index("#") if "#" in lowered else None
                continue
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue
            if len(cells) <= max(story_index, status_index):
                continue
            number = cells[number_index] if number_index is not None and number_index < len(cells) else ""
            target = match_story(cells[story_index], number, path.parent, stories)
            if target and cells[status_index]:
                values[target] = cells[status_index]
    return values


def read_ledgers(root: Path, stories: dict[str, dict]) -> dict[str, str]:
    verdicts: dict[str, str] = {}
    for path in sorted((root / "production/story-readiness").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        target = None
        for story_path, story in stories.items():
            if story["stem"] == path.stem:
                target = story_path
                break
        if target is None and data.get("story"):
            candidate = norm_path(data["story"])
            if candidate in stories:
                target = candidate
        if target is not None:
            verdicts[target] = str(data.get("verdict", "")).strip()
    return verdicts


def comparable(source: str, value: str) -> str:
    text = normalize(value)
    if source == "sprint-status":
        return YAML_TO_STORY.get(text, text)
    return text


def build(root: Path) -> dict:
    stories = read_stories(root)
    plan_path = newest_plan(root)
    plan: dict[str, dict] = {}
    missing: dict[str, dict] = {}
    if plan_path is not None:
        plan, missing = read_plan(plan_path, stories)

    status_path = root / "production/sprint-status.yaml"
    sprint_status: dict[str, dict] = {}
    unresolved: list[str] = []
    layout_ok = True
    if status_path.is_file():
        sprint_status, unresolved, layout_ok = read_sprint_status(status_path, stories)

    epics = read_epics(root, stories)
    ledgers = read_ledgers(root, stories)

    issues: list[dict] = []

    def add(severity: str, check: str, message: str) -> None:
        issues.append({"severity": severity, "check": check, "message": message})

    if plan_path is None:
        add("warning", "empty-plan", "no sprint plan found in production/sprints/")
    elif not plan and not missing:
        add("warning", "empty-plan", f"sprint plan lists no stories: {rel(root, plan_path)}")

    for path in sorted(missing):
        add("error", "plan-missing", f"sprint plan lists {path}, but it is not on disk")

    if status_path.is_file() and not layout_ok:
        add(
            "warning",
            "sprint-status-layout",
            f"unsupported layout in {rel(root, status_path)}: expected "
            "'- file: ... status: ...' entries or 'story: status' mappings",
        )
    for ref in unresolved:
        add("warning", "sprint-status-ref", f"sprint-status names {ref}, but no story on disk matches")

    for path in sorted(stories):
        values: list[tuple[str, str]] = []
        if path in sprint_status and sprint_status[path]["status"]:
            values.append(("sprint-status", sprint_status[path]["status"]))
        if path in epics and epics[path]:
            values.append(("EPIC", epics[path]))
        if stories[path]["status"]:
            values.append(("story", stories[path]["status"]))
        if len({comparable(source, value) for source, value in values}) > 1:
            add(
                "warning",
                "status-mismatch",
                f"{path}: " + ", ".join(f"{source}={value}" for source, value in values),
            )

    must: set[str] = {
        path for path, entry in plan.items() if entry["priority"] == "must-have"
    }
    must |= {
        path
        for path, record in sprint_status.items()
        if record["priority"] == "must-have"
    }
    for path in sorted(must):
        verdict = ledgers.get(path, "")
        if verdict != "READY":
            add(
                "warning",
                "must-have-not-ready",
                f"{path} (must-have): {verdict or 'no readiness ledger'}",
            )

    if plan or missing:
        for path in sorted(stories):
            if path not in plan:
                add("info", "unplanned", f"{path} is on disk but in no sprint plan")

    matrix: list[dict] = []
    for path in sorted(stories):
        matrix.append(
            {
                "story": path,
                "on_disk": True,
                "plan": (plan.get(path) or {}).get("priority") or "-",
                "sprint_status": (sprint_status.get(path) or {}).get("status") or "-",
                "epic": epics.get(path) or "-",
                "readiness": ledgers.get(path) or "-",
            }
        )
    for path in sorted(missing):
        matrix.append(
            {
                "story": path,
                "on_disk": False,
                "plan": missing[path]["priority"] or "-",
                "sprint_status": "-",
                "epic": "-",
                "readiness": "-",
            }
        )

    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        counts[issue["severity"]] += 1
    return {
        "plan": rel(root, plan_path) if plan_path else None,
        "sprint_status": rel(root, status_path) if status_path.is_file() else None,
        "matrix": matrix,
        "issues": issues,
        "counts": counts,
    }


def render(data: dict) -> None:
    print(f"Sprint plan: {data['plan'] or 'none found'}")
    if data["sprint_status"]:
        print(f"sprint-status: {data['sprint_status']}")
    if not data["matrix"]:
        print(
            "No stories on disk under production/epics/ and no sprint plan entries: "
            "nothing to show."
        )
    else:
        print("| Story | On disk | Sprint plan | sprint-status | EPIC | Readiness |")
        print("|---|---|---|---|---|---|")
        for row in data["matrix"]:
            on_disk = "yes" if row["on_disk"] else "MISSING"
            print(
                f"| {row['story']} | {on_disk} | {row['plan']} | "
                f"{row['sprint_status']} | {row['epic']} | {row['readiness']} |"
            )
    if data["issues"]:
        print()
        for issue in data["issues"]:
            print(f"{issue['severity'].upper():7} {issue['check']}: {issue['message']}")
    counts = data["counts"]
    print()
    print(
        f"sprint-readiness: {counts['error']} error, {counts['warning']} warning, "
        f"{counts['info']} info"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sprint readiness matrix.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    data = build(Path(args.root))
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        render(data)
    return 1 if args.strict and data["counts"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
