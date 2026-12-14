#!/usr/bin/env python3
"""Design review ledger: stable findings across reviews of one GDD.

The review log is prose; this ledger is its machine view. Each finding gets a
fingerprint that survives re-wording of the surrounding report, so a re-review
can say deterministically whether a prior blocking item was resolved, is
recurring, or reopened instead of trusting a hand-written
"Prior verdict resolved: Yes/No".

Usage:
    python3 .claude/scripts/design-review-ledger.py diff design/gdd/reviews/combat-review.json
    python3 .claude/scripts/design-review-ledger.py diff NEW.json --write
    python3 .claude/scripts/design-review-ledger.py status
    python3 .claude/scripts/design-review-ledger.py status design/gdd/combat.md

Ledger schema (id/fingerprint/first_seen/reviews_open are filled by diff):
{
  "doc": "design/gdd/combat.md",
  "review_id": "DR-2026-12-14",
  "date": "2026-12-14",
  "mode": "full",
  "workflow": "standard",
  "verdict": "NEEDS REVISION",
  "scope_signal": "M",
  "findings": [
    {"section": "Formulas", "severity": "blocking", "title": "...",
     "quote": "...", "status": "open"}
  ]
}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

OPEN_STATUSES = {"open", "reopened"}
CLOSED_STATUSES = {"fixed", "resolved"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def fingerprint(finding: dict) -> str:
    key = "|".join(
        [
            normalize(finding.get("section", "")),
            normalize(finding.get("severity", "")),
            normalize(finding.get("title", "")),
        ]
    )
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"design-review-ledger: {path} is not a JSON object")
    data.setdefault("findings", [])
    return data


def prepare(ledger: dict) -> dict:
    date = ledger.get("date", "")
    for index, finding in enumerate(ledger["findings"], 1):
        finding.setdefault("fingerprint", fingerprint(finding))
        finding.setdefault("id", f"DR-{date}-F{index:02d}")
        finding.setdefault("status", "open")
        finding.setdefault("first_seen", date)
        finding.setdefault("last_seen", date)
        finding.setdefault("reviews_open", 1)
        finding.setdefault("severity", "recommended")
    return ledger


def latest(root: Path, exclude: Path | None = None) -> Path | None:
    candidates = sorted((root / "design/gdd/reviews").glob("*.json"))
    if exclude is not None:
        candidates = [path for path in candidates if path.resolve() != exclude]
    return candidates[-1] if candidates else None


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        try:
            root = new_path.resolve().parents[3]
        except IndexError:
            root = Path(".")
        previous_path = latest(root, exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    prev_map = {item["fingerprint"]: item for item in (previous or {}).get("findings", [])}
    date = new.get("date", "")
    counts: dict[str, int] = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()

    for finding in new["findings"]:
        fp = finding["fingerprint"]
        seen.add(fp)
        prior = prev_map.get(fp)
        if prior is None:
            finding["transition"] = "new"
            finding["reviews_open"] = 1
        else:
            prior_status = str(prior.get("status", "open"))
            finding["first_seen"] = prior.get("first_seen", date)
            finding["reviews_open"] = int(prior.get("reviews_open", 1)) + 1
            if prior_status in CLOSED_STATUSES:
                finding["transition"] = "reopened"
                finding["status"] = "open"
            else:
                finding["transition"] = "recurring"
                finding["status"] = prior_status if prior_status == "waived" else "open"
            finding["history"] = list(prior.get("history", [])) + [finding["transition"]]
        finding["last_seen"] = date
        counts[finding["transition"]] += 1
        summary.append(
            f"{finding['transition'].upper():9} {finding['id']} "
            f"[{finding['severity']}] {finding.get('title', '')} "
            f"(open {finding['reviews_open']} review(s))"
        )

    for fp, prior in prev_map.items():
        if fp in seen or prior.get("status") not in OPEN_STATUSES:
            continue
        entry = dict(prior)
        entry.update(status="resolved", transition="resolved", last_seen=date, resolved_in=date)
        entry["history"] = list(prior.get("history", [])) + ["resolved"]
        new["findings"].append(entry)
        counts["resolved"] += 1
        summary.append(f"RESOLVED  {entry['id']} [{entry['severity']}] {entry.get('title', '')}")

    prior_open = [
        item for item in (previous or {}).get("findings", [])
        if str(item.get("status", "open")) in OPEN_STATUSES
    ]
    all_resolved = all(
        not any(
            entry["fingerprint"] == item["fingerprint"] and entry["status"] in OPEN_STATUSES
            for entry in new["findings"]
        )
        for item in prior_open
    )
    prior_verdict = str((previous or {}).get("verdict", "")).upper()
    new["prior_resolved"] = bool(
        previous
        and prior_verdict not in ("", "APPROVED")
        and str(new.get("verdict", "")).upper() == "APPROVED"
        and all_resolved
    )
    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")},
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "prior_resolved": new["prior_resolved"], "summary": summary}, indent=2))
    else:
        print(f"## Design review ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **{key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")}
            )
        )
        for line in summary:
            print(f"- {line}")
        print(f"PRIOR VERDICT RESOLVED: {'Yes' if new['prior_resolved'] else 'No'}")
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, doc: str | None, as_json: bool) -> int:
    directory = root / "design/gdd/reviews"
    if doc:
        stem = Path(doc).stem
        candidates = sorted(directory.glob(f"{stem}-review*.json"))
        path = candidates[-1] if candidates else None
    else:
        path = latest(root)
    if not path:
        raise SystemExit("design-review-ledger: no review ledger found")
    ledger = prepare(load(path))
    open_findings = [
        item for item in ledger["findings"] if item["status"] not in CLOSED_STATUSES
    ]
    open_findings.sort(key=lambda item: (item["severity"] != "blocking", -int(item.get("reviews_open", 1))))
    if as_json:
        print(json.dumps({"ledger": str(path), "open": open_findings}, indent=2))
    else:
        print(f"Ledger: {path}  ({len(open_findings)} open)")
        for item in open_findings:
            print(
                f"- {item['id']} [{item['severity']}] {item.get('section', '')}: "
                f"{item.get('title', '')} (open {item.get('reviews_open', 1)} review(s))"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Design review ledger operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify findings against the previous review")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="list open findings")
    status_parser.add_argument("doc", nargs="?")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    return status(Path(args.root).resolve(), args.doc, args.json)


if __name__ == "__main__":
    sys.exit(main())
