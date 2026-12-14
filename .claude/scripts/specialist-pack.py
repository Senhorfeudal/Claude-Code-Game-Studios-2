#!/usr/bin/env python3
"""Generate the adversarial specialist pack for /design-review Phase 3b.

The pack is deterministic: the GDD's section headings and the domain-signal
table in the design-review skill decide which specialists review it, which
sections each one challenges, and the adversarial questions each brief carries.
The script only reads the GDD and writes the pack (stdout or --out): it never
spawns an agent and never edits the GDD.

Usage:
    python3 .claude/scripts/specialist-pack.py --gdd design/gdd/combat.md
    python3 .claude/scripts/specialist-pack.py --gdd design/gdd/combat.md --mode lean
    python3 .claude/scripts/specialist-pack.py --gdd design/gdd/combat.md --json --out /tmp/opencode/specialist-pack.json

Exit codes: 0 pack written, 1 unreadable GDD or refusing to overwrite it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SKILL_PATH = Path(".claude/skills/design-review/SKILL.md")
ENGINE_AGENTS = {
    "godot": "godot-specialist",
    "unity": "unity-specialist",
    "unreal": "unreal-specialist",
}
STOP_SIGNAL_WORDS = {
    "and",
    "any",
    "contains",
    "etc",
    "gdd",
    "if",
    "or",
    "player",
    "system",
    "the",
}
PRESENTATION_SIGNALS = ("ui,", "audio", "dialogue", "performance")
TECHNICAL_SIGNALS = ("acceptance criteria", "engine-specific")
AGENT_ORDER = (
    "game-designer",
    "systems-designer",
    "economy-designer",
    "ai-programmer",
    "level-designer",
    "ux-designer",
    "ui-programmer",
    "narrative-director",
    "gameplay-programmer",
    "network-programmer",
    "audio-director",
    "performance-analyst",
    "qa-lead",
    "lead-programmer",
    "godot-specialist",
    "unity-specialist",
    "unreal-specialist",
)
SECTION_PATTERNS = {
    "game-designer": ("player fantasy", "overview", "summary", "detailed design", "detailed rules"),
    "systems-designer": (
        "formulas",
        "detailed design",
        "detailed rules",
        "states and transitions",
        "edge cases",
        "tuning knobs",
    ),
    "economy-designer": ("formulas", "detailed design", "detailed rules", "tuning knobs"),
    "ai-programmer": ("detailed design", "detailed rules", "states and transitions", "edge cases"),
    "level-designer": ("detailed design", "detailed rules", "dependencies"),
    "ux-designer": ("player fantasy", "ui requirements", "visual/audio requirements", "detailed design"),
    "ui-programmer": (
        "ui requirements",
        "detailed design",
        "detailed rules",
        "states and transitions",
        "edge cases",
        "acceptance criteria",
    ),
    "narrative-director": ("overview", "summary", "player fantasy", "dependencies"),
    "gameplay-programmer": (
        "detailed design",
        "detailed rules",
        "game feel",
        "edge cases",
        "tuning knobs",
    ),
    "network-programmer": ("detailed design", "detailed rules", "edge cases"),
    "audio-director": ("visual/audio requirements", "game feel", "detailed design"),
    "performance-analyst": ("detailed design", "detailed rules", "tuning knobs"),
    "qa-lead": ("acceptance criteria", "edge cases", "formulas"),
    "lead-programmer": ("detailed design", "detailed rules", "dependencies", "edge cases"),
}
VAGUE_AC_WORDS = (
    "feels",
    "feel",
    "works correctly",
    "performs well",
    "balanced",
    "fun",
    "smooth",
    "intuitive",
    "responsive",
    "properly",
    "appropriate",
    "reasonable",
    "fast enough",
    "good",
)
GENERIC_QUESTIONS = (
    "Which rule is ambiguous enough that two programmers would implement it differently?",
    "Which value appears twice in the document and can drift out of sync?",
    "What is the failure mode the document does not mention?",
)
CHECKLIST = (
    "Completeness: every section REQUIRED at this project's workflow tier is present (Overview, Detailed Rules/Detailed Design, Formulas when the system defines numeric rules, Edge Cases, Dependencies, Acceptance Criteria).",
    "Internal consistency: formulas match the described behaviour; edge cases do not contradict the main rules; dependencies are bidirectional.",
    "Implementability: rules are precise enough to implement without guessing; no hand-wave sections; performance implications considered.",
    'Acceptance criteria: each one is independently testable (flag "feels balanced", "works correctly", "performs well").',
    "Cross-system consistency: no conflict with existing mechanics, no unintended interactions, consistent with tone and pillars.",
    "Registry values: every value restated in tables, catalogue entries and variant notes matches the registry.",
)
SHARED_BRIEF = (
    "> Here is the GDD for the system under review and the main review's structural findings so far.\n"
    "> Your job is NOT to validate this design - your job is to find problems. Challenge the\n"
    "> design choices from your domain expertise. What is wrong, underspecified, likely to cause\n"
    "> problems, or missing entirely? Be specific and critical. Disagreement with the main review\n"
    "> is welcome. Read the GDD by section: find the headings (pattern `^#`) and read those ranges."
)

# Fallback copy of the Phase 3b domain table, used when the skill file is not
# under --root (for example when the script runs against a scratch project).
EMBEDDED_SIGNALS = (
    ("Costs, prices, drops, rewards, economy", ("economy-designer",)),
    ("Combat stats, damage, health, DPS", ("game-designer", "systems-designer")),
    ("AI behaviour, pathfinding, targeting", ("ai-programmer",)),
    ("Level layout, spawning, wave structure", ("level-designer",)),
    ("Player progression, XP, unlocks", ("economy-designer", "game-designer")),
    ("UI, HUD, menus, player-facing displays", ("ux-designer", "ui-programmer")),
    ("Dialogue, quests, story, lore", ("narrative-director",)),
    ("Animation, feel, timing, juice", ("gameplay-programmer",)),
    ("Multiplayer, sync, replication", ("network-programmer",)),
    ("Audio cues, music triggers", ("audio-director",)),
    ("Performance, draw calls, memory", ("performance-analyst",)),
    ("Engine-specific patterns or APIs", ("<engine>",)),
    ("Acceptance criteria, test coverage", ("qa-lead",)),
    ("Data schema, resource structure", ("systems-designer",)),
    ("Any gameplay system", ("game-designer",)),
)


@dataclass
class Section:
    heading: str
    level: int
    start: int
    end: int
    body: list[str] = field(default_factory=list)


@dataclass
class Match:
    agent: str
    signals: list[str] = field(default_factory=list)
    baseline: bool = False


@dataclass
class Context:
    sections: list[Section]
    engine: str
    formulas: list[str] = field(default_factory=list)
    vague_acs: list[str] = field(default_factory=list)
    knobs: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)


def normalize(heading: str) -> str:
    """Lowercase a heading and strip its numbering and trailing qualifier."""
    text = heading.strip()
    text = re.sub(r"^(?:section\s+)?[A-Za-z0-9][.)]\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^section\s+[A-Za-z0-9]+\s*[:.-]?\s*", "", text, flags=re.IGNORECASE)
    text = text.split(":", 1)[0]
    return re.sub(r"\s+", " ", text).strip().lower()


def parse_sections(text: str) -> list[Section]:
    """Split a GDD into heading sections, ignoring headings inside code fences."""
    lines = text.splitlines()
    headings: list[tuple[int, int, str]] = []
    fence = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        marker = re.match(r"^(```|~~~)", stripped)
        if marker:
            token = marker.group(1)
            if not fence:
                fence = token
            elif stripped.startswith(fence):
                fence = ""
            continue
        if fence:
            continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))
    sections: list[Section] = []
    for position, (index, level, heading) in enumerate(headings):
        end = len(lines)
        for next_index, next_level, _ in headings[position + 1:]:
            if next_level <= level:
                end = next_index
                break
        sections.append(Section(heading, level, index + 1, end, lines[index + 1:end]))
    return sections


def has_section(sections: list[Section], name: str) -> bool:
    return any(
        normalize(section.heading) == name or normalize(section.heading).startswith(name)
        for section in sections
    )


def matching_body(sections: list[Section], name: str) -> list[str]:
    for section in sections:
        normalized = normalize(section.heading)
        if normalized == name or normalized.startswith(name):
            return section.body
    return []


def bullets(lines: list[str]) -> list[str]:
    found = []
    for line in lines:
        match = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.+)$", line)
        if match:
            found.append(re.sub(r"\s+", " ", match.group(1)).strip())
    return found


def clean_line(line: str) -> str:
    text = line.strip()
    text = re.sub(r"^[-*]\s+", "", text)
    text = text.strip("`").strip()
    return re.sub(r"\s+", " ", text)


def formula_lines(sections: list[Section]) -> list[str]:
    body = matching_body(sections, "formulas")
    candidates = [clean_line(line) for line in body if "=" in line and not line.strip().startswith("#")]
    if not candidates:
        candidates = [
            clean_line(line)
            for line in body
            if re.search(r"\d", line) and re.search(r"[*/+^-]", line) and not line.strip().startswith("#")
        ]
    return [line for line in dict.fromkeys(candidates) if line][:3]


def is_vague(ac: str) -> bool:
    lowered = ac.lower()
    return any(word in lowered for word in VAGUE_AC_WORDS)


def build_context(sections: list[Section], engine: str) -> Context:
    acs = bullets(matching_body(sections, "acceptance criteria"))
    knobs = [line for line in bullets(matching_body(sections, "tuning knobs")) if re.search(r"\d", line)]
    if not knobs:
        knobs = bullets(matching_body(sections, "tuning knobs"))
    return Context(
        sections=sections,
        engine=engine,
        formulas=formula_lines(sections),
        vague_acs=[ac for ac in acs if is_vague(ac)],
        knobs=knobs,
        states=bullets(matching_body(sections, "states and transitions")),
        dependencies=bullets(matching_body(sections, "dependencies")),
    )


def parse_signal_table(text: str) -> list[tuple[str, list[str]]]:
    """Read the Phase 3b domain table as (signal, agents) rows."""
    rows: list[tuple[str, list[str]]] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"^###\s+Step 1\b", line):
            inside = True
            continue
        if inside and re.match(r"^###\s+Step 2\b", line):
            break
        if not inside or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        signal = cells[0]
        if set(signal) <= set("-: ") or signal.lower().startswith("if the gdd"):
            continue
        if "<engine>-specialist" in cells[1]:
            agents = ["<engine>"]
        else:
            agents = list(
                dict.fromkeys(
                    re.findall(r"`?([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`?", cells[1])
                )
            )
        if agents:
            rows.append((signal, agents))
    return rows


def signal_rows(root: Path) -> list[tuple[str, list[str]]]:
    path = root / SKILL_PATH
    if path.is_file():
        rows = parse_signal_table(path.read_text(encoding="utf-8", errors="replace"))
        if rows:
            return rows
    return [(signal, list(agents)) for signal, agents in EMBEDDED_SIGNALS]


def signal_keywords(signal: str) -> list[str]:
    if signal.lower().startswith("any gameplay"):
        return ["gameplay"]
    keywords = []
    for word in re.findall(r"[a-z0-9]+", signal.lower()):
        if word in STOP_SIGNAL_WORDS or len(word) < 2:
            continue
        keywords.append(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return sorted(set(keywords))


def word_matches(keyword: str, lowered: str) -> bool:
    return re.search(rf"\b{re.escape(keyword)}s?\b", lowered) is not None


def signal_kind(signal: str) -> str:
    lowered = signal.lower()
    if lowered.startswith(PRESENTATION_SIGNALS):
        return "presentation"
    if lowered.startswith(TECHNICAL_SIGNALS):
        return "technical"
    return "gameplay"


def engine_name(root: Path) -> str:
    project = root / "project.yaml"
    if project.is_file():
        text = project.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^\s*engine:\s*([A-Za-z0-9_-]+)\s*$", text, re.MULTILINE)
        if match:
            return match.group(1).lower()
        block = re.search(r"^\s*engine:\s*$\n((?:[ \t]+.*\n?)+)", text, re.MULTILINE)
        if block:
            name = re.search(r"^\s*name:\s*([A-Za-z0-9_-]+)\s*$", block.group(1), re.MULTILINE)
            if name:
                return name.group(1).lower()
    preferences = root / ".claude/docs/technical-preferences.md"
    if preferences.is_file():
        text = preferences.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"\*\*Engine\*\*:\s*([A-Za-z0-9 _-]+)", text)
        if match and "TO BE CONFIGURED" not in match.group(1).upper():
            value = match.group(1).lower()
            for engine in ("godot", "unity", "unreal", "web"):
                if engine in value:
                    return engine
    return "web"


def engine_agent(engine: str) -> str:
    return ENGINE_AGENTS.get(engine, "lead-programmer")


def agent_rank(agent: str) -> tuple[int, str]:
    if agent in AGENT_ORDER:
        return (AGENT_ORDER.index(agent), "")
    return (len(AGENT_ORDER), agent)


def match_specialists(
    text: str,
    sections: list[Section],
    rows: list[tuple[str, list[str]]],
    engine: str,
) -> list[Match]:
    lowered = text.lower()
    matches: dict[str, Match] = {}
    gameplay_facing = has_section(sections, "formulas") or has_section(sections, "player fantasy")
    for signal, agents in rows:
        keywords = signal_keywords(signal)
        if not keywords or not any(word_matches(keyword, lowered) for keyword in keywords):
            continue
        if signal_kind(signal) == "gameplay":
            gameplay_facing = True
        for agent in agents:
            resolved = engine_agent(engine) if agent == "<engine>" else agent
            entry = matches.setdefault(resolved, Match(resolved))
            if signal not in entry.signals:
                entry.signals.append(signal)
    if gameplay_facing:
        for agent in ("game-designer", "systems-designer"):
            entry = matches.setdefault(agent, Match(agent))
            if not entry.signals:
                entry.signals.append("baseline: gameplay-facing GDD")
                entry.baseline = True
    return sorted(matches.values(), key=lambda match: agent_rank(match.agent))


def patterns_for(agent: str) -> tuple[str, ...]:
    return SECTION_PATTERNS.get(agent, SECTION_PATTERNS["lead-programmer"])


def challenge_sections(sections: list[Section], agent: str) -> list[Section]:
    patterns = patterns_for(agent)
    return [
        section
        for section in sections
        if any(normalize(section.heading).startswith(pattern) for pattern in patterns)
    ]


def section_heading(context: Context, name: str) -> str:
    for section in context.sections:
        if normalize(section.heading).startswith(name):
            return section.heading
    return ""


def q_game_designer(context: Context) -> list[str]:
    fantasy = section_heading(context, "player fantasy") or "the Overview"
    return [
        f"Anchor on **{fantasy}**: does every rule deliver that feeling, or does one serve implementability while undermining it?",
        "Which moment-to-moment choice does the player make, and what meaningful trade-off does it force?",
        "What dominant strategy appears when a player optimises the numbers? Name it and the rule that enables it.",
        "Which rule is interesting to read but boring to repeat on the tenth encounter?",
        "Does the design reward mastery, or does it only gate progress behind bigger numbers?",
    ]


def q_systems_designer(context: Context) -> list[str]:
    questions = [
        f"Boundary values for `{formula}`: plug in 0, the minimum, the maximum, a negative input and 10x the cap. Does any output go negative, divide by zero, overflow or become nonsensical?"
        for formula in context.formulas
    ]
    questions += [
        "Which formulas share an input? Move that input to its extreme and check every dependent formula for a compounding blow-up.",
        "Are units, rounding and order of operations stated for every formula? Where two orderings differ, name the expected one.",
        "Which state transition can loop forever, deadlock or skip a state?",
        "What is the maximum entity/item count, and which rule degrades there?",
    ]
    return questions


def q_economy_designer(context: Context) -> list[str]:
    knobs = f" Tuning knobs present: {'; '.join(context.knobs[:3])}." if context.knobs else ""
    return [
        "List every source and every sink. Which sink can be skipped, and what does the economy look like when it is?",
        "What is the infinite loop: which action converts time into currency faster than any sink drains it?",
        "Which price, drop rate or reward is a round number that was never derived? Derive it from a target progression time.",
        f"What happens at zero currency, at the cap, and after an hour of hoarding?{knobs}",
        "Which reward is mandatory for progression but random? What is the worst-case time to obtain it?",
    ]


def q_ai_programmer(context: Context) -> list[str]:
    return [
        "What does the AI do when the target is dead, unreachable or behind a wall?",
        "What is the worst-case pathfinding cost with the maximum number of agents, and does it fit the frame budget?",
        "Which state can the AI get stuck in, and what observable condition breaks the tie?",
        "How does targeting resolve ties, and is the tie-break deterministic and testable?",
        "What happens when line of sight is lost mid-action?",
    ]


def q_level_designer(context: Context) -> list[str]:
    dependencies = (
        f" Declared dependencies: {'; '.join(context.dependencies[:3])}." if context.dependencies else ""
    )
    return [
        "Where does the player spawn relative to the first threat, and is that distance derived or guessed?",
        "Which encounter has no fail state, and which one is unwinnable?",
        f"How does the layout teach the mechanic before it tests it?{dependencies}",
        "What is the traversal time between beats, and does pacing survive backtracking?",
        "Which spawn point can place an entity outside the navmesh or inside geometry?",
    ]


def q_ux_designer(context: Context) -> list[str]:
    return [
        "Walk every screen state (default, hover, focus, pressed, disabled, error, empty, loading). Which one is missing?",
        "Which element is the only path to a critical action, and what happens when it is off-screen or scrolled away?",
        "How does a keyboard/controller-only player reach and dismiss every control?",
        "What does the screen show with zero items, 999 items, or no permission?",
        "Which action has confirming feedback, and which one has none?",
    ]


def q_ui_programmer(context: Context) -> list[str]:
    states = "; ".join(context.states[:4]) if context.states else "none listed"
    return [
        f"States in the document: {states}. Which state (empty, loading, error, disabled, overflowing text) is missing?",
        "What is the focus order, and where does focus go when the focused element disappears?",
        "Which labels are hardcoded strings, and which layout breaks when a translation doubles their length?",
        "How many elements update per frame, and which are polled instead of event-driven?",
        "Which accessibility path is promised (contrast, scalable text, screen reader, reduced motion), and which is unimplementable as written?",
    ]


def q_narrative_director(context: Context) -> list[str]:
    return [
        "Which line of lore contradicts an established fact in design/narrative/ or the game concept?",
        "Which dialogue or quest branch assumes the player did something they can skip?",
        "Whose voice is this, and would that character say these exact words?",
        "What happens narratively when the player fails or refuses?",
        "Which named entity is introduced without a registry entry or cross-reference?",
    ]


def q_gameplay_programmer(context: Context) -> list[str]:
    return [
        "Which timing window is described as 'fast' or 'snappy' without milliseconds? Put a number on it.",
        "What cancels what? List every action and its interrupt rules.",
        "Which feel parameter (hitstop, shake, easing) is missing from the Game Feel section?",
        "What is the frame-by-frame order of resolution when two actions land on the same tick?",
        "Which edge case changes the animation state but not the logical state, or the reverse?",
    ]


def q_network_programmer(context: Context) -> list[str]:
    return [
        "Which state is authoritative: client, server or both? Where do they disagree?",
        "What happens on packet loss, reordering or a 200 ms round trip?",
        "Which value is predicted locally and corrected later, and how visible is the correction?",
        "Which action can be double-submitted, and what is its idempotency key?",
        "Which player can see hidden state through replication?",
    ]


def q_audio_director(context: Context) -> list[str]:
    return [
        "Which action has no audio cue, and which cue has no cooldown or priority rule?",
        "What ducks what, and what is the mix priority when ten sounds fire at once?",
        "Which sound is the only feedback for a state change, and what happens with audio disabled?",
        "Which cue loops, and what stops it on state change or scene unload?",
        "Does the voice/memory budget survive the worst-case scene?",
    ]


def q_performance_analyst(context: Context) -> list[str]:
    return [
        "What is the per-frame cost budget for this system, and which rule can exceed it?",
        "Which allocation happens per entity per frame, and can it be pooled?",
        "What is the worst-case entity count, and what is the cost at that count?",
        "Which algorithm is O(n^2) at the stated maximum?",
        "What degrades first on the minimum target device?",
    ]


def q_qa_lead(context: Context) -> list[str]:
    questions = [
        f'This acceptance criterion is not independently testable: "{ac}". What observable, measurable outcome replaces it?'
        for ac in context.vague_acs[:3]
    ]
    questions += [
        "Which acceptance criterion needs a fixture or state that is not described? Name the fixture.",
        "Which edge case or formula boundary has no acceptance criterion?",
        "Can every criterion be automated, and which one needs a human judgment call?",
    ]
    return questions


def q_engine_specialist(context: Context) -> list[str]:
    return [
        f"Which {context.engine} API or pattern is assumed but not pinned to a version? Name the version-dependent call and its replacement.",
        "Which rule needs a new ADR because it changes architecture, data flow or a public API?",
        "Which declared dependency does not exist yet, and what is the fallback?",
        "Which implementation detail is hand-waved ('handle appropriately') and will be guessed by the programmer?",
        "What is the smallest testable seam for this system, and which rule crosses it?",
    ]


BUILDERS = {
    "game-designer": q_game_designer,
    "systems-designer": q_systems_designer,
    "economy-designer": q_economy_designer,
    "ai-programmer": q_ai_programmer,
    "level-designer": q_level_designer,
    "ux-designer": q_ux_designer,
    "ui-programmer": q_ui_programmer,
    "narrative-director": q_narrative_director,
    "gameplay-programmer": q_gameplay_programmer,
    "network-programmer": q_network_programmer,
    "audio-director": q_audio_director,
    "performance-analyst": q_performance_analyst,
    "qa-lead": q_qa_lead,
}


def questions_for(agent: str, context: Context) -> list[str]:
    builder = BUILDERS.get(agent, q_engine_specialist)
    questions = [question for question in builder(context) if question]
    for filler in GENERIC_QUESTIONS:
        if len(questions) >= 3:
            break
        questions.append(filler)
    return questions[:5]


def synthesis_prompt(pack: dict) -> str:
    agents = ", ".join(specialist["agent"] for specialist in pack["specialists"])
    if agents:
        opening = f"You are the senior reviewer. Read the GDD and every specialist brief above ({agents})."
    else:
        opening = (
            "You are the senior reviewer. No domain signal fired: read the GDD, run the "
            "main-review checklist, and decide whether a specialist is genuinely relevant."
        )
    return (
        f"{opening} Synthesise their findings: what are the most important issues? Do you agree "
        "with the specialists? Where they disagree with each other, present both sides instead "
        "of silently resolving them. Return an overall verdict on this design in the design-review "
        "vocabulary: APPROVED, NEEDS REVISION or MAJOR REVISION NEEDED (never a director-gate word "
        "such as READY or REJECT)."
    )


def build_pack(gdd: Path, root: Path, mode: str) -> dict:
    text = gdd.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(text)
    title = next((section.heading for section in sections if section.level == 1), gdd.stem)
    pack = {
        "gdd": str(gdd),
        "mode": mode,
        "title": title,
        "skipped": mode != "full",
        "sections": [
            {"heading": section.heading, "level": section.level, "start": section.start, "end": section.end}
            for section in sections
        ],
        "specialists": [],
    }
    if pack["skipped"]:
        pack["message"] = f"specialists skipped at {mode}"
        pack["checklist"] = list(CHECKLIST)
        return pack
    engine = engine_name(root)
    context = build_context(sections, engine)
    matches = match_specialists(text, sections, signal_rows(root), engine)
    pack["specialists"] = [
        {
            "agent": match.agent,
            "signals": match.signals,
            "baseline": match.baseline,
            "sections": [
                {"heading": section.heading, "start": section.start, "end": section.end}
                for section in challenge_sections(sections, match.agent)
            ],
            "questions": questions_for(match.agent, context),
        }
        for match in matches
    ]
    pack["synthesis"] = synthesis_prompt(pack)
    return pack


def render_markdown(pack: dict) -> str:
    lines = [
        f"# Adversarial specialist pack: {pack['title']}",
        "",
        f"- GDD: `{pack['gdd']}`",
        f"- Mode: `{pack['mode']}`",
    ]
    if pack["sections"]:
        names = ", ".join(section["heading"] for section in pack["sections"])
        lines.append(f"- Sections found ({len(pack['sections'])}): {names}")
    lines.append("")
    if pack["skipped"]:
        lines += [pack["message"], "", "## Main-review checklist", ""]
        lines += [f"- [ ] {item}" for item in pack["checklist"]]
        return "\n".join(lines) + "\n"
    lines += ["## Specialists", ""]
    for specialist in pack["specialists"]:
        lines.append(f"- **{specialist['agent']}** - signal: {'; '.join(specialist['signals'])}")
    lines += ["", "## Briefs", "", SHARED_BRIEF, ""]
    for specialist in pack["specialists"]:
        lines += [f"### {specialist['agent']}", ""]
        if specialist["sections"]:
            challenge = ", ".join(
                f"**{section['heading']}** (lines {section['start']}-{section['end']})"
                for section in specialist["sections"]
            )
        else:
            challenge = "the whole document (no dedicated section matched)"
        lines += [f"Challenge: {challenge}", ""]
        for index, question in enumerate(specialist["questions"], 1):
            lines.append(f"{index}. {question}")
        lines.append("")
    lines += ["## `creative-director` synthesis prompt", "", pack["synthesis"], ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate the adversarial specialist pack for /design-review Phase 3b."
    )
    parser.add_argument("--gdd", required=True, help="GDD file to review")
    parser.add_argument("--root", default=".", help="project root holding the skill and project.yaml")
    parser.add_argument("--mode", default="full", choices=("full", "lean", "solo"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the pack to this file instead of stdout")
    args = parser.parse_args(argv)

    gdd = Path(args.gdd).resolve()
    if not gdd.is_file():
        raise SystemExit(f"specialist-pack: no such GDD: {gdd}")
    root = Path(args.root).resolve()

    out = Path(args.out).resolve() if args.out else None
    if out is not None and out == gdd:
        raise SystemExit("specialist-pack: refusing to overwrite the GDD with the pack")

    pack = build_pack(gdd, root, args.mode)
    rendered = json.dumps(pack, indent=2) + "\n" if args.json else render_markdown(pack)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
