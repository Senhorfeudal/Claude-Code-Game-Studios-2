#!/usr/bin/env python3
"""Validate a written design brief against the /brainstorm templates.

/brainstorm writes a one-page brief at `workflow: minimal` (game) or in the
app/tool branch (software); this checker is the mechanical half of the
post-write self-check. It reads the file on disk (never the conversation) and
validates:

- required fields present and non-empty;
- no template placeholder left;
- Features: every item is a `- [ ]` or `- [x]` checkbox with text;
- Build order: every unbuilt Features item is named exactly once;
- cross-kind sections: no software-only section in a game brief and no
  game-only one in a software brief;
- Goal & fail state (game): non-empty and naming both a goal and a fail
  condition.

Kind (`--kind`, inferred from the file name when omitted):
    game      design/game-brief.md
    software  design/software-brief.md

Required fields, from the templates the skill names:
    game      Pitch, Goal & fail state, Features, Build order
    software  Problem (the pitch field), Platform and stack, Features,
              Build order
A game brief never restates Platform/engine (project.yaml owns them); if such a
field is present it must still have content. `Goal & fail state` belongs to the
game brief: it is required there and reported as a game-only section in a
software brief.

Cross-kind section lists (heading names, case and punctuation ignored):
    game-only      Genre, Controls, Question, Hooks, Look and references,
                   First minute, Challenge, Core loop, Goal & fail state,
                   Your systems, Keep
    software-only  Problem, Who it is for, Core workflow, Platform and stack,
                   Look and feel, Acceptance criteria, Next step
Shared sections (In your words, Features, Out of scope, Avoid, Build order,
Intent, Kill condition...) are allowed in both.

Placeholders: a bracketed span with letters that is not a checkbox (`[ ]`,
`[x]`, `[-]`), a markdown link (`[text](url)` or `[text][ref]`), an image or a
code span is treated as a leftover template placeholder; so are `{{...}}` and
standalone TODO / TBD / FIXME. HTML comments are ignored.

Build order matching: an entry names a feature when the normalized feature text
is contained in the entry (the longest match wins) or, failing that, the entry is
contained in the feature text (the shortest match wins). A feature named twice is
a duplicate; an entry naming no feature is an extra; an unbuilt feature named
zero times is missing. An entry naming an already built `[x]` feature is a
warning.

Goal & fail state: the goal markers are goal, win, reach, score, objective,
complete, survive, achieve, success, target, earn, escape, deliver, protect,
collect, build, find; the fail markers are fail, lose, lost, game over, defeat,
die, dies, death, run ends, session ends, ends when, ends if, time runs out,
runs out, out of time, out of health, out of lives, collapse, bankrupt, no
moves, no lives, reaches zero, hits zero, destroyed. A brief can phrase the
field plainly ("Goal: ... Fail: ...") to pass.

Usage:
    python3 .claude/scripts/brief-check.py
    python3 .claude/scripts/brief-check.py --brief design/game-brief.md --strict
    python3 .claude/scripts/brief-check.py --brief design/software-brief.md --kind software --json

Exit codes: 0 done (or errors without --strict), 1 errors with --strict or the
brief cannot be read, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KINDS = ("game", "software")
AUTO_DETECT = (
    ("game", "design/game-brief.md"),
    ("software", "design/software-brief.md"),
)
REQUIRED = {
    "game": (
        ("Pitch", ("Pitch", "Elevator Pitch")),
        ("Goal & fail state", ("Goal & fail state",)),
        ("Features", ("Features",)),
        ("Build order", ("Build order",)),
    ),
    "software": (
        ("Problem", ("Problem", "Pitch", "Elevator Pitch")),
        ("Platform and stack", ("Platform and stack", "Platform", "Tech stack")),
        ("Features", ("Features",)),
        ("Build order", ("Build order",)),
    ),
}
GAME_ONLY_SECTIONS = (
    "Genre",
    "Controls",
    "Question",
    "Hooks",
    "Look and references",
    "First minute",
    "Challenge",
    "Core loop",
    "Goal & fail state",
    "Your systems",
    "Keep",
)
SOFTWARE_ONLY_SECTIONS = (
    "Problem",
    "Who it is for",
    "Core workflow",
    "Platform and stack",
    "Look and feel",
    "Acceptance criteria",
    "Next step",
)
GOAL_MARKERS = (
    "goal", "win", "reach", "score", "objective", "complete", "survive",
    "achieve", "success", "target", "earn", "escape", "deliver", "protect",
    "collect", "build", "find",
)
FAIL_MARKERS = (
    "fail", "lose", "lost", "game over", "defeat", "die", "dies", "death",
    "run ends", "session ends", "ends when", "ends if", "time runs out",
    "runs out", "out of time", "out of health", "out of lives", "collapse",
    "bankrupt", "no moves", "no lives", "reaches zero", "hits zero", "destroyed",
)
MAX_FEATURES = 7
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
LABEL = re.compile(r"^\*\*([^*]+?)\*\*\s*:?\s*(.*)$")
CHECKBOX = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s*(.*)$")
ORDER_ITEM = re.compile(r"^\s*(?:(\d+)[.)]|[-*+])\s+(.*)$")
BRACKET = re.compile(r"\[([^\[\]]*)\]")
PLACEHOLDER_WORD = re.compile(r"\b(?:TODO|TBD|FIXME)\b")


def normalize(text: str) -> str:
    """Comparable heading/field name: case, numbering and punctuation ignored."""
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"\(.*?\)", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def content_lines(lines: list[str]) -> list[tuple[int, str]]:
    """(line number, text) with HTML comments removed."""
    result: list[tuple[int, str]] = []
    in_comment = False
    for number, line in enumerate(lines, 1):
        text = line
        if in_comment:
            end = text.find("-->")
            if end == -1:
                result.append((number, ""))
                continue
            text = text[end + 3:]
            in_comment = False
        while True:
            start = text.find("<!--")
            if start == -1:
                break
            end = text.find("-->", start + 4)
            if end == -1:
                text = text[:start]
                in_comment = True
                break
            text = text[:start] + text[end + 3:]
        result.append((number, text))
    return result


def find_field(
    entries: list[tuple[int, str]], aliases: tuple[str, ...]
) -> tuple[int, list[tuple[int, str]]] | None:
    """First heading or bold label matching an alias, with its body lines."""
    wanted = {normalize(alias) for alias in aliases}
    for index, (number, line) in enumerate(entries):
        heading = HEADING.match(line)
        if heading and normalize(heading.group(2)) in wanted:
            level = len(heading.group(1))
            body: list[tuple[int, str]] = []
            for body_number, text in entries[index + 1:]:
                match = HEADING.match(text)
                if match and len(match.group(1)) <= level:
                    break
                if text.strip() == "---":
                    break
                body.append((body_number, text))
            return number, body
        label = LABEL.match(line)
        if label and normalize(label.group(1)) in wanted:
            body = []
            if label.group(2).strip():
                body.append((number, label.group(2)))
            for body_number, text in entries[index + 1:]:
                if HEADING.match(text) or LABEL.match(text) or text.strip() == "---":
                    break
                body.append((body_number, text))
            return number, body
    return None


def field_text(body: list[tuple[int, str]]) -> str:
    return " ".join(text for _, text in body)


def check_required(
    entries: list[tuple[int, str]], kind: str, add
) -> dict[str, tuple[int, list]]:
    found: dict[str, tuple[int, list]] = {}
    for label, aliases in REQUIRED[kind]:
        field = find_field(entries, aliases)
        if field is None:
            add("error", "required-field", f"required field missing: {label}")
            continue
        number, body = field
        found[label] = field
        if label not in ("Features", "Build order") and not re.search(
            r"[A-Za-z]", field_text(body)
        ):
            add("error", "required-field-empty", f"required field is empty: {label}", line=number)
    return found


def check_placeholders(entries: list[tuple[int, str]], add) -> None:
    for number, text in entries:
        for match in BRACKET.finditer(text):
            content = match.group(1)
            if not re.search(r"[A-Za-z]", content):
                continue
            if content.strip().lower() in {"x", "-"}:
                continue
            before, after = text[: match.start()], text[match.end():]
            if before.count("`") % 2 == 1:
                continue
            if before.endswith("!") or after.startswith(("(", "[")):
                continue
            if content.strip().startswith("^"):
                continue
            add(
                "error",
                "placeholder",
                f"template placeholder left: [{content.strip()[:80]}]",
                line=number,
            )
        for match in re.finditer(r"\{\{([^}]*)\}\}", text):
            add(
                "error",
                "placeholder",
                f"template placeholder left: {{{{{match.group(1).strip()[:80]}}}}}",
                line=number,
            )
        word = PLACEHOLDER_WORD.search(text)
        if word:
            add("error", "placeholder", f"template placeholder left: {word.group(0)}", line=number)


def check_cross_kind(entries: list[tuple[int, str]], kind: str, add) -> None:
    if kind == "game":
        banned, label = SOFTWARE_ONLY_SECTIONS, "software-only"
    else:
        banned, label = GAME_ONLY_SECTIONS, "game-only"
    wanted = {normalize(section) for section in banned}
    for number, line in entries:
        heading = HEADING.match(line)
        if heading and normalize(heading.group(2)) in wanted:
            add(
                "error",
                "cross-kind",
                f"{label} section in a {kind} brief: {heading.group(2).strip()}",
                line=number,
            )


def parse_features(body: list[tuple[int, str]], add) -> list[dict]:
    features: list[dict] = []
    for number, text in body:
        stripped = text.strip()
        if not stripped or HEADING.match(text):
            continue
        match = CHECKBOX.match(text)
        if match:
            label = match.group(2).strip()
            if not label:
                add("error", "feature-empty", "Features item has no text", line=number)
                continue
            features.append(
                {"line": number, "text": label, "built": match.group(1).lower() == "x"}
            )
            continue
        if text[:1] in (" ", "\t") and features and not re.match(r"^\s*[-*+]\s", text):
            features[-1]["text"] += " " + stripped
            continue
        add(
            "error",
            "feature-checkbox",
            f"Features item is not a '- [ ]' or '- [x]' checkbox: {stripped[:90]}",
            line=number,
        )
    if not features:
        add("error", "features-empty", "Features has no checkbox item")
    elif len(features) > MAX_FEATURES:
        add(
            "warning",
            "features-many",
            f"Features has {len(features)} items (max {MAX_FEATURES} for an MVP)",
            line=features[MAX_FEATURES]["line"],
        )
    return features


def parse_build_order(body: list[tuple[int, str]], add) -> list[dict]:
    entries: list[dict] = []
    for number, text in body:
        stripped = text.strip()
        if not stripped or HEADING.match(text):
            continue
        match = ORDER_ITEM.match(text)
        if match:
            label = match.group(2).strip()
            if not label:
                add("error", "build-order-empty", "Build order entry has no text", line=number)
                continue
            entries.append({"line": number, "text": label})
            continue
        if text[:1] in (" ", "\t") and entries:
            entries[-1]["text"] += " " + stripped
            continue
        add(
            "error",
            "build-order-item",
            f"Build order line is not a numbered or bulleted entry: {stripped[:90]}",
            line=number,
        )
    return entries


def match_feature(entry: str, features: list[dict]) -> dict | None:
    entry_norm = normalize(entry)
    if not entry_norm:
        return None
    best: tuple[tuple[int, int], dict] | None = None
    for feature in features:
        feature_norm = normalize(feature["text"])
        if not feature_norm:
            continue
        if feature_norm in entry_norm:
            score = (1, len(feature_norm))
        elif entry_norm in feature_norm:
            score = (2, -len(feature_norm))
        else:
            continue
        if best is None or score > best[0]:
            best = (score, feature)
    return best[1] if best else None


def check_build_order(features: list[dict], entries: list[dict], add) -> None:
    matches: dict[int, list[dict]] = {id(feature): [] for feature in features}
    for entry in entries:
        feature = match_feature(entry["text"], features)
        if feature is None:
            add(
                "error",
                "build-order-extra",
                f"Build order entry names no Features item: {entry['text'][:90]}",
                line=entry["line"],
            )
            continue
        matches[id(feature)].append(entry)
    for feature in features:
        named = matches[id(feature)]
        if feature["built"]:
            if named:
                add(
                    "warning",
                    "build-order-built",
                    f"Build order names an already built feature: {feature['text'][:90]}",
                    line=named[0]["line"],
                )
            continue
        if not named:
            add(
                "error",
                "build-order-missing",
                f"unbuilt feature missing from Build order: {feature['text'][:90]}",
                line=feature["line"],
            )
        for entry in named[1:]:
            add(
                "error",
                "build-order-duplicate",
                f"feature named more than once in Build order: {feature['text'][:90]}",
                line=entry["line"],
            )


def check_goal(body: list[tuple[int, str]], add) -> None:
    text = field_text(body)
    line = body[0][0] if body else 0
    if not re.search(r"[A-Za-z]", text):
        add("error", "goal-empty", "Goal & fail state is empty", line=line)
        return
    lowered = text.lower()
    has_goal = any(
        re.search(rf"\b{re.escape(marker)}\b", lowered) for marker in GOAL_MARKERS
    )
    has_fail = any(
        re.search(rf"\b{re.escape(marker)}\b", lowered) for marker in FAIL_MARKERS
    )
    if not has_goal:
        add(
            "error",
            "goal-missing-goal",
            "Goal & fail state names no goal (say what the player tries to do: win, reach, score, survive...)",
            line=line,
        )
    if not has_fail:
        add(
            "error",
            "goal-missing-fail",
            "Goal & fail state names no fail condition (say how a run ends or fails: lose, game over, run ends...)",
            line=line,
        )


def check_platform(entries: list[tuple[int, str]], add) -> None:
    field = find_field(entries, ("Platform", "Engine", "Platform and stack"))
    if field is None:
        return
    number, body = field
    if not re.search(r"[A-Za-z]", field_text(body)):
        add("error", "platform-empty", "Platform/engine field is empty", line=number)


def resolve_brief(root: Path, brief: str | None, kind: str | None) -> tuple[Path, str]:
    if brief:
        path = Path(brief)
        if not path.is_file():
            path = root / brief
        if not path.is_file():
            print(f"brief-check: brief not found: {brief}", file=sys.stderr)
            raise SystemExit(1)
    else:
        candidates = [(name, root / rel) for name, rel in AUTO_DETECT if (root / rel).is_file()]
        if not candidates:
            print(
                "brief-check: no brief found (looked for design/game-brief.md and "
                "design/software-brief.md)",
                file=sys.stderr,
            )
            raise SystemExit(1)
        if len(candidates) > 1:
            if kind is None:
                print("brief-check: both briefs exist; pass --brief or --kind", file=sys.stderr)
                raise SystemExit(1)
            candidates = [item for item in candidates if item[0] == kind]
            if not candidates:
                print(f"brief-check: no {kind} brief found", file=sys.stderr)
                raise SystemExit(1)
        kind, path = candidates[0]
    if kind is None:
        name = path.name.lower()
        if "software" in name:
            kind = "software"
        elif "game" in name:
            kind = "game"
        else:
            print(
                f"brief-check: cannot infer kind from {path.name}; pass --kind game|software",
                file=sys.stderr,
            )
            raise SystemExit(1)
    return path, kind


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a design brief against the /brainstorm templates."
    )
    parser.add_argument(
        "--brief",
        help="brief to validate (default: design/game-brief.md or design/software-brief.md)",
    )
    parser.add_argument("--kind", choices=KINDS, help="brief kind (default: inferred)")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    brief_path, kind = resolve_brief(root, args.brief, args.kind)
    try:
        display = brief_path.resolve().relative_to(root).as_posix()
    except ValueError:
        display = str(brief_path)
    lines = brief_path.read_text(encoding="utf-8", errors="replace").splitlines()
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "file": display, "line": line}
        )

    entries = content_lines(lines)
    check_placeholders(entries, add)
    check_cross_kind(entries, kind, add)
    fields = check_required(entries, kind, add)

    features = parse_features(fields["Features"][1], add) if "Features" in fields else None
    order = parse_build_order(fields["Build order"][1], add) if "Build order" in fields else None
    if features is not None and order is not None:
        check_build_order(features, order, add)
    if "Goal & fail state" in fields:
        check_goal(fields["Goal & fail state"][1], add)
    if kind == "game":
        check_platform(entries, add)

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {"brief": display, "kind": kind, "counts": counts, "problems": problems},
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"brief-check: {display} ({kind}, "
            f"{counts['error']} error, {counts['warning']} warning)"
        )
        for problem in problems:
            where = problem["file"]
            if problem["line"]:
                where = f"{where}:{problem['line']}"
            print(f"{problem['severity'].upper():8} {problem['check']} {where}: {problem['message']}")

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
