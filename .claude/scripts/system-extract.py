#!/usr/bin/env python3
"""Extract candidate systems from the concept or brief for /map-systems Phase 2.

Phase 2 of /map-systems enumerates the systems a game needs. Done from memory it
drifts: a feature listed in the brief never becomes a row, a mechanic word
repeated across sections stays implicit, a system already in the index is
proposed twice. This script reads the written documents once and prints a
deterministic candidate table:

    Candidate | Source (file:line, quoted) | Layer hint | Rationale | State

Source document: design/gdd/game-concept.md when it exists, otherwise
design/game-brief.md (the `minimal` workflow uses the brief). From it the
script reads:
  - the Features list (brief), the "Your systems" lines (brief), or the MVP
    "Required for MVP" list and Core Mechanics (concept): one candidate per
    entry, named from the item and quoting its source line;
  - the Core Loop (every tier), Hooks, First minute, Challenge and Goal & fail
    state (brief), or Core Loop, Core Mechanics and Technical Considerations
    (concept): a noun or verb repeated across these mechanic sentences
    (count >= 2) becomes a candidate. A word already inside a feature
    candidate is not proposed again.

When design/gdd/systems-index.md exists, a candidate matching a system there is
marked `existing` and appears once. The script never writes the systems index:
the model curates the table with the user in Phase 2.

Layer hint: one of Foundation / Core / Feature / Presentation / Polish,
derived from the systems-index template's category guidance (Core, Gameplay,
Progression, Economy, Persistence, UI, Audio, Narrative, Meta) mapped to the
Phase 3 layers, with keyword matching per category. It is a hint, not a
decision.

Usage:
    python3 .claude/scripts/system-extract.py --root .
    python3 .claude/scripts/system-extract.py --root . --json
    python3 .claude/scripts/system-extract.py --root . --out /tmp/opencode/system-candidates.md

--out writes a copy of the rendered output; the output is always printed too.
The markdown table truncates a quoted source line at 120 characters; --json
keeps the full line.

Exit codes: 0 done, 1 the --out file cannot be written, 2 no concept or brief
found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CONCEPT = "design/gdd/game-concept.md"
BRIEF = "design/game-brief.md"
INDEX = "design/gdd/systems-index.md"

HEADING = re.compile(r"^(#+)\s+(.*)$")
ENTRY = re.compile(r"^\s*(?:(\d+)[.)]|[-*+])\s+(.*)$")
CHECKBOX = re.compile(r"^\s*[-*+]\s+\[([ xX-])\]\s*(.*)$")
LABEL = re.compile(r"^\*\*([^*]+?)\*\*\s*:?\s*(.*)$")
WORD = re.compile(r"[^\W\d_]+")
TABLE_SEPARATOR = re.compile(r":?-{2,}:?")

# Function words, generic document words and game-agnostic filler, English and
# Portuguese. A word here never becomes a repeated-mechanic candidate.
STOPWORDS = frozenset(
    """
    a about after again against all also an and any are around as at be been
    before being both but by can could did do does doing down during each even
    every few first for from further get gets had has have having he her here
    him his how if in into is it its just keep keeps know last less like made
    make makes many may me might more most much must need needs new next no not
    now of off on once one only or other our out over own same second see seem
    seems she should so some start starts still such than that the their them
    then there these they thing things third this those through time to too
    two under up us use used using very want wants was way we well were what
    when where which while who why will with would you your

    game games gameplay level levels line lines section sections doc docs
    concept brief design idea mechanic mechanics player players system systems
    feature features play played playing run runs end ends feel feels seen
    guessed provisional inferred maybe roughly zero per via vs etc eg ie lot
    lots bit quite rather really since though although unless within without
    toward towards across along behind below beside beyond near onto upon
    whether either neither nor yet none low medium high minimal moderate heavy
    custom simple complex

    a à às ao aos as o os um uma uns umas e ou que com sem por para em no na
    nos nas do da dos das de se é são ser estar está estão foi há mais menos
    como quando onde também já não sim mas seu sua ele ela isso isto esse essa
    este esta jogo jogos jogador jogadores mecânica mecânicas sistema sistemas
    nível níveis linha linhas seção seções ideia coisa coisas forma vezes
    primeiro segunda segundo novo nova sobre depois antes ainda mesmo todo
    toda todos todas cada pode podem deve devem quer precisa fica ficar fazer
    feito usa usar ver visto chega chegar fora dentro zero custa custar clique
    segundos volta lado costas paga pagar perde perder restar morrer morte vem
    vir anda andar entra entrar aparece aparecer aproxima aproximar dispara
    disparar toca tocar reposicionar momento então porém contudo assim talvez
    cerca quase bastante demais próprio própria outra outro outros outras
    direção
    """.split()
)

# Category guidance from .claude/docs/templates/systems-index.md, with the
# English and Portuguese words a candidate name may use. Order breaks ties.
CATEGORY_KEYWORDS = (
    (
        "Core",
        (
            "player", "jogador", "controller", "input", "entrada", "keyboard",
            "mouse", "camera", "câmera", "physics", "física", "collision",
            "colisão", "wasd", "scene", "cena",
            "state machine", "game state", "estado", "pause", "pausa",
            "restart", "reinício", "reiniciar", "game over", "victory",
            "vitória", "defeat", "derrota", "network", "networking",
            "multiplayer", "server", "servidor", "sync", "procedural",
            "geração procedural",
        ),
    ),
    (
        "Gameplay",
        (
            "combat", "combate", "attack", "ataque", "shoot", "shot",
            "shooting", "atirar", "tiro", "fire", "fogo", "aim", "mira",
            "mirar", "damage", "dano", "health", "vida", "enemy", "inimigo",
            "bot", "bots", "ai", "stealth", "vision", "visão", "cone", "sight",
            "hit", "weapon", "arma", "dodge", "esquiva", "esquivar", "spawn",
            "wave", "onda", "boss", "status effect", "pursue", "perseguir",
            "chase", "hunt", "occlusion", "oclusão", "obstacle", "obstáculo",
            "arena", "movement", "movimento", "mover",
        ),
    ),
    (
        "Progression",
        (
            "xp", "level up", "level-up", "leveling", "skill tree",
            "árvore de habilidades", "unlock", "desbloqueio", "achievement",
            "conquista", "reputation", "reputação", "progression", "progressão",
            "upgrade", "talent",
        ),
    ),
    (
        "Economy",
        (
            "currency", "moeda", "gold", "ouro", "coin", "loot", "drop",
            "craft", "crafting", "recipe", "receita", "shop", "loja", "item",
            "items", "inventory", "inventário", "equipment", "equipamento",
            "economy", "economia", "resource", "recurso", "cost", "custo",
            "price", "preço",
        ),
    ),
    (
        "Persistence",
        (
            "save", "load", "settings", "configurações", "profile", "perfil",
            "cloud", "checkpoint", "serialization", "serialização", "persist",
            "persistência",
        ),
    ),
    (
        "UI",
        (
            "hud", "menu", "menus", "ui", "screen", "tela", "button", "botão",
            "notification", "notificação", "health bar", "barra de vida", "map",
            "mapa", "minimap", "minimapa", "tooltip", "widget", "interface",
        ),
    ),
    (
        "Audio",
        (
            "audio", "áudio", "sound", "som", "music", "música", "sfx",
            "voice", "voz", "ambient", "ambiente sonoro",
        ),
    ),
    (
        "Narrative",
        (
            "dialogue", "diálogo", "quest", "missão", "cutscene", "cinemática",
            "journal", "diário", "lore", "story", "história", "narrative",
            "narrativa", "npc",
        ),
    ),
    (
        "Meta",
        (
            "analytics", "tutorial", "onboarding", "accessibility",
            "acessibilidade", "photo mode", "modo foto",
        ),
    ),
)

CATEGORY_LAYER = {
    "Core": "Foundation",
    "Gameplay": "Core",
    "Progression": "Feature",
    "Economy": "Feature",
    "Persistence": "Core",
    "UI": "Presentation",
    "Audio": "Presentation",
    "Narrative": "Feature",
    "Meta": "Polish",
}

QUOTE_LIMIT = 120

ORIGIN_REASON = {
    "brief-features": "Features entry",
    "brief-systems": "system named in Your systems",
    "concept-mvp": "MVP required feature",
    "concept-mechanics": "core mechanic",
}


def normalize(text: str) -> str:
    """Comparable heading/label name: case, numbering and punctuation ignored."""
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^\w ]+", " ", text)
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip()


def name_key(value: str) -> str:
    text = re.sub(r"\s+", " ", value).strip().casefold()
    text = re.sub(r"\s*\((?:inferred|inferida)\)\s*$", "", text)
    return text


def section(
    lines: list[str], wanted: tuple[str, ...], prefix: bool = False
) -> list[tuple[int, str]]:
    """(line number, line) of the first matching section body."""
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    targets = [normalize(name) for name in wanted]
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                break
            title = normalize(heading.group(2))
            if any(title == target or (prefix and title.startswith(target)) for target in targets):
                inside, level = True, len(heading.group(1))
                continue
        if inside:
            collected.append((number, line))
    return collected


def labelled(lines: list[str], name: str) -> list[tuple[int, str]]:
    """Body after a `**Label**:` line, until the next bold label or heading."""
    collected: list[tuple[int, str]] = []
    inside = False
    target = normalize(name)
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
        label = LABEL.match(line)
        if heading:
            if inside:
                break
            continue
        if label:
            if inside:
                break
            if normalize(label.group(1)) == target:
                inside = True
                if label.group(2).strip():
                    collected.append((number, label.group(2).strip()))
                continue
        if inside:
            collected.append((number, line))
    return collected


def clean_item(text: str) -> str:
    text = re.sub(r"^\[[ xX-]\]\s*", "", text.strip())
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(" .;:")


def list_entries(body: list[tuple[int, str]]) -> list[dict]:
    """Numbered or bulleted entries, with indented continuation lines merged."""
    entries: list[dict] = []
    for number, line in body:
        if not line.strip() or HEADING.match(line):
            continue
        match = ENTRY.match(line)
        if match:
            text = match.group(2).strip()
            if text:
                entries.append({"line": number, "text": text})
            continue
        if line[:1] in (" ", "\t") and entries:
            entries[-1]["text"] += " " + line.strip()
    return entries


def checkbox_entries(body: list[tuple[int, str]]) -> list[dict]:
    entries: list[dict] = []
    for number, line in body:
        match = CHECKBOX.match(line)
        if match:
            text = match.group(2).strip()
            if text:
                entries.append(
                    {"line": number, "text": text, "built": match.group(1).lower() == "x"}
                )
            continue
        if line.strip() and line[:1] in (" ", "\t") and entries and not ENTRY.match(line):
            entries[-1]["text"] += " " + line.strip()
    return entries


def systems_entries(body: list[tuple[int, str]]) -> list[dict]:
    """`- <system> · in the slice` lines from the brief's Your systems."""
    entries: list[dict] = []
    for number, line in body:
        match = ENTRY.match(line)
        if not match:
            continue
        text = re.split(r"\s*[·|]\s*", match.group(2).strip(), maxsplit=1)[0]
        text = re.sub(r"\s*\*\([^)]*\)\*\s*$", "", text)
        text = clean_item(text)
        if text:
            entries.append({"line": number, "text": text})
    return entries


