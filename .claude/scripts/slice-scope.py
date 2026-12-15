#!/usr/bin/env python3
"""Build the scope of a vertical slice from its validation question.

/vertical-slice Phase 2 agrees a falsifiable validation question, then picks the
systems that answer it. Picking by feel drifts: a system the question names is
included without the systems it needs to run, or a system the question never
mentions is pulled in "just in case". This script derives the scope from
design/gdd/systems-index.md deterministically:

  - MATCHES: the question is matched against system names first (a name phrase,
    or every significant word of a name, appears in the question), then against
    the Summary/Overview text of each system's GDD for the remaining mechanic
    words. `--core "a,b"` seeds systems explicitly when the question is vague.
  - IN SCOPE: the matched systems plus their dependency closure -- every system
    needed for them to run end to end. Each entry says why it is in scope
    (named in the question / GDD summary mentions a term / dependency of X) and
    its layer.
  - OUT OF SCOPE: every other system, with a one-line reason.
  - RISKIEST DEPENDENCY: the system deepest in the closure, with the in-scope
    systems that directly depend on it and what a stub could stand in for.

When the question matches nothing it prints
`question matches no system: name one or pick from the index` and stops; it
never invents a scope. The index is authoritative: this script observes, it
never edits it.

Usage:
    python3 .claude/scripts/slice-scope.py --question "Does combat feel good within 5 minutes?"
    python3 .claude/scripts/slice-scope.py --question "..." --core "Combat,Player Controller"
    python3 .claude/scripts/slice-scope.py --question "..." --root . --json

Exit codes: 0 done (a question matching nothing is a warning), 2 the index is
missing or --core names a system that is not in it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

INDEX = "design/gdd/systems-index.md"
EMPTY_CELLS = {"", "—", "–", "-", "n/a", "na", "none", "nil"}
LAYER_ORDER = ("Foundation", "Core", "Feature", "Presentation", "Polish", "Unassigned")
GENERIC_NAME_TOKENS = {"system", "systems", "manager", "module", "subsystem"}
STOPWORDS = {
    # English function words and validation-question boilerplate.
    "about", "after", "again", "also", "and", "answer", "any", "are", "because",
    "been", "before", "being", "build", "but", "can", "could", "day", "days",
    "does", "doing", "done", "each", "even", "every", "experience", "feel",
    "from", "game", "games", "give", "good", "guidance", "has", "have", "how",
    "into", "its", "just", "like", "loop", "make", "many", "may", "might",
    "minutes", "more", "most", "much", "must", "need", "nothing", "one", "only",
    "other", "our", "out", "over", "player", "players", "question", "really",
    "representative", "same", "should", "slice", "some", "starting", "still",
    "such", "system", "systems", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "thing", "this", "those", "through", "time",
    "under", "until", "validation", "very", "want", "was", "way", "well", "were",
    "what", "when", "where", "which", "while", "will", "with", "within",
    "without", "would", "you", "your",
    # Portuguese function words.
    "como", "das", "dos", "ele", "ela", "essa", "esse", "esta", "este", "jogo",
    "jogador", "mais", "mas", "não", "para", "pela", "pelo", "por", "que", "sem",
    "ser", "sistema", "sua", "um", "uma",
}


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clean_cell(value: object) -> str:
    text = normalize(value)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return text.replace("`", "").replace("**", "").strip()


def name_key(value: object) -> str:
    text = clean_cell(value).strip("[]")
    text = re.sub(r"\s*\((?:inferred|inferida)\)\s*$", "", text, flags=re.IGNORECASE)
    return normalize(text).casefold()


def norm_gdd(value: object) -> str:
    text = clean_cell(value)
    if text.casefold() in EMPTY_CELLS:
        return ""
    text = normalize(text).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if "/" not in text:
        text = f"design/gdd/{text}"
    return text


def split_dependencies(value: object) -> list[str]:
    text = clean_cell(value)
    if text.casefold().startswith("depends on:"):
        text = text[len("depends on:"):].strip()
    dependencies: list[str] = []
    for part in re.split(r"[,;]", text):
        dependency = part.strip()
        if dependency.casefold() in EMPTY_CELLS:
            continue
        dependencies.append(dependency)
    return dependencies


def section(lines: list[str], name: str) -> list[tuple[int, str]]:
    collected: list[tuple[int, str]] = []
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                break
            if re.sub(r"\s+", " ", heading.group(2)).strip().casefold() == name.casefold():
                inside, level = True, len(heading.group(1))
                continue
        if inside:
            collected.append((number, line))
    return collected


def tables(
    section_lines: list[tuple[int, str]],
) -> list[tuple[int, list[str], list[tuple[int, list[str]]]]]:
    found: list[tuple[int, list[str], list[tuple[int, list[str]]]]] = []
    header: list[str] | None = None
    header_line = 0
    rows: list[tuple[int, list[str]]] = []
    for number, line in section_lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if header is not None:
                found.append((header_line, header, rows))
                header, rows = None, []
            continue
        cells = [clean_cell(cell) for cell in stripped.strip("|").split("|")]
        if header is None:
            header, header_line = cells, number
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append((number, cells))
    if header is not None:
        found.append((header_line, header, rows))
    return found


def match_system(candidate: str, keys: list[str]) -> str | None:
    """The index system a name means: exact key first, then longest prefix."""
    key = name_key(candidate)
    if key in keys:
        return key
    best: str | None = None
    for known in keys:
        if not key.startswith(known):
            continue
        if len(key) > len(known) and key[len(known)].isalnum():
            continue
        if best is None or len(known) > len(best):
            best = known
    return best


def read_systems(lines: list[str]) -> list[dict]:
    systems: list[dict] = []
    found = tables(section(lines, "Systems Enumeration"))
    if not found:
        return systems
    _, header, rows = found[0]
    lowered = [cell.casefold() for cell in header]
    if "system name" not in lowered:
        return systems
    name_index = lowered.index("system name")
    priority_index = lowered.index("priority") if "priority" in lowered else None
    gdd_index = lowered.index("design doc") if "design doc" in lowered else None
    depends_index = lowered.index("depends on") if "depends on" in lowered else None
    for line, values in rows:
        name = normalize(values[name_index]) if name_index < len(values) else ""
        if not name or name.casefold() in EMPTY_CELLS:
            continue
        priority = ""
        if priority_index is not None and priority_index < len(values):
            priority = normalize(values[priority_index])
        gdd = ""
        if gdd_index is not None and gdd_index < len(values):
            gdd = norm_gdd(values[gdd_index])
        depends = ""
        if depends_index is not None and depends_index < len(values):
            depends = values[depends_index]
        systems.append(
            {
                "name": name,
                "key": name_key(name),
                "line": line,
                "priority": priority,
                "gdd": gdd,
                "dependencies": split_dependencies(depends),
                "layer": "Unassigned",
            }
        )
    return systems


def read_layers(lines: list[str], systems: list[dict]) -> dict[str, str]:
    keys = [system["key"] for system in systems]
    layers: dict[str, str] = {}
    layer = ""
    for _, line in section(lines, "Dependency Map"):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            if level == 3:
                title = heading.group(2).strip()
                found = re.match(r"^(.*?)\s+layer\b", title, re.IGNORECASE)
                layer = (found.group(1) if found else title).strip()
            elif level < 3:
                layer = ""
            continue
        if not layer:
            continue
        item = re.match(r"^\s*(?:\d+\.|[-*])\s+(.*)$", line)
        if not item:
            continue
        candidate = re.split(r"\s+[—–-]\s+", item.group(1), maxsplit=1)[0]
        key = match_system(candidate, keys)
        if key and key not in layers:
            layers[key] = layer
    for _, header, rows in tables(section(lines, "Recommended Design Order")):
        lowered = [cell.casefold() for cell in header]
        if "system" not in lowered or "layer" not in lowered:
            continue
        system_index = lowered.index("system")
        layer_index = lowered.index("layer")
        for _, values in rows:
            name = values[system_index] if system_index < len(values) else ""
            value = normalize(values[layer_index]) if layer_index < len(values) else ""
            key = match_system(name, keys)
            if key and key not in layers and value:
                layers[key] = value
    return layers


def build_graph(
    systems: list[dict],
) -> tuple[dict[str, dict], dict[str, list[str]], dict[str, list[str]], dict[str, list[str]]]:
    by_key: dict[str, dict] = {}
    for system in systems:
        by_key.setdefault(system["key"], system)
    keys = list(by_key)
    edges: dict[str, list[str]] = {key: [] for key in keys}
    dependents: dict[str, list[str]] = {key: [] for key in keys}
    dangling: dict[str, list[str]] = {key: [] for key in keys}
    for system in systems:
        key = system["key"]
        for dependency in system["dependencies"]:
            target = match_system(dependency, keys)
            if target is None:
                if dependency not in dangling[key]:
                    dangling[key].append(dependency)
                continue
            if target in edges[key]:
                continue
            edges[key].append(target)
            dependents[target].append(key)
    return by_key, edges, dependents, dangling


def tokenize(text: str) -> set[str]:
    return {token for token in re.findall(r"[^\W_]+", text.casefold()) if token}


def significant_terms(text: str) -> set[str]:
    return {term for term in tokenize(text) if len(term) >= 4 and term not in STOPWORDS}


def phrase_in(phrase: str, text: str) -> bool:
    if not phrase:
        return False
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def name_in_question(name: str, question: str, question_tokens: set[str]) -> bool:
    key = name_key(name)
    if phrase_in(key, question):
        return True
    tokens = [token for token in tokenize(key) if token not in GENERIC_NAME_TOKENS]
    return bool(tokens) and all(token in question_tokens for token in tokens)


def gdd_summary_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    collected: list[str] = []
    for line in lines:
        if re.match(r"^#\s+\S", line):
            collected.append(line.lstrip("#").strip())
            break
    for name in ("Summary", "Overview"):
        found = section(lines, name)
        if found:
            collected.append("\n".join(line for _, line in found))
            break
    return "\n".join(collected)


def match_question(
    question: str,
    systems: list[dict],
    core: str | None,
    root: Path,
    order: dict[str, int],
) -> tuple[dict[str, dict], list[str]]:
    """(seeds by key with why/match, unknown --core names)."""
    keys = list(order)
    seeds: dict[str, dict] = {}
    unknown: list[str] = []
    if core:
        for name in (part.strip() for part in core.split(",")):
            if not name:
                continue
            key = match_system(name, keys)
            if key is None:
                unknown.append(name)
            else:
                seeds[key] = {"why": "named by --core", "match": "core"}
    if unknown:
        return seeds, unknown

    question_text = question.casefold()
    question_tokens = tokenize(question)
    named_terms: set[str] = set()
    for system in systems:
        if name_in_question(system["name"], question_text, question_tokens):
            seeds[system["key"]] = {"why": "named in the question", "match": "name"}
            named_terms |= tokenize(system["name"])

    terms = significant_terms(question) - named_terms
    if terms:
        summaries: dict[str, set[str]] = {}
        for system in systems:
            if not system["gdd"]:
                continue
            path = root / system["gdd"]
            if path.is_file():
                summaries[system["key"]] = tokenize(gdd_summary_text(path))
        for key in sorted(summaries, key=order.__getitem__):
            if key in seeds:
                continue
            matched = sorted(terms & summaries[key])
            if matched:
                listed = ", ".join(f"'{term}'" for term in matched)
                seeds[key] = {
                    "why": f"GDD summary mentions {listed}",
                    "match": "summary",
                    "terms": matched,
                }
    return seeds, []


def closure(
    seeds: set[str], edges: dict[str, list[str]], order: dict[str, int]
) -> tuple[dict[str, int], dict[str, str]]:
    """Longest dependency depth from the seeds and the dependent that set it."""
    depth = {key: 0 for key in seeds}
    parent: dict[str, str] = {}
    for _ in range(len(edges) + 1):
        changed = False
        for key in sorted(depth, key=order.__getitem__):
            for dependency in sorted(edges.get(key, ()), key=order.__getitem__):
                if dependency in seeds:
                    continue
                candidate = depth[key] + 1
                if candidate > depth.get(dependency, -1):
                    depth[dependency] = candidate
                    parent[dependency] = key
                    changed = True
        if not changed:
            break
    return depth, parent


def layer_rank(layer: str) -> int:
    rank = {value: position for position, value in enumerate(LAYER_ORDER)}
    return rank.get(layer, len(rank))


def riskiest(
    keys: set[str],
    seeds: set[str],
    depth: dict[str, int],
    dependents: dict[str, list[str]],
    by_key: dict[str, dict],
    order: dict[str, int],
) -> dict | None:
    candidates = [key for key in keys if key not in seeds]
    if not candidates:
        return None

    def sort_key(key: str) -> tuple:
        in_scope = [item for item in dependents.get(key, ()) if item in keys]
        return (-depth.get(key, 0), -len(in_scope), layer_rank(by_key[key]["layer"]), order[key])

    chosen = min(candidates, key=sort_key)
    in_scope = [
        by_key[item]["name"]
        for item in dependents.get(chosen, ())
        if item in keys
    ]
    stub = (
        "A stub can stand in for it: keep the interface, return fixed data, and let "
        f"its dependents in scope ({', '.join(in_scope)}) run end to end."
    )
    return {
        "name": by_key[chosen]["name"],
        "layer": by_key[chosen]["layer"],
        "depth": depth.get(chosen, 0),
        "dependents": in_scope,
        "stub": stub,
    }


def render_text(report: dict) -> str:
    lines = [f"## Slice scope: {report['index']}", ""]
    lines.append(f"VALIDATION QUESTION: {report['question']}")
    lines.append("")
    if report["warning"]:
        lines.append(f"WARNING: {report['warning']}")
        if report["candidates"]:
            lines.append("Systems in the index: " + ", ".join(report["candidates"]))
        return "\n".join(lines)
    lines.append(f"IN SCOPE ({len(report['in_scope'])} system(s)):")
    for entry in report["in_scope"]:
        lines.append(f"- {entry['name']} ({entry['layer']}) — {entry['why']}")
    lines.append("")
    lines.append(f"OUT OF SCOPE ({len(report['out_of_scope'])} system(s)):")
    for entry in report["out_of_scope"]:
        lines.append(f"- {entry['name']} ({entry['layer']}) — {entry['reason']}")
    if not report["out_of_scope"]:
        lines.append("- none")
    lines.append("")
    risk = report["riskiest"]
    if risk is None:
        lines.append(
            "RISKIEST DEPENDENCY: none — the named systems have no in-index dependencies"
        )
    else:
        lines.append(
            f"RISKIEST DEPENDENCY: {risk['name']} ({risk['layer']}, depth {risk['depth']})"
        )
        lines.append(f"  {risk['stub']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a vertical-slice scope from its validation question."
    )
    parser.add_argument("--question", required=True, help="the validation question")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument(
        "--core",
        help="comma-separated systems to seed the scope when the question is vague",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    path = root / INDEX
    if not path.is_file():
        print(f"slice-scope: {INDEX} not found under {root}", file=sys.stderr)
        return 2

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    systems = read_systems(lines)
    layers = read_layers(lines, systems)
    for system in systems:
        system["layer"] = layers.get(system["key"], "Unassigned")
    by_key, edges, dependents, _ = build_graph(systems)
    order = {key: position for position, key in enumerate(by_key)}

    seeds, unknown = match_question(args.question, systems, args.core, root, order)
    if unknown:
        print(
            f"slice-scope: --core names system(s) not in {INDEX}: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 2

    warning = ""
    if not seeds:
        warning = "question matches no system: name one or pick from the index"
    depth, parent = closure(set(seeds), edges, order)

    in_scope = [
        {
            "name": by_key[key]["name"],
            "layer": by_key[key]["layer"],
            "why": seeds[key]["why"]
            if key in seeds
            else f"dependency of {by_key[parent[key]]['name']}"
            if key in parent
            else "dependency of the named system(s)",
            "depth": depth[key],
        }
        for key in sorted(depth, key=lambda key: (layer_rank(by_key[key]["layer"]), order[key]))
    ]
    out_of_scope = [
        {
            "name": by_key[key]["name"],
            "layer": by_key[key]["layer"],
            "reason": "not needed to answer the question",
        }
        for key in sorted(by_key, key=order.__getitem__)
        if depth and key not in depth
    ]
    risk = riskiest(set(depth), set(seeds), depth, dependents, by_key, order)
    report = {
        "question": args.question,
        "index": INDEX,
        "warning": warning,
        "candidates": [by_key[key]["name"] for key in sorted(by_key, key=order.__getitem__)]
        if warning
        else [],
        "seeds": [
            {"name": by_key[key]["name"], "why": seeds[key]["why"], "match": seeds[key]["match"]}
            for key in sorted(seeds, key=order.__getitem__)
        ],
        "in_scope": in_scope,
        "out_of_scope": out_of_scope,
        "riskiest": risk,
        "summary": {
            "systems": len(by_key),
            "in_scope": len(in_scope),
            "out_of_scope": len(out_of_scope),
            "max_depth": max(depth.values()) if depth else 0,
        },
    }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
