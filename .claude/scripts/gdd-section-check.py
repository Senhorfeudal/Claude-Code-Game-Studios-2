#!/usr/bin/env python3
"""Validate a written GDD against the section standard and the workflow tier.

/design-system writes a GDD section by section; this checker is the mechanical
half of the post-design self-check. It reads the file on disk (never the
conversation) and validates:

- required sections present at the tier (Player Fantasy and Tuning Knobs are
  skipped at standard/minimal; Formulas is required at standard when the
  document defines numeric rules -- a hint, since the category never decides it);
- no `[To be designed]` placeholder left in a required section;
- Formulas: every variable used is defined by the variable table, a `where`
  line or another formula's left-hand side, and no formula line is empty;
- Acceptance Criteria: every item is a checklist item, and no item uses an
  untestable phrase (feels, works correctly, performs well, balanced, fun, ...)
  without a number;
- Dependencies: every named .md file exists;
- Cross-References: every target .md exists and every backticked element on
  its line appears in that target;
- Tuning Knobs: every table row carries a value and a range;
- Edge Cases: at least one real item (not a placeholder, not "None").

Usage:
    python3 .claude/scripts/gdd-section-check.py --gdd design/gdd/combat.md
    python3 .claude/scripts/gdd-section-check.py --gdd design/gdd/combat.md --tier full --strict
    python3 .claude/scripts/gdd-section-check.py --gdd design/gdd/combat.md --json

Exit codes: 0 done (or errors without --strict), 1 errors with --strict or the
GDD cannot be read, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECTION_ALIASES = {
    "Overview": ("Overview",),
    "Player Fantasy": ("Player Fantasy",),
    "Detailed Rules": ("Detailed Rules", "Detailed Design"),
    "Formulas": ("Formulas",),
    "Edge Cases": ("Edge Cases",),
    "Dependencies": ("Dependencies",),
    "Tuning Knobs": ("Tuning Knobs",),
    "Acceptance Criteria": ("Acceptance Criteria",),
}
STANDARD_REQUIRED = (
    "Overview",
    "Detailed Rules",
    "Edge Cases",
    "Dependencies",
    "Acceptance Criteria",
)
PLACEHOLDER = "[To be designed]"
BANNED_AC = (
    "feels", "works correctly", "performs well", "as expected", "properly",
    "balanced", "fun", "good", "reasonable", "appropriate", "etc.",
)
TABLE_HEADERS = {
    "variable", "name", "symbol", "type", "range", "source", "description",
    "value", "default", "min", "max", "knob", "parameter", "notes",
}
MATH_WORDS = {
    "min", "max", "clamp", "floor", "ceil", "round", "abs", "sqrt", "pow",
    "lerp", "if", "else", "and", "or", "not", "true", "false", "pi",
}
UNITS = {"s", "ms", "sec", "seconds", "px", "deg", "rad", "kg", "m", "cm"}
MD_REF = re.compile(r"[A-Za-z0-9_./-]+\.md")


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def headings(lines: list[str]) -> set[str]:
    found: set[str] = set()
    for line in lines:
        match = re.match(r"^#{2,}\s+(.*)$", line)
        if match:
            found.add(normalize_heading(match.group(1)))
    return found


def section_text(lines: list[str], name: str) -> list[tuple[int, str]] | None:
    """Body lines (line number, text) of the first section matching name."""
    start = None
    level = 0
    for number, line in enumerate(lines, 1):
        match = re.match(r"^(#+)\s+(.*)$", line)
        if not match:
            continue
        if start is None and normalize_heading(match.group(2)) == normalize_heading(name):
            start, level = number, len(match.group(1))
            continue
        if start is not None and len(match.group(1)) <= level:
            return [(n, text) for n, text in enumerate(lines[start:number - 1], start + 1)]
    if start is not None:
        return [(n, text) for n, text in enumerate(lines[start:], start + 1)]
    return None


def find_section(lines: list[str], name: str) -> list[tuple[int, str]] | None:
    for alias in SECTION_ALIASES.get(name, (name,)):
        entries = section_text(lines, alias)
        if entries is not None:
            return entries
    return None


def has_numeric_rules(lines: list[str]) -> bool:
    """A hint for the conditional Formulas rule at standard -- never the category."""
    for line in lines:
        if re.search(r"[A-Za-z_]\w*\s*=\s*[^=\s]", line):
            return True
        if re.search(r"\d+(?:\.\d+)?\s*%", line):
            return True
        if re.search(r"\bper\s+(?:second|turn|level|hit|tick)\b", line, re.IGNORECASE):
            return True
        if re.search(r"\d+\s*/\s*s\b", line):
            return True
    return False


def resolve_md(name: str, gdd_dir: Path, root: Path) -> Path | None:
    path = Path(name)
    if path.is_absolute():
        return path if path.is_file() else None
    for base in (gdd_dir, root):
        candidate = base / path
        if candidate.is_file():
            return candidate
    candidate = gdd_dir / path.name
    return candidate if candidate.is_file() else None


def check_required(lines: list[str], tier: str, numeric_rules: bool, add) -> set[str]:
    required = list(SECTION_ALIASES) if tier == "full" else list(STANDARD_REQUIRED)
    if tier == "standard" and numeric_rules:
        required.append("Formulas")
    for name in required:
        if find_section(lines, name) is None:
            add("error", "required-section", f"required section missing at tier {tier}: {name}")
    return set(required)


def check_placeholders(lines: list[str], required: set[str], add) -> None:
    for name in SECTION_ALIASES:
        entries = find_section(lines, name)
        if entries is None:
            continue
        severity = "error" if name in required else "warning"
        body = [(n, text) for n, text in entries if text.strip() and not re.match(r"^#+\s", text)]
        placeholder = [(n, text) for n, text in body if PLACEHOLDER.lower() in text.lower()]
        if placeholder:
            for number, _ in placeholder:
                add(severity, "placeholder", f"{name} still contains {PLACEHOLDER}", line=number)
        elif not body:
            add(severity, "placeholder", f"{name} has no content", line=entries[0][0] - 1 if entries else 0)


def check_formulas(entries: list[tuple[int, str]] | None, add) -> None:
    if entries is None:
        return
    defined: set[str] = set()
    used: dict[str, int] = {}
    for number, text in entries:
        stripped = text.strip()
        if not stripped or re.match(r"^#+\s", stripped):
            continue
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if not cells or all(re.fullmatch(r"[-: ]*", cell) for cell in cells):
                continue
            first = cells[0].strip("`* ")
            if not first or first.lower() in TABLE_HEADERS:
                continue
            defined.add(first)
            continue
        cleaned = stripped.replace("`", "")
        where = re.search(r"\bwhere\b(.*)", cleaned, re.IGNORECASE)
        if where:
            defined.update(re.findall(r"([A-Za-z_]\w*)\s*(?:is|=|:)", where.group(1)))
        candidate = re.sub(r"^[-*+]\s+", "", cleaned).strip("* ")
        match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.*)$", candidate)
        if not match:
            continue
        lhs, rhs = match.group(1), match.group(2).strip()
        if not rhs:
            add("error", "formula-empty", f"formula line has no right-hand side: {stripped[:90]}", line=number)
            continue
        defined.add(lhs)
        for name in re.findall(r"[A-Za-z_]\w*", rhs):
            if name in MATH_WORDS or name in UNITS:
                continue
            used.setdefault(name, number)
    for name, number in used.items():
        if name not in defined:
            add(
                "error",
                "formula-variable",
                f"variable used but not defined (add it to the variable table or a 'where' line): {name}",
                line=number,
            )


def check_acceptance(entries: list[tuple[int, str]] | None, add) -> None:
    if entries is None:
        return
    items: list[tuple[int, str]] = []
    for number, text in entries:
        stripped = text.strip()
        if not stripped or re.match(r"^#+\s", stripped) or stripped.startswith(("|", ">")):
            continue
        if re.match(r"^(?:[-*+]|\d+[.)])\s+\S", stripped):
            items.append((number, stripped))
            continue
        if text[:1] in (" ", "\t") and items:
            continue  # wrapped continuation of the previous item
        add("error", "acceptance-item", f"not a checklist item: {stripped[:90]}", line=number)
    if not items:
        add("error", "acceptance-empty", "Acceptance Criteria has no checklist item")
    for number, item in items:
        lowered = item.lower()
        for phrase in BANNED_AC:
            pattern = rf"(?<![a-z]){re.escape(phrase)}(?![a-z])"
            if re.search(pattern, lowered) and not re.search(r"\d", item):
                add(
                    "error",
                    "acceptance-criteria",
                    f"'{phrase}' is not testable without a number: {item[:90]}",
                    line=number,
                )
                break


def check_dependencies(
    entries: list[tuple[int, str]] | None, gdd_dir: Path, root: Path, add
) -> None:
    if entries is None:
        return
    for number, text in entries:
        for name in MD_REF.findall(text):
            if resolve_md(name, gdd_dir, root) is None:
                add("error", "dependency-missing", f"dependency GDD not found: {name}", line=number)


def check_cross_references(
    entries: list[tuple[int, str]] | None, gdd_dir: Path, root: Path, add
) -> None:
    if entries is None:
        return
    for number, text in entries:
        targets = MD_REF.findall(text)
        if not targets:
            continue
        tokens = [token.strip() for token in re.findall(r"`([^`]+)`", text)]
        for name in targets:
            target = resolve_md(name, gdd_dir, root)
            if target is None:
                add("error", "cross-reference-target", f"cross-reference target not found: {name}", line=number)
                continue
            content = target.read_text(encoding="utf-8", errors="replace")
            for token in tokens:
                if not token or token.endswith(".md") or "/" in token:
                    continue
                if token not in content:
                    add(
                        "error",
                        "cross-reference-element",
                        f"'{token}' does not appear in {name}",
                        line=number,
                    )


def check_tuning_knobs(entries: list[tuple[int, str]] | None, add) -> None:
    if entries is None:
        return
    for number, text in entries:
        stripped = text.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not cells or all(re.fullmatch(r"[-: ]*", cell) for cell in cells):
            continue
        lowered = [cell.lower() for cell in cells]
        if any(cell in {"knob", "name", "parameter"} for cell in lowered) or any(
            cell in {"value", "default", "range", "min", "max"} for cell in lowered
        ):
            continue
        has_value = any(re.search(r"\d", cell) or cell.lower().startswith("default") for cell in cells)
        has_range = any(
            re.search(r"\d\s*(?:[-–—~]|\.\.|to)\s*\d", cell, re.IGNORECASE)
            or (re.search(r"\bmin\b", cell, re.IGNORECASE) and re.search(r"\bmax\b", cell, re.IGNORECASE))
            for cell in cells
        )
        if not has_value:
            add("error", "tuning-value", f"tuning knob row has no value: {stripped[:90]}", line=number)
        if not has_range:
            add("error", "tuning-range", f"tuning knob row has no range: {stripped[:90]}", line=number)


def check_edge_cases(entries: list[tuple[int, str]] | None, add) -> None:
    if entries is None:
        return
    real = False
    for _, text in entries:
        stripped = text.strip()
        if not stripped or re.match(r"^#+\s", stripped):
            continue
        if PLACEHOLDER.lower() in stripped.lower():
            continue
        if re.fullmatch(r"(?:[-*]\s*)?(?:none|n/a)\.?", stripped, re.IGNORECASE):
            continue
        if stripped.startswith("|"):
            if re.fullmatch(r"\|[\s:|-]+\|?", stripped):
                continue
            real = True
            continue
        if re.match(r"^(?:[-*+]|\d+[.)])\s+\S", stripped) or len(stripped) >= 10:
            real = True
    if not real:
        add("error", "edge-cases-empty", "Edge Cases has no real item (only placeholders or none)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a GDD against the section standard and tier.")
    parser.add_argument("--gdd", required=True, help="the GDD to validate")
    parser.add_argument("--tier", default="standard", choices=("full", "standard", "minimal"))
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    gdd_path = Path(args.gdd)
    if not gdd_path.is_file():
        gdd_path = root / args.gdd
    if not gdd_path.is_file():
        print(f"gdd-section-check: GDD not found: {args.gdd}", file=sys.stderr)
        return 1

    try:
        display = gdd_path.resolve().relative_to(root).as_posix()
    except ValueError:
        display = str(gdd_path)
    lines = gdd_path.read_text(encoding="utf-8", errors="replace").splitlines()
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 0) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "file": display, "line": line}
        )

    numeric_rules = has_numeric_rules(lines)
    required = check_required(lines, args.tier, numeric_rules, add)
    check_placeholders(lines, required, add)
    check_formulas(find_section(lines, "Formulas"), add)
    check_acceptance(find_section(lines, "Acceptance Criteria"), add)
    check_dependencies(find_section(lines, "Dependencies"), gdd_path.parent, root, add)
    check_cross_references(find_section(lines, "Cross-References"), gdd_path.parent, root, add)
    check_tuning_knobs(find_section(lines, "Tuning Knobs"), add)
    check_edge_cases(find_section(lines, "Edge Cases"), add)

    counts = {"error": 0, "warning": 0, "info": 0}
    for problem in problems:
        counts[problem["severity"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "gdd": display,
                    "tier": args.tier,
                    "numeric_rules": numeric_rules,
                    "counts": counts,
                    "problems": problems,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"gdd-section-check: {display} (tier {args.tier}, "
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
