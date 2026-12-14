#!/usr/bin/env python3
"""Reusable sector profile so a /spy re-scan starts from what is already known.

A re-scan should not start from zero: the sources a previous scan opened, the
findings that keep coming back and the number of scans that fed them are the
starting list. This script keeps that list, one JSON profile per sector, under
`design/external-scan-profiles/<sector-slug>.json`. It is a starting list,
never evidence: every source is re-checked before it is cited. It only reads a
scan and only writes the profile; it never edits a GDD or a scan file.

Profile schema:
    {
      "sector": "roguelike deckbuilders",  # as given; the file name is its slug
      "updated": "2026-12-14",            # last profile write
      "sources": [
        {"id": "S1", "url": "https://...", "title": "[...]",
         "date": "2026-06-01",             # from the scan recency
         "evidence_strength": "High",      # High | Medium | Low
         "status": "active"}             # active | stale | dead
      ],
      "recurring_findings": [
        {"type": "IMPROVEMENT", "text": "[...]", "count": 2,
         "first_seen": "2026-12-14", "last_seen": "2026-12-14"}
      ],
      "scans": 2
    }

`update` merges the scan's sources by URL (a known URL keeps its id and
refreshes its title, date, evidence and status), maps a scan source status
ok→active, blocked→stale, dead→dead, bumps `scans`, and counts the scan's
proposals as findings (`count` is how many scans reported one; `seed` prints
only count >= 2 as recurring). A relative `--scan` path resolves against
`--root`. A source date comes from the scan recency (ISO date, month, year or
"N days/weeks/months/years ago"), falling back to the scan date and then today.

`seed` prints the active sources as the starting list for a new scan, with the
stale and dead ones named separately. `age` marks sources older than `--days`
as stale (a dead source stays dead). `show` prints one profile.

Usage:
    python3 .claude/scripts/sector-profile.py update \\
        --sector "roguelike deckbuilders" --scan design/external-scan.json
    python3 .claude/scripts/sector-profile.py show \\
        --sector "roguelike deckbuilders" --json
    python3 .claude/scripts/sector-profile.py seed --sector "roguelike deckbuilders"
    python3 .claude/scripts/sector-profile.py age --days 180

Exit codes: 0 done, 1 profile/slug/scan error, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

PROFILE_DIR = "design/external-scan-profiles"
STATUSES = ("active", "stale", "dead")
SCAN_STATUS = {"ok": "active", "blocked": "stale", "dead": "dead"}
DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
YEAR = re.compile(r"\b(\d{4})\b")
RELATIVE = re.compile(r"(\d+)\s*(day|week|month|year)s?\s+ago", re.IGNORECASE)
RELATIVE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
SOURCE_ID = re.compile(r"S(\d+)$")


def slug(name: str) -> str:
    """Kebab-case id used in the profile file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("sector-profile: the sector name has no usable characters")
    return value


def profile_path(root: Path, sector: str) -> Path:
    return root / PROFILE_DIR / f"{slug(sector)}.json"


def display(path: Path, root: Path) -> str:
    """Project-relative path when it lives under the root, absolute otherwise."""
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def new_profile(sector: str) -> dict:
    return {
        "sector": sector,
        "updated": "",
        "sources": [],
        "recurring_findings": [],
        "scans": 0,
    }


def load(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"sector-profile: no profile at {path} (run update first)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"sector-profile: cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"sector-profile: {path} is not a JSON object")
    data.setdefault("sector", "")
    data.setdefault("updated", "")
    data.setdefault("sources", [])
    data.setdefault("recurring_findings", [])
    data.setdefault("scans", 0)
    return data


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_date(text: object, today: date) -> date | None:
    """Best-effort date from a scan recency: ISO date, month, year or relative text."""
    value = str(text or "")
    match = DATE.search(value)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    match = MONTH.search(value)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), 1)
        except ValueError:
            return None
    match = RELATIVE.search(value)
    if match:
        days = int(match.group(1)) * RELATIVE_DAYS[match.group(2).lower()]
        return today - timedelta(days=days)
    match = YEAR.search(value)
    if match:
        return date(int(match.group(1)), 1, 1)
    return None


