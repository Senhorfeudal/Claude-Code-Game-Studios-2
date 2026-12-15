#!/usr/bin/env python3
"""Generate an ADR skeleton with the safe parts already filled.

/architecture-decision numbers the next ADR (Step 2) and writes it (Step 5).
Doing that by hand from `.claude/docs/templates/architecture-decision-record.md`
retypes the number, the dates, the engine row and the TR trace rows every time,
and each is a place to be wrong: a reused number, a stale date, an engine row
for a version the project does not pin, a GDD Requirements table that misses
the TR ids the ADR is meant to cover. This script computes those from the
project and leaves every decision as a prompt.

It fills ONLY what the project already answers:
  - `# ADR-NNNN: <title>`   next number from docs/architecture/adr-*.md
  - Status                  Proposed, with the acceptance note
  - Date / Last Verified    today (ISO)
  - Engine Compatibility    Engine from engine.name + engine.version
                            (project.yaml, else technical-preferences.md);
                            Layer from systems-index.md when --system is given
  - ADR Dependencies        the table skeleton
  - GDD Requirements Addressed
                            one row per active TR id of --system, with its
                            requirement text from tr-registry.yaml

Domain, Knowledge Risk, Context, Decision, Alternatives and every other prose
prompt stay unfilled on purpose: the skeleton must never choose a decision.

Usage:
    python3 .claude/scripts/adr-skeleton.py --title "Event system architecture"
    python3 .claude/scripts/adr-skeleton.py --title "Combat hitbox" --system combat
    python3 .claude/scripts/adr-skeleton.py --title "Combat hitbox" --system combat \
        --out docs/architecture/adr-0004-combat-hitbox.md
    python3 .claude/scripts/adr-skeleton.py --title "Combat hitbox" --out FILE --force

Exit codes: 0 a skeleton (printed or written), 1 an existing --out file without
--force.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ADR_DIR = "docs/architecture"
SYSTEMS_INDEX = "design/gdd/systems-index.md"
TR_REGISTRY = "docs/architecture/tr-registry.yaml"
PREFERENCES = ".claude/docs/technical-preferences.md"
ADR_LAYERS = ("Foundation", "Core", "Feature", "Presentation")
INDEX_LAYERS = ADR_LAYERS + ("Polish",)

STATUS_NOTE = """\
> **Who may move this to `Accepted`: the user, or `technical-director` on the
> user's explicit confirmation. No other agent, and no skill on its own.**
> Why this is stated here: stories referencing a `Proposed` ADR are set `Blocked`,
> and epics require `Accepted`, so the field needs a named owner.
> `technical-director` is the role `coordination-rules.md` already escalates
> technical conflicts to, and an ADR is that decision made durable.
>
> This does **not** relax the existing rule that `Status: Accepted` is never set
> without explicit user confirmation — it narrows *which agent* may set it once
> that confirmation exists. An agent that believes an ADR is ready says so and
> escalates; it does not edit this field."""

LAYER_NOTE = """\
> **`Layer` is the ADR's own layer, not the referencing epic's — and it is a
> different taxonomy from `Domain`.** Several sites branch on whether an ADR is
> *critical (Foundation-layer)*: `/create-stories`, `/create-epics`,
> `/architecture-decision`, `/story-readiness`, `/propagate-design-change` and
> `gate-pre-production.md`; a missing row counts as critical. At `standard`,
> `/create-stories` **stops** for a missing critical ADR and only **warns** for a
> non-critical one, so this row decides whether a run halts. Do not infer the
> layer from the referencing epic: a Foundation-layer ADR is commonly referenced
> by a Core-layer epic, which would give the wrong answer.
>
> The vocabulary is the same `Foundation / Core / Feature / Presentation` that
> epics and stories already carry — do not invent a fifth value, and do not
> reuse a `Domain` value here. `Domain` says *what part of the engine this
> touches*; `Layer` says *how early in the build it must exist*."""

TEMPLATE = """\
# {{NUMBER}}: {{TITLE}}

## Status

Proposed

{{STATUS_NOTE}}

## Date

{{DATE}}

## Last Verified

{{DATE}}

## Decision Makers

[Who was involved in this decision]

## Summary

