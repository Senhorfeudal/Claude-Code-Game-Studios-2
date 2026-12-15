#!/usr/bin/env python3
"""Generate the authoring outline for a GDD section walk.

/design-system Phase 3 creates the GDD skeleton and Phase 4 walks it section
by section. This script derives that walk from the sources of truth instead of
a hand-kept list: the GDD template (section order and sub-headings), its
authoring guidance (authoring prompts) and the skill's tier rules (which
sections are required at the resolved workflow tier).

Every template section is emitted in order with its status at the tier:
REQUIRED, ADVISORY or CONDITIONAL (Formulas at standard when the system
defines numeric rules; Cross-References when Dependencies names another GDD).
Player Fantasy and Tuning Knobs are ADVISORY at standard, as the skill says;
at minimal the GDD itself is optional and nothing is forced.

Usage:
    python3 .claude/scripts/section-outline.py --system combat --tier standard
    python3 .claude/scripts/section-outline.py --system combat --tier full --category Gameplay
    python3 .claude/scripts/section-outline.py --system economy --tier standard --json
    python3 .claude/scripts/section-outline.py --system ui-hud --tier standard --out production/outlines/ui-hud.md

It never writes the GDD: --out refuses a design/gdd/*.md path (exit 2).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

TEMPLATE = Path(".claude/docs/templates/game-design-document.md")
GUIDANCE = Path(".claude/docs/templates/guidance/game-design-document-guide.md")
TIER_RULES = Path(".claude/skills/design-system/references/1-parse-arguments.md")

# The 8 sections the tier rules govern; Summary and the optional sections are
# classified separately.
TIER_SECTIONS = (
    "Overview",
    "Player Fantasy",
    "Detailed Design",
    "Formulas",
    "Edge Cases",
    "Dependencies",
    "Tuning Knobs",
    "Acceptance Criteria",
)
CATEGORIES = (
    "Persistence",
    "Progression",
    "Narrative",
    "Gameplay",
    "Economy",
    "Audio",
    "Meta",
    "Core",
    "UI",
)
NUMERIC_CATEGORIES = {"Gameplay", "Economy", "Progression"}
NUMERIC_HINTS = (
    "gameplay",
    "economy",
    "progression",
    "combat",
    "damage",
    "health",
    "loot",
    "crafting",
    "xp",
    "skill",
    "score",
    "currency",
)
VISUAL_AUDIO_REQUIRED = {"Gameplay", "UI", "Narrative", "Audio"}
GAME_FEEL_REQUIRED = {"Gameplay", "UI"}
STATUS_ORDER = ("REQUIRED", "CONDITIONAL", "ADVISORY")

CATEGORY_PROMPTS = {
    "Gameplay": "name the player action, the feedback and the outcome this system must specify.",
    "Economy": "name the source and the sink of every value, with the rate that connects them.",
    "Progression": "state the curve and the unlock gate: what changes, at what threshold, and how the player sees it.",
    "Core": "describe the contract other systems consume: inputs, outputs, failure behavior and ownership.",
    "Persistence": "state what is saved, when, in what format, and what happens to a corrupt or missing save.",
    "UI": "for each piece of information, name where it appears, how often it updates and what condition shows it.",
    "Audio": "for each event, name the sound, its priority and how it ducks or layers with the others.",
    "Narrative": "name the story beat, the speaker and the player choice each line serves.",
    "Meta": "state what the player sees and what the studio learns: the surface, the data and the feedback loop.",
}

ACCEPTANCE = {
    "Summary": "2-3 plain sentences (what it is, what the player does, why it exists) plus a filled-in Quick reference line: Layer, Priority, Key deps.",
    "Overview": "One paragraph a stranger can read: the framing (technical, player-facing or both), the ADR cited when one exists, and the player-fantasy question answered when relevant.",
    "Player Fantasy": "The emotional target in the game's tone, anchored to one player moment and quoting the pillar it serves; direct/indirect/both framing stated.",
    "Detailed Design": "Three sub-sections complete: numbered Core Rules, a States and Transitions table (entry, exit, behavior), and one Interactions entry per dependency (data in, data out, owner).",
    "Formulas": "Every formula in the required shape: name, expression, variable table (Variable, Type, Range, Source, Description), output range and a worked example; no [Formula TBD] and no prose-only formula.",
    "Edge Cases": "One 'If [condition]: [exact outcome].' entry per edge - zero, maximum, out-of-range, simultaneous rules, degenerate strategies - each with a resolution, not 'handle appropriately'.",
    "Dependencies": "A table with System, Direction and Nature for every connection, marked hard or soft, bidirectionally consistent with the other GDD.",
    "Tuning Knobs": "One row per designer-adjustable value: parameter, current value, safe range, effect of increase and decrease; interacting knobs named; no duplicate of another GDD's knob.",
    "Visual/Audio Requirements": "A table of Event, Visual Feedback, Audio Feedback and Priority for every event this system raises.",
    "Game Feel": "All six parts written: Feel Reference, Input Responsiveness, Animation Feel Targets, Impact Moments, Weight and Responsiveness Profile, Feel Acceptance Criteria.",
    "UI Requirements": "A table of Information, Display Location, Update Frequency and Condition for each piece of information shown.",
    "Cross-References": "One table row per explicit reference: This Document References, Target GDD, Specific Element Referenced, Nature (Data dependency / State trigger / Rule dependency / Ownership handoff); 'None' written when nothing is referenced.",
    "Acceptance Criteria": "Given-When-Then criteria, at least one per Core Rule and one per Formula; each independently verifiable by QA without the GDD; a performance budget; no 'works as designed'.",
    "Open Questions": "A table of Question, Owner, Deadline, Resolution, with every unresolved decision from the walk captured.",
}

HEADING = re.compile(r"^(#+)\s+(.*\S)\s*$")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
TIER_BULLET = re.compile(r"^- `(full|standard|minimal)`\s+[-\u2014\u2013]\s*(.*)$")


class OutlineError(Exception):
    """A source file does not have the shape this script relies on."""


@dataclass
class GuidanceBlock:
    text: list[str] = field(default_factory=list)
    sub: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class TierRule:
    required: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    formulas_conditional: bool = False


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise OutlineError(f"cannot read {path}: {error.strerror}") from error


def template_sections(text: str) -> list[tuple[str, list[str]]]:
    """Section order and sub-headings, as the template defines them."""
    sections: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        match = HEADING.match(line)
        if not match:
            continue
        level, title = len(match.group(1)), match.group(2).strip()
        if level == 2:
            sections.append((title, []))
        elif level == 3 and sections:
            sections[-1][1].append(title)
    return sections


def guidance_blocks(text: str) -> dict[str, GuidanceBlock]:
    """Guidance prose per template section, with h3 sub-blocks kept apart."""
    blocks: dict[str, GuidanceBlock] = {}
    current: GuidanceBlock | None = None
    sub: list[str] | None = None
    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            level, title = len(match.group(1)), match.group(2).strip()
            if level == 2:
                current = blocks.setdefault(title, GuidanceBlock())
                sub = None
                continue
            if level == 3 and current is not None:
                sub = current.sub.setdefault(title, [])
                continue
            if level >= 4 and sub is not None:
                sub.append(line)
                continue
        if current is not None:
            (sub if sub is not None else current.text).append(line)
    return blocks


def sentences(lines: list[str]) -> list[str]:
    """Prose sentences from markdown lines: headings, tables, quotes, code
    fences and checkbox placeholders dropped."""
    chunks: list[str] = []
    fenced = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not stripped or stripped.startswith(("#", ">", "|", "---", "[ ]")):
            continue
        stripped = re.sub(r"^[-*]\s+", "", stripped)
        stripped = stripped.replace("**", "").replace("`", "")
        chunks.append(stripped)
    text = re.sub(r"\s+", " ", " ".join(chunks)).strip()
    parts = [part.strip() for part in SENTENCE_BREAK.split(text) if part.strip()]
    return [part for part in parts if not (part.endswith(":") and len(part.split()) <= 5)]


def as_prompt(sentence: str) -> str:
    sentence = sentence.strip().rstrip(".")
    if sentence.endswith("?"):
        return sentence
    if sentence and sentence[0].isupper() and not sentence[:2].isupper():
        sentence = sentence[0].lower() + sentence[1:]
    return f"Cover: {sentence}"


def category_key(category: str | None) -> str | None:
    if not category:
        return None
    text = category.lower()
    for name in CATEGORIES:
        if re.search(rf"\b{re.escape(name.lower())}\b", text):
            return name
    return None


def suggests_numeric(category: str | None, key: str | None) -> bool:
    if not category:
        return False
    if key in NUMERIC_CATEGORIES:
        return True
    text = category.lower()
    return any(re.search(rf"\b{re.escape(hint)}", text) for hint in NUMERIC_HINTS)


def category_prompt(category: str, key: str | None) -> str:
    if key in CATEGORY_PROMPTS:
        return f"{key} lens: {CATEGORY_PROMPTS[key]}"
    return f"{category} lens: keep every claim specific to this system's events, values and failure modes."


def first_sentence(lines: list[str]) -> str:
    found = sentences(lines)
    return found[0] if found else "Cover the section as the guidance describes."


def build_prompts(block: GuidanceBlock, category: str | None, key: str | None) -> list[str]:
    """1-3 prompts: guidance first (per sub-heading when the template has them),
    with a category lens taking the last slot when a category was given."""
    prompts: list[str] = []
    if block.sub:
        for name, lines in block.sub.items():
            found = sentences(lines)
            if not found:
                continue
            first = next((item for item in found if item.endswith("?")), found[0])
            prompts.append(f"{name} - {as_prompt(first)}")
            if len(prompts) >= 3:
                break
    if len(prompts) < 3:
        for sentence in sentences(block.text):
            prompts.append(as_prompt(sentence))
            if len(prompts) >= 3:
                break
    if category:
        lens = category_prompt(category, key)
        if len(prompts) >= 3:
            prompts[-1] = lens
        else:
            prompts.append(lens)
    return prompts[:3] or ["Cover the section as the guidance describes."]


def parse_tier_rules(text: str) -> dict[str, TierRule]:
    """The per-tier section lists from the skill's Phase 1 reference."""
    blocks: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        match = TIER_BULLET.match(line)
        if match:
            if current:
                blocks[current] = " ".join(lines)
            current, lines = match.group(1), [match.group(2)]
        elif current and line.strip():
            lines.append(line.strip())
    if current:
        blocks[current] = " ".join(lines)
    if set(blocks) != {"full", "standard", "minimal"}:
        raise OutlineError(f"{TIER_RULES}: cannot find the full/standard/minimal tier rules")

    rules: dict[str, TierRule] = {}
    for tier, block in blocks.items():
        rule = TierRule()
        if tier == "full":
            if "all 8 sections" not in block:
                raise OutlineError(f"{TIER_RULES}: the full tier no longer says 'all 8 sections'")
            rule.required = list(TIER_SECTIONS)
        elif tier == "standard":
            match = re.search(r"([A-Z][A-Za-z/ ]+(?:, [A-Z][A-Za-z/ ]+)+) \(\d+ required\)", block)
            if not match:
                raise OutlineError(f"{TIER_RULES}: cannot read the standard tier's required sections")
            rule.required = [part.strip() for part in match.group(1).split(",")]
            rule.formulas_conditional = "Formulas conditional" in block
            skipped = re.search(r"([A-Z][A-Za-z ]+) and ([A-Z][A-Za-z ]+) skipped", block)
            if skipped:
                rule.skipped = [skipped.group(1).strip(), skipped.group(2).strip()]
        else:
            match = re.search(r"exactly the \d+ standard sections \(([^)]+)\)", block)
            if not match:
                raise OutlineError(f"{TIER_RULES}: cannot read the minimal tier's section list")
            rule.required = [part.strip() for part in match.group(1).split(",")]
            # The conditional Formulas rule does not re-apply at minimal.
            rule.formulas_conditional = False
        unknown = [name for name in rule.required + rule.skipped if name not in TIER_SECTIONS]
        if unknown:
            raise OutlineError(f"{TIER_RULES}: unknown section name(s) in the {tier} rules: {', '.join(unknown)}")
        rules[tier] = rule
    return rules


