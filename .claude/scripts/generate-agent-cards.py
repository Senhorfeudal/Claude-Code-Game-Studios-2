#!/usr/bin/env python3
"""Generate agent cards from the 91 agent definitions.

Each card is a one-page summary of an agent: name, domain, tools, what it owns,
what it delegates, escalation path and the question-delivery rule. Cards live in
.claude/agent-cards/<name>.md and an index is written at
.claude/agent-cards/AGENT-CARDS.md.

Run: python3 .claude/scripts/generate-agent-cards.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / ".claude" / "agents"
OUT = ROOT / ".claude" / "agent-cards"

FRONT = re.compile(r"^---\n(.*?)\n---\n", re.S)
META = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$", re.M)

# Any heading whose title contains one of these is treated as domain content.
DOMAIN_KEYWORDS = (
    "domain", "responsib", "core responsib", "you are the", "owns",
    "mission", "purpose", "role", "what it does", "overview",
    "what this agent", "agent role", "agent owns",
)

# Any heading whose title contains one of these is treated as delegation content.
DELEGATE_KEYWORDS = (
    "delegat", "escalat", "coordination", "escalation", "hands off",
    "works with", "consults",
)

# Canonical clause headings (any level) that are never domain content.
CANONICAL_HEADINGS = (
    "language matching", "question delivery", "error-prevention rules",
    "collaboration protocol", "runtime tool mapping",
)


def parse_agent(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    m = FRONT.match(text)
    if m:
        for line in m.group(1).splitlines():
            mm = META.match(line.strip())
            if mm:
                meta[mm.group(1)] = mm.group(2).strip().strip('"')
    body = text[m.end():] if m else text
    return {"id": path.stem, "path": path, "meta": meta, "body": body}


def split_sections(body: str) -> list[tuple[str, str]]:
    """Split body into (heading, content) pairs for every heading (any # level).

    Returns a list where each item is (heading_text_or_None, content_lines).
    The first item has heading=None and holds text before the first heading.
    """
    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_lines: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            if current_heading is not None or current_lines:
                sections.append((current_heading, current_lines))
            current_heading = m.group(2).strip()
            current_lines = []
        else:
            current_lines.append(line)
    if current_heading is not None or current_lines:
        sections.append((current_heading, current_lines))
    return sections


def first_domain_section(sections: list[tuple[str | None, list[str]]]) -> str:
    """Return content of the first section whose heading matches a domain keyword."""
    for heading, lines in sections:
        if heading and any(kw in heading.lower() for kw in DOMAIN_KEYWORDS):
            text = " ".join(line.strip() for line in lines if line.strip())
            return text[:160]
    return ""


def first_delegate_section(sections: list[tuple[str | None, list[str]]]) -> str:
    """Return content of the first section whose heading matches a delegate keyword."""
    for heading, lines in sections:
        if heading and any(kw in heading.lower() for kw in DELEGATE_KEYWORDS):
            text = " ".join(line.strip() for line in lines if line.strip())
            return text[:160]
    return ""


def fallback_domain(sections: list[tuple[str | None, list[str]]], body: str) -> str:
    """First substantive paragraph from sections before any domain heading,
    skipping canonical clause sections entirely. As last resort, look for a
    "You are the …" sentence anywhere in the body."""
    for heading, lines in sections:
        if heading is None:
            # Text before the first heading — skip canonical clauses.
            text_lines = []
            skip = False
            for line in lines:
                ls = line.strip()
                if not ls:
                    continue
                if any(ls.lower().startswith(c) for c in CANONICAL_HEADINGS):
                    skip = True
                    continue
                if skip and ls.startswith("#"):
                    skip = False
                if skip:
                    continue
                text_lines.append(ls)
            if text_lines:
                return " ".join(text_lines)[:160]
        elif heading:
            # A named section that is not a domain heading — stop here.
            break
    # Last resort: find a "You are the …" sentence anywhere in the body.
    m = re.search(r"You are (?:the|a) ([^\.\n]+)", body)
    if m:
        return f"You are the {m.group(1).strip()}"[:160]
    return ""


def render_card(agent: dict[str, str]) -> str:
    meta = agent["meta"]
    body = agent["body"]
    aid = agent["id"]

    description = meta.get("description", f"Studio agent: {aid}")
    tools = meta.get("tools", "")
    model = meta.get("model", "inherit")
    max_turns = meta.get("maxTurns", "20")

    sections = split_sections(body)
    domain = first_domain_section(sections) or fallback_domain(sections, body)
    delegates = first_delegate_section(sections)
    question_rule = any(
        h and "question delivery" in h.lower() for h, _ in sections
    )

    lines: list[str] = []
    lines.append(f"# Agent card — {aid}")
    lines.append("")
    lines.append(f"**Description:** {description}")
    lines.append(f"**Domain:** {domain or '—'}")
    lines.append(f"**Tools:** {tools or '—'}")
    lines.append(f"**Model tier:** {model}  (maxTurns: {max_turns})")
    lines.append("")
    if delegates:
        lines.append("**Delegates / escalates:**")
        lines.append(f"  {delegates}")
        lines.append("")
    lines.append("**Question delivery:**")
    lines.append(f"  {'Card-first — oc-ui_show (canonical clause present)' if question_rule else '—'}")
    lines.append("")
    lines.append("**Read-only boundary:**")
    lines.append("  No Write / Edit / question tool unless declared above.")
    lines.append("")
    lines.append("**Card:** agent card — read-only summary. Full rules at "
                 f".claude/agents/{aid}.md")
    return "\n".join(lines) + "\n"


def render_index(cards: list[dict[str, str]]) -> str:
    lines: list[str] = []
    lines.append("# Agent cards")
    lines.append("")
    lines.append("One-page summary cards for every studio agent. Full rules live at "
                 "`.claude/agents/<name>.md`; this index is generated by "
                 "`.claude/scripts/generate-agent-cards.py` and stays in sync with the agents.")
    lines.append("")
    lines.append(f"**Total agents:** {len(cards)}")
    lines.append("")
    lines.append("| Agent | Domain | Tools |")
    lines.append("|-------|--------|-------|")
    for card in sorted(cards, key=lambda c: c["id"]):
        sections = split_sections(card["body"])
        domain = first_domain_section(sections) or fallback_domain(sections, card["body"])
        if len(domain) > 40:
            domain = domain[:37] + "..."
        lines.append(f"| `{card['id']}` | {domain} | {card['meta'].get('tools', '—')} |")
    lines.append("")
    lines.append("**How to use:** read a card for a one-line summary, then open the full "
                 "agent file for the complete contract.")
    return "\n".join(lines) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    agents = [parse_agent(p) for p in sorted(AGENTS.glob("*.md"))]
    for agent in agents:
        card = render_card(agent)
        (OUT / f"{agent['id']}.md").write_text(card, encoding="utf-8")
    (OUT / "AGENT-CARDS.md").write_text(render_index(agents), encoding="utf-8")
    print(f"generated {len(agents)} agent cards into {OUT}")


if __name__ == "__main__":
    main()
