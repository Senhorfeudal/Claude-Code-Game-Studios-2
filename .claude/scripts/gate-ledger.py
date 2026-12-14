#!/usr/bin/env python3
"""Gate ledger, deterministic verdict engine and report contract check.

/gate-check produces a markdown report and a JSON ledger. This script keeps the
ledger honest: it classifies each checklist item against the previous run of the
same gate (new / recurring / reopened / resolved, with aging), recomputes the
verdict from the items by the skill's own precedence (FAIL > CONCERNS >
NOT ASSESSED > PASS), decides whether the CONCERNS override may be offered, and
validates a written report against its contract.

Usage:
    python3 .claude/scripts/gate-ledger.py diff production/gate-checks/gate-production-2026-12-14.json
    python3 .claude/scripts/gate-ledger.py diff NEW.json --write
    python3 .claude/scripts/gate-ledger.py verdict production/gate-checks/gate-production-2026-12-14.json
    python3 .claude/scripts/gate-ledger.py contract production/gate-checks/gate-production-2026-12-14.md
    python3 .claude/scripts/gate-ledger.py status
    python3 .claude/scripts/gate-ledger.py dashboard

Exit codes: 0 clean, 1 FAIL verdict, 2 NOT ASSESSED verdict, 3 declared verdict
disagrees with the computed one, 4 report contract violation (with --strict).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

VERDICT_ORDER = {"PASS": 0, "NOT ASSESSED": 1, "CONCERNS": 2, "FAIL": 3}
ITEM_FAIL = {"fail"}
ITEM_CONCERNS = {"concerns"}
ITEM_UNKNOWN = {"not-assessed", "manual"}
ITEM_PASS = {"pass", "na"}
DIRECTOR_VERDICTS = {
    "READY": "pass",
    "CONCERNS": "concerns",
    "NOT READY": "fail",
    "NOT ASSESSED": "not-assessed",
}
REPORT_SECTIONS = (
    "Required Artifacts",
    "Quality Checks",
    "Blockers",
    "Recommendations",
    "Verdict",
    "Chain-of-Verification",
)


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"gate-ledger: {path} is not a JSON object")
    data.setdefault("items", [])
    return data


def item_key(item: dict) -> str:
    return "|".join(
        [
            str(item.get("kind", "")),
            re.sub(r"\s+", " ", str(item.get("name", ""))).strip().lower(),
        ]
    )


def prepare(ledger: dict) -> dict:
    date = ledger.get("date", "")
    for index, item in enumerate(ledger["items"], 1):
        item.setdefault("id", f"GATE-{date}-I{index:02d}")
        item.setdefault("kind", "artifact")
        item.setdefault("status", "manual")
        item.setdefault("required", True)
        item.setdefault("first_seen", date)
        item.setdefault("runs_open", 0)
    return ledger


def latest(root: Path, gate: str | None = None, exclude: Path | None = None) -> Path | None:
    pattern = f"gate-{gate}-*.json" if gate else "gate-*.json"
    candidates = sorted((root / "production/gate-checks").glob(pattern))
    if exclude is not None:
        candidates = [path for path in candidates if path.resolve() != exclude]
    return candidates[-1] if candidates else None


def effective_verdict(ledger: dict) -> dict:
    """Apply the skill's precedence to the items and director verdicts."""
    statuses = [str(item.get("status", "manual")).lower() for item in ledger["items"]]
    for verdict in (ledger.get("directors") or {}).values():
        mapped = DIRECTOR_VERDICTS.get(str(verdict).strip().upper())
        if mapped:
            statuses.append(mapped)
    has_fail = any(status in ITEM_FAIL for status in statuses)
    has_concerns = any(status in ITEM_CONCERNS for status in statuses)
    required_unknown = [
        item
        for item in ledger["items"]
        if item.get("required", True)
        and str(item.get("status", "")).lower() in ITEM_UNKNOWN
    ]
    has_unknown = bool(required_unknown)
    if has_fail:
        verdict = "FAIL"
    elif has_concerns:
        verdict = "CONCERNS"
    elif has_unknown:
        verdict = "NOT ASSESSED"
    else:
        verdict = "PASS"
    override_allowed = verdict == "CONCERNS" and not required_unknown
    return {
        "verdict": verdict,
        "override_allowed": override_allowed,
        "unknown_required": [item.get("name", item["id"]) for item in required_unknown],
        "declared": str(ledger.get("verdict", "")).upper() or None,
    }


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        try:
            root = new_path.resolve().parents[2]
        except IndexError:
            root = Path(".")
        previous_path = latest(root, gate=new.get("gate"), exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    prev_map = {item_key(item): item for item in (previous or {}).get("items", [])}
    date = new.get("date", "")
    counts: dict[str, int] = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()

    for item in new["items"]:
        key = item_key(item)
        seen.add(key)
        prior = prev_map.get(key)
        status = str(item["status"]).lower()
        if prior is None:
            item["transition"] = "new"
            item["runs_open"] = 0 if status in ITEM_PASS else 1
        else:
            item["first_seen"] = prior.get("first_seen", date)
            prior_status = str(prior.get("status", "")).lower()
            prior_runs = int(prior.get("runs_open", 0))
            if prior_status not in ITEM_PASS:
                prior_runs = max(prior_runs, 1)
            if status in ITEM_PASS:
                item["transition"] = "resolved" if prior_status not in ITEM_PASS else "unchanged"
                item["runs_open"] = 0
            elif prior_status in ITEM_PASS:
                item["transition"] = "reopened"
                item["runs_open"] = prior_runs + 1
            else:
                item["transition"] = "recurring"
                item["runs_open"] = prior_runs + 1
        counts[item["transition"]] += 1
        if item["transition"] not in ("unchanged",):
            summary.append(
                f"{item['transition'].upper():9} {item['id']} [{item['status']}] "
                f"{item.get('name', '')} (open {item['runs_open']} run(s))"
            )

    resolved = []
    for key, prior in prev_map.items():
        if key in seen or str(prior.get("status", "")).lower() in ITEM_PASS:
            continue
        entry = dict(prior)
        entry.update(status="pass", transition="resolved", resolved_in=date, runs_open=0)
        new["items"].append(entry)
        resolved.append(entry)
        counts["resolved"] += 1
        summary.append(f"RESOLVED  {entry['id']} {entry.get('name', '')}")

    previous_risks = {
        risk.get("item"): risk for risk in (previous or {}).get("accepted_risks", [])
    }
    carried = []
    for risk in previous_risks.values():
        matching = next(
            (item for item in new["items"] if item["id"] == risk.get("item")), None
        )
        if matching and str(matching.get("status", "")).lower() not in ITEM_PASS:
            carried.append({**risk, "still_open": True})
    if carried:
        new["accepted_risks"] = carried + [
            risk for risk in new.get("accepted_risks", [])
            if risk.get("item") not in {entry["item"] for entry in carried}
        ]

    computed = effective_verdict(new)
    new["computed"] = computed
    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")},
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "computed": computed, "summary": summary}, indent=2))
    else:
        print(f"## Gate ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **{key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")}
            )
        )
        for line in summary:
            print(f"- {line}")
        if carried:
            print(f"- {len(carried)} previously accepted risk(s) still open")
        print(f"COMPUTED VERDICT: {computed['verdict']}")
        if write:
            print(f"Wrote {new_path}")
    return 0


