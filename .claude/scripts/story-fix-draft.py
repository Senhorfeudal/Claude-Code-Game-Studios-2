#!/usr/bin/env python3
"""Draft the exact fixes for /story-readiness gaps as patch proposals.

The "Offer help" step of /story-readiness used to answer in prose. This script
turns each Gaps item and its `Fix:` line into a concrete replacement: the Test
Evidence skeleton for the story's type at the current qa.level, an S/M/L
estimate from the acceptance criteria and the files the story names, a
Given/When/Then rewrite of an untestable criterion, the Blocked status line for
a Proposed/Deprecated/Superseded ADR, or the Depends on: line.

It never writes the story: /story-readiness is read-only. Each draft is a patch
proposal (Section | Line | Before | After | Why) that the user or
/create-stories applies. `--out` may write a scratch file under /tmp/opencode
only; any path inside the project is refused.

Usage:
    python3 .claude/scripts/story-fix-draft.py --story production/epics/core/combat/story-001-hitbox.md \\
        --report /tmp/opencode/story-readiness-story-001-hitbox.md
    python3 .claude/scripts/story-fix-draft.py --story ... --report ... --json \\
        --out /tmp/opencode/story-fix-draft.json

Exit codes: 0 drafted (or nothing to draft), 1 unreadable input or no matching
report block, 2 refused --out or usage error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

SCRATCH = Path("/tmp/opencode")
ADR_ID = re.compile(r"\bADR[-_ ]?(\d{3,4})\b", re.IGNORECASE)
CODE_PATH = re.compile(
    r"[\w./-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|hpp|py|lua)\b"
)
STORY_PATH = re.compile(r"[\w./-]*story-[\w.-]+\.md\b")
GDD_PATH = re.compile(r"design/gdd/[\w./-]+\.md\b")
TR_ID = re.compile(r"\bTR-([A-Za-z0-9][A-Za-z0-9_-]*)-\d+\b")
HEADER = re.compile(r"^##\s+(.+?)\s*$")
STATUSES = ("Proposed", "Deprecated", "Superseded")
TYPES = ("Logic", "Integration", "Visual/Feel", "UI", "Config/Data")
EXT_BY_ENGINE = {"godot": "gd", "unity": "cs", "unreal": "cpp", "web": "ts"}
EXT_BY_LANGUAGE = {
    "gdscript": "gd",
    "c#": "cs",
    "csharp": "cs",
    "c++": "cpp",
    "cpp": "cpp",
    "typescript": "ts",
    "javascript": "js",
    "python": "py",
    "lua": "lua",
}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise SystemExit(f"story-fix-draft: cannot read {path}: {error}") from error


def clean_scalar(value: str) -> str:
    text = value.strip().strip("'\"")
    if not text or text.lower() in ("~", "null"):
        return ""
    if text.startswith("[") and text.endswith("]"):
        return ""
    return text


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
            return clean_scalar(value)
    return ""


def resolve_qa_level(root: Path) -> tuple[str, str]:
    config = root / "project.yaml"
    text = read_text(config) if config.is_file() else ""
    explicit = yaml_scalar(text, ("qa", "level"))
    if explicit in ("minimal", "standard", "full"):
        return explicit, "project.yaml"
    rigor = yaml_scalar(text, ("modes", "rigor"))
    if rigor not in ("minimal", "standard", "full"):
        rigor = "minimal"
    return rigor, f"rigor:{rigor}"


def normalize_type(value: str) -> str:
    text = value.strip().strip("`")
    for candidate in TYPES:
        if text.lower().startswith(candidate.lower()):
            return candidate
    return text


def header_field(lines: list[str], name: str) -> tuple[int, str]:
    """First header field line before the first ## heading, else anywhere."""
    pattern = re.compile(rf"\b{re.escape(name)}\b\**\s*:\s*(.*)$", re.IGNORECASE)
    first_section = next(
        (number for number, line in enumerate(lines, 1) if HEADER.match(line)),
        len(lines) + 1,
    )
    for limit in (first_section, len(lines) + 1):
        for number, line in enumerate(lines, 1):
            if number >= limit:
                break
            match = pattern.search(line)
            if match:
                return number, match.group(1).strip()
    return 0, ""