def iso_date(text: object) -> date | None:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def normalize_url(url: str) -> str:
    """Merge key: surrounding whitespace and a trailing slash are not a new source."""
    return url.strip().rstrip("/")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def next_id(sources: list[dict]) -> str:
    numbers = [
        int(match.group(1))
        for source in sources
        if (match := SOURCE_ID.match(str(source.get("id", ""))))
    ]
    return f"S{max(numbers, default=0) + 1}"


def source_line(source: dict) -> str:
    title = f"  {source['title']}" if source.get("title") else ""
    date_text = source.get("date") or "no date"
    strength = source.get("evidence_strength") or "-"
    return (
        f"{source.get('id') or '?'} {source.get('url') or '(no url)'}"
        f"{title}  ({date_text}, {strength})"
    )


def update(root: Path, sector: str, scan_arg: str) -> int:
    scan_path = Path(scan_arg)
    if not scan_path.is_absolute():
        scan_path = root / scan_path
    try:
        scan = json.loads(scan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"sector-profile: cannot read scan {scan_path}: {error}") from error
    if not isinstance(scan, dict) or not isinstance(scan.get("sources"), list):
        raise SystemExit(
            f"sector-profile: {scan_path} has no sources list; "
            "expected design/external-scan.json"
        )

    path = profile_path(root, sector)
    data = load(path) if path.is_file() else new_profile(sector)
    today = date.today()
    scanned = parse_date(scan.get("scanned", ""), today) or today
    by_url = {
        normalize_url(str(source.get("url", ""))): source
        for source in data["sources"]
        if source.get("url")
    }

    added = refreshed = 0
    for source in scan["sources"]:
        if not isinstance(source, dict):
            continue
        url = str(source.get("url", "")).strip()
        if not url:
            continue
        key = normalize_url(url)
        strength = str(source.get("evidence_strength", "")).strip() or "Low"
        source_date = (parse_date(source.get("recency", ""), today) or scanned).isoformat()
        status = SCAN_STATUS.get(str(source.get("status", "")).strip().lower(), "active")
        title = str(source.get("title", "")).strip()
        known = by_url.get(key)
        if known is None:
            known = {
                "id": next_id(data["sources"]),
                "url": url,
                "title": title,
                "date": source_date,
                "evidence_strength": strength,
                "status": status,
            }
            data["sources"].append(known)
            by_url[key] = known
            added += 1
        else:
            if title:
                known["title"] = title
            known["date"] = source_date
            known["evidence_strength"] = strength
            known["status"] = status
            refreshed += 1

    findings = {
        (str(item.get("type", "")), normalize_text(str(item.get("text", "")))): item
        for item in data["recurring_findings"]
    }
    new_findings = 0
    for proposal in scan.get("proposals") or []:
        if not isinstance(proposal, dict):
            continue
        text = str(proposal.get("proposal", "")).strip()
        if not text:
            continue
        kind = str(proposal.get("type", "")).strip()
        key = (kind, normalize_text(text))
        known = findings.get(key)
        if known is not None:
            known["count"] = int(known.get("count", 1)) + 1
            known["last_seen"] = today.isoformat()
        else:
            known = {
                "type": kind,
                "text": text,
                "count": 1,
                "first_seen": today.isoformat(),
                "last_seen": today.isoformat(),
            }
            data["recurring_findings"].append(known)
            findings[key] = known
            new_findings += 1

    previous_scans = int(data.get("scans") or 0)
    data["scans"] = previous_scans + 1
    data["updated"] = today.isoformat()
    save(path, data)

    print(f"update: {display(path, root)}")
    print(f"- sources: {added} added, {refreshed} refreshed ({len(data['sources'])} known)")
    print(f"- findings: {new_findings} new ({len(data['recurring_findings'])} tracked)")
    print(f"- scans: {previous_scans} -> {data['scans']}")
    return 0


