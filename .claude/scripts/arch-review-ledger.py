#!/usr/bin/env python3
"""Architecture review ledger: coverage history of the GDD → ADR matrix.

The traceability matrix is prose in the report; this ledger is its machine view.
Each requirement keeps its TR id (or a stable fingerprint when the id is
missing), so a re-review can say deterministically whether a gap is new,
recurring, reopened or resolved, how long it has been open, and what coverage
would be lost if an ADR were superseded.

Usage:
    python3 .claude/scripts/arch-review-ledger.py diff docs/architecture/architecture-review-2026-12-14.json
    python3 .claude/scripts/arch-review-ledger.py diff NEW.json --write
    python3 .claude/scripts/arch-review-ledger.py trend
    python3 .claude/scripts/arch-review-ledger.py status
    python3 .claude/scripts/arch-review-ledger.py impact ADR-0003

Requirement status values: covered, proposed, partial, gap, not-assessed,
resolved, retired.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

COVERED = {"covered"}
OPEN = {"proposed", "partial", "gap", "not-assessed"}
STATUSES = COVERED | OPEN | {"resolved", "retired"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def fingerprint(requirement: dict) -> str:
    key = "|".join(
        [normalize(requirement.get("gdd", "")), normalize(requirement.get("requirement", ""))]
    )
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"arch-review-ledger: {path} is not a JSON object")
    data.setdefault("requirements", [])
    return data


def prepare(ledger: dict) -> dict:
    date = ledger.get("date", "")
    for index, requirement in enumerate(ledger["requirements"], 1):
        requirement.setdefault("fingerprint", fingerprint(requirement))
        requirement.setdefault("id", requirement.get("tr") or f"AR-{date}-R{index:02d}")
        requirement.setdefault("status", "not-assessed")
        requirement.setdefault("adrs", [])
        requirement.setdefault("first_seen", date)
        requirement.setdefault("reviews_open", 0 if requirement["status"] in COVERED else 1)
    return ledger


def latest(root: Path, exclude: Path | None = None) -> Path | None:
    candidates = sorted((root / "docs/architecture").glob("architecture-review-*.json"))
    if exclude is not None:
        candidates = [path for path in candidates if path.resolve() != exclude]
    return candidates[-1] if candidates else None


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        try:
            root = new_path.resolve().parents[2]
        except IndexError:
            root = Path(".")
        previous_path = latest(root, exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    prev_map = {item["fingerprint"]: item for item in (previous or {}).get("requirements", [])}
    date = new.get("date", "")
    counts: dict[str, int] = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()

    for requirement in new["requirements"]:
        key = requirement["fingerprint"]
        seen.add(key)
        prior = prev_map.get(key)
        status = requirement["status"]
        if prior is None:
            requirement["transition"] = "new"
            requirement["reviews_open"] = 0 if status in COVERED else 1
        else:
            requirement["first_seen"] = prior.get("first_seen", date)
            prior_status = prior.get("status", "not-assessed")
            prior_runs = int(prior.get("reviews_open", 0))
            if status in COVERED:
                requirement["transition"] = "resolved" if prior_status in OPEN else "unchanged"
                requirement["reviews_open"] = 0
            elif prior_status in COVERED:
                requirement["transition"] = "reopened"
                requirement["reviews_open"] = prior_runs + 1
            else:
                requirement["transition"] = "recurring"
                requirement["reviews_open"] = max(prior_runs, 1) + 1
        counts[requirement["transition"]] += 1
        if requirement["transition"] != "unchanged":
            summary.append(
                f"{requirement['transition'].upper():9} {requirement['id']} [{status}] "
                f"{requirement.get('requirement', '')[:70]} (open {requirement['reviews_open']})"
            )

    for key, prior in prev_map.items():
        if key in seen or prior.get("status") not in OPEN:
            continue
        entry = dict(prior)
        entry.update(status="resolved", transition="resolved", resolved_in=date, reviews_open=0)
        new["requirements"].append(entry)
        counts["resolved"] += 1
        summary.append(f"RESOLVED  {entry['id']} {entry.get('requirement', '')[:70]}")

    coverage = defaultdict(int)
    for requirement in new["requirements"]:
        coverage[requirement["status"]] += 1
    new["coverage"] = dict(coverage)
    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")},
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "coverage": new["coverage"], "summary": summary}, indent=2))
    else:
        print(f"## Architecture ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **{key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")}
            )
        )
        for line in summary:
            print(f"- {line}")
        print(
            "COVERAGE: "
            + ", ".join(f"{key}={coverage.get(key, 0)}" for key in ("covered", "proposed", "partial", "gap", "not-assessed"))
        )
        if write:
            print(f"Wrote {new_path}")
    return 0


def load_all(root: Path) -> list[tuple[Path, dict]]:
    return [
        (path, prepare(load(path)))
        for path in sorted((root / "docs/architecture").glob("architecture-review-*.json"))
    ]


def trend(root: Path, as_json: bool) -> int:
    rows = []
    for path, ledger in load_all(root):
        coverage = defaultdict(int)
        for requirement in ledger["requirements"]:
            coverage[requirement["status"]] += 1
        rows.append(
            {
                "date": ledger.get("date", ""),
                "file": path.name,
                "verdict": ledger.get("verdict", ""),
                **{key: coverage.get(key, 0) for key in ("covered", "proposed", "partial", "gap", "not-assessed")},
            }
        )
    if as_json:
        print(json.dumps(rows, indent=2))
        return 0
    print("| Date | Verdict | Covered | Proposed | Partial | Gap | Not assessed |")
    print("|---|---|---|---|---|---|---|")
    for row in rows:
        print(
            f"| {row['date']} | {row['verdict']} | {row['covered']} | {row['proposed']} | "
            f"{row['partial']} | {row['gap']} | {row['not-assessed']} |"
        )
    if not rows:
        print("(no architecture review ledgers yet)")
    return 0


def status(root: Path, as_json: bool) -> int:
    path = latest(root)
    if not path:
        raise SystemExit("arch-review-ledger: no docs/architecture/architecture-review-*.json found")
    ledger = prepare(load(path))
    open_requirements = [
        item for item in ledger["requirements"] if item["status"] in OPEN
    ]
    open_requirements.sort(key=lambda item: (-int(item.get("reviews_open", 1)), item["id"]))
    if as_json:
        print(json.dumps({"ledger": str(path), "open": open_requirements}, indent=2))
    else:
        print(f"Ledger: {path}  ({len(open_requirements)} open)")
        for item in open_requirements:
            print(
                f"- {item['id']} [{item['status']}] {item.get('requirement', '')[:80]} "
                f"(open {item.get('reviews_open', 1)} review(s))"
            )
    return 0


def impact(root: Path, adr: str, as_json: bool) -> int:
    path = latest(root)
    if not path:
        raise SystemExit("arch-review-ledger: no architecture review ledger found")
    ledger = prepare(load(path))
    affected = [
        item for item in ledger["requirements"]
        if adr.lower() in {str(value).lower() for value in item.get("adrs", [])}
    ]
    if as_json:
        print(json.dumps({"adr": adr, "ledger": str(path), "affected": affected}, indent=2))
    else:
        print(f"ADR {adr}: {len(affected)} requirement(s) depend on it ({path.name})")
        for item in affected:
            print(f"- {item['id']} [{item['status']}] {item.get('requirement', '')[:80]}")
        if affected:
            print("If it is superseded or deprecated, re-cover these before the next gate.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Architecture review ledger operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify requirements against the previous review")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    trend_parser = sub.add_parser("trend", help="coverage across every review")
    trend_parser.add_argument("--root", default=".")
    trend_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="open requirements of the latest review")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    impact_parser = sub.add_parser("impact", help="requirements that depend on one ADR")
    impact_parser.add_argument("adr")
    impact_parser.add_argument("--root", default=".")
    impact_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    root = Path(getattr(args, "root", ".")).resolve()
    if args.command == "trend":
        return trend(root, args.json)
    if args.command == "impact":
        return impact(root, args.adr, args.json)
    return status(root, args.json)


if __name__ == "__main__":
    sys.exit(main())