def section_bounds(lines: list[str], name: str) -> tuple[int, int]:
    """1-based (heading line, last line) of a ## section; (0, 0) when absent."""
    start = 0
    for number, line in enumerate(lines, 1):
        match = HEADER.match(line)
        if not match:
            continue
        if start:
            return start, number - 1
        if re.sub(r"\s+", " ", match.group(1)).strip().lower() == name.lower():
            start = number
    return (start, len(lines)) if start else (0, 0)


def ac_items(lines: list[str]) -> list[dict]:
    start, end = section_bounds(lines, "Acceptance Criteria")
    if not start:
        return []
    items: list[dict] = []
    for number in range(start + 1, end + 1):
        match = re.match(r"^(\s*[-*]\s*\[[ xX]\]\s*)(.*\S)\s*$", lines[number - 1])
        if match:
            items.append(
                {"line": number, "prefix": match.group(1), "text": match.group(2)}
            )
    return items


def named_files(lines: list[str]) -> list[str]:
    """Code and test paths the story names, unique and in order."""
    found: list[str] = []
    for line in lines:
        for token in CODE_PATH.findall(line):
            if token not in found:
                found.append(token)
    return found


def story_system(lines: list[str]) -> str:
    for line in lines:
        match = GDD_PATH.search(line)
        if match:
            return Path(match.group(0)).stem
        match = TR_ID.search(line)
        if match:
            return match.group(1).lower()
    return "story"


def story_slug(path: Path) -> str:
    return path.stem


def engine_ext(root: Path, lines: list[str]) -> str:
    for line in lines:
        match = CODE_PATH.search(line)
        if match:
            return Path(match.group(0)).suffix.lstrip(".")
    config = root / "project.yaml"
    text = read_text(config) if config.is_file() else ""
    name = yaml_scalar(text, ("engine", "name")).lower()
    language = yaml_scalar(text, ("engine", "language")).lower()
    for key, ext in EXT_BY_ENGINE.items():
        if key in name:
            return ext
    return EXT_BY_LANGUAGE.get(language, "ts")


def evidence_skeleton(
    story_type: str,
    qa_level: str,
    system: str,
    slug: str,
    ext: str,
    today: str,
) -> list[str]:
    kind = story_type or "Logic"
    waived = qa_level == "minimal" and kind in ("Logic", "Integration", "Config/Data")
    suffix = " — optional: tests are waived at qa.level minimal" if waived else ""
    if kind == "Logic":
        evidence = (
            f"- Logic: `tests/unit/{system}/{slug}_test.{ext}`{suffix}"
            if waived
            else f"- Logic: `tests/unit/{system}/{slug}_test.{ext}` — must exist and pass "
            "(`/story-done` checks that it EXISTS; pass/fail is established by "
            "`/gate-check` and `/smoke-check`, both later)"
        )
    elif kind == "Integration":
        evidence = (
            f"- Integration: `tests/integration/{system}/{slug}_test.{ext}` OR a playtest "
            f"record under `production/qa/playtests/`{suffix}"
        )
    elif kind == "Visual/Feel":
        evidence = (
            "- Visual/Feel: a retained screenshot in `production/qa/evidence/` + sign-off "
            f"in `production/qa/evidence/{slug}-evidence.md`"
        )
    elif kind == "UI":
        evidence = (
            "- UI: a retained screenshot of each screen touched, in "
            "`production/qa/evidence/`"
        )
    elif kind == "Config/Data":
        evidence = f"- Config/Data: smoke check pass (`production/qa/smoke-{today}.md`){suffix}"
    else:
        evidence = (
            f"- {kind}: state the evidence location (a test, a screenshot under "
            "`production/qa/evidence/`, or a smoke check)"
        )
    return [
        "## Test Evidence",
        "",
        f"**Story Type**: {kind}",
        "**Required evidence**:",
        evidence,
        "",
        "**Status**: [ ] Not yet created",
    ]


def patch(section: str, line: int, before: str, after: str, why: str) -> dict:
    return {
        "section": section,
        "line": line,
        "before": before,
        "after": after,
        "why": why,
    }