def classify(
    name: str,
    tier: str,
    key: str | None,
    category: str | None,
    rules: dict[str, TierRule],
) -> tuple[str, str]:
    if name == "Summary":
        return "REQUIRED", "required at every tier (## Summary is not one of the 8)"
    rule = rules[tier]
    if name in rule.required:
        return "REQUIRED", f"one of the {len(rule.required)} sections required at {tier}"
    if name == "Formulas" and tier == "standard" and rule.formulas_conditional:
        if suggests_numeric(category, key):
            return (
                "REQUIRED",
                (
                    "Formulas is conditional at standard and this category suggests numeric rules; "
                    "confirm in Detailed Design (the category is a hint, not the test)"
                ),
            )
        return (
            "CONDITIONAL",
            (
                "required at standard only when the system defines numeric rules (rates, curves, "
                "thresholds, costs, damage, drop weights); optional otherwise"
            ),
        )
    if name in TIER_SECTIONS:
        if tier == "minimal":
            return (
                "ADVISORY",
                (
                    "the GDD is optional at minimal; a voluntary GDD authors the 5 standard "
                    "sections and the conditional Formulas rule does not re-apply"
                ),
            )
        if name in rule.skipped:
            return "ADVISORY", f"skipped at {tier} by design unless workflow_overrides forces it"
        return "ADVISORY", f"not required at {tier}"
    if name == "Visual/Audio Requirements":
        if tier == "minimal":
            return "ADVISORY", "at minimal nothing is forced; both drop to optional"
        if key in VISUAL_AUDIO_REQUIRED:
            return "REQUIRED", f"Visual/Audio is required for {key} systems"
        return "ADVISORY", f"optional for {key or 'this category'}; offer it after the required sections"
    if name == "Game Feel":
        if tier == "minimal":
            return "ADVISORY", "at minimal nothing is forced; both drop to optional"
        if key in GAME_FEEL_REQUIRED:
            return "REQUIRED", f"Game Feel is required for {key} systems"
        return "ADVISORY", f"optional for {key or 'this category'}"
    if name == "Cross-References":
        return "CONDITIONAL", "required whenever Dependencies names another GDD; write 'None' when nothing is referenced"
    if name == "UI Requirements":
        return "ADVISORY", "advisory; coordinate with ux-designer for complex UI"
    if name == "Open Questions":
        return "ADVISORY", "advisory; capture unresolved decisions with owner and deadline"
    return "ADVISORY", "optional template section"


