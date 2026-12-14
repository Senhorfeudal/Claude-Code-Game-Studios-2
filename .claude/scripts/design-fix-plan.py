#!/usr/bin/env python3
"""Turn a design-review ledger into an ordered, section-level fix plan.

The ledger is the machine view of a review; this planner is the work list a
revision session follows. It reads the ledger's findings and the target GDD's
headings, and writes a markdown plan (or JSON): one row per open finding with
the section, the exact heading line, a fix category, the related GDDs to
re-check and the re-review mode needed.

Ordering: blocking findings first, then by `reviews_open` (the finding open the
longest goes first). Findings whose status is `fixed`, `resolved` or `waived`
are skipped. The planner only reads the ledger and the GDD: it never edits the
GDD, and refuses an --out path that resolves to it.

Fix categories are classified from the finding's title/quote, in this order:
`dependency`, `testability`, `contradiction`, `scope`, `missing content`.
A finding in the Dependencies section with no text signal is `dependency`; one
in Acceptance Criteria is `testability`; everything else defaults to
`missing content`.

Re-review mode: `full` when any open finding is blocking, `lean` with three or
more open findings, `solo` otherwise. A blocking row always asks for `full`.

Usage:
    python3 .claude/scripts/design-fix-plan.py --ledger design/gdd/reviews/combat-review.json
    python3 .claude/scripts/design-fix-plan.py --ledger design/gdd/reviews/combat-review.json --root .
    python3 .claude/scripts/design-fix-plan.py --ledger design/gdd/reviews/combat-review.json --json
    python3 .claude/scripts/design-fix-plan.py --ledger design/gdd/reviews/combat-review.json --out /tmp/opencode/combat-fix-plan.md

Exit codes: 0 plan written, 1 unreadable ledger/GDD or refusing to overwrite one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

SKIP_STATUSES = {"fixed", "resolved", "waived"}
SEVERITY_RANK = {"blocking": 0, "recommended": 1}
NOTHING_TO_FIX = "Nothing to fix: every finding is fixed or waived."
NONE_WORDS = {"none", "n/a", "na", "no dependencies", "nothing", "tbd", "[to be designed]"}
SECTION_ALIASES = {
    "detailed rules": ("detailed design",),
    "detailed design": ("detailed rules",),
    "core rules": ("detailed design", "detailed rules"),
}
SECTION_HINTS = {
    "dependencies": "dependency",
    "acceptance criteria": "testability",
}
FIX_RULES = (
    (
        "dependency",
        re.compile(
            r"\bdepend(?:s|ed|ency|encies)?\b|missing gdd|broken reference|"
            r"bidirectional|cross[- ]reference|not found",
            re.IGNORECASE,
        ),
    ),
    (
        "testability",
        re.compile(
            r"testab|measurab|acceptance criteri|vague|observable|verif|criteria",
            re.IGNORECASE,
        ),
    ),
    (
        "contradiction",
        re.compile(
            r"contradict|conflict|inconsisten|mismatch|differ|registry|duplicate|"
            r"drift|wrong value|stale|negative|overflow|divide by zero|degenerate",
            re.IGNORECASE,
        ),
    ),
    (
        "scope",
        re.compile(
            r"\bscope\b|too (?:large|big|broad)|multi[- ]system|cross[- ]cutting|"
            r"overreach|split (?:this|it)",
            re.IGNORECASE,
        ),
    ),
    (
        "missing content",
        re.compile(
            r"missing|absent|empty|placeholder|undefined|unspecified|not specified|"
            r"incomplete|hand[- ]wave|to be designed|no section|silent|never says",
            re.IGNORECASE,
        ),
    ),
)


@dataclass
class Heading:
    text: str
    line_text: str
    line: int
    level: int


@dataclass
class Dependency:
    name: str
    keys: list[str]


def heading_key(text: str) -> str:
    """Lowercase a heading, strip its numbering and any trailing qualifier."""
    value = text.strip()
    value = re.sub(r"^(?:section\s+)?[A-Za-z0-9][.)]\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^section\s+[A-Za-z0-9]+\s*[:.-]?\s*", "", value, flags=re.IGNORECASE)
    value = value.split(":", 1)[0]
    return re.sub(r"\s+", " ", value).strip().lower()


def dependency_key(text: str) -> str:
    value = text.lower()
    value = re.sub(r"\.md\b", "", value)
    value = re.sub(r"[`*_\[\]]", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def parse_headings(lines: list[str]) -> list[Heading]:
    """Collect heading lines, ignoring headings inside code fences."""
    headings: list[Heading] = []
    fence = ""
    for index, line in enumerate(lines, 1):
        stripped = line.strip()
        marker = re.match(r"^(```|~~~)", stripped)
        if marker:
            token = marker.group(1)
            if not fence:
                fence = token
            elif stripped.startswith(fence):
                fence = ""
            continue
        if fence:
            continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            headings.append(
                Heading(
                    text=match.group(2).strip(),
                    line_text=line.rstrip(),
                    line=index,
                    level=len(match.group(1)),
                )
            )
    return headings


def find_heading(headings: list[Heading], section: str) -> Heading | None:
    raw = str(section or "").strip()
    if not raw:
        return None
    candidates = [raw]
    for part in re.split(r"[>/·|]", raw):
        if part.strip():
            candidates.append(part.strip())
    for candidate in candidates:
        key = heading_key(candidate)
        if not key:
            continue
        for heading in headings:
            if heading_key(heading.text) == key:
                return heading
        for heading in headings:
            other = heading_key(heading.text)
            if min(len(other), len(key)) >= 4 and (other.startswith(key) or key.startswith(other)):
                return heading
        for alias in SECTION_ALIASES.get(key, ()):
            for heading in headings:
                if heading_key(heading.text) == alias:
                    return heading
    return None


def section_body(lines: list[str], headings: list[Heading], heading: Heading) -> list[str]:
    end = len(lines) + 1
    for other in headings:
        if other.line > heading.line and other.level <= heading.level:
            end = other.line
            break
    return lines[heading.line:end - 1]


def parse_dependencies(lines: list[str]) -> list[Dependency]:
    dependencies: list[Dependency] = []
    for line in lines:
        match = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.+)$", line)
        if not match:
            continue
        entry = match.group(1).strip()
        if not entry or entry.lower() in NONE_WORDS:
            continue
        label = entry
        stem = ""
        link = re.search(r"\[([^\]]+)\]\(([^)]+)\)", entry)
        if link:
            label = link.group(1).strip()
            stem = Path(link.group(2).strip()).stem
        label = re.split(r"\s*(?:\(|:\s|–|—)", label, maxsplit=1)[0].strip(" `*_")
        if not label:
            continue
        keys = {dependency_key(label)}
        if stem:
            keys.add(dependency_key(stem))
        dependencies.append(Dependency(label, sorted(key for key in keys if key)))
    return dependencies


def related_dependencies(dependencies: list[Dependency], text: str) -> list[str]:
    haystack = dependency_key(text)
    found: list[str] = []
    for dependency in dependencies:
        if any(
            key and re.search(rf"\b{re.escape(key)}\b", haystack)
            for key in dependency.keys
        ):
            found.append(dependency.name)
    return found


def fix_category(finding: dict) -> str:
    text = " ".join(
        str(finding.get(key, "")) for key in ("title", "quote", "detail", "note")
    )
    section = heading_key(str(finding.get("section", "")))
    for category, pattern in FIX_RULES:
        if pattern.search(text):
            return category
    if section in SECTION_HINTS:
        return SECTION_HINTS[section]
    return "missing content"


def finding_text(finding: dict) -> str:
    return " ".join(
        str(finding.get(key, ""))
        for key in ("section", "title", "quote", "detail", "note")
    )


def reviews_open(finding: dict) -> int:
    try:
        return max(1, int(finding.get("reviews_open", 1)))
    except (TypeError, ValueError):
        return 1


def load_ledger(path: Path) -> tuple[dict, list]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"design-fix-plan: cannot read ledger {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"design-fix-plan: {path} is not a JSON object")
    findings = data.get("findings")
    return data, findings if isinstance(findings, list) else []


def resolve_doc(ledger: dict, root: Path) -> Path:
    doc = str(ledger.get("doc", "") or "").strip()
    if not doc:
        raise SystemExit("design-fix-plan: ledger has no 'doc' field naming the GDD")
    path = Path(doc)
    return path if path.is_absolute() else root / path


def build_plan(ledger_path: Path, root: Path) -> tuple[dict, Path]:
    ledger, findings = load_ledger(ledger_path)
    gdd = resolve_doc(ledger, root)
    if not gdd.is_file():
        raise SystemExit(f"design-fix-plan: no such GDD: {gdd}")
    lines = gdd.read_text(encoding="utf-8", errors="replace").splitlines()
    headings = parse_headings(lines)
    dependencies_heading = find_heading(headings, "dependencies")
    dependencies = (
        parse_dependencies(section_body(lines, headings, dependencies_heading))
        if dependencies_heading
        else []
    )
    title = next(
        (heading.text for heading in headings if heading.level == 1),
        gdd.stem,
    )

    items: list[dict] = []
    skipped = 0
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        status = str(finding.get("status", "open") or "open").lower()
        if status in SKIP_STATUSES:
            skipped += 1
            continue
        severity = str(finding.get("severity", "recommended") or "recommended").lower()
        if severity not in SEVERITY_RANK:
            severity = "recommended"
        section = str(finding.get("section", "")).strip()
        heading = find_heading(headings, section)
        category = fix_category(finding)
        related = related_dependencies(dependencies, finding_text(finding))
        if category == "dependency" and not related:
            related = [dependency.name for dependency in dependencies]
        items.append(
            {
                "id": str(finding.get("id", f"F{index + 1:02d}")),
                "severity": severity,
                "section": section or "whole document",
                "title": str(finding.get("title", "") or "(untitled finding)"),
                "status": status,
                "reviews_open": reviews_open(finding),
                "heading": heading.line_text if heading else "",
                "heading_line": heading.line if heading else 0,
                "fix_category": category,
                "related_gdds": related,
                "re_review_mode": "",
                "index": index,
            }
        )

    items.sort(
        key=lambda item: (
            SEVERITY_RANK.get(item["severity"], len(SEVERITY_RANK)),
            -item["reviews_open"],
            item["index"],
        )
    )
    count = len(items)
    for order, item in enumerate(items, 1):
        item["order"] = order
        if item["severity"] == "blocking":
            item["re_review_mode"] = "full"
        else:
            item["re_review_mode"] = "lean" if count >= 3 else "solo"
        del item["index"]

    blocking = sum(1 for item in items if item["severity"] == "blocking")
    if any(item["severity"] == "blocking" for item in items):
        mode = "full"
    elif count >= 3:
        mode = "lean"
    else:
        mode = "solo"

    plan = {
        "ledger": str(ledger_path),
        "gdd": str(gdd),
        "title": title,
        "verdict": str(ledger.get("verdict", "") or ""),
        "date": str(ledger.get("date", "") or ""),
        "counts": {
            "open": count,
            "blocking": blocking,
            "recommended": count - blocking,
            "skipped": skipped,
        },
        "re_review_mode": mode,
        "dependencies": [dependency.name for dependency in dependencies],
        "items": items,
    }
    if not items:
        plan["message"] = NOTHING_TO_FIX
    return plan, gdd


def cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def heading_cell(item: dict) -> str:
    if not item["heading"]:
        return "_(no matching heading)_"
    return f"`{cell(item['heading'])}` (L{item['heading_line']})"


def render_markdown(plan: dict) -> str:
    counts = plan["counts"]
    lines = [
        f"# Design fix plan: {plan['title']}",
        "",
        f"- Ledger: `{plan['ledger']}`",
        f"- GDD: `{plan['gdd']}`",
    ]
    if plan["verdict"] or plan["date"]:
        stamp = f" ({plan['date']})" if plan["date"] else ""
        lines.append(f"- Verdict: {plan['verdict'] or 'unknown'}{stamp}")
    lines.append(
        f"- Open: {counts['open']} ({counts['blocking']} blocking, "
        f"{counts['recommended']} recommended) · Skipped: {counts['skipped']} (fixed/waived)"
    )
    lines.append(f"- Re-review mode: {plan['re_review_mode']}")
    lines.append(
        "- Declared dependencies: "
        + (", ".join(plan["dependencies"]) if plan["dependencies"] else "none")
    )
    lines.append("")
    if not plan["items"]:
        lines += [plan["message"], ""]
        return "\n".join(lines)
    lines += [
        "| # | Severity | Finding | Section | Heading | Fix category | Related GDDs | Re-review |",
        "|---|----------|---------|---------|---------|--------------|--------------|-----------|",
    ]
    for item in plan["items"]:
        reviews = item["reviews_open"]
        severity = f"{item['severity']} · {reviews} review{'s' if reviews != 1 else ''}"
        related = ", ".join(item["related_gdds"]) if item["related_gdds"] else "none"
        lines.append(
            "| {order} | {severity} | {title} | {section} | {heading} | {category} | {related} | {mode} |".format(
                order=item["order"],
                severity=cell(severity),
                title=cell(item["title"]),
                section=cell(item["section"]),
                heading=heading_cell(item),
                category=item["fix_category"],
                related=cell(related),
                mode=item["re_review_mode"],
            )
        )
    lines += [
        "",
        "> The planner never edits the GDD. Work the rows top to bottom, then re-run it",
        "> after the revisions: a finding still listed is still open.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Turn a design-review ledger into an ordered, section-level fix plan."
    )
    parser.add_argument("--ledger", required=True, help="review ledger JSON for the GDD")
    parser.add_argument("--root", default=".", help="project root the ledger's doc path is relative to")
    parser.add_argument("--json", action="store_true", help="emit the plan as JSON")
    parser.add_argument("--out", help="write the plan to this file instead of stdout")
    args = parser.parse_args(argv)

    ledger_path = Path(args.ledger).resolve()
    if not ledger_path.is_file():
        raise SystemExit(f"design-fix-plan: no such ledger: {ledger_path}")
    root = Path(args.root).resolve()
    plan, gdd = build_plan(ledger_path, root)

    out = Path(args.out).resolve() if args.out else None
    if out is not None and out == gdd.resolve():
        raise SystemExit("design-fix-plan: refusing to overwrite the GDD with the plan")
    if out is not None and out == ledger_path:
        raise SystemExit("design-fix-plan: refusing to overwrite the review ledger with the plan")

    rendered = json.dumps(plan, indent=2, ensure_ascii=False) + "\n" if args.json else render_markdown(plan)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