def feature_entries(lines: list[str], kind: str) -> list[tuple[dict, str]]:
    """(entry, origin) pairs: every explicit system named by the document."""
    found: list[tuple[dict, str]] = []
    if kind == "brief":
        body = section(lines, ("Features", "MVP"))
        checkbox = checkbox_entries(body)
        entries = checkbox if checkbox else list_entries(body)
        found += [(entry, "brief-features") for entry in entries]
        found += [
            (entry, "brief-systems")
            for entry in systems_entries(section(lines, ("Your systems",)))
        ]
    else:
        found += [
            (entry, "concept-mvp") for entry in list_entries(labelled(lines, "Required for MVP"))
        ]
        found += [
            (entry, "concept-mechanics")
            for entry in list_entries(section(lines, ("Core Mechanics",), prefix=True))
        ]
    return found


def mechanic_lines(lines: list[str], kind: str) -> list[tuple[int, str]]:
    """Lines that describe mechanics, for repeated noun/verb counting."""
    names = (
        ("Core loop", "Hooks", "First minute", "Challenge", "Goal & fail state")
        if kind == "brief"
        else ("Core Loop", "Technical Considerations")
    )
    collected: list[tuple[int, str]] = []
    for name in names:
        if name == "Hooks":
            collected.extend(labelled(lines, name))
        else:
            collected.extend(section(lines, (name,)))
    if kind == "concept":
        collected.extend(section(lines, ("Core Mechanics",), prefix=True))
    return collected