def build(root: Path, system: str, tier: str, category: str | None) -> dict:
    sections = template_sections(read(root / TEMPLATE))
    if not sections:
        raise OutlineError(f"{TEMPLATE}: no sections found")
    blocks = guidance_blocks(read(root / GUIDANCE))
    rules = parse_tier_rules(read(root / TIER_RULES))
    key = category_key(category)

    rows: list[dict] = []
    for name, subheadings in sections:
        block = blocks.get(name)
        if block is None:
            raise OutlineError(f"{GUIDANCE}: no authoring guidance for section '{name}'")
        status, reason = classify(name, tier, key, category, rules)
        rows.append(
            {
                "name": name,
                "status": status,
                "reason": reason,
                "subheadings": subheadings,
                "prompts": build_prompts(block, category, key),
                "acceptance": ACCEPTANCE.get(name, f"Guidance: {first_sentence(block.text)}"),
            }
        )

    note = ""
    if tier == "minimal":
        note = (
            "The GDD is optional at minimal: this outline covers a voluntary GDD, "
            "which authors the 5 standard sections."
        )
    return {
        "system": system,
        "tier": tier,
        "category": category,
        "note": note,
        "sources": {
            "template": TEMPLATE.as_posix(),
            "guidance": GUIDANCE.as_posix(),
            "tier_rules": TIER_RULES.as_posix(),
        },
        "summary": {
            status.lower(): sum(1 for row in rows if row["status"] == status) for status in STATUS_ORDER
        },
        "sections": rows,
    }


