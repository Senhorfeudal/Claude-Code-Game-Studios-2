#!/usr/bin/env python3
"""Order an epic's stories for /create-stories Phase 6 and Phase 7.

The stories of one epic are written in dependency order, but the links live
inside each story's `## Dependencies` section and the natural file order is the
story number. Read one file at a time, a story that needs a later one looks
fine, and a cycle stays invisible until two stories each wait for the other.
This planner joins the per-story fields into one graph and prints:

    - the build order, dependencies first;
    - the parallel waves (stories in one wave depend on no story in it);
    - every cycle with its members, and no order claimed past it;
    - a warning when a story depends on a later-numbered one, because the
      number order would build it first.

Ordering rules, applied to the stories that are ready at the same time:
dependency edges first, then foundation behaviour before edge cases, then
Visual/Feel, then UI last; Layer (Foundation, Core, Feature, Presentation) and
finally the story number break the remaining ties. A story whose title names
edge-case vocabulary (invalid, error, timeout, boundary, ...) counts as an edge
case. `Blocked` stories stay in the order, marked `BLOCKED (ADR-NNNN Proposed)`.

It observes only: it never edits a story. --out refuses a story file.

Usage:
    python3 .claude/scripts/story-build-order.py --epic-dir production/epics/combat
    python3 .claude/scripts/story-build-order.py --stories production/epics/combat/story-001-hitbox.md production/epics/combat/story-002-damage.md --json
    python3 .claude/scripts/story-build-order.py --epic-dir production/epics/combat --json --out /tmp/opencode/build-order.json

Exit codes: 0 planned (a cycle is reported, not gated), 1 an input cannot be
read, 2 usage error (including --out naming a story file).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LAYERS = ("Foundation", "Core", "Feature", "Presentation")
LAYER_RANK = {layer.casefold(): rank for rank, layer in enumerate(LAYERS)}
EDGE_WORDS = {
    "boundary", "empty", "error", "errors", "fail", "fails", "failure",
    "invalid", "missing", "overflow", "reject", "rejected", "rejects",
    "timeout", "underflow",
}
HEADING = re.compile(r"^(#+)\s+(.*)$")
FIELD = re.compile(r"\*\*([^*]+?)\*\*\s*:\s*(.*?)(?=\s*\|\s*\*\*|$)")
STORY_FILE = re.compile(r"^story-(\d+)-(.+)\.md$")
STORY_IN_PATH = re.compile(r"story-(\d+)")
MD_PATH = re.compile(r"[A-Za-z0-9_./\\-]+\.md")
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR_ID = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
DEPENDS = re.compile(r"^\s*[-*]?\s*(?:\*\*)?Depends on(?:\*\*)?\s*:\s*(.*)$", re.IGNORECASE)
STATUS_ADR = re.compile(r"(ADR[-_ ]?\d{3,4})\s+is\s+([A-Za-z]+)", re.IGNORECASE)
STATUSES = ("Accepted", "Proposed", "Deprecated", "Superseded", "Rejected")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                break
            if normalize(heading.group(2)).casefold() == name.casefold():
                inside, level = True, len(heading.group(1))
                continue
        if inside:
            collected.append((number, line))
    return collected


def header_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if re.match(r"^---\s*$", line):
            break
        for match in FIELD.finditer(line):
            fields.setdefault(normalize(match.group(1)).casefold(), normalize(match.group(2)))
    return fields


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = ADR_ID.search(path.name)
            if match:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""
    value = match.group(1).strip().strip("`")
    for candidate in STATUSES:
        if candidate.lower() in value.lower():
            return candidate
    return value.split("|")[0].strip()


def repo_root(paths: list[Path]) -> Path | None:
    for path in paths:
        parts = path.resolve().parts
        if "production" in parts and "epics" in parts:
            index = parts.index("production")
            if index + 1 < len(parts) and parts[index + 1] == "epics":
                return Path(*parts[:index])
    return None


def parse_story(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    match = STORY_FILE.match(path.name)
    number = match.group(1) if match else "000"
    fields = header_fields(lines)
    story = {
        "number": number,
        "file": path.name,
        "path": str(path),
        "title": path.stem,
        "type": fields.get("type", ""),
        "layer": fields.get("layer", ""),
        "status": fields.get("status", ""),
        "tr": [],
        "adr": [],
        "depends_on": [],
        "dependencies": [],
        "blocked": None,
    }
    for line in lines:
        title = re.match(r"^#\s+Story\s+\d+\s*:\s*(.+)$", line)
        if title:
            story["title"] = title.group(1).strip()
            break
    requirement = fields.get("requirement", "")
    story["tr"] = sorted(set(TR.findall(requirement)))
    if not story["tr"]:
        context = "\n".join(line for _, line in section(lines, "Context"))
        story["tr"] = sorted(set(TR.findall(context)))
    adr_field = fields.get("adr governing implementation", fields.get("adr", ""))
    story["adr"] = sorted(
        {f"ADR-{int(found.group(1)):04d}" for found in ADR_ID.finditer(adr_field)}
    )
    for _, line in section(lines, "Dependencies"):
        depends = DEPENDS.match(line)
        if depends:
            for token in MD_PATH.findall(depends.group(1)):
                story["depends_on"].append(token)
    return story


def resolve(token: str, stories: list[dict]) -> dict | None:
    text = token.replace("\\", "/").strip("`'\" ")
    while text.startswith("./"):
        text = text[2:]
    base = text.rsplit("/", 1)[-1]
    for story in stories:
        if story["file"] == base:
            return story
    for story in stories:
        if story["path"].replace("\\", "/").endswith(text):
            return story
    number = STORY_IN_PATH.search(text)
    if number:
        for story in stories:
            if story["number"] == number.group(1):
                return story
    return None


def blocked_label(story: dict, adrs: dict[str, Path]) -> str | None:
    status = story["status"]
    if not status.casefold().startswith("blocked"):
        return None
    match = STATUS_ADR.search(status)
    if match:
        number = re.search(r"\d{3,4}", match.group(1))
        if number:
            adr = f"ADR-{int(number.group(0)):04d}"
            return f"BLOCKED ({adr} {match.group(2).capitalize()})"
    adr = story["adr"][0] if story["adr"] else ""
    if not adr:
        return "BLOCKED"
    status_text = adr_status(adrs[adr]) if adr in adrs else ""
    return f"BLOCKED ({adr} {status_text})" if status_text else f"BLOCKED ({adr} status unknown)"


def kind_rank(story: dict) -> int:
    if story["type"] == "UI":
        return 3
    if story["type"] == "Visual/Feel":
        return 2
    words = set(re.findall(r"[a-z]+", story["title"].casefold()))
    return 1 if words & EDGE_WORDS else 0


def sort_key(story: dict) -> tuple[int, int, int]:
    layer = LAYER_RANK.get(story["layer"].casefold(), len(LAYERS))
    return (kind_rank(story), layer, int(story["number"]))


def strongly_connected(nodes: list[str], successors: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's strongly connected components over the given nodes."""
    counter = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    result: list[list[str]] = []
    members = set(nodes)

    def visit(node: str) -> None:
        nonlocal counter
        indices[node] = low[node] = counter
        counter += 1
        stack.append(node)
        on_stack.add(node)
        for successor in sorted(successors.get(node, set()) & members):
            if successor not in indices:
                visit(successor)
                low[node] = min(low[node], low[successor])
            elif successor in on_stack:
                low[node] = min(low[node], indices[successor])
        if low[node] == indices[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            result.append(component)

    for node in nodes:
        if node not in indices:
            visit(node)
    return result


def cycle_path(members: list[str], successors: dict[str, set[str]]) -> list[str]:
    """One concrete cycle through the component's first member."""
    inside = set(members)
    start = members[0]
    parent: dict[str, str] = {}
    queue = [start]
    visited = {start}
    while queue:
        node = queue.pop(0)
        for successor in sorted(successors.get(node, set()) & inside):
            if successor == start:
                path = [node]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                path.reverse()
                return path + [start]
            if successor not in visited:
                visited.add(successor)
                parent[successor] = node
                queue.append(successor)
    return [start]


def analyze(stories: list[dict]) -> dict:
    keys = {story["number"]: sort_key(story) for story in stories}
    successors: dict[str, set[str]] = defaultdict(set)
    predecessors: dict[str, set[str]] = defaultdict(set)
    issues: list[dict] = []
    warnings: list[dict] = []
    seen: set[str] = set()
    for story in stories:
        if story["number"] in seen:
            issues.append(
                {
                    "check": "duplicate-number",
                    "story": story["file"],
                    "message": f"story number {story['number']} appears more than once",
                }
            )
        seen.add(story["number"])
        resolved: list[str] = []
        for token in story["depends_on"]:
            target = resolve(token, stories)
            if target is None:
                issues.append(
                    {
                        "check": "unknown-dependency",
                        "story": story["file"],
                        "message": f"dependency {token!r} matches no story in this set",
                    }
                )
                continue
            if target["number"] == story["number"]:
                issues.append(
                    {
                        "check": "self-dependency",
                        "story": story["file"],
                        "message": f"{story['file']} depends on itself",
                    }
                )
                continue
            if target["number"] not in resolved:
                resolved.append(target["number"])
            successors[target["number"]].add(story["number"])
            predecessors[story["number"]].add(target["number"])
            if int(target["number"]) > int(story["number"]):
                warnings.append(
                    {
                        "check": "depends-on-later",
                        "story": story["file"],
                        "depends_on": target["file"],
                        "message": (
                            f"{story['file']} depends on later {target['file']}: "
                            "the number order would build it first"
                        ),
                    }
                )
        story["dependencies"] = resolved

    indegree = {story["number"]: len(predecessors[story["number"]]) for story in stories}
    ready = sorted((number for number in indegree if indegree[number] == 0), key=keys.get)
    order: list[str] = []
    waves: list[list[str]] = []
    while ready:
        waves.append(list(ready))
        order.extend(ready)
        following: list[str] = []
        for node in ready:
            for successor in sorted(successors.get(node, set()), key=keys.get):
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    following.append(successor)
        ready = sorted(following, key=keys.get)

    placed = set(order)
    remaining = [story["number"] for story in stories if story["number"] not in placed]
    cycles: list[dict] = []
    for component in strongly_connected(remaining, successors):
        if len(component) < 2:
            continue
        members = sorted(component, key=keys.get)
        cycles.append({"members": members, "path": cycle_path(members, successors)})
    cyclic = {member for cycle in cycles for member in cycle["members"]}
    waiting = sorted(
        (number for number in remaining if number not in cyclic), key=keys.get
    )
    return {
        "order": order,
        "waves": waves,
        "cycles": cycles,
        "waiting_on_cycle": waiting,
        "warnings": warnings,
        "issues": issues,
    }


def build(paths: list[Path]) -> dict:
    stories = [parse_story(path) for path in sorted(paths)]
    root = repo_root(paths)
    adrs = adr_files(root) if root is not None else {}
    for story in stories:
        story["blocked"] = blocked_label(story, adrs)
    data = analyze(stories)
    epic = ""
    if stories:
        parents = {path.resolve().parent for path in paths}
        if len(parents) == 1:
            epic = next(iter(parents)).name
    data.update(
        {
            "epic": epic,
            "count": len(stories),
            "stories": [
                {
                    key: story[key]
                    for key in (
                        "number", "file", "path", "title", "type", "layer", "status",
                        "tr", "adr", "depends_on", "dependencies", "blocked",
                    )
                }
                for story in stories
            ],
            "message": None if stories else "no stories found",
        }
    )
    return data


def story_line(story: dict, by_number: dict[str, dict]) -> str:
    depends = (
        ", ".join(by_number[number]["file"] for number in story["dependencies"])
        if story["dependencies"]
        else "none"
    )
    suffix = f" {story['blocked']}" if story["blocked"] else ""
    return (
        f"{story['number']} {story['file']} [{story['type'] or '?'}] "
        f"(depends on: {depends}){suffix}"
    )


def render(data: dict) -> str:
    epic = data["epic"] or "(no epic)"
    lines = [
        f"Build order: {epic} · {data['count']} stories · {len(data['waves'])} waves"
    ]
    if not data["stories"]:
        lines.append(data["message"] or "No stories.")
        return "\n".join(lines)
    by_number = {story["number"]: story for story in data["stories"]}
    lines.append("")
    lines.append("Order:")
    for number in data["order"]:
        lines.append(story_line(by_number[number], by_number))
    if data["waves"]:
        lines.append("")
        lines.append("Parallel waves:")
        for index, wave in enumerate(data["waves"], 1):
            members = ", ".join(story_line(by_number[number], by_number) for number in wave)
            lines.append(f"Wave {index}: {members}")
    for warning in data["warnings"]:
        lines.append("")
        lines.append(f"WARNING {warning['message']}")
    for cycle in data["cycles"]:
        members = [by_number[number]["file"] for number in cycle["members"]]
        path = [by_number[number]["file"] for number in cycle["path"]]
        lines.append("")
        lines.append(f"Cycle: {' -> '.join(path)}")
        lines.append(f"  members: {', '.join(members)}")
        lines.append("  No order is claimed past this cycle.")
    if data["waiting_on_cycle"]:
        waiting = ", ".join(by_number[number]["file"] for number in data["waiting_on_cycle"])
        lines.append(f"  Waiting on the cycle: {waiting}")
    for issue in data["issues"]:
        lines.append("")
        lines.append(f"Note: {issue['check']}: {issue['message']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Order an epic's stories for /create-stories.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--epic-dir", help="production/epics/<slug> with story-*.md files")
    source.add_argument("--stories", nargs="+", help="story files to order")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the report to FILE")
    args = parser.parse_args(argv)

    if args.epic_dir:
        directory = Path(args.epic_dir)
        if not directory.is_dir():
            print(f"story-build-order: epic directory not found: {directory}", file=sys.stderr)
            return 1
        paths = sorted(directory.glob("story-*.md"))
    else:
        paths = []
        for value in args.stories:
            path = Path(value)
            if not path.is_file():
                print(f"story-build-order: story file not found: {path}", file=sys.stderr)
                return 1
            paths.append(path)

    out = Path(args.out) if args.out else None
    if out is not None and STORY_FILE.match(out.name):
        print(
            f"story-build-order: --out never writes a story file: {out}",
            file=sys.stderr,
        )
        return 2

    data = build(paths)
    output = json.dumps(data, indent=2) if args.json else render(data)
    print(output)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(output + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