def repeated_words(lines: list[tuple[int, str]]) -> list[dict]:
    counts: dict[str, int] = {}
    occurrences: dict[str, list[int]] = {}
    for number, line in lines:
        for token in WORD.findall(line.lower()):
            if len(token) < 3 or token in STOPWORDS:
                continue
            counts[token] = counts.get(token, 0) + 1
            occurrences.setdefault(token, []).append(number)
    line_text = {number: line.strip() for number, line in lines}
    repeated = []
    for token, count in counts.items():
        if count < 2:
            continue
        numbers = sorted(set(occurrences[token]))
        repeated.append(
            {
                "token": token,
                "count": count,
                "lines": numbers,
                "first": (numbers[0], line_text[numbers[0]]),
            }
        )
    repeated.sort(key=lambda item: (-item["count"], item["lines"][0], item["token"]))
    return repeated


def covered(token: str, names: list[str]) -> bool:
    """True when a feature name already contains the word (plural included)."""
    pattern = re.compile(rf"(?<!\w){re.escape(token)}s?(?!\w)")
    return any(pattern.search(name.casefold()) for name in names)


def keyword_hit(text: str, keyword: str) -> bool:
    if " " in keyword or "-" in keyword:
        return keyword in text
    return re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", text) is not None


def classify(name: str) -> tuple[str, str, str]:
    """(category, layer, reason) from the template's category guidance."""
    text = name.casefold()
    best: tuple[tuple[int, int], str, list[str]] | None = None
    for order, (category, keywords) in enumerate(CATEGORY_KEYWORDS):
        hits = [keyword for keyword in keywords if keyword_hit(text, keyword)]
        if not hits:
            continue
        score = (len(hits), -order)
        if best is None or score > best[0]:
            best = (score, category, hits)
    if best is None:
        return "Gameplay", "Core", "no category keyword matched; defaulted to Gameplay/Core"
    _, category, hits = best
    shown = ", ".join(hits[:3])
    return category, CATEGORY_LAYER[category], f"category guidance: {category} ({shown})"


