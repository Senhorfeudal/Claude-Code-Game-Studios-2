#!/usr/bin/env python3
"""Check the GDD → TR → ADR → story → test chain and ADR impact.

Each link lives in a different file type, so a broken chain is invisible from
any one document: a story cites a TR no GDD defines, a story's test path does
not exist, an ADR covering a requirement is still Proposed, a requirement has
no story. This script joins the four sources deterministically.

Usage:
    python3 .claude/scripts/arch-chain.py
    python3 .claude/scripts/arch-chain.py --json --strict
    python3 .claude/scripts/arch-chain.py impact ADR-0003

Severities: error (broken chain / missing test), warning (no ADR, no story,
non-Accepted ADR), info (counts).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*\b")
TEST_FILE = re.compile(r"[\w./-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|py|lua)\b")
NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)


def adr_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in directory.rglob("*.md"):
            match = re.search(r"ADR[-_ ]?(\d{3,4})", path.name, re.IGNORECASE)
            if match:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def adr_status(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""
    value = match.group(1).strip().strip("`")
    for candidate in ("Accepted", "Proposed", "Deprecated", "Superseded"):
        if candidate.lower() in value.lower():
            return candidate
    return value.split("|")[0].strip()


def section(lines: list[str], name: str) -> list[str]:
    collected: list[str] = []
    inside = False
    level = 0
    for line in lines:
        match = re.match(r"^(#+)\s+(.*)$", line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            if re.sub(r"\s+", " ", match.group(2)).strip().lower() == name.lower():
                inside, level = True, len(match.group(1))
                continue
        elif inside:
            collected.append(line)
    return collected


def build(root: Path) -> dict:
    gdds: dict[str, list[str]] = defaultdict(list)
    for path in sorted((root / "design/gdd").glob("*.md")):
        if NON_SYSTEM_GDD.match(path.name):
            continue
        for tr in set(TR.findall(path.read_text(encoding="utf-8", errors="replace"))):
            gdds[tr].append(f"design/gdd/{path.name}")

    adrs: dict[str, list[dict]] = defaultdict(list)
    files = adr_files(root)
    for adr, path in sorted(files.items()):
        text = path.read_text(encoding="utf-8", errors="replace")
        for tr in set(TR.findall(text)):
            adrs[tr].append({"adr": adr, "status": adr_status(path) or "NO STATUS", "file": path.name})

    stories: dict[str, list[dict]] = defaultdict(list)
    for path in sorted((root / "production/epics").rglob("story-*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        evidence = "\n".join(section(lines, "Test Evidence"))
        tests = sorted(set(TEST_FILE.findall(evidence)))
        for tr in set(TR.findall(text)):
            stories[tr].append(
                {"story": path.as_posix(), "tests": tests, "status": section_status(lines)}
            )

    all_trs = sorted(set(gdds) | set(adrs) | set(stories))
    issues: list[dict] = []
    chains: dict[str, dict] = {}
    for tr in all_trs:
        tr_adrs = adrs.get(tr, [])
        tr_stories = stories.get(tr, [])
        tests = [test for story in tr_stories for test in story["tests"]]
        existing_tests = [test for test in tests if (root / test).is_file()]
        missing_tests = [test for test in tests if not (root / test).is_file()]
        chain = {
            "tr": tr,
            "gdds": gdds.get(tr, []),
            "adrs": tr_adrs,
            "stories": [story["story"] for story in tr_stories],
            "tests": tests,
            "complete": bool(gdds.get(tr) and tr_adrs and tr_stories and existing_tests),
        }
        chains[tr] = chain
        if not gdds.get(tr):
            issues.append({"severity": "error", "check": "orphan-tr", "tr": tr,
                           "message": f"{tr} is cited by ADR/story but no GDD defines it"})
        if gdds.get(tr) and not tr_adrs:
            issues.append({"severity": "warning", "check": "no-adr", "tr": tr,
                           "message": f"{tr} has no ADR covering it"})
        if gdds.get(tr) and tr_adrs and not tr_stories:
            issues.append({"severity": "warning", "check": "no-story", "tr": tr,
                           "message": f"{tr} has an ADR but no story implements it"})
        if tr_adrs and all(item["status"] != "Accepted" for item in tr_adrs):
            issues.append({"severity": "warning", "check": "adr-not-accepted", "tr": tr,
                           "message": f"{tr} is covered only by non-Accepted ADRs: "
                                      + ", ".join(f"{i['adr']} ({i['status']})" for i in tr_adrs)})
        for test in missing_tests:
            issues.append({"severity": "error", "check": "missing-test", "tr": tr,
                           "message": f"{tr} cites a test file that does not exist: {test}"})

    complete = sum(1 for chain in chains.values() if chain["complete"])
    return {
        "chains": chains,
        "issues": issues,
        "summary": {
            "total_trs": len(all_trs),
            "complete": complete,
            "percent": round(100 * complete / len(all_trs), 1) if all_trs else 0.0,
            "no_adr": sum(1 for issue in issues if issue["check"] == "no-adr"),
            "no_story": sum(1 for issue in issues if issue["check"] == "no-story"),
            "missing_test": sum(1 for issue in issues if issue["check"] == "missing-test"),
            "orphan_tr": sum(1 for issue in issues if issue["check"] == "orphan-tr"),
        },
    }


def section_status(lines: list[str]) -> str:
    for line in lines[:15]:
        match = re.search(r"\*\*?Status\*?\*?:\s*([A-Za-z -]+)", line)
        if match:
            return match.group(1).strip()
    return ""


def impact(root: Path, adr: str) -> int:
    data = build(root)
    affected = [
        chain for chain in data["chains"].values()
        if any(item["adr"].lower() == adr.lower() for item in chain["adrs"])
    ]
    print(f"{adr}: {len(affected)} requirement(s) depend on it")
    for chain in affected:
        print(
            f"- {chain['tr']} → {', '.join(chain['gdds']) or 'no GDD'} "
            f"→ stories: {len(chain['stories'])}, tests: {len(chain['tests'])}"
        )
    if affected:
        print("If it is superseded or deprecated, re-cover these requirements.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the architecture traceability chain.")
    parser.add_argument("command", nargs="?", default="check", choices=("check", "impact"))
    parser.add_argument("adr", nargs="?")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if args.command == "impact":
        if not args.adr:
            raise SystemExit("arch-chain: impact needs an ADR id, e.g. impact ADR-0003")
        return impact(root, args.adr)

    data = build(root)
    errors = sum(1 for issue in data["issues"] if issue["severity"] == "error")
    warnings = sum(1 for issue in data["issues"] if issue["severity"] == "warning")
    if args.json:
        print(json.dumps({"summary": data["summary"], "issues": data["issues"], "chains": data["chains"]}, indent=2))
    else:
        summary = data["summary"]
        print(
            f"arch-chain: {summary['total_trs']} TR(s), full chain {summary['complete']} "
            f"({summary['percent']}%) — {errors} error, {warnings} warning"
        )
        print(
            f"NO ADR: {summary['no_adr']} · NO STORY: {summary['no_story']} · "
            f"MISSING TEST: {summary['missing_test']} · ORPHAN TR: {summary['orphan_tr']}"
        )
        for issue in data["issues"]:
            print(f"{issue['severity'].upper():8} {issue['check']}: {issue['message']}")
    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