[2 sentences: what problem this ADR solves, and what was decided. Written for
tiered context loading — a skill scanning 20 ADRs uses this to decide whether to
read the full decision. Be specific: name the system, the problem, and the
chosen approach.]

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Engine** | {{ENGINE}} |
| **Domain** | [Physics / Rendering / UI / Audio / Navigation / Animation / Networking / Core / Input] |
| **Layer** | {{LAYER}} |
| **Knowledge Risk** | [LOW / MEDIUM / HIGH — from VERSION.md] |
| **References Consulted** | [List engine-reference docs read, e.g. `docs/engine-reference/godot/modules/physics.md`] |
| **Post-Cutoff APIs Used** | [Any APIs from post-LLM-cutoff versions this decision depends on, or "None"] |
| **Verification Required** | [Specific behaviours to test before shipping, or "None"] |

> **Note**: If Knowledge Risk is MEDIUM or HIGH, this ADR must be re-validated if the
> project upgrades engine versions. Flag it as "Superseded" and write a new ADR.

{{LAYER_NOTE}}

## ADR Dependencies

| Field | Value |
|-------|-------|
| **Depends On** | [ADR-NNNN (must be Accepted before this can be implemented), or "None"] |
| **Enables** | [ADR-NNNN (this ADR unlocks that decision), or "None"] |
| **Blocks** | [Epic/Story name — cannot start until this ADR is Accepted, or "None"] |
| **Ordering Note** | [Any sequencing constraint that isn't captured above] |

## Context

### Problem Statement
[What problem are we solving? Why does this decision need to be made now?]

### Current State
[How does the system work today? What is wrong with the current approach?]

### Constraints
- [Technical constraints]
- [Timeline constraints]
- [Resource constraints]
- [Compatibility requirements]

### Requirements
- [Must support X]
- [Must perform within Y budget]
- [Must integrate with Z]

## Decision

[The specific technical decision made, described in enough detail for someone
to implement it.]

### Architecture Diagram
[ASCII diagram or description of the system architecture this creates]

### Key Interfaces
[API contracts or interface definitions this decision creates]

### Implementation Guidelines
[Specific guidance for the programmer implementing this decision — the rules a
`/create-control-manifest` or `/dev-story` run should follow. State mandates as
"must / must never" so they extract cleanly.]

## Alternatives Considered

### Alternative 1: [Name]
- **Description**: [How this would work]
- **Pros**: [Advantages]
- **Cons**: [Disadvantages]
- **Estimated Effort**: [Relative effort compared to the chosen approach]
- **Rejection Reason**: [Why this was not chosen]

### Alternative 2: [Name]
- **Description**: [How this would work]
- **Pros**: [Advantages]
- **Cons**: [Disadvantages]
- **Estimated Effort**: [Relative effort compared to the chosen approach]
- **Rejection Reason**: [Why this was not chosen]

## Consequences

### Positive
- [Good outcomes of this decision]

### Negative
- [Trade-offs and costs accepted]

### Neutral
- [Changes that are neither good nor bad, just different]

## Risks
- [Things that could go wrong]
- [Mitigation for each risk]

## GDD Requirements Addressed

<!-- This section is MANDATORY. Every ADR must trace back to at least one GDD
     requirement, or explicitly state it is a foundational decision with no GDD
     dependency. Traceability is audited by /architecture-review. -->

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
{{GDD_ROWS}}

> If this is a foundational decision with no direct GDD dependency, write:
> "Foundational — no GDD requirement. Enables: [list what GDD systems this
> decision unlocks or constrains]"

## Performance Implications
- **CPU**: [Expected impact]
- **Memory**: [Expected impact]
- **Load Time**: [Expected impact]
- **Network**: [Expected impact, if applicable]

## Migration Plan
[If this changes existing code, how do we get from here to there?]

**Rollback plan**: [How to revert if this decision proves wrong]

## Validation Criteria
[How will we know this decision was correct? What metrics or tests?]

## Related
- [Links to related ADRs — note if supersedes, contradicts, or depends on]
- [Links to related design documents]
- [Links to relevant code files once implemented]
"""


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def clean_scalar(value: str) -> str:
    text = value.strip()
    if text.lower() in ("~", "null"):
        return ""
    if len(text) >= 2 and text[:1] in ("'", '"') and text[-1:] == text[:1]:
        return text[1:-1]
    return text


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path from the small YAML subset project.yaml uses."""
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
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