def index_systems(root: Path) -> tuple[list[str], bool]:
    """System Name column of the systems index, and whether the index exists."""
    path = root / INDEX
    if not path.is_file():
        return [], False
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    systems: list[str] = []
    header: list[str] | None = None
    for _, line in section(lines, ("Systems Enumeration",)):
        stripped = line.strip()
        if not stripped.startswith("|"):
            if header is not None:
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if header is None:
            header = [normalize(cell) for cell in cells]
            continue
        if all(TABLE_SEPARATOR.fullmatch(cell.replace(" ", "")) for cell in cells if cell):
            continue
        if "system name" not in header:
            continue
        index = header.index("system name")
        if index >= len(cells):
            continue
        name = cells[index].replace("**", "").replace("`", "").strip()
        if not name or name.startswith("["):
            continue
        systems.append(name)
    return systems, True


def match_index(name: str, known: dict[str, str]) -> str | None:
    """The index entry a candidate names, exact first then longest prefix."""
    key = name_key(name)
    if key in known:
        return known[key]
    best: tuple[str, str] | None = None
    for known_key, display in known.items():
        if not key.startswith(known_key):
            continue
        if len(key) > len(known_key) and key[len(known_key)].isalnum():
            continue
        if best is None or len(known_key) > len(best[0]):
            best = (known_key, display)
    return best[1] if best else None


def make_candidate(
    name: str,
    source_file: str,
    line: int,
    quote: str,
    kind: str,
    rationale: str,
    count: int,
) -> dict:
    category, layer, hint = classify(name)
    return {
        "name": name,
        "kind": kind,
        "source": {"file": source_file, "line": line, "quote": quote.strip()},
        "layer": layer,
        "category": category,
        "layer_reason": hint,
        "rationale": rationale,
        "count": count,
        "state": "new",
    }


