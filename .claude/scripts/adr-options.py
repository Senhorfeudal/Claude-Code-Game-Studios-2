#!/usr/bin/env python3
"""Validate and score the options considered in an ADR's decision phase.

/architecture-decision Step 4 gathers 2-3 alternatives, then asks the user to
choose. That question is only a decision if each option carries a real pro and
con and the options are distinct: a single option, a repeated name, or a row
with no downside passes a chat prompt unchecked. This script validates them and
ranks them so the question shows the trade-offs instead of asking the user to
hold them all in their head.

Input (--options FILE, or - for stdin) is JSON or a markdown table:
  JSON       a list, or an object with an "options" list, of objects with
             option (or name), pros, cons, and optional engine_risk and effort.
             pros/cons are lists, or strings split on ";".
  Markdown   a table whose header carries Option, Pros, Cons and optionally
             Engine risk and Effort; pros/cons cells are split on ";".
             "none", "-" and empty items do not count as a pro or con.

Scoring (documented, deterministic):
  engine fit   LOW 3, MEDIUM 2, HIGH 1   (the option's risk, else --engine-risk,
                                         else the highest Risk Level in
                                         docs/engine-reference/<engine>/VERSION.md;
                                         NOT ASSESSED scores 0)
  effort       S 3, M 2, L 1             (not stated scores 0)
  net          pros minus cons, clamped to 0-3
  score        the three added (0-9), ties broken by option name

It prints the matrix ordered by score and one RECOMMENDED line with the reason.
It observes only: it never writes the ADR.

Usage:
    python3 .claude/scripts/adr-options.py --options options.json
    python3 .claude/scripts/adr-options.py --options options.md --engine-risk MEDIUM
    python3 .claude/scripts/adr-options.py --options - --json

Exit codes: 0 a scored matrix, 1 invalid options (printed as ERROR lines).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ENGINE_REFERENCE = "docs/engine-reference"
PREFERENCES = ".claude/docs/technical-preferences.md"
ENGINE_FIT = {"LOW": 3, "MEDIUM": 2, "HIGH": 1}
EFFORT_SCORE = {"S": 3, "M": 2, "L": 1}
RISK_RANK = {"NOT ASSESSED": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
MAX_NET = 3
EMPTY_ITEMS = {"", "-", "none", "n/a", "na"}


class InputError(Exception):
    """The options input cannot be read as JSON or a markdown table."""


def normalize_key(value: object) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "")).strip("_")
    return text.casefold()


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def split_items(value: object) -> list[str]:
    """Pros/cons from a list or a ';'-separated string; empty markers dropped."""
    if value is None:
        return []
    raw = value if isinstance(value, list) else str(value).split(";")
    items = []
    for item in raw:
        text = normalize(item)
        if text.casefold() in EMPTY_ITEMS:
            continue
        items.append(text)
    return items


def from_json(text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(f"options are not valid JSON: {error}") from error
    if isinstance(data, dict):
        data = data.get("options", [])
    if not isinstance(data, list):
        raise InputError("JSON options must be a list or an object with an 'options' list")
    options = []
    for item in data:
        if not isinstance(item, dict):
            raise InputError("each JSON option must be an object")
        fields = {normalize_key(key): value for key, value in item.items()}
        options.append(
            {
                "option": normalize(fields.get("option") or fields.get("name") or ""),
                "pros": split_items(fields.get("pros")),
                "cons": split_items(fields.get("cons")),
                "engine_risk": normalize(fields.get("engine_risk") or ""),
                "effort": normalize(fields.get("effort") or ""),
            }
        )
    return options


def from_markdown(text: str) -> list[dict]:
    header: list[str] | None = None
    options: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if header is None:
            header = [normalize_key(cell) for cell in cells]
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        row = dict(zip(header, cells, strict=False))
        options.append(
            {
                "option": normalize(row.get("option") or row.get("name") or ""),
                "pros": split_items(row.get("pros", "")),
                "cons": split_items(row.get("cons", "")),
                "engine_risk": normalize(row.get("engine_risk", "")),
                "effort": normalize(row.get("effort", "")),
            }
        )
    if header is None:
        raise InputError("markdown input has no table")
    for column in ("option", "pros", "cons"):
        if column not in header:
            raise InputError(
                f"markdown table has no '{column}' column "
                "(expected Option | Pros | Cons | Engine risk | Effort)"
            )
    return options


def load_options(text: str) -> list[dict]:
    stripped = text.lstrip()
    if stripped[:1] in ("[", "{"):
        return from_json(text)
    return from_markdown(text)


def read_engine_name(root: Path) -> str:
    """engine.name from project.yaml/project.local.yaml, then technical-preferences."""
    for filename in ("project.yaml", "project.local.yaml"):
        path = root / filename
        if not path.is_file():
            continue
        in_engine = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^engine:\s*", line):
                inline = re.search(r"name\s*:\s*['\"]?([^,'\"}]+)", line)
                if inline:
                    return inline.group(1).strip()
                in_engine = True
                continue
            if in_engine:
                if re.match(r"^\S", line):
                    break
                match = re.match(r"^\s+name:\s*(.+?)\s*$", line)
                if match:
                    return match.group(1).strip().strip("'\"")
    preferences = root / PREFERENCES
    if preferences.is_file():
        for line in preferences.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"^\s*-\s*\*\*Primary\*\*\s*:\s*(.+)", line)
            if match:
                value = match.group(1).strip()
                return "" if value.startswith("[") else value
    return ""


def engine_key(name: str) -> str:
    lowered = name.casefold()
    for key in ("godot", "unity", "unreal", "web"):
        if key in lowered:
            return key
    return ""


def risk_of(value: str) -> str:
    text = re.sub(r"[*_`]", "", value).upper()
    for level in ("HIGH", "MEDIUM", "LOW"):
        if re.search(rf"\b{level}\b", text):
            return level
    return "NOT ASSESSED"


def table_rows(lines: list[str]):
    """(header, cells) for every markdown table row, each header once."""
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


def engine_risk_default(root: Path) -> tuple[str, str]:
    """The highest Risk Level stated in VERSION.md, and where it came from."""
    key = engine_key(read_engine_name(root))
    if not key:
        return "", ""
    path = root / ENGINE_REFERENCE / key / "VERSION.md"
    if not path.is_file():
        return "", ""
    best = "NOT ASSESSED"
    for header, cells in table_rows(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        lowered = [cell.casefold() for cell in header]
        risk_index = next((i for i, cell in enumerate(lowered) if cell.startswith("risk")), None)
        if risk_index is None or risk_index >= len(cells):
            continue
        level = risk_of(cells[risk_index])
        if RISK_RANK[level] > RISK_RANK[best]:
            best = level
    if best == "NOT ASSESSED":
        return "", path.relative_to(root).as_posix()
    return best, path.relative_to(root).as_posix()


def validate(options: list[dict]) -> list[str]:
    errors: list[str] = []
    if not options:
        errors.append("no options given: an ADR needs at least two")
        return errors
    if len(options) == 1:
        errors.append("an ADR with one option is not a decision: give at least two options")
    seen: dict[str, int] = {}
    for index, option in enumerate(options, 1):
        name = option["option"] or f"#{index}"
        if not option["option"]:
            errors.append(f"option #{index} has no name")
        if not option["pros"]:
            errors.append(f"{name}: has no pro")
        if not option["cons"]:
            errors.append(f"{name}: has no con")
        key = name.casefold()
        if key in seen:
            errors.append(f"duplicate option name {name!r} (also option #{seen[key]})")
        else:
            seen[key] = index
        risk = option["engine_risk"].upper()
        if risk and risk not in ENGINE_FIT:
            errors.append(f"{name}: engine risk must be LOW, MEDIUM or HIGH: got {risk!r}")
        effort = option["effort"].upper()
        if effort and effort not in EFFORT_SCORE:
            errors.append(f"{name}: effort must be S, M or L: got {effort!r}")
    return errors


def score(option: dict, default_risk: str) -> dict:
    risk = option["engine_risk"].upper() or default_risk
    effort = option["effort"].upper()
    net = max(0, min(MAX_NET, len(option["pros"]) - len(option["cons"])))
    engine_fit = ENGINE_FIT.get(risk, 0)
    effort_score = EFFORT_SCORE.get(effort, 0)
    return {
        "option": option["option"],
        "engine_risk": risk or "NOT ASSESSED",
        "engine_fit": engine_fit,
        "effort": effort or "-",
        "effort_score": effort_score,
        "pros": len(option["pros"]),
        "cons": len(option["cons"]),
        "net": net,
        "score": engine_fit + effort_score + net,
    }


def reason(row: dict) -> str:
    parts = [
        f"engine fit {row['engine_risk']} (+{row['engine_fit']})",
        f"effort {row['effort']} (+{row['effort_score']})",
        f"net pros-cons {row['pros']}-{row['cons']} (+{row['net']})",
    ]
    return f"score {row['score']}/9: " + ", ".join(parts)


def report(rows: list[dict], default_risk: str, source: str) -> dict:
    ordered = sorted(rows, key=lambda row: (-row["score"], row["option"].casefold()))
    best = ordered[0]
    tied = [row["option"] for row in ordered[1:] if row["score"] == best["score"]]
    why = reason(best)
    if tied:
        why += "; tied with " + ", ".join(tied) + ", listed alphabetically"
    return {
        "engine_risk": default_risk or "NOT ASSESSED",
        "engine_risk_source": source or None,
        "weights": {
            "engine_fit": ENGINE_FIT,
            "effort": EFFORT_SCORE,
            "net_pros_cons": "0-3",
        },
        "options": ordered,
        "recommended": {"option": best["option"], "score": best["score"], "reason": why},
    }


def print_matrix(data: dict) -> None:
    print("## ADR options matrix")
    source = f" ({data['engine_risk_source']})" if data["engine_risk_source"] else ""
    print(f"Engine risk default: {data['engine_risk']}{source}")
    print("Weights: engine fit LOW 3 / MEDIUM 2 / HIGH 1 · effort S 3 / M 2 / L 1 · net pros-cons capped 0-3")
    print()
    print("| Option | Engine risk | Engine fit | Effort | Effort pts | Pros | Cons | Net | Score |")
    print("|--------|-------------|------------|--------|------------|------|------|-----|-------|")
    for row in data["options"]:
        print(
            f"| {row['option']} | {row['engine_risk']} | {row['engine_fit']} | "
            f"{row['effort']} | {row['effort_score']} | {row['pros']} | {row['cons']} | "
            f"{row['net']} | {row['score']} |"
        )
    print()
    print(f"RECOMMENDED: {data['recommended']['option']} ({data['recommended']['reason']})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate and score the options of an ADR decision."
    )
    parser.add_argument("--options", required=True, help="JSON or markdown options file, or - for stdin")
    parser.add_argument("--engine-risk", choices=("LOW", "MEDIUM", "HIGH"),
                        help="default engine risk (default: highest in VERSION.md)")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        if args.options == "-":
            text = sys.stdin.read()
        else:
            text = Path(args.options).read_text(encoding="utf-8", errors="replace")
        options = load_options(text)
    except (InputError, OSError) as error:
        print(f"adr-options: {error}", file=sys.stderr)
        return 1

    errors = validate(options)
    if errors:
        if args.json:
            print(json.dumps({"errors": errors, "options": []}, indent=2))
        else:
            for error in errors:
                print(f"adr-options: ERROR {error}", file=sys.stderr)
        return 1

    default_risk, source = engine_risk_default(root)
    if args.engine_risk:
        default_risk, source = args.engine_risk, ""

    data = report([score(option, default_risk) for option in options], default_risk, source)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print_matrix(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