def show(root: Path, sector: str, as_json: bool) -> int:
    path = profile_path(root, sector)
    data = load(path)
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    counts = {
        status: sum(1 for source in data["sources"] if source.get("status") == status)
        for status in STATUSES
    }
    print(f"Sector profile: {data.get('sector') or sector}  ({display(path, root)})")
    print(
        f"  Updated: {data.get('updated') or '-'} · Scans: {data.get('scans', 0)} · "
        f"Sources: {len(data['sources'])} ({counts['active']} active, "
        f"{counts['stale']} stale, {counts['dead']} dead)"
    )
    for source in data["sources"]:
        print(f"    [{source.get('status') or 'active'}] {source_line(source)}")
    print(f"  Recurring findings ({len(data['recurring_findings'])}):")
    if not data["recurring_findings"]:
        print("    (none)")
    for finding in data["recurring_findings"]:
        print(
            f"    [{finding.get('type') or '?'}] {finding.get('text', '')} "
            f"({finding.get('count', 1)} scan(s), last {finding.get('last_seen') or '-'})"
        )
    return 0


def seed(root: Path, sector: str) -> int:
    path = profile_path(root, sector)
    data = load(path)
    groups = {
        status: [
            source for source in data["sources"] if (source.get("status") or "active") == status
        ]
        for status in STATUSES
    }
    unknown = [
        source
        for source in data["sources"]
        if (source.get("status") or "active") not in STATUSES
    ]
    print(
        f"Starting list for {data.get('sector') or sector} "
        f"(profile {display(path, root)}, updated {data.get('updated') or '-'}):"
    )
    labels = (
        ("active", "Active sources (start here; re-check each before citing)"),
        ("stale", "Stale sources (re-open or drop; do not cite without re-checking)"),
        ("dead", "Dead sources (never cite)"),
    )
    for status, label in labels:
        entries = groups[status] + (unknown if status == "dead" else [])
        print(f"{label}:")
        if not entries:
            print("  (none)")
        for source in entries:
            print(f"  {source_line(source)}")
    recurring = [
        finding
        for finding in data["recurring_findings"]
        if int(finding.get("count", 1)) >= 2
    ]
    print("Recurring findings (seen in 2+ scans):")
    if not recurring:
        print("  (none)")
    for finding in recurring:
        print(
            f"  [{finding.get('type') or '?'}] {finding.get('text', '')} "
            f"({finding.get('count')} scans)"
        )
    print("Every source above is a lead, not evidence: open it again before citing it.")
    return 0


def age(root: Path, days: int) -> int:
    if days < 0:
        raise SystemExit("sector-profile: --days must be 0 or more")
    directory = root / PROFILE_DIR
    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not files:
        print(f"age: no profile under {PROFILE_DIR}")
        return 0
    today = date.today()
    total = 0
    for path in files:
        data = load(path)
        marked = undated = 0
        for source in data["sources"]:
            if source.get("status") == "dead":
                continue
            parsed = iso_date(source.get("date"))
            if parsed is None:
                undated += 1
                continue
            source_age = (today - parsed).days
            if source_age > days and source.get("status") != "stale":
                source["status"] = "stale"
                marked += 1
                print(
                    f"- {source.get('id') or '?'} {source.get('url') or ''}: "
                    f"{source_age} day(s) old -> stale"
                )
        if marked:
            data["updated"] = today.isoformat()
            save(path, data)
        total += marked
        note = f", {undated} undated" if undated else ""
        print(f"{data.get('sector') or path.stem}: {marked} source(s) marked stale{note}")
    print(f"age: {total} source(s) stale after {days} day(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reusable sector profile for /spy re-scans.")
    sub = parser.add_subparsers(dest="command", required=True)

    update_parser = sub.add_parser("update", help="merge a scan into the sector profile")
    update_parser.add_argument("--sector", required=True)
    update_parser.add_argument("--scan", required=True, help="design/external-scan.json")
    update_parser.add_argument("--root", default=".")

    show_parser = sub.add_parser("show", help="print one sector profile")
    show_parser.add_argument("--sector", required=True)
    show_parser.add_argument("--json", action="store_true")
    show_parser.add_argument("--root", default=".")

    seed_parser = sub.add_parser("seed", help="starting list for a new scan")
    seed_parser.add_argument("--sector", required=True)
    seed_parser.add_argument("--root", default=".")

    age_parser = sub.add_parser("age", help="mark sources older than --days as stale")
    age_parser.add_argument("--days", type=int, default=180)
    age_parser.add_argument("--root", default=".")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "update":
        return update(root, args.sector, args.scan)
    if args.command == "show":
        return show(root, args.sector, args.json)
    if args.command == "seed":
        return seed(root, args.sector)
    return age(root, args.days)


if __name__ == "__main__":
    sys.exit(main())