def build_candidates(
    lines: list[str], kind: str, source_file: str, index: list[str]
) -> list[dict]:
    candidates: list[dict] = []
    seen: set[str] = set()

    for entry, origin in feature_entries(lines, kind):
        name = clean_item(entry["text"])
        if not name:
            continue
        key = name_key(name)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            make_candidate(
                name,
                source_file,
                entry["line"],
                entry["text"],
                "feature",
                ORIGIN_REASON[origin],
                1,
            )
        )

    feature_names = [candidate["name"] for candidate in candidates]
    for repeated in repeated_words(mechanic_lines(lines, kind)):
        token = repeated["token"]
        if covered(token, feature_names):
            continue
        name = token[0].upper() + token[1:]
        key = name_key(name)
        if key in seen:
            continue
        seen.add(key)
        line_numbers = ", ".join(str(number) for number in repeated["lines"])
        candidates.append(
            make_candidate(
                name,
                source_file,
                repeated["first"][0],
                repeated["first"][1],
                "mechanic",
                f"mechanic word repeated {repeated['count']}× (lines {line_numbers})",
                repeated["count"],
            )
        )

    known: dict[str, str] = {}
    for system in index:
        known.setdefault(name_key(system), system)
    for candidate in candidates:
        match = match_index(candidate["name"], known)
        if match:
            candidate["state"] = "existing"
            candidate["index_name"] = match
            candidate["rationale"] += f"; already in {INDEX} as {match!r}"
    return candidates


def cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict) -> str:
    source = report["source"]
    index = report["index"]
    index_note = (
        f"{index['file']} ({len(index['systems'])} system(s))"
        if index["found"]
        else f"{index['file']} not found (all candidates new)"
    )
    lines = [
        f"## Candidate systems: {source['file']}",
        "",
        f"SOURCE {source['file']} ({source['kind']}) · INDEX {index_note}",
        "",
        "| Candidate | Source | Layer hint | Rationale | State |",
        "| --- | --- | --- | --- | --- |",
    ]
    for candidate in report["candidates"]:
        src = candidate["source"]
        quote = cell(src["quote"]).replace('"', "'")
        if len(quote) > QUOTE_LIMIT:
            quote = quote[: QUOTE_LIMIT - 1].rstrip() + "…"
        lines.append(
            f"| {cell(candidate['name'])} | `{src['file']}:{src['line']}` \"{quote}\" "
            f"| {candidate['layer']} | {cell(candidate['rationale'])} | {candidate['state']} |"
        )
    summary = report["summary"]
    lines += [
        "",
        f"CANDIDATES {summary['candidates']} · NEW {summary['new']} · EXISTING {summary['existing']}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract candidate systems from the concept or brief for /map-systems."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write a copy of the output to this file")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    concept = root / CONCEPT
    brief = root / BRIEF
    if concept.is_file():
        path, kind = concept, "concept"
    elif brief.is_file():
        path, kind = brief, "brief"
    else:
        print(
            "system-extract: no game concept found (looked for "
            f"{CONCEPT} and {BRIEF}). Run /brainstorm first to create one, "
            "then come back to decompose it into systems.",
            file=sys.stderr,
        )
        return 2

    display = path.relative_to(root).as_posix()
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    systems, index_found = index_systems(root)
    candidates = build_candidates(lines, kind, display, systems)
    summary = {
        "candidates": len(candidates),
        "new": sum(1 for candidate in candidates if candidate["state"] == "new"),
        "existing": sum(1 for candidate in candidates if candidate["state"] == "existing"),
    }
    report = {
        "root": str(root),
        "source": {"file": display, "kind": kind},
        "index": {"file": INDEX, "found": index_found, "systems": systems},
        "candidates": candidates,
        "summary": summary,
    }

    text = (
        json.dumps(report, indent=2, ensure_ascii=False)
        if args.json
        else render_markdown(report)
    )
    print(text)
    if args.out:
        try:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n", encoding="utf-8")
        except OSError as error:
            print(f"system-extract: cannot write --out {args.out}: {error}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
