#!/usr/bin/env python3
"""Numeric curve check for /review-all-gdds (economy and difficulty scaling).

Formulas from the GDDs are written into a small JSON model, then evaluated at
fixed checkpoints so scaling mismatches become numbers instead of adjectives:
enemy health x2 per area against player damage +10% per level stops being a
hunch once area 5 shows the actual ratio.

The model is data, never code: expressions are parsed with ast and only
arithmetic, the checkpoint name, previously defined series and a short list of
math functions are allowed. `^` is read as exponentiation (GDD notation).

Usage:
    python3 .claude/scripts/review-curves.py design/gdd/review-model.json
    python3 .claude/scripts/review-curves.py model.json --json --fail-on warning

Model:
{
  "checkpoint": {"name": "level", "values": [1, 5, 10, 20, 30]},
  "series": [
    {"name": "enemy_hp", "system": "combat.md",
     "formula": "100 * 2^(level-1)", "citation": "combat.md · Formulas"},
    {"name": "player_damage", "system": "progression.md",
     "formula": "10 * (1 + 0.1*(level-1))", "citation": "progression.md · Formulas"}
  ],
  "pairs": [
    {"left": "enemy_hp", "right": "player_damage", "max_ratio": 5,
     "note": "time-to-kill should stay bounded"}
  ]
}
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import sys
from pathlib import Path

ALLOWED_FUNCS = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log2": math.log2,
    "log10": math.log10,
    "exp": math.exp,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
}
ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Call,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.FloorDiv,
    ast.USub,
    ast.UAdd,
)
SPARK = "▁▂▃▄▅▆▇█"


def normalize_formula(formula: str) -> str:
    text = formula.strip().strip("`").strip()
    for source, target in (("×", "*"), ("÷", "/"), ("−", "-"), ("–", "-")):
        text = text.replace(source, target)
    return text.replace("^", "**")


def evaluate(formula: str, env: dict[str, float]) -> float:
    tree = ast.parse(normalize_formula(formula), mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_NODES):
            raise ValueError(f"unsupported expression element: {type(node).__name__}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCS:
                raise ValueError(f"function not allowed: {ast.dump(node.func)}")
        if isinstance(node, ast.Name) and node.id not in env and node.id not in ALLOWED_FUNCS:
            raise ValueError(f"unknown name: {node.id}")
    result = eval(compile(tree, "<formula>", "eval"), {"__builtins__": {}}, {**ALLOWED_FUNCS, **env})
    if not isinstance(result, (int, float)):
        raise ValueError(f"formula is not numeric: {formula}")
    return float(result)


def sparkline(values: list[float]) -> str:
    if not values:
        return ""
    low, high = min(values), max(values)
    if high == low:
        return SPARK[0] * len(values)
    return "".join(
        SPARK[round((value - low) / (high - low) * (len(SPARK) - 1))] for value in values
    )


def growth(values: list[float], checkpoints: list[float]) -> str:
    if not values:
        return "not evaluated"
    if len(values) < 2:
        return "single point"
    if max(values) == min(values):
        return "flat"
    steps = [
        checkpoints[i + 1] - checkpoints[i] for i in range(len(values) - 1)
    ] or [1.0] * (len(values) - 1)
    ratios = [
        (values[i + 1] / values[i]) ** (1 / steps[i])
        for i in range(len(values) - 1)
        if values[i] > 0 and steps[i]
    ]
    diffs = [
        (values[i + 1] - values[i]) / steps[i]
        for i in range(len(values) - 1)
        if steps[i]
    ]
    # Linear first: a linear series also has near-constant per-step ratios when
    # the checkpoints are wide apart, so testing geometric first mislabels it.
    if diffs and max(diffs) - min(diffs) < 0.05 * max(abs(d) for d in diffs + [1e-9]):
        return f"linear (+{sum(diffs) / len(diffs):.2f} per step)"
    if ratios and max(ratios) - min(ratios) < 0.05 * max(ratios):
        return f"geometric (×{sum(ratios) / len(ratios):.2f} per step)"
    return "mixed"


def run(model: dict) -> dict:
    checkpoint = model.get("checkpoint") or {}
    name = checkpoint.get("name", "step")
    values = [float(item) for item in checkpoint.get("values", [])]
    series = model.get("series") or []
    if not values or not series:
        raise SystemExit("review-curves: the model needs checkpoint.values and series")

    table: list[dict] = []
    errors: list[str] = []
    columns: dict[str, list[float]] = {item["name"]: [] for item in series}
    for value in values:
        env: dict[str, float] = {name: value}
        row: dict[str, float] = {name: value}
        for item in series:
            try:
                env[item["name"]] = evaluate(item["formula"], env)
                row[item["name"]] = env[item["name"]]
                columns[item["name"]].append(env[item["name"]])
            except ValueError as error:
                errors.append(f"{item.get('name', '?')} at {name}={value:g}: {error}")
                row[item["name"]] = float("nan")
        table.append(row)

    findings: list[dict] = []
    for item in series:
        series_name = item["name"]
        findings.append(
            {
                "kind": "growth",
                "severity": "info",
                "series": series_name,
                "system": item.get("system", ""),
                "message": f"{series_name}: {growth(columns[series_name], values)} "
                f"[{sparkline(columns[series_name])}]",
            }
        )

    threshold = float(model.get("max_jump_factor", 2.0))
    for pair in model.get("pairs") or []:
        left, right = pair.get("left"), pair.get("right")
        if left not in columns or right not in columns:
            findings.append(
                {
                    "kind": "pair",
                    "severity": "warning",
                    "message": f"pair {left}/{right}: unknown series",
                }
            )
            continue
        max_ratio = float(pair.get("max_ratio", 5))
        ratios = [
            columns[left][i] / columns[right][i]
            if columns[right][i] not in (0, float("nan"))
            else float("nan")
            for i in range(len(values))
        ]
        label = pair.get("note") or f"{left}/{right}"
        for index, ratio in enumerate(ratios):
            if math.isnan(ratio):
                continue
            if ratio > max_ratio:
                findings.append(
                    {
                        "kind": "pair",
                        "severity": "warning",
                        "message": f"{label}: {left}/{right} = {ratio:.1f} at "
                        f"{name}={values[index]:g} (limit {max_ratio:g})",
                    }
                )
        for index in range(1, len(ratios)):
            if math.isnan(ratios[index]) or math.isnan(ratios[index - 1]):
                continue
            if ratios[index - 1] > 0 and ratios[index] / ratios[index - 1] > threshold:
                findings.append(
                    {
                        "kind": "pair",
                        "severity": "warning",
                        "message": f"{label}: ratio jumps ×{ratios[index] / ratios[index - 1]:.1f} "
                        f"between {name}={values[index - 1]:g} and {values[index]:g}",
                    }
                )

    return {
        "checkpoint": name,
        "values": values,
        "series": [
            {
                "name": item["name"],
                "system": item.get("system", ""),
                "citation": item.get("citation", ""),
                "formula": item["formula"],
                "values": columns[item["name"]],
                "growth": growth(columns[item["name"]], values),
            }
            for item in series
        ],
        "table": table,
        "findings": findings,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate GDD scaling formulas at checkpoints."
    )
    parser.add_argument("model", help="JSON model with checkpoint, series and pairs")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--fail-on", choices=("warning", "info"), help="exit 1 when a finding exists"
    )
    args = parser.parse_args(argv)

    model = json.loads(Path(args.model).read_text(encoding="utf-8"))
    result = run(model)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        names = [item["name"] for item in result["series"]]
        header = [result["checkpoint"], *names]
        print(" | ".join(f"{item:>14}" for item in header))
        print("-+-".join("-" * 14 for _ in header))
        for row in result["table"]:
            print(
                " | ".join(
                    f"{row[item]:>14.2f}" if item != result["checkpoint"] else f"{row[item]:>14g}"
                    for item in header
                )
            )
        print()
        for item in result["series"]:
            citation = f"  ({item['citation']})" if item["citation"] else ""
            print(f"{item['name']}: {item['growth']} [{sparkline(item['values'])}]{citation}")
        for finding in result["findings"]:
            if finding["severity"] != "info":
                print(f"{finding['severity'].upper():8} {finding['message']}")
        for error in result["errors"]:
            print(f"ERROR    {error}")

    if args.fail_on:
        wanted = {"warning": {"warning"}, "info": {"warning", "info"}}[args.fail_on]
        if any(finding["severity"] in wanted for finding in result["findings"]):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