def preferences_engine(root: Path) -> str:
    """The 'Engine' line of technical-preferences.md, or '' when unset."""
    path = root / PREFERENCES
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^\s*-\s*\*\*Engine\*\*\s*:\s*(.+?)\s*$", line)
        if match:
            value = match.group(1).strip()
            return "" if value.startswith("[") else value
    return ""


def read_engine(root: Path) -> tuple[str, str]:
    """engine.name and engine.version, each resolved independently."""
    name = version = ""
    config = root / "project.yaml"
    if config.is_file():
        text = config.read_text(encoding="utf-8", errors="replace")
        name = yaml_scalar(text, ("engine", "name"))
        version = yaml_scalar(text, ("engine", "version"))
    if name and version:
        return name, version
    legacy = preferences_engine(root)
    if legacy:
        match = re.match(r"^(.*?)\s+(\d+(?:\.\d+)*)$", legacy)
        legacy_name = match.group(1) if match else legacy
        legacy_version = match.group(2) if match else ""
        name = name or legacy_name
        version = version or legacy_version
    return name, version


def next_adr_number(root: Path) -> int:
    """The highest adr-NNNN seen plus one; a gap is never reused."""
    highest = 0
    directory = root / ADR_DIR
    if directory.is_dir():
        for path in sorted(directory.glob("adr-*.md")):
            match = re.search(r"adr[-_]?(\d{3,4})", path.name, re.IGNORECASE)
            if match:
                highest = max(highest, int(match.group(1)))
    return highest + 1


def system_key(value: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    text = re.sub(r"[`*]", "", text)
    text = re.sub(r"\s*\((?:inferred|inferida)\)\s*$", "", text, flags=re.IGNORECASE)
    text = normalize(text.split("—")[0])
    return text.casefold().replace("-", " ")


def same_system(left: str, right: str) -> bool:
    def bare(key: str) -> str:
        return key[: -len(" system")] if key.endswith(" system") else key

    return bool(left) and bare(left) == bare(right)


def table_rows(lines: list[str]):
    """(header, cells) for every markdown table row, header included once."""
    header: list[str] | None = None
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        yield header, cells


def canonical_layer(value: str) -> str:
    text = normalize(value)
    for layer in INDEX_LAYERS:
        if text.casefold().startswith(layer.casefold()):
            return layer
    return ""


def system_layer(root: Path, system: str) -> str:
    """The layer systems-index.md gives a system, or '' when it is not there."""
    path = root / SYSTEMS_INDEX
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    wanted = system_key(system)
    for header, cells in table_rows(lines):
        lowered = [cell.casefold() for cell in header]
        if "layer" not in lowered or "system" not in lowered:
            continue
        system_index = lowered.index("system")
        layer_index = lowered.index("layer")
        if system_index >= len(cells) or layer_index >= len(cells):
            continue
        if same_system(system_key(cells[system_index]), wanted):
            return canonical_layer(cells[layer_index])
    layer = ""
    for line in lines:
        heading = re.match(r"^###\s+(.*?)\s+layer\b", line, re.IGNORECASE)
        if heading:
            layer = heading.group(1)
            continue
        if line.startswith("## "):
            layer = ""
            continue
        if not layer:
            continue
        item = re.match(r"^\s*(?:\d+\.|[-*])\s+(.*)$", line)
        if item and same_system(system_key(item.group(1)), wanted):
            return canonical_layer(layer)
    return ""


def is_block(value: str) -> bool:
    return re.fullmatch(r"[|>][-+0-9]*\s*(#.*)?", value.strip()) is not None


def registry_scalar(value: str) -> str:
    text = value.strip()
    if text[:1] in ("'", '"'):
        quote = text[0]
        end = text.find(quote, 1)
        return text[1:end] if end >= 0 else text[1:]
    if " #" in text:
        text = text.split(" #", 1)[0].rstrip()
    return text


def parse_tr_registry(path: Path) -> list[dict[str, str]]:
    """Read the flat entries of tr-registry.yaml in the layout registry.sh documents."""
    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    entry_indent = -1
    field_indent = -1
    block_indent = -1
    block_key = ""
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.rstrip()
        stripped = line.lstrip(" ")
        if not stripped.strip():
            continue
        indent = len(line) - len(stripped)
        if block_indent >= 0:
            if indent > block_indent:
                if current is not None:
                    current[block_key] = (current[block_key] + "\n" + stripped).strip()
                continue
            block_indent, block_key = -1, ""
        if stripped.startswith("#"):
            continue
        if stripped == "-" or stripped.startswith("- "):
            rest = stripped[2:].strip() if stripped.startswith("- ") else ""
            match = re.match(r"([A-Za-z0-9_.-]+)\s*:\s*(.*)$", rest)
            if match and (entry_indent < 0 or indent == entry_indent):
                entry_indent = indent
                field_indent = indent + 2
                current = {}
                entries.append(current)
                key, value = match.group(1), match.group(2)
                current[key] = "" if is_block(value) else registry_scalar(value)
                if is_block(value):
                    block_indent, block_key = field_indent, key
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)\s*:\s*(.*)$", stripped)
        if match and current is not None and indent == field_indent:
            key, value = match.group(1), match.group(2)
            current[key] = "" if is_block(value) else registry_scalar(value)
            if is_block(value):
                block_indent, block_key = field_indent, key
    return entries


