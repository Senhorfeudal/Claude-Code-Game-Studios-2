#!/usr/bin/env python3
"""Deterministic evidence strength for an external scan.

Every source is scored from three documented factors:

- recency (0-2): within 12 months = 2, within 3 years = 1, older or no
  parseable date = 0. Measured against the scan's own `Scanned:` date when it
  has one, else today, so re-scoring an old scan does not change the weights.
- source type (0-2): official docs, repository or engine reference = 2,
  developer write-up = 1, forum / Q&A / listicle = 0. Read from the URL host;
  an unclassified host counts as a developer write-up.
- corroboration (0-2): +1 per other source that states the same key terms,
  capped at 2. Key terms are the title words (lowercase, 4+ characters,
  stopwords and a naive plural removed); two sources corroborate when the
  Jaccard overlap of their key-term sets is at least 0.5. A dead source never
  corroborates.

The total maps to High (>= 5), Medium (3-4) or Low (<= 2). A lone source
reaches at most 4 (Medium): High needs corroboration.

A proposal's strength is the minimum of its evidence sources (High > Medium >
Low). No evidence, or an unknown evidence id, makes it Low.

Usage:
    python3 .claude/scripts/source-score.py --scan design/external-scan.json
    python3 .claude/scripts/source-score.py --scan design/external-scan.md --md
    python3 .claude/scripts/source-score.py --scan design/external-scan.json --json
    python3 .claude/scripts/source-score.py --scan design/external-scan.json --write

`--md` reads the markdown tables of design/external-scan.md instead of the
JSON and is read-only. `--write` updates the scan JSON in place: each source's
`evidence_strength`, and a proposal's `confidence` only when it sits above the
computed strength (or is missing) - a proposal is never upgraded above its
weakest source. Without `--write` nothing is written.

Exit codes: 0 done, 1 scan error, 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

HIGH_MIN = 5
MEDIUM_MIN = 3
MAX_CORROBORATION = 2
CORROBORATION_OVERLAP = 0.5
KEY_TERM_MIN = 4
STRENGTH_RANK = {"High": 3, "Medium": 2, "Low": 1}

DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
YEAR = re.compile(r"\b(\d{4})\b")
RELATIVE = re.compile(r"(\d+)\s*(day|week|month|year)s?\s+ago", re.IGNORECASE)
RELATIVE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}

DOC_PREFIXES = ("docs.", "developer.", "api.", "learn.", "reference.")
REPOSITORY_HOSTS = (
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "codeberg.org",
    "sourceforge.net",
    "sr.ht",
    "savannah.gnu.org",
)
OFFICIAL_HOSTS = (
    "godotengine.org",
    "unity.com",
    "unity3d.com",
    "unrealengine.com",
    "epicgames.com",
    "python.org",
    "mozilla.org",
    "microsoft.com",
    "apple.com",
    "android.com",
    "w3.org",
    "khronos.org",
    "rust-lang.org",
    "go.dev",
    "nodejs.org",
    "typescriptlang.org",
)
FORUM_HOSTS = (
    "reddit.com",
    "stackoverflow.com",
    "stackexchange.com",
    "superuser.com",
    "serverfault.com",
    "quora.com",
    "news.ycombinator.com",
    "gamedev.net",
    "indiedb.com",
    "moddb.com",
    "steamcommunity.com",
    "resetera.com",
    "neogaf.com",
    "tigsource.com",
    "buzzfeed.com",
    "listverse.com",
    "ranker.com",
)
WRITEUP_HOSTS = (
    "medium.com",
    "dev.to",
    "hashnode.com",
    "substack.com",
    "wordpress.com",
    "blogspot.com",
    "gamasutra.com",
    "gamedeveloper.com",
    "itch.io",
    "youtube.com",
    "youtu.be",
    "github.io",
)
STOPWORDS = frozenset(
    """
    a about after all also an and any are as at be because been before being
    between both but by can could did do does doing down during each few for
    from further had has have having he her here hers herself him himself his
    how i if in into is it its itself just like more most my no nor not now of
    off on once only or other our ours ourselves out over own same she should
    so some such than that the their theirs them themselves then there these
    they this those through to too under until up very was we were what when
    where which while who whom why will with would you your yours yourself
    """.split()
)


def host_of(url: str) -> str:
    value = url.strip()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    try:
        host = urlsplit(value).hostname or ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def on_domain(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def classify(url: str) -> tuple[int, str]:
    """Source type points and label, from the URL host alone."""
    host = host_of(url)
    if not host:
        return 0, "no URL"
    if host.startswith(DOC_PREFIXES) or on_domain(host, "readthedocs.io"):
        return 2, "official docs / engine reference"
    if any(on_domain(host, domain) for domain in REPOSITORY_HOSTS):
        return 2, "repository"
    if host.startswith(("forum.", "discuss.", "community.")):
        return 0, "forum / Q&A / listicle"
    if any(on_domain(host, domain) for domain in FORUM_HOSTS):
        return 0, "forum / Q&A / listicle"
    if any(on_domain(host, domain) for domain in OFFICIAL_HOSTS):
        return 2, "official docs / engine reference"
    if host.startswith("blog.") or any(on_domain(host, domain) for domain in WRITEUP_HOSTS):
        return 1, "developer write-up"
    return 1, "web write-up (unclassified)"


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


def scan_date(scan: dict) -> date | None:
    """The scan's own `Scanned:` date, so re-scoring an old scan is stable."""
    match = re.search(r"(20\d{2})-(\d{2})-(\d{2})", str(scan.get("scanned") or ""))
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def key_terms(text: str) -> set[str]:
    terms = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) < KEY_TERM_MIN or word in STOPWORDS:
            continue
        if word.endswith("s") and not word.endswith("ss") and len(word) > KEY_TERM_MIN:
            word = word[:-1]
        terms.add(word)
    return terms