# --- report parsing ---------------------------------------------------------


def parse_report(text: str) -> list[dict]:
    blocks: list[dict] = []
    current: dict | None = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^## Story Readiness:\s*(.*)$", line)
        if match:
            current = {"title": match.group(1).strip(), "line": number, "lines": []}
            blocks.append(current)
            continue
        if re.match(r"^##\s", line):
            current = None
            continue
        if current is not None:
            current["lines"].append((number, line))
    if not blocks:
        blocks.append({"title": "", "line": 1, "lines": list(enumerate(text.splitlines(), 1))})
    for block in blocks:
        block["file"] = ""
        block["gaps"] = []
        for _number, line in block["lines"]:
            match = re.match(r"^\s*File:\s*(.*)$", line)
            if match and not block["file"]:
                block["file"] = match.group(1).strip().strip("`")
        block["gaps"] = parse_gaps(block["lines"])
    return blocks


def parse_gaps(lines: list[tuple[int, str]]) -> list[dict]:
    start = 0
    level = 0
    for number, line in lines:
        match = re.match(r"^(#+)\s+(.*)$", line)
        if match and re.sub(r"\s+", " ", match.group(2)).strip().lower() == "gaps":
            start, level = number, len(match.group(1))
            break
    if not start:
        return []
    gaps: list[dict] = []
    current: dict | None = None
    inside = False
    for number, line in lines:
        match = re.match(r"^(#+)\s+(.*)$", line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            inside = number >= start
            continue
        if not inside:
            continue
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if bullet:
            text = bullet.group(1).strip()
            if re.fullmatch(r"none\.?", text, re.IGNORECASE):
                current = None
                continue
            current = {"line": number, "text": text, "fix": ""}
            gaps.append(current)
            continue
        if current is not None:
            fix = re.match(r"^\s*Fix:\s*(.*)$", line)
            if fix:
                current["fix"] = (current["fix"] + " " + fix.group(1).strip()).strip()
            elif line.strip() and not line.startswith("```"):
                current["fix"] = (current["fix"] + " " + line.strip()).strip()
    return gaps


def select_block(blocks: list[dict], story: Path, root: Path) -> dict:
    wanted = story.resolve()
    matches = []
    for block in blocks:
        value = block.get("file", "")
        if not value:
            continue
        path = Path(value)
        if not path.is_absolute():
            path = root / path
        try:
            if path.resolve() == wanted or path.name == story.name:
                matches.append(block)
        except OSError:
            continue
    if matches:
        return matches[0]
    if len(blocks) == 1:
        return blocks[0]
    named = ", ".join(block.get("file") or "(no File: line)" for block in blocks)
    raise SystemExit(
        f"story-fix-draft: no report block for {story.name}; blocks name: {named}"
    )


def check_name(text: str) -> str:
    match = re.match(r"^([^:]{2,80}):\s+(.*)$", text)
    return match.group(1).strip() if match else text.strip()


# --- drafts -----------------------------------------------------------------


def draft_test_evidence(
    gap: dict,
    lines: list[str],
    story_type: str,
    qa_level: str,
    system: str,
    slug: str,
    ext: str,
) -> dict | None:
    today = datetime.date.today().isoformat()
    skeleton = evidence_skeleton(story_type, qa_level, system, slug, ext, today)
    start, end = section_bounds(lines, "Test Evidence")
    if start:
        body = [line for line in lines[start:end] if line.strip()]
        before = "\n".join(body) if body else "(empty ## Test Evidence section)"
        return patch(
            "Test Evidence",
            start + 1,
            before,
            "\n".join(skeleton[1:]),
            f"the section exists but does not state where {story_type or 'this type'} "
            f"evidence goes at qa.level {qa_level}",
        )
    deps_start, _ = section_bounds(lines, "Dependencies")
    insertion = deps_start if deps_start else len(lines) + 1
    return patch(
        "Test Evidence",
        insertion,
        "(no ## Test Evidence section)",
        "\n".join(skeleton),
        f"a {story_type or 'typed'} story at qa.level {qa_level} needs its evidence "
        "location written down",
    )


def propose_estimate(ac_count: int, file_count: int) -> tuple[str, str]:
    if ac_count <= 3 and file_count <= 2:
        size = "S"
    elif ac_count >= 6 or file_count >= 5:
        size = "L"
    else:
        size = "M"
    reason = (
        f"{ac_count} acceptance criteria across {file_count} named file(s) → {size} "
        "(S ≤ 3 AC and ≤ 2 files; L at ≥ 6 AC or ≥ 5 files)"
    )
    return size, reason


def draft_estimate(gap: dict, lines: list[str]) -> dict | None:
    number, value = header_field(lines, "Estimate")
    ac_count = len(ac_items(lines))
    file_count = len(named_files(lines))
    size, reason = propose_estimate(ac_count, file_count)
    if number:
        before = lines[number - 1]
        after = re.sub(r"(Estimate\**\s*:\s*).*$", rf"\g<1>{size}", before, flags=re.IGNORECASE)
        return patch("Header", number, before, after, reason)
    return patch(
        "Header",
        1,
        "(no Estimate line)",
        f"> **Estimate**: {size}",
        reason,
    )


def lower_start(text: str) -> str:
    word = text.split(" ", 1)[0]
    if word[:1].isupper() and word[1:].islower():
        return text[:1].lower() + text[1:]
    return text


def rewrite_criterion(criterion: str) -> str:
    text = criterion.strip().rstrip(".")
    trigger = re.search(r"\b(when|after|once|if|while)\b\s+(.+)$", text, re.IGNORECASE)
    given = "the game is running"
    action = ""
    result = text
    if trigger:
        marker = trigger.group(1).lower()
        clause_full = trigger.group(2).strip()
        clause, _, rest = clause_full.partition(",")
        clause, rest = clause.strip(), rest.strip()
        head = text[: trigger.start()].strip(" ,;")
        result = rest or head or text
        if marker in ("when", "once"):
            if len(clause.split()) <= 2 and not clause.lower().startswith(
                ("the ", "a ", "an ", "player", "you")
            ):
                subject = (rest or head or text).split(" ", 1)[0].lower()
                action = f"the {subject} is {clause}"
            else:
                action = clause
        elif marker == "after":
            given = clause
            action = "the previous step finishes"
        elif marker == "if":
            given = clause
            action = "the condition holds"
        else:
            given = clause
            action = "the story's action runs"
    if not action:
        imperative = re.match(
            r"^(implement|add|create|make|build|ensure|update|show|display|play|apply|"
            r"grant|spawn|move|set|support)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if imperative:
            obj = imperative.group(2).strip()
            action = f"{obj} is exercised"
            result = f"{obj} is implemented"
        else:
            verb = re.search(
                r"\b(reaches|returns|shows|plays|updates|deals|takes|moves|jumps|spawns|"
                r"applies|feels|looks|is|are|has|have|can|must|should|will)\b",
                text,
                re.IGNORECASE,
            )
            if verb:
                subject = text[: verb.start()].strip(" ,;") or "the story's subject"
                action = f"{subject.lower()} is exercised"
            else:
                action = "the story's action runs"
    return f"Given {given}, when {lower_start(action)}, then {lower_start(result)}."


def draft_criterion(gap: dict, lines: list[str]) -> dict | None:
    items = ac_items(lines)
    if not items:
        return None
    target = None
    quoted = re.findall(r"`([^`]+)`|\"([^\"]+)\"", f"{gap['text']} {gap['fix']}")
    quotes = [first or second for first, second in quoted if (first or second)]
    for item in items:
        if any(quote.strip().lower() in item["text"].lower() for quote in quotes):
            target = item
            break
    if target is None:
        index = re.search(r"\bAC-(\d+)\b", gap["text"])
        if index and 0 < int(index.group(1)) <= len(items):
            target = items[int(index.group(1)) - 1]
    if target is None:
        target = next((item for item in items if not re.search(r"\d", item["text"])), items[0])
    rewritten = rewrite_criterion(target["text"])
    prefix = target["prefix"]
    return patch(
        "Acceptance Criteria",
        target["line"],
        lines[target["line"] - 1],
        f"{prefix}{rewritten}",
        "keeps the criterion's own words and numbers and names an input, an action "
        "and an observable result",
    )


def adr_file(root: Path, adr: str) -> Path | None:
    directory = root / "docs/architecture"
    if not directory.is_dir():
        return None
    number = adr.split("-")[-1]
    for path in sorted(directory.rglob("*.md")):
        if re.search(rf"ADR[-_ ]?0*{int(number)}\b", path.name, re.IGNORECASE):
            return path
    return None


def draft_adr(gap: dict, lines: list[str], root: Path) -> dict | None:
    match = ADR_ID.search(f"{gap['text']} {gap['fix']}")
    if not match:
        return None
    adr = f"ADR-{int(match.group(1)):04d}"
    status = next(
        (item for item in STATUSES if re.search(rf"\b{item}\b", gap["text"], re.IGNORECASE)),
        "",
    )
    path = adr_file(root, adr)
    adr_text = read_text(path) if path and path.is_file() else ""
    if not status:
        status = next(
            (item for item in STATUSES if re.search(rf"\b{item}\b", adr_text, re.IGNORECASE)),
            "Proposed",
        )
    successor = re.search(
        r"(?:superseded by|successor|replaced by)[^.\n]*?ADR[-_ ]?(\d{3,4})",
        adr_text,
        re.IGNORECASE,
    )
    if status == "Proposed":
        blocked = (
            f"Blocked — BLOCKED: {adr} is Proposed; accept it with "
            f"/architecture-decision accept {adr} once decided"
        )
        why = f"{adr} is Proposed, so the story cannot start"
    else:
        target = f"ADR-{int(successor.group(1)):04d}" if successor else "its successor"
        blocked = (
            f"Blocked — BLOCKED: {adr} is {status}; point this story at {target} "
            "(edit its ADR field; /create-stories never rewrites an existing story)"
        )
        why = f"{adr} is {status}; the story must cite the current ADR"
    number, _ = header_field(lines, "Status")
    if number:
        before = lines[number - 1]
        after = re.sub(r"(Status\**\s*:\s*).*$", rf"\g<1>{blocked}", before, flags=re.IGNORECASE)
        return patch("Header", number, before, after, why)
    return patch("Header", 1, "(no Status line)", f"> **Status**: {blocked}", why)


def dependency_mention(gap: dict, story: Path, root: Path) -> str:
    text = f"{gap['text']} {gap['fix']}"
    path_match = STORY_PATH.search(text)
    if path_match:
        return path_match.group(0).strip("./")
    number = re.search(r"\bStory\s+(\d{1,3})\b", text)
    if number:
        wanted = int(number.group(1))
        for candidate in sorted(story.parent.glob("story-*.md")):
            match = re.match(r"story-(\d+)", candidate.name)
            if match and int(match.group(1)) == wanted:
                try:
                    return candidate.relative_to(root).as_posix()
                except ValueError:
                    return candidate.as_posix()
        return f"production/epics/{story.parent.name}/story-{wanted:03d}-<slug>.md"
    return ""


def draft_dependency(gap: dict, lines: list[str], story: Path, root: Path) -> dict:
    start, end = section_bounds(lines, "Dependencies")
    existing_line = 0
    existing = ""
    if start:
        for number in range(start + 1, end + 1):
            match = re.match(r"^\s*[-*]?\s*Depends on\s*:\s*(.*)$", lines[number - 1], re.IGNORECASE)
            if match:
                existing_line, existing = number, match.group(1).strip()
                break
    mention = dependency_mention(gap, story, root)
    if existing and mention and mention.lower() not in existing.lower():
        value = mention if existing.lower().startswith("none") else f"{existing}, {mention}"
    elif existing:
        value = existing if mention else "None"
    else:
        value = mention or "None"
    after = f"- Depends on: {value}"
    if existing_line:
        return patch(
            "Dependencies",
            existing_line,
            lines[existing_line - 1],
            after,
            "states the story this one needs, by path",
        )
    insertion = (start + 1) if start else len(lines) + 1
    return patch(
        "Dependencies",
        insertion,
        "(no Depends on line)",
        after,
        "the Dependencies section must name each story this one needs, or None",
    )


def draft_for(gap: dict, lines: list[str], story: Path, root: Path, context: dict) -> dict | None:
    text = f"{gap['text']} {gap['fix']}"
    if ADR_ID.search(gap["text"]) and re.search(
        r"proposed|deprecated|superseded|adr status", text, re.IGNORECASE
    ):
        return draft_adr(gap, lines, root)
    if re.search(r"dependenc|depends on", text, re.IGNORECASE):
        return draft_dependency(gap, lines, story, root)
    if re.search(r"test evidence", text, re.IGNORECASE):
        return draft_test_evidence(gap, lines, **context)
    if re.search(r"\bestimate\b", text, re.IGNORECASE):
        return draft_estimate(gap, lines)
    if re.search(r"testable|observable|vague|judgement call", text, re.IGNORECASE):
        return draft_criterion(gap, lines)
    return None


# --- output -----------------------------------------------------------------


def cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def render_text(
    story: Path,
    story_type: str,
    qa_level: str,
    qa_source: str,
    drafts: list[dict],
    skipped: list[dict],
) -> str:
    if not drafts and not skipped:
        return "nothing to draft"
    out = [
        f"Story: {story}",
        f"Type: {story_type or '-'} · qa.level: {qa_level} ({qa_source})",
        "",
    ]
    if drafts:
        out.append("| Section | Line | Before | After | Why |")
        out.append("|---|---|---|---|---|")
        for draft in drafts:
            out.append(
                "| "
                + " | ".join(
                    cell(draft[key]) for key in ("section", "line", "before", "after", "why")
                )
                + " |"
            )
    for item in skipped:
        detail = item["fix"] or item["text"]
        out.append(f"- not drafted ({item['check']}): {detail}")
    return "\n".join(out)


def validate_out(out: Path, root: Path) -> Path:
    target = out.expanduser().resolve()
    scratch = SCRATCH.resolve()
    if target.is_relative_to(root):
        print(
            f"story-fix-draft: refusing --out inside the project: {target} "
            "(the skill is read-only; only a scratch file under /tmp/opencode is allowed)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if not target.is_relative_to(scratch):
        print(
            f"story-fix-draft: refusing --out outside /tmp/opencode: {target} "
            "(the skill is read-only; only a scratch file under /tmp/opencode is allowed)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Draft exact fixes for /story-readiness gaps as patch proposals."
    )
    parser.add_argument("--story", required=True, help="the story file the report checked")
    parser.add_argument("--report", required=True, help="the Phase 6 readiness report, or - for stdin")
    parser.add_argument("--root", default=".", help="project root (default: .)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="scratch file under /tmp/opencode (optional)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    story = Path(args.story)
    if not story.is_absolute():
        story = root / story
    story = story.resolve()
    if not story.is_file():
        raise SystemExit(f"story-fix-draft: story not found: {story}")

    if args.report == "-":
        report_text = sys.stdin.read()
    else:
        report_text = read_text(Path(args.report))

    lines = read_text(story).splitlines()
    story_type = normalize_type(header_field(lines, "Type")[1])
    qa_level, qa_source = resolve_qa_level(root)
    blocks = parse_report(report_text)
    block = select_block(blocks, story, root)

    context = {
        "story_type": story_type,
        "qa_level": qa_level,
        "system": story_system(lines),
        "slug": story_slug(story),
        "ext": engine_ext(root, lines),
    }
    drafts: list[dict] = []
    skipped: list[dict] = []
    for gap in block["gaps"]:
        draft = draft_for(gap, lines, story, root, context)
        if draft:
            draft["check"] = check_name(gap["text"])
            drafts.append(draft)
        else:
            skipped.append(gap)

    if args.json:
        payload = {
            "story": story.as_posix(),
            "type": story_type,
            "qa_level": {"value": qa_level, "source": qa_source},
            "drafts": drafts,
            "skipped": skipped,
        }
        output = json.dumps(payload, indent=2)
    else:
        output = render_text(story, story_type, qa_level, qa_source, drafts, skipped)

    print(output)
    if args.out:
        target = validate_out(Path(args.out), root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(output + "\n", encoding="utf-8")
        print(f"Wrote {target}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