def render(data: dict) -> str:
    lines = [
        f"# Section outline: {data['system']}",
        "",
        f"- Tier: {data['tier']}",
        f"- Category: {data['category'] or '(not given)'}",
        f"- Template: {data['sources']['template']}",
        f"- Guidance: {data['sources']['guidance']}",
        f"- Tier rules: {data['sources']['tier_rules']}",
        "",
        "Required {required} · Conditional {conditional} · Advisory {advisory}".format(**data["summary"]),
        "",
    ]
    if data["note"]:
        lines.extend([data["note"], ""])
    for index, section in enumerate(data["sections"], 1):
        lines.append(f"## {index}. {section['name']} - {section['status']}")
        lines.append("")
        lines.append(f"Why: {section['reason']}")
        if section["subheadings"]:
            lines.append("Sub-headings: " + ", ".join(section["subheadings"]))
        lines.append("")
        lines.append("Prompts:")
        lines.extend(f"- {prompt}" for prompt in section["prompts"])
        lines.append("")
        lines.append(f"Acceptance shape: {section['acceptance']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def is_gdd_path(path: Path, root: Path) -> bool:
    if path.suffix.lower() != ".md":
        return False
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path
    parts = relative.parts
    return any(parts[index] == "design" and parts[index + 1] == "gdd" for index in range(len(parts) - 1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the authoring outline for a GDD section walk.")
    parser.add_argument("--system", required=True, help="system name, e.g. combat")
    parser.add_argument("--tier", required=True, choices=("full", "standard", "minimal"))
    parser.add_argument("--category", help="systems-index Category (Core, Gameplay, ...); free text is a hint only")
    parser.add_argument("--root", default=".", help="workspace root (default: .)")
    parser.add_argument("--json", action="store_true", help="emit the outline as JSON")
    parser.add_argument("--out", help="write the outline here (relative paths resolve under --root)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    out = None
    if args.out:
        out = (Path(args.out) if Path(args.out).is_absolute() else root / args.out).resolve()
        if is_gdd_path(out, root):
            print(
                f"section-outline: refusing --out {out}: design/gdd/*.md is the GDD, "
                "and this script only writes the outline",
                file=sys.stderr,
            )
            return 2

    try:
        data = build(root, args.system, args.tier, args.category)
    except OutlineError as error:
        print(f"section-outline: {error}", file=sys.stderr)
        return 2

    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n" if args.json else render(data)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"section-outline: wrote {out}", file=sys.stderr)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
