#!/usr/bin/env python3
"""Propose a deterministic split for a story draft over the granularity range.

/create-stories drafts stories to a `story_granularity` acceptance-criteria
load: coarse 5-10, balanced 2-4, fine 1 AC per story. An over-range draft is
hard to implement in one pass and hides its own ordering, and splitting it is a
judgment call the skill must show before the write ask. This script clusters
the criteria and proposes the parts; the user decides.

Clustering is deterministic: criteria citing the same requirement (TR id) or
sharing the same inferred criterion type first, then criteria sharing keywords,
then document order. Setup criteria stay with the first cluster. Clusters are
capped at the range maximum and rebalanced toward the minimum. A story inside
the range is left alone; a single criterion that is itself compound (more than
one sentence, semicolon-joined clauses, a nested list or over 40 words) cannot
be split and says so.

It never writes a story file: --out may only write the report under
/tmp/opencode.

Usage:
    python3 .claude/scripts/story-split.py --stories /tmp/opencode/story-drafts.md --granularity balanced
    python3 .claude/scripts/story-split.py --epic-dir production/epics/combat --granularity coarse --json
    python3 .claude/scripts/story-split.py --epic-dir production/epics/combat --json --out /tmp/opencode/split.json

Exit codes: 0 reported, 1 the input cannot be read, 2 usage error (including an
--out outside /tmp/opencode).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

AC_RANGE = {"coarse": (5, 10), "balanced": (2, 4), "fine": (1, 1)}
OUT_ROOT = Path("/tmp/opencode")
TYPES = ("Logic", "Integration", "Visual/Feel", "UI", "Config/Data")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "does", "each",
    "every", "for", "from", "has", "have", "if", "in", "into", "is", "it",
    "its", "may", "must", "no", "not", "of", "on", "once", "only", "or",
    "same", "should", "than", "that", "the", "then", "this", "to", "via",
    "when", "will", "with",
}
SETUP_WORDS = {
    "given", "setup", "fixture", "initialize", "initialise", "spawn", "load",
    "configure", "register", "prepare",
}
# Ordered: the first vocabulary a criterion matches names its type. Setup is
# handled before this table.
TYPE_HINTS = (
    ("ui", {"ui", "menu", "hud", "button", "screen", "tooltip", "label", "panel"}),
    ("visual", {"animation", "vfx", "visual", "feel", "camera", "shake", "sound", "audio", "timing", "fade"}),
    ("perf", {"performance", "fps", "latency", "budget", "millisecond", "milliseconds"}),
    ("edge", {"edge", "invalid", "empty", "missing", "error", "fails", "failure", "timeout", "boundary", "rejects"}),
    ("data", {"config", "data", "table", "balance", "value", "values"}),
    ("logic", {"damage", "hitbox", "collision", "state", "transition", "threshold", "score", "calculates"}),
)
CHECKBOX = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s*(.*)$")
NESTED_BULLET = re.compile(r"^\s{2,}[-*]\s+\S")
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
ADR = re.compile(r"\bADR[-_ ]?(\d{3,4})\b", re.IGNORECASE)
STORY_HEADER = re.compile(r"^\s*(?:#{1,6}\s*)?Story\s+(\d{1,3})\s*[:.\-–—]\s*(.+)$", re.IGNORECASE)
FIELD = re.compile(r"^\s*(?:[->*]+\s*)?\*{0,2}([A-Za-z][A-Za-z /]+?)\*{0,2}\s*:\s*(.+?)\s*$")
HEADING = re.compile(r"^(#+)\s+(.*)$")
SEGMENT = re.compile(r"\s+[—–]\s+|\s+-\s+")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def keywords(text: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9][a-z0-9_-]*", text.lower())
        if word not in STOPWORDS and len(word) > 2
    }


def is_setup(text: str) -> bool:
    return bool(keywords(text) & SETUP_WORDS)


def infer_type(text: str) -> str:
    words = keywords(text)
    for tag, vocabulary in TYPE_HINTS:
        if words & vocabulary:
            return tag
    return "logic"


def requirement_key(text: str) -> str:
    trs = sorted(set(TR.findall(text)))
    return "tr:" + ",".join(trs) if trs else "type:" + infer_type(text)


def similar(left: set[str], right: set[str]) -> bool:
    shared = left & right
    if len(shared) >= 2:
        return True
    return len(shared) == 1 and len(left | right) <= 4


def compound(text: str) -> bool:
    """A criterion too big to be one story even when it is the only one."""
    if len(text.split()) > 40:
        return True
    if len([part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]) > 1:
        return True
    if len([part for part in text.split(";") if part.strip()]) > 1:
        return True
    return "\n" in text


def cluster_criteria(criteria: list[dict], low: int, high: int) -> list[dict]:
    clusters: list[dict] = []
    for criterion in criteria:
        text = criterion["text"]
        words = keywords(text)
        if is_setup(text):
            if clusters:
                clusters[0]["items"].append(criterion)
                clusters[0]["keywords"] |= words
            else:
                clusters.append({"key": "setup", "keywords": words, "items": [criterion]})
            continue
        key = requirement_key(text)
        candidates = [
            cluster
            for cluster in clusters
            if cluster["key"] == key and len(cluster["items"]) < high
        ]
        if not candidates:
            candidates = [
                cluster
                for cluster in clusters
                if cluster["key"] != "setup"
                and len(cluster["items"]) < high
                and similar(cluster["keywords"], words)
            ]
        best = None
        best_score = -1
        for cluster in candidates:
            score = len(cluster["keywords"] & words)
            if score > best_score:
                best, best_score = cluster, score
        if best is None:
            clusters.append({"key": key, "keywords": words, "items": [criterion]})
        else:
            best["items"].append(criterion)
            best["keywords"] |= words
    return rebalance(clusters, low, high)


def rebalance(clusters: list[dict], low: int, high: int) -> list[dict]:
    merged: list[dict] = []
    for cluster in clusters:
        if (
            merged
            and len(merged[-1]["items"]) < low
            and len(merged[-1]["items"]) + len(cluster["items"]) <= high
        ):
            merged[-1]["items"].extend(cluster["items"])
            merged[-1]["keywords"] |= cluster["keywords"]
        else:
            merged.append(cluster)
    for index in range(len(merged) - 1):
        while len(merged[index]["items"]) < low and len(merged[index + 1]["items"]) > low:
            merged[index]["items"].append(merged[index + 1]["items"].pop(0))
    for index in range(len(merged) - 1, 0, -1):
        while len(merged[index]["items"]) < low and len(merged[index - 1]["items"]) > low:
            merged[index]["items"].insert(0, merged[index - 1]["items"].pop())
    return [cluster for cluster in merged if cluster["items"]]


def short_label(text: str, limit: int = 48) -> str:
    label = normalize(text).rstrip(".")
    if len(label) <= limit:
        return label
    cut = label[:limit].rsplit(" ", 1)[0] or label[:limit]
    return cut.rstrip(",;:") + "..."


def ordering(index: int, total: int) -> str:
    if total == 1:
        return "Ordering: single part; keeps the story's Dependencies and Unlocks."
    if index == 1:
        return "Ordering: first part; keeps the story's Dependencies and unlocks part 2."
    if index == total:
        return f"Ordering: last part; depends on part {index - 1} and keeps the story's Unlocks."
    return f"Ordering: depends on part {index - 1} and unlocks part {index + 1}."


def build_parts(story: dict, clusters: list[dict]) -> list[dict]:
    total = len(clusters)
    parts: list[dict] = []
    for index, cluster in enumerate(clusters, 1):
        texts = [item["text"] for item in cluster["items"]]
        parts.append(
            {
                "part": index,
                "title": f"{story['title']} (part {index}/{total}: {short_label(texts[0])})",
                "count": len(texts),
                "criteria": texts,
                "tr": list(story["tr"]),
                "adr": list(story["adr"]),
                "depends_on": [f"part {index - 1}"] if index > 1 else [],
                "ordering": ordering(index, total),
            }
        )
    return parts


def analyse(story: dict, granularity: str, low: int, high: int) -> dict:
    criteria = story["criteria"]
    count = len(criteria)
    result = {
        "id": story["id"],
        "title": story["title"],
        "type": story["type"],
        "tr": story["tr"],
        "adr": story["adr"],
        "story_status": story["status"],
        "criteria": count,
    }
    if story.get("path"):
        result["path"] = story["path"]
    if count == 0:
        result.update(status="NO_ACS", message="no acceptance criteria to split")
        return result
    if count == 1 and compound(criteria[0]["text"]):
        result.update(
            status="CANNOT_SPLIT",
            message="cannot split: one criterion, needs a design decision",
        )
        return result
    if count <= high:
        result.update(
            status="OK",
            message=""
            if count >= low
            else f"below the {granularity} range {low}-{high} (not split)",
        )
        return result
    clusters = cluster_criteria(criteria, low, high)
    result.update(
        status="SPLIT",
        message=f"{count} criteria -> {len(clusters)} parts",
        parts=build_parts(story, clusters),
    )
    return result


def summarize(stories: list[dict]) -> dict:
    return {
        "stories": len(stories),
        "ok": sum(1 for story in stories if story["status"] == "OK"),
        "split": sum(1 for story in stories if story["status"] == "SPLIT"),
        "cannot_split": sum(1 for story in stories if story["status"] == "CANNOT_SPLIT"),
        "no_acs": sum(1 for story in stories if story["status"] == "NO_ACS"),
        "proposed_parts": sum(len(story.get("parts", [])) for story in stories),
    }


def new_story(number: str, title: str) -> dict:
    return {
        "id": number,
        "title": title,
        "type": "",
        "tr": [],
        "adr": [],
        "status": "",
        "criteria": [],
    }


def add_ids(story: dict, name: str, value: str) -> None:
    if name in ("tr", "requirement", "covers", "tracks"):
        for tr in TR.findall(value):
            if tr not in story["tr"]:
                story["tr"].append(tr)
    elif name in ("adr", "adr governing implementation", "governing adrs"):
        for match in ADR.finditer(value):
            adr = f"ADR-{int(match.group(1)):04d}"
            if adr not in story["adr"]:
                story["adr"].append(adr)


def read_inline_metadata(story: dict, rest: str) -> None:
    segments = [segment.strip() for segment in SEGMENT.split(rest)]
    for segment in segments[1:]:
        low = segment.lower()
        for story_type in TYPES:
            if low == story_type.lower():
                story["type"] = story_type
        for match in ADR.finditer(segment):
            adr = f"ADR-{int(match.group(1)):04d}"
            if adr not in story["adr"]:
                story["adr"].append(adr)
        if low in ("ready", "blocked") or low.startswith("blocked "):
            story["status"] = segment


def parse_stories_markdown(path: Path) -> list[dict]:
    stories: list[dict] = []
    current: dict | None = None
    last_ac: dict | None = None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for number, raw in enumerate(lines, 1):
        line = raw.rstrip()
        header = STORY_HEADER.match(line)
        if header:
            title = SEGMENT.split(header.group(2))[0].strip()
            current = new_story(header.group(1), title)
            read_inline_metadata(current, header.group(2))
            stories.append(current)
            last_ac = None
            continue
        if current is None:
            continue
        checkbox = CHECKBOX.match(line)
        if checkbox:
            last_ac = {"text": checkbox.group(1).strip(), "line": number}
            current["criteria"].append(last_ac)
            continue
        field = FIELD.match(line)
        if field:
            name = field.group(1).strip().lower()
            value = field.group(2).strip()
            if name == "type":
                for story_type in TYPES:
                    if value.lower() == story_type.lower():
                        current["type"] = story_type
            elif name == "status":
                current["status"] = value
            else:
                add_ids(current, name, value)
            last_ac = None
            continue
        if last_ac is not None and NESTED_BULLET.match(raw):
            last_ac["text"] = normalize(
                last_ac["text"] + "; " + re.sub(r"^\s*[-*]\s+", "", raw)
            )
            continue
        if line.strip() and not raw.startswith(" "):
            last_ac = None
    return stories


def header_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if re.match(r"^---\s*$", line):
            break
        for match in FIELD.finditer(line):
            fields.setdefault(match.group(1).strip().lower(), match.group(2).strip().strip("|").strip())
    return fields


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                inside = False
            if normalize(heading.group(2)).lower() == name.lower():
                inside, level = True, len(heading.group(1))
            continue
        if inside:
            entries.append((number, line))
    return entries


def parse_story_file(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    number = re.search(r"story-(\d+)", path.name)
    story = new_story(number.group(1) if number else "000", path.stem)
    for line in lines:
        title = re.match(r"^#\s+Story\s+\d+\s*:\s*(.+)$", line)
        if title:
            story["title"] = title.group(1).strip()
            break
    fields = header_fields(lines)
    story["status"] = fields.get("status", "")
    story["type"] = fields.get("type", "")
    add_ids(story, "requirement", fields.get("requirement", ""))
    add_ids(story, "adr", fields.get("adr governing implementation", fields.get("adr", "")))
    if not story["tr"]:
        for _, line in section(lines, "Context"):
            add_ids(story, "tr", line)
    last_ac: dict | None = None
    for number, line in section(lines, "Acceptance Criteria"):
        checkbox = CHECKBOX.match(line)
        if checkbox:
            last_ac = {"text": checkbox.group(1).strip(), "line": number}
            story["criteria"].append(last_ac)
            continue
        if last_ac is not None and NESTED_BULLET.match(line):
            last_ac["text"] = normalize(
                last_ac["text"] + "; " + re.sub(r"^\s*[-*]\s+", "", line)
            )
    story["path"] = str(path)
    return story


def parse_epic_dir(directory: Path) -> list[dict]:
    return [parse_story_file(path) for path in sorted(directory.glob("story-*.md"))]


def render(data: dict) -> str:
    low, high = data["range"]
    lines = [
        (
            f"story-split: {data['granularity']} ({low}-{high} AC per story) · "
            f"{data['summary']['stories']} stories"
        )
    ]
    for story in data["stories"]:
        label = story.get("path") or f"Story {story['id']}: {story['title']}"
        meta = f"{story['criteria']} AC"
        if story["status"] == "OK":
            note = f" · {story['message']}" if story.get("message") else ""
            lines.append(f"OK       {label} · {meta}{note}")
        elif story["status"] == "NO_ACS":
            lines.append(f"NO_ACS   {label} · no acceptance criteria to split")
        elif story["status"] == "CANNOT_SPLIT":
            lines.append(f"CANNOT   {label} · {meta} · {story['message']}")
        else:
            lines.append(f"SPLIT    {label} · {meta} -> {len(story['parts'])} parts")
            for part in story["parts"]:
                trace = " · ".join([*part["tr"], *part["adr"]]) or "no TR/ADR"
                lines.append(
                    f"  part {part['part']}: {part['title']} · {part['count']} AC · {trace}"
                )
                for criterion in part["criteria"]:
                    lines.append(f"    - [ ] {criterion}")
                lines.append(f"    {part['ordering']}")
    summary = data["summary"]
    lines.append(
        f"Summary: {summary['stories']} stories · {summary['ok']} OK · "
        f"{summary['split']} split ({summary['proposed_parts']} parts) · "
        f"{summary['cannot_split']} cannot split · {summary['no_acs']} without ACs"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Split over-range story drafts at the granularity range.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--stories", help="story list markdown (Story NNN blocks with acceptance criteria)")
    source.add_argument("--epic-dir", help="directory of story-*.md files")
    parser.add_argument("--granularity", choices=("coarse", "balanced", "fine"), default="coarse")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the report to FILE (only under /tmp/opencode)")
    args = parser.parse_args(argv)

    out = Path(args.out).resolve() if args.out else None
    if out is not None and not out.is_relative_to(OUT_ROOT.resolve()):
        print(
            f"story-split: --out may only write under {OUT_ROOT.resolve()}: {out}",
            file=sys.stderr,
        )
        return 2

    if args.stories:
        source_path = Path(args.stories)
        if not source_path.is_file():
            print(f"story-split: stories file not found: {source_path}", file=sys.stderr)
            return 1
        stories = parse_stories_markdown(source_path)
    else:
        source_path = Path(args.epic_dir)
        if not source_path.is_dir():
            print(f"story-split: epic directory not found: {source_path}", file=sys.stderr)
            return 1
        stories = parse_epic_dir(source_path)

    low, high = AC_RANGE[args.granularity]
    analysed = [analyse(story, args.granularity, low, high) for story in stories]
    data = {
        "source": str(source_path),
        "granularity": args.granularity,
        "range": [low, high],
        "stories": analysed,
        "summary": summarize(analysed),
    }
    output = json.dumps(data, indent=2) if args.json else render(data)

    print(output)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(output + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