def system_tr_entries(root: Path, system: str) -> list[dict[str, str]]:
    """Active TR entries of one system; deprecated and superseded ids are skipped."""
    path = root / TR_REGISTRY
    if not path.is_file():
        return []
    slug = normalize(system).casefold().replace(" ", "-")
    candidates = {slug}
    if slug.endswith("-system"):
        candidates.add(slug[: -len("-system")])
    found: list[dict[str, str]] = []
    for entry in parse_tr_registry(path):
        tr_id = entry.get("id", "")
        owner = entry.get("system", "").strip().casefold()
        on_id = any(
            re.fullmatch(rf"TR-{re.escape(candidate)}-\d{{3}}", tr_id) is not None
            for candidate in candidates
        )
        if owner not in candidates and not on_id:
            continue
        status = entry.get("status", "").strip().casefold()
        if status and status != "active":
            continue
        found.append(entry)
    return found


def cell(text: str) -> str:
    return normalize(text).replace("|", "\\|")


def gdd_rows(entries: list[dict[str, str]]) -> str:
    if not entries:
        return "| [system-name].md | [specific rule, formula, or performance constraint from that GDD] | [how this decision satisfies it] |"
    rows = []
    for entry in entries:
        tr_id = entry.get("id", "")
        gdd = cell(entry.get("gdd", "")) or "[system-name].md"
        requirement = cell(entry.get("requirement", ""))
        detail = f"{tr_id}: {requirement}" if requirement else f"{tr_id}: [requirement text]"
        rows.append(f"| {gdd} | {detail} | [How this ADR satisfies it] |")
    return "\n".join(rows)


def render(root: Path, title: str, system: str) -> str:
    number = next_adr_number(root)
    name, version = read_engine(root)
    engine = normalize(f"{name} {version}") or "[e.g. Godot 4.7]"
    layer = ""
    if system:
        layer = system_layer(root, system)
        if layer and layer not in ADR_LAYERS:
            print(
                f"adr-skeleton: systems-index layer {layer!r} is not an ADR layer "
                f"({'/'.join(ADR_LAYERS)}); Layer left as a prompt",
                file=sys.stderr,
            )
            layer = ""
    entries = system_tr_entries(root, system) if system else []
    content = TEMPLATE
    replacements = {
        "{{NUMBER}}": f"ADR-{number:04d}",
        "{{TITLE}}": normalize(title),
        "{{STATUS_NOTE}}": STATUS_NOTE,
        "{{DATE}}": date.today().isoformat(),
        "{{ENGINE}}": engine,
        "{{LAYER}}": layer or "[Foundation / Core / Feature / Presentation]",
        "{{LAYER_NOTE}}": LAYER_NOTE,
        "{{GDD_ROWS}}": gdd_rows(entries),
    }
    for token, value in replacements.items():
        content = content.replace(token, value)
    return content


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate an ADR skeleton with the safe parts filled."
    )
    parser.add_argument("--title", required=True, help="the ADR title")
    parser.add_argument("--system", help="system whose layer and TR ids are read")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--out", help="write the skeleton here instead of stdout")
    parser.add_argument("--force", action="store_true", help="overwrite an existing --out file")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    content = render(root, args.title, args.system or "")

    if not args.out:
        sys.stdout.write(content)
        return 0

    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"adr-skeleton: {out} exists; pass --force to overwrite", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    print(f"adr-skeleton: wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