def overlap(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def strength_for(total: int) -> str:
    if total >= HIGH_MIN:
        return "High"
    if total >= MEDIUM_MIN:
        return "Medium"
    return "Low"


def display(path: Path, root: Path) -> str:
    """Project-relative path when it lives under the root, absolute otherwise."""
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def load_scan(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"source-score: cannot read scan {path}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise SystemExit(
            f"source-score: {path} has no sources list; expected design/external-scan.json"
        )
    return data


def parse_md_tables(text: str) -> tuple[list[dict], list[dict]]:
    """Sources and proposals from the markdown tables, matched by header name."""
    sources: list[dict] = []
    proposals: list[dict] = []
    header: list[str] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        if header is None:
            header = [cell.lower() for cell in cells]
            continue
        row = dict(zip(header, cells, strict=False))
        if "url" in row:
            sources.append(
                {
                    "id": row.get("source", ""),
                    "url": row.get("url", ""),
                    "title": row.get("what it shows", ""),
                    "recency": row.get("recency", ""),
                    "status": "ok",
                }
            )
        elif "proposal" in row:
            evidence = [
                item
                for item in re.split(r"[,; ]+", row.get("evidence", ""))
                if item
            ]
            proposals.append(
                {
                    "id": f"P{len(proposals) + 1}",
                    "type": row.get("type", ""),
                    "proposal": row.get("proposal", ""),
                    "evidence": evidence,
                    "confidence": row.get("confidence", ""),
                }
            )
    return sources, proposals


def load_md(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SystemExit(f"source-score: cannot read scan {path}: {error}") from error
    sources, proposals = parse_md_tables(text)
    if not sources:
        raise SystemExit(f"source-score: no Sources table in {path}")
    scanned = re.search(r"Scanned:\s*(20\d{2}-\d{2}-\d{2})", text)
    return {
        "sources": sources,
        "proposals": proposals,
        "scanned": scanned.group(1) if scanned else "",
    }


def score_sources(sources: list[dict], today: date) -> list[dict]:
    labels = [str(source.get("id") or f"S{index + 1}") for index, source in enumerate(sources)]
    terms = [key_terms(str(source.get("title") or "")) for source in sources]
    results = []
    for index, source in enumerate(sources):
        corroborators = []
        for other_index, other in enumerate(sources):
            if other_index == index:
                continue
            if str(other.get("status", "")).strip().lower() == "dead":
                continue
            if overlap(terms[index], terms[other_index]) >= CORROBORATION_OVERLAP:
                corroborators.append(labels[other_index])
        parsed = parse_date(source.get("recency", ""), today)
        if parsed is None:
            recency, recency_note = 0, "no date"
        else:
            days = max((today - parsed).days, 0)
            if days <= 365:
                recency, recency_note = 2, f"{parsed.isoformat()} (within 12 months)"
            elif days <= 3 * 365:
                recency, recency_note = 1, f"{parsed.isoformat()} (within 3 years)"
            else:
                recency, recency_note = 0, f"{parsed.isoformat()} (older than 3 years)"
        source_type, type_note = classify(str(source.get("url") or ""))
        corroboration = min(len(corroborators), MAX_CORROBORATION)
        total = recency + source_type + corroboration
        results.append(
            {
                "id": labels[index],
                "url": str(source.get("url") or ""),
                "title": str(source.get("title") or ""),
                "date": parsed.isoformat() if parsed else None,
                "factors": {
                    "recency": recency,
                    "source_type": source_type,
                    "corroboration": corroboration,
                },
                "notes": {
                    "recency": recency_note,
                    "source_type": type_note,
                    "corroboration": ", ".join(corroborators) if corroborators else "-",
                },
                "total": total,
                "strength": strength_for(total),
                "corroborated_by": corroborators,
            }
        )
    return results


def score_proposals(proposals: list[dict], source_results: list[dict]) -> list[dict]:
    by_id = {result["id"]: result for result in source_results}
    results = []
    for index, proposal in enumerate(proposals):
        evidence = [str(item) for item in proposal.get("evidence") or []]
        known = [by_id[item] for item in evidence if item in by_id]
        unknown = [item for item in evidence if item not in by_id]
        weakest = (
            min(known, key=lambda result: STRENGTH_RANK[result["strength"]])
            if known
            else None
        )
        strength = weakest["strength"] if weakest else "Low"
        if unknown:
            strength = "Low"
        results.append(
            {
                "id": str(proposal.get("id") or f"P{index + 1}"),
                "type": str(proposal.get("type") or ""),
                "text": str(proposal.get("proposal") or ""),
                "evidence": evidence,
                "evidence_strength": [
                    {"id": result["id"], "strength": result["strength"]} for result in known
                ],
                "weakest": weakest["id"] if weakest else None,
                "unknown_evidence": unknown,
                "strength": strength,
            }
        )
    return results


def write_back(
    scan: dict,
    scan_path: Path,
    source_results: list[dict],
    proposal_results: list[dict],
) -> tuple[int, int]:
    sources = [source for source in scan["sources"] if isinstance(source, dict)]
    updated = 0
    for source, result in zip(sources, source_results, strict=True):
        if source.get("evidence_strength") != result["strength"]:
            source["evidence_strength"] = result["strength"]
            updated += 1
    proposals = [item for item in scan.get("proposals") or [] if isinstance(item, dict)]
    capped = 0
    for proposal, result in zip(proposals, proposal_results, strict=True):
        current = str(proposal.get("confidence") or "").strip()
        computed = result["strength"]
        if not current:
            proposal["confidence"] = computed
            capped += 1
        elif STRENGTH_RANK.get(current, 0) > STRENGTH_RANK[computed]:
            proposal["confidence"] = computed
            capped += 1
    scan_path.write_text(
        json.dumps(scan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return updated, capped


def print_report(report: dict) -> None:
    print(f"source-score: {report['scan']}  ({report['scored']})")
    print()
    print("Sources")
    if not report["sources"]:
        print("  (none)")
    for source in report["sources"]:
        factors = source["factors"]
        print(f"  {source['id']}  {source['url'] or '(no url)'}")
        print(f"    total {source['total']} -> {source['strength']}")
        print(f"    - recency {factors['recency']}: {source['notes']['recency']}")
        print(f"    - source type {factors['source_type']}: {source['notes']['source_type']}")
        print(f"    - corroboration {factors['corroboration']}: {source['notes']['corroboration']}")
    print()
    print("Proposals")
    if not report["proposals"]:
        print("  (none)")
    for proposal in report["proposals"]:
        label = f"[{proposal['type']}] " if proposal["type"] else ""
        print(f"  {proposal['id']} {label}{proposal['text']}".rstrip())
        weakest = f"weakest: {proposal['weakest']}; " if proposal["weakest"] else ""
        evidence = ", ".join(
            f"{item['id']} {item['strength']}" for item in proposal["evidence_strength"]
        )
        print(f"    strength {proposal['strength']} ({weakest}evidence {evidence or 'none'})")
        if proposal["unknown_evidence"]:
            print(
                "    unknown evidence (treated as Low): "
                + ", ".join(proposal["unknown_evidence"])
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score external-scan sources into deterministic evidence strengths."
    )
    parser.add_argument(
        "--scan",
        required=True,
        help="design/external-scan.json, or the markdown scan with --md",
    )
    parser.add_argument("--md", action="store_true", help="read the markdown tables")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--write", action="store_true", help="write the strengths back")
    args = parser.parse_args(argv)
    if args.md and args.write:
        parser.error("--write needs the JSON scan; the markdown view is read-only")

    root = Path(args.root).resolve()
    scan_path = Path(args.scan)
    if not scan_path.is_absolute():
        scan_path = root / scan_path
    scan = load_md(scan_path) if args.md else load_scan(scan_path)
    sources = [source for source in scan["sources"] if isinstance(source, dict)]
    proposals = [item for item in scan.get("proposals") or [] if isinstance(item, dict)]
    scan_day = scan_date(scan)
    today = scan_day or date.today()
    source_results = score_sources(sources, today)
    proposal_results = score_proposals(proposals, source_results)

    written = None
    if args.write:
        updated, capped = write_back(scan, scan_path, source_results, proposal_results)
        written = {
            "path": display(scan_path, root),
            "sources_updated": updated,
            "proposals_capped": capped,
        }

    report = {
        "scan": display(scan_path, root),
        "mode": "md" if args.md else "json",
        "scored": today.isoformat(),
        "date_source": "scan" if scan_day else "today",
        "sources": source_results,
        "proposals": proposal_results,
        "written": written,
    }
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_report(report)
        if written:
            print()
            print(
                f"Wrote {written['path']}: {written['sources_updated']} source "
                f"strength(s), {written['proposals_capped']} proposal confidence(s) capped."
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
