#!/usr/bin/env python3
"""Draft ADR revisions for /propagate-design-change, never apply them.

Phase 7 resolves each affected ADR. This script drafts the "update it in place"
option: for every ADR the impact report classifies Needs Review or Likely
Superseded, it reads the ADR's Context, Decision, Consequences, ADR Dependencies
and GDD Requirements Addressed sections, compares the quoted assumption with the
GDD's new text, and proposes exact edits as
Section | Line | Before (quoted) | After (proposed) | Why. A Superseded ADR also
gets its Status line and the successor ADR id placeholder.

It never writes an ADR: --out refuses a path that resolves to one, and the text
is the draft a person edits by hand. With --report, --adr narrows the draft to
those ADRs; without --report, each --adr is read, the GDDs its GDD Requirements
Addressed table names are read, and the change digest finds the before → after
pairs.

Usage:
    python3 .claude/scripts/adr-update-draft.py --report /tmp/opencode/propagate-combat.md
    python3 .claude/scripts/adr-update-draft.py --report report.md --adr docs/architecture/adr-0002-damage.md
    python3 .claude/scripts/adr-update-draft.py --adr docs/architecture/adr-0002-damage.md --json
    python3 .claude/scripts/adr-update-draft.py --report report.md --out /tmp/opencode/adr-revision.md

Exit codes: 0 a draft was produced (including "no revision needed"); 1 a report,
GDD or ADR was not found; 2 a usage error, including an --out that resolves to an
ADR.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

STATUSES = ("Still Valid", "Needs Review", "Likely Superseded")
STATUS_BY_KEY = {status.lower(): status for status in STATUSES}
DRAFTED = ("Needs Review", "Likely Superseded")
SCOPE = {"context", "decision", "consequences", "adr dependencies", "gdd requirements addressed"}
SUCCESSOR = "ADR-XXXX"
ADR_HEADING = re.compile(r"^###\s+(ADR[-_ ]?\d{3,4})\b\s*:?\s*(.*)$", re.IGNORECASE)
GROUP_HEADING = re.compile(
    r"^###\s+(Not Affected|Needs Review|Likely Superseded)\s*(?:\((\d+)\))?\s*$",
    re.IGNORECASE,
)
FIELD = re.compile(r"^([A-Z][A-Za-z ]+):\s*(.*)$")
HEADING = re.compile(r"^(#+)\s+(.*)$")
FENCE = re.compile(r"^(`{3,}|~{3,})")
ADR_FILE = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
GDD_LINE = re.compile(r"^GDD:\s*(\S+)\s*$", re.MULTILINE)
QUOTED = re.compile(r'"[^"]+"')
NUMBER = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?(?!\w)")
BACKTICK = re.compile(r"`([^`\n]+)`")


def normalize_adr(value: str) -> str:
    match = re.search(r"(\d{3,4})", value)
    return f"ADR-{int(match.group(1)):04d}" if match else value.strip().upper()


def normalize_status(value: str) -> str | None:
    text = re.sub(r"[^a-z ]+", " ", value.lower())
    return STATUS_BY_KEY.get(re.sub(r"\s+", " ", text).strip())


def normalize_heading(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def adr_index(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    directory = root / "docs/architecture"
    if directory.is_dir():
        for path in sorted(directory.rglob("*.md")):
            match = ADR_FILE.search(path.name)
            if match and f"ADR-{int(match.group(1)):04d}" not in found:
                found[f"ADR-{int(match.group(1)):04d}"] = path
    return found


def resolve_adr(root: Path, value: str, index: dict[str, Path]) -> Path:
    path = Path(value)
    if not path.is_file():
        path = root / value
    if path.is_file():
        return path.resolve()
    adr = normalize_adr(value)
    if adr in index:
        return index[adr].resolve()
    raise SystemExit(f"adr-update-draft: ADR not found: {value}")


def first_quote(value: str) -> str:
    match = QUOTED.search(value)
    return match.group(0)[1:-1] if match else value.strip()


def block_fields(lines: list[tuple[int, str]]) -> dict[str, str]:
    found: dict[str, str] = {}
    index = 0
    while index < len(lines):
        _, text = lines[index]
        match = FIELD.match(text.strip())
        if not match:
            index += 1
            continue
        name = match.group(1).strip().lower()
        value = [match.group(2).strip()]
        cursor = index + 1
        while cursor < len(lines):
            following = lines[cursor][1].strip()
            if FIELD.match(following) or HEADING.match(following):
                break
            if following:
                value.append(following)
            cursor += 1
        found.setdefault(name, " ".join(part for part in value if part))
        index = cursor
    return found


def parse_report(path: Path) -> tuple[str, list[dict]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    gdd_match = GDD_LINE.search(text)
    gdd = gdd_match.group(1).strip() if gdd_match else ""
    blocks: list[dict] = []
    group = ""
    current: dict | None = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        group_match = GROUP_HEADING.match(stripped)
        if group_match:
            if current:
                blocks.append(current)
            group = group_match.group(1)
            current = None
            continue
        adr_match = ADR_HEADING.match(stripped)
        if adr_match:
            if current:
                blocks.append(current)
            current = {
                "adr": normalize_adr(adr_match.group(1)),
                "title": adr_match.group(2).strip(),
                "line": number,
                "group": group,
                "lines": [],
            }
            continue
        if current is None:
            continue
        if HEADING.match(stripped):
            blocks.append(current)
            current = None
            continue
        current["lines"].append((number, line))
    if current:
        blocks.append(current)
    for block in blocks:
        block["fields"] = block_fields(block["lines"])
    return gdd, blocks


def adr_view(path: Path) -> tuple[list[str], list[dict], list[tuple[int, int, str]]]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    headings: list[tuple[int, int, str]] = []
    fence = ""
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line.lstrip())
        if fence:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                fence = ""
            continue
        if match:
            fence = match.group(1)
            continue
        heading = HEADING.match(line)
        if heading:
            headings.append((number, len(heading.group(1)), heading.group(2).strip()))
    scoped: list[dict] = []
    top = ""
    nearest = ""
    index = 0
    for number, line in enumerate(lines, 1):
        while index < len(headings) and headings[index][0] == number:
            _, level, title = headings[index]
            nearest = title
            if level <= 2:
                top = normalize_heading(title)
            index += 1
        if top in SCOPE:
            scoped.append({"line": number, "text": line, "section": nearest})
    return lines, scoped, headings


def status_line(lines: list[str], headings: list[tuple[int, int, str]]) -> tuple[int, str]:
    inside = False
    level = 0
    for number, line in enumerate(lines, 1):
        heading = HEADING.match(line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                break
            if normalize_heading(heading.group(2)) == "status":
                inside = True
                level = len(heading.group(1))
            continue
        if inside:
            text = line.strip()
            if text and not text.startswith(">") and not text.startswith("["):
                return number, text
    return 0, ""


def token_pattern(token: str, kind: str) -> re.Pattern:
    if kind == "number":
        return re.compile(rf"(?<![\w.-]){re.escape(token)}(?!\w)")
    return re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")


def token_pairs(before: str, after: str, pattern: re.Pattern) -> list[tuple[str, str | None]]:
    old = pattern.findall(before)
    new = pattern.findall(after)
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    pairs: list[tuple[str, str | None]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        olds, news = old[i1:i2], new[j1:j2]
        for index in range(max(len(olds), len(news))):
            if index < len(olds):
                pairs.append((olds[index], news[index] if index < len(news) else None))
    return pairs


def quote_span(line: str, quote: str) -> tuple[int, int] | None:
    if not quote:
        return None
    if quote in line:
        start = line.index(quote)
        return start, start + len(quote)
    words = quote.split()
    if not words:
        return None
    pattern = re.compile(r"\s+".join(re.escape(word) for word in words))
    match = pattern.search(line)
    return (match.start(), match.end()) if match else None


def draft_rows(
    scoped: list[dict],
    assumed: str,
    now: str,
    gdd_text: str | None,
) -> list[dict]:
    replacements: list[tuple[str, str, str | None]] = [
        ("number", old, new) for old, new in token_pairs(assumed, now, NUMBER)
    ] + [("identifier", old, new) for old, new in token_pairs(assumed, now, BACKTICK)]
    rows: list[dict] = []
    for item in scoped:
        text = item["text"]
        proposed = text
        reasons: list[str] = []
        span = quote_span(text, assumed) if now else None
        if span:
            proposed = text[: span[0]] + now + text[span[1] :]
            changed = [
                f"{old} → {new}"
                for kind, old, new in replacements
                if new and token_pattern(old, kind).search(text)
            ]
            suffix = f" ({', '.join(changed)})" if changed else ""
            reasons.append(
                f'the ADR quotes the GDD\'s old text; the GDD now says "{now}"{suffix}'
            )
        else:
            for kind, old, new in replacements:
                pattern = token_pattern(old, kind)
                if not pattern.search(proposed):
                    continue
                if new:
                    proposed = pattern.sub(new, proposed)
                    reasons.append(f"{old} → {new}")
                elif gdd_text is not None and not pattern.search(gdd_text):
                    proposed = pattern.sub("[TBD]", proposed)
                    reasons.append(f"the GDD no longer defines {old}")
        if reasons and proposed != text:
            rows.append(
                {
                    "section": item["section"],
                    "line": item["line"],
                    "before": text,
                    "after": proposed,
                    "why": "; ".join(dict.fromkeys(reasons)),
                }
            )
    return rows


def referenced_gdds(scoped: list[dict], root: Path) -> list[str]:
    found: list[str] = []
    for item in scoped:
        if normalize_heading(item["section"]) != "gdd requirements addressed":
            continue
        text = item["text"].strip()
        if not text.startswith("|"):
            continue
        cell = text.split("|")[1].strip() if text.count("|") >= 2 else ""
        if not cell or cell.lower() == "gdd system" or set(cell) <= set("-: "):
            continue
        if cell.lower().startswith("foundational"):
            continue
        if not cell.endswith(".md"):
            continue
        candidates = [root / cell, root / "design/gdd" / Path(cell).name]
        for candidate in candidates:
            if candidate.is_file():
                gdd = rel(candidate, root)
                if gdd not in found:
                    found.append(gdd)
                break
    return found


def run_digest(root: Path, gdd: str) -> dict:
    script = Path(__file__).resolve().parent / "change-digest.py"
    try:
        result = subprocess.run(
            [sys.executable, str(script), "--gdd", gdd, "--root", str(root), "--json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode != 0:
        return {}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}


def entry_message(rows: list[dict], status: str) -> str:
    if status == "Still Valid":
        return "no revision needed"
    if rows:
        return ""
    return "no matching assumption found in the scoped ADR sections"


def draft_from_report(
    root: Path,
    report: Path,
    selected: list[str] | None,
) -> dict:
    gdd, blocks = parse_report(report)
    warnings: list[str] = []
    gdd_text: str | None = None
    if gdd:
        candidate = Path(gdd)
        if not candidate.is_file():
            candidate = root / gdd
        if candidate.is_file():
            gdd_text = candidate.read_text(encoding="utf-8", errors="replace")
        else:
            warnings.append(f"changed GDD not found: {gdd}")
    index = adr_index(root)
    wanted = {normalize_adr(value) for value in selected} if selected else None
    seen: set[str] = set()
    results: list[dict] = []
    for block in blocks:
        if wanted is not None and block["adr"] not in wanted:
            continue
        seen.add(block["adr"])
        status = normalize_status(block["fields"].get("status", "")) or normalize_status(block["group"])
        path = index.get(block["adr"])
        result = {
            "adr": block["adr"],
            "title": block["title"],
            "file": rel(path, root) if path else "",
            "status": status or "NOT ASSESSED",
            "rows": [],
            "message": "",
        }
        if path is None:
            result["message"] = "ADR file not found in docs/architecture"
            warnings.append(f"{block['adr']} has no file in docs/architecture")
            results.append(result)
            continue
        if status in DRAFTED:
            assumed = first_quote(block["fields"].get("what the adr assumed about this gdd", ""))
            now = first_quote(block["fields"].get("what the gdd now says", ""))
            if not assumed:
                result["message"] = "the report block has no assumed-quote line to locate"
                warnings.append(f"{block['adr']}: no 'What the ADR assumed about this GDD' line")
            else:
                lines, scoped, headings = adr_view(path)
                rows = draft_rows(scoped, assumed, now, gdd_text)
                if status == "Likely Superseded":
                    number, text = status_line(lines, headings)
                    if number and "superseded" not in text.lower():
                        rows.append(
                            {
                                "section": "Status",
                                "line": number,
                                "before": text,
                                "after": f"Superseded by {SUCCESSOR}",
                                "why": (
                                    "the report classifies this ADR Likely Superseded; "
                                    f"{SUCCESSOR} is the successor placeholder"
                                ),
                            }
                        )
                result["rows"] = sorted(rows, key=lambda row: row["line"])
                result["message"] = entry_message(result["rows"], status)
        elif status:
            result["message"] = entry_message([], status)
        else:
            result["message"] = "no Status line in the report block"
            warnings.append(f"{block['adr']}: no Status line in the report block")
        results.append(result)
    if wanted is not None:
        for missing in sorted(wanted - seen):
            warnings.append(f"{missing} is not in the report")
    return {
        "gdd": gdd,
        "source": "report",
        "report": str(report),
        "date": date.today().isoformat(),
        "adrs": results,
        "warnings": warnings,
    }


def draft_from_adrs(root: Path, values: list[str]) -> dict:
    index = adr_index(root)
    warnings: list[str] = []
    results: list[dict] = []
    for value in values:
        path = resolve_adr(root, value, index)
        lines, scoped, headings = adr_view(path)
        number, status_text = status_line(lines, headings)
        adr = normalize_adr(path.name)
        result = {
            "adr": adr,
            "title": "",
            "file": rel(path, root),
            "status": "Needs Review",
            "rows": [],
            "message": "",
        }
        title = next((line.lstrip("# ").strip() for line in lines if line.startswith("# ")), "")
        result["title"] = title.split(":", 1)[1].strip() if ":" in title else title
        if status_text.lower().startswith("superseded"):
            result["message"] = "no revision needed (already superseded)"
            results.append(result)
            continue
        gdds = referenced_gdds(scoped, root)
        if not gdds:
            result["message"] = "no GDD named in GDD Requirements Addressed"
            warnings.append(f"{adr}: no GDD named in GDD Requirements Addressed")
            results.append(result)
            continue
        for gdd in gdds:
            digest = run_digest(root, gdd)
            if not digest:
                warnings.append(f"{adr}: change digest failed for {gdd}")
                continue
            if not digest.get("history"):
                warnings.extend(f"{adr}: {item}" for item in digest.get("warnings", []))
                continue
            candidate = root / gdd
            gdd_text = (
                candidate.read_text(encoding="utf-8", errors="replace")
                if candidate.is_file()
                else None
            )
            for entry in digest.get("entries", []):
                result["rows"].extend(
                    draft_rows(scoped, entry["before"], entry["after"], gdd_text)
                )
        deduped: dict[tuple[int, str], dict] = {}
        for row in result["rows"]:
            deduped.setdefault((row["line"], row["after"]), row)
        result["rows"] = sorted(deduped.values(), key=lambda row: row["line"])
        result["message"] = entry_message(result["rows"], result["status"])
        results.append(result)
    return {
        "gdd": "",
        "source": "adr",
        "report": "",
        "date": date.today().isoformat(),
        "adrs": results,
        "warnings": warnings,
    }


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(draft: dict) -> str:
    lines = [
        "## ADR revision draft",
        f"GDD: {draft['gdd'] or '(not given)'}",
        f"Date: {draft['date']}",
        f"Source: {draft['source']}"
        + (f" {draft['report']}" if draft["report"] else ""),
    ]
    for warning in draft["warnings"]:
        lines.append(f"WARNING: {warning}")
    for result in draft["adrs"]:
        lines.append("")
        lines.append(f"### {result['adr']}: {result['title']} ({result['status']})")
        if result["file"]:
            lines.append(f"File: {result['file']}")
        if result["message"]:
            lines.append(result["message"])
        if not result["rows"]:
            continue
        lines.append("| Section | Line | Before (quoted) | After (proposed) | Why |")
        lines.append("|---|---|---|---|---|")
        for row in result["rows"]:
            lines.append(
                f"| {cell(row['section'])} | {row['line']} | \"{cell(row['before'])}\" | "
                f"\"{cell(row['after'])}\" | {cell(row['why'])} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draft ADR revisions for /propagate-design-change.")
    parser.add_argument("--report", help="the Design Change Impact Report")
    parser.add_argument("--adr", nargs="+", help="one or more ADR paths or ids")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="also write the draft to this file")
    args = parser.parse_args(argv)
    if not args.report and not args.adr:
        parser.error("one of --report or --adr is required")

    root = Path(args.root).resolve()
    if args.out:
        out = Path(args.out).resolve()
        adr_paths = {path.resolve() for path in adr_index(root).values()}
        if out in adr_paths or ADR_FILE.search(out.name):
            parser.error(f"--out resolves to an ADR, which this script never writes: {args.out}")

    if args.report:
        report = Path(args.report)
        if not report.is_file():
            raise SystemExit(f"adr-update-draft: report not found: {args.report}")
        draft = draft_from_report(root, report.resolve(), args.adr)
    else:
        draft = draft_from_adrs(root, args.adr)

    rendered = json.dumps(draft, indent=2, ensure_ascii=False) if args.json else render(draft)
    if not rendered.endswith("\n"):
        rendered += "\n"
    sys.stdout.write(rendered)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