def verdict(path: Path, as_json: bool) -> int:
    ledger = prepare(load(path))
    computed = effective_verdict(ledger)
    if as_json:
        print(json.dumps(computed, indent=2))
    else:
        print(f"VERDICT: {computed['verdict']}")
        print(
            "OVERRIDE: "
            + ("may be offered (CONCERNS, every required check assessed)"
               if computed["override_allowed"]
               else "not offered")
        )
        if computed["unknown_required"]:
            print("NOT ASSESSED (required): " + ", ".join(computed["unknown_required"]))
        if computed["declared"] and computed["declared"] != computed["verdict"]:
            print(
                f"MISMATCH: the ledger declares {computed['declared']} but the items "
                f"compute {computed['verdict']}"
            )
    if computed["declared"] and computed["declared"] != computed["verdict"]:
        return 3
    return {"PASS": 0, "NOT ASSESSED": 2, "CONCERNS": 0, "FAIL": 1}[computed["verdict"]]


def contract(path: Path, strict: bool) -> int:
    text = path.read_text(encoding="utf-8", errors="replace")
    problems: list[str] = []
    for section in REPORT_SECTIONS:
        if not re.search(rf"^#+\s+.*{re.escape(section)}", text, re.MULTILINE | re.IGNORECASE):
            problems.append(f"missing section: {section}")
    verdict_match = re.search(r"^#+\s*Verdict:\s*(PASS|CONCERNS|FAIL|NOT ASSESSED)", text, re.MULTILINE | re.IGNORECASE)
    verdict = verdict_match.group(1).upper() if verdict_match else None
    if verdict is None:
        problems.append("no 'Verdict: PASS|CONCERNS|FAIL|NOT ASSESSED' line")
    artifacts = text.split("### Quality Checks", 1)[0]
    unchecked = re.findall(r"^\s*-\s*\[ \]", artifacts, re.MULTILINE)
    manual = re.findall(r"^\s*-\s*\[\?\]", text, re.MULTILINE)
    blockers = text.split("### Blockers", 1)[1].split("### Recommendations", 1)[0] if "### Blockers" in text and "### Recommendations" in text else ""
    blocker_items = [
        line for line in blockers.splitlines()
        if re.match(r"^\s*(?:\d+\.|[-*])\s+\S", line) and "none" not in line.lower()
    ]
    if verdict == "PASS":
        if unchecked:
            problems.append(f"PASS with {len(unchecked)} unchecked artifact(s)")
        if manual:
            problems.append(f"PASS with {len(manual)} MANUAL CHECK item(s)")
        if "MISSING" in artifacts.upper():
            problems.append("PASS with a MISSING artifact")
        if blocker_items:
            problems.append(f"PASS with {len(blocker_items)} blocker(s) listed")
    if verdict == "FAIL" and not blocker_items:
        problems.append("FAIL without a listed blocker")
    if verdict == "NOT ASSESSED" and "NOT ASSESSED" not in blockers.upper():
        problems.append("NOT ASSESSED verdict without naming the check in Blockers")
    if not re.search(r"Chain-of-Verification:\s*\d+\s*questions?", text, re.IGNORECASE):
        problems.append("missing 'Chain-of-Verification: [N] questions checked' note")

    if problems:
        print(f"CONTRACT: {len(problems)} problem(s) in {path}")
        for problem in problems:
            print(f"- {problem}")
        return 1 if strict else 0
    print(f"CONTRACT: OK ({path.name}, verdict {verdict})")
    return 0


