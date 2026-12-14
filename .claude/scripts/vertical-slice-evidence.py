#!/usr/bin/env python3
"""Verify the evidence behind a /vertical-slice ledger, read-only.

The vertical-slice ledger records a run: scope, built items, playtests with
their evidence paths, and a verdict. This script checks that the evidence on
disk backs those claims, so a PROCEED is never accepted on paper alone.

Ledger: production/vertical-slices/<slice-name>.json (the latest run is read)

Checks:
    slice      the ledger exists and has a run
    playtest   every playtest has a date and an evidence path that exists
               (screenshot or notes file). No date or no path is an ERROR.
               The image count of each evidence path is printed per playtest
    scope      a scope item that is neither built nor marked cut / not built
               is a WARNING; a built item that looks like a path (a slash or a
               code/asset suffix) must exist on disk, else an ERROR
    verdict    PROCEED needs every scope item built or explicitly cut, and at
               least one playtest with existing evidence; KILL and PIVOT need a
               reason (reason / rationale / why / notes on the run, or a
               `Reason:` line in the ledger)
    grow       when production/qa/evidence/grow-*/replay.args exists, the
               ledger must carry the same-seed line (same_seed, or a
               `Same-seed run:` line) and it must not be
               `CHANGED, not accepted`

It observes only: it never edits the ledger or the evidence.

Usage:
    python3 .claude/scripts/vertical-slice-evidence.py --slice combat-loop
    python3 .claude/scripts/vertical-slice-evidence.py --slice production/vertical-slices/combat-loop.json --root . --json --strict

Exit codes: 0 clean or warnings only, 1 errors with --strict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LEDGER_DIR = Path("production/vertical-slices")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
PATH_SUFFIXES = (
    "gd|cs|ts|tsx|js|mjs|cpp|h|py|lua|rs|go|json|yaml|yml|md|png|jpg|jpeg|webp|bmp"
    "|tscn|tres|prefab|uasset|html|css|sh"
)
PATH_TOKEN = re.compile(rf"[\w./-]+\.(?:{PATH_SUFFIXES})\b")
CUT_MARKER = re.compile(r"\b(cut|not built|unbuilt|pending|dropped)\b", re.IGNORECASE)
VERDICTS = ("PROCEED", "PIVOT", "KILL", "NOT ASSESSED")
SAMESEED = re.compile(
    r"Same-seed run:\s*(SAME|CHANGED,\s*accepted|CHANGED,\s*not accepted|NOT ASSESSED)",
    re.IGNORECASE,
)
REASON_FIELDS = ("reason", "verdict_reason", "rationale", "why", "kill_reason", "pivot_note", "notes")
SAMESEED_FIELDS = ("same_seed", "same-seed", "sameSeed", "same seed")


def slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return text or "slice"


def resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def slice_path(root: Path, value: str) -> Path:
    if value.endswith(".json") or "/" in value:
        return resolve(root, value)
    return root / LEDGER_DIR / f"{slug(value)}.json"


def load(path: Path) -> tuple[dict, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"vertical-slice-evidence: {path} is not a JSON object")
    runs = data.get("runs")
    if isinstance(runs, list):
        if not runs:
            raise SystemExit(f"vertical-slice-evidence: {path} has no runs")
        run = runs[-1]
    else:
        run = data
    if not isinstance(run, dict):
        raise SystemExit(f"vertical-slice-evidence: {path} has no run object")
    return data, run


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def names(values: object) -> list[str]:
    return [str(value).strip() for value in values or [] if str(value).strip()]


def looks_like_path(value: str) -> bool:
    return bool(PATH_TOKEN.search(value)) or "/" in value


def path_of(value: str) -> str:
    match = PATH_TOKEN.search(value)
    if match:
        return match.group(0)
    token = next((part for part in value.split() if "/" in part), "")
    return token.strip("`'\"()[],;:")


def image_count(path: Path) -> int:
    if path.is_file():
        return 1 if path.suffix.lower() in IMAGE_SUFFIXES else 0
    if path.is_dir():
        return sum(
            1
            for found in path.rglob("*")
            if found.is_file() and found.suffix.lower() in IMAGE_SUFFIXES
        )
    return 0


def find_reason(run: dict, data: dict, text: str) -> str:
    for source in (run, data):
        for field in REASON_FIELDS:
            value = source.get(field)
            if isinstance(value, str) and len(re.sub(r"\W", "", value)) >= 6:
                return value.strip()
            if isinstance(value, list):
                joined = " ".join(str(item) for item in value if str(item).strip())
                if len(re.sub(r"\W", "", joined)) >= 6:
                    return joined
    match = re.search(
        r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:Kill |Pivot )?Reason(?:\*\*)?:\s*(.+)$",
        text,
        re.MULTILINE | re.IGNORECASE,
    )
    if match and len(re.sub(r"\W", "", match.group(1))) >= 6:
        return match.group(1).strip()
    return ""


def find_same_seed(run: dict, data: dict, text: str) -> str:
    for source in (run, data):
        for field in SAMESEED_FIELDS:
            if field in source and str(source[field]).strip():
                return str(source[field]).strip()
    match = SAMESEED.search(text)
    if match:
        return re.sub(r"\s+", " ", match.group(0).split(":", 1)[1]).strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the evidence behind a vertical-slice ledger.")
    parser.add_argument("--slice", required=True, help="slice name or ledger path")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    path = slice_path(root, args.slice)
    rows: list[dict] = []
    playtest_rows: list[dict] = []

    def add(status: str, check: str, message: str) -> None:
        rows.append({"status": status, "check": check, "message": message})

    if not path.is_file():
        add("error", "slice", f"ledger not found: {path}")
        data: dict = {}
        run: dict = {}
        text = ""
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
        data, run = load(path)
        add("ok", "slice", f"read {path.relative_to(root) if path.is_relative_to(root) else path}")

    verdict = ""
    if run:
        verdict = re.sub(r"[\s_-]+", " ", str(run.get("verdict", "")).strip().upper()).strip()
        if verdict not in VERDICTS:
            add("error", "verdict", f"run verdict is not one of {', '.join(VERDICTS)}: {run.get('verdict', '')!r}")
            verdict = ""

    playtests = run.get("playtests") or []
    good_playtests = 0
    for index, playtest in enumerate(playtests, 1):
        if not isinstance(playtest, dict):
            add("error", "playtest", f"playtest {index} is not an object")
            continue
        date = str(playtest.get("date", "")).strip()
        evidence = str(playtest.get("evidence", "")).strip()
        label = f"playtest {index} ({date or 'no date'})"
        if not date:
            add("error", "playtest", f"{label}: no date")
        if not evidence:
            add("error", "playtest", f"{label}: no evidence path")
            playtest_rows.append({"index": index, "date": date, "evidence": "", "exists": False, "images": 0})
            continue
        target = resolve(root, evidence)
        exists = target.exists()
        images = image_count(target)
        playtest_rows.append(
            {"index": index, "date": date, "evidence": evidence, "exists": exists, "images": images}
        )
        if not exists:
            add("error", "playtest", f"{label}: evidence path does not exist: {evidence}")
            continue
        if not date:
            continue
        good_playtests += 1
        add("info", "playtest", f"{label}: {images} image(s) in {evidence}")

    scope = names(run.get("scope_items"))
    built = names(run.get("built_items"))
    built_keys = {normalize(item) for item in built}
    checked_paths: set[str] = set()
    for item in scope:
        if normalize(item) in built_keys:
            continue
        if CUT_MARKER.search(item):
            add("ok", "scope", f"cut or not built: {item}")
        else:
            add("warning", "scope", f"scope item has no status (built / not built / cut): {item}")
    for item in built:
        if not looks_like_path(item):
            continue
        path_token = path_of(item)
        if not path_token or path_token in checked_paths:
            continue
        checked_paths.add(path_token)
        if resolve(root, path_token).exists():
            add("ok", "scope", f"built path exists: {path_token}")
        else:
            add("error", "scope", f"built item names a path that does not exist: {path_token}")

    if verdict == "PROCEED":
        unbuilt = [
            item
            for item in scope
            if normalize(item) not in built_keys and not CUT_MARKER.search(item)
        ]
        if unbuilt:
            add(
                "error",
                "verdict",
                "PROCEED with scope item(s) not built and not cut: " + ", ".join(unbuilt),
            )
        if not good_playtests:
            add("error", "verdict", "PROCEED needs at least one playtest with a date and existing evidence")
    elif verdict in ("KILL", "PIVOT"):
        if not find_reason(run, data, text):
            add("error", "verdict", f"{verdict} without a reason (add reason / rationale / notes to the run)")

    grows = sorted(root.glob("production/qa/evidence/grow-*/replay.args"))
    if grows:
        same_seed = find_same_seed(run, data, text)
        where = ", ".join(str(path.relative_to(root)) for path in grows)
        normalized = re.sub(r"\s+", " ", same_seed).strip().upper()
        if not same_seed:
            add("error", "grow", f"grow evidence exists ({where}) but the ledger has no same-seed line")
        elif normalized.startswith("CHANGED, NOT ACCEPTED"):
            add("error", "grow", f"same-seed run is CHANGED, not accepted ({where}): {same_seed}")
        else:
            add("info", "grow", f"same-seed: {same_seed} ({where})")

    counts = {"error": 0, "warning": 0, "info": 0, "ok": 0}
    for row in rows:
        counts[row["status"]] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "slice": args.slice,
                    "ledger": str(path),
                    "root": str(root),
                    "verdict": verdict,
                    "playtests": playtest_rows,
                    "rows": rows,
                    "counts": counts,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"vertical-slice-evidence: {args.slice} · verdict {verdict or '?'} · {path}")
        for row in rows:
            print(f"{row['status'].upper():8} {row['check']:9} {row['message']}")
        print(
            f"SUMMARY: {len(rows)} check(s) · {counts['error']} error · "
            f"{counts['warning']} warning · {counts['info']} info · {counts['ok']} ok"
        )

    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