def status(root: Path, as_json: bool) -> int:
    path = latest(root)
    if not path:
        raise SystemExit("gate-ledger: no production/gate-checks/gate-*.json found")
    ledger = prepare(load(path))
    open_items = [
        item for item in ledger["items"] if str(item.get("status", "")).lower() not in ITEM_PASS
    ]
    open_items.sort(key=lambda item: (-int(item.get("runs_open", 0)), item.get("name", "")))
    if as_json:
        print(json.dumps({"ledger": str(path), "open": open_items}, indent=2))
    else:
        print(f"Ledger: {path}  ({len(open_items)} open)")
        for item in open_items:
            print(
                f"- {item['id']} [{item['status']}] {item.get('name', '')} "
                f"(open {item.get('runs_open', 0)} run(s))"
            )
    return 0


def dashboard(root: Path, as_json: bool) -> int:
    files = sorted((root / "production/gate-checks").glob("gate-*.json"))
    rows = []
    for path in files:
        try:
            ledger = prepare(load(path))
        except (json.JSONDecodeError, OSError):
            continue
        computed = effective_verdict(ledger)
        rows.append(
            {
                "gate": ledger.get("gate", ""),
                "date": ledger.get("date", ""),
                "file": path.name,
                "declared": computed["declared"],
                "computed": computed["verdict"],
                "override_allowed": computed["override_allowed"],
                "open": sum(
                    1 for item in ledger["items"]
                    if str(item.get("status", "")).lower() not in ITEM_PASS
                ),
                "blocking": sum(
                    1 for item in ledger["items"]
                    if str(item.get("status", "")).lower() in ITEM_FAIL
                ),
            }
        )
    if as_json:
        print(json.dumps(rows, indent=2))
        return 0
    print("| Gate | Date | Declared | Computed | Override | Open | Blocking |")
    print("|---|---|---|---|---|---|---|")
    for row in rows:
        print(
            f"| {row['gate'] or '?'} | {row['date']} | {row['declared'] or '-'} | "
            f"{row['computed']} | {'yes' if row['override_allowed'] else 'no'} | "
            f"{row['open']} | {row['blocking']} |"
        )
    if not rows:
        print("(no gate ledgers yet)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate ledger operations for /gate-check.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify items against the previous run")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    verdict_parser = sub.add_parser("verdict", help="recompute the verdict from the items")
    verdict_parser.add_argument("ledger")
    verdict_parser.add_argument("--json", action="store_true")

    contract_parser = sub.add_parser("contract", help="validate a gate report against its contract")
    contract_parser.add_argument("report")
    contract_parser.add_argument("--strict", action="store_true")

    status_parser = sub.add_parser("status", help="open items of the latest ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    dashboard_parser = sub.add_parser("dashboard", help="all gate ledgers at a glance")
    dashboard_parser.add_argument("--root", default=".")
    dashboard_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    if args.command == "verdict":
        return verdict(Path(args.ledger).resolve(), args.json)
    if args.command == "contract":
        return contract(Path(args.report).resolve(), args.strict)
    if args.command == "status":
        return status(Path(args.root).resolve(), args.json)
    return dashboard(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
