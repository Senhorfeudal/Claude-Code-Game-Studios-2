#!/usr/bin/env python3
"""Turn a cross-GDD review ledger into an ordered, per-GDD fix plan.

The ledger is the machine view of a /review-all-gdds run; this planner is the
work list the next revision session follows. It groups the open findings by the
GDD that owns them and orders those GDDs upstream first: a GDD that others
depend on is fixed before its dependents, so a value changed upstream is not
re-litigated downstream.

Each row carries the finding, its anchor (`file:line` plus quote), the related
GDDs to re-check, the checklist item to re-run (2a-2f / 3a-3g / 4a-4c) and a
suggested action. Findings whose status is `fixed`, `resolved` or `waived` are
skipped. Dependency edges come from `ledger["dependencies"]`; when the ledger
has none they are derived from each GDD's Dependencies section.

The planner only reads: it never edits a GDD, and refuses an --out path that
would overwrite one (or the ledger).

Usage:
    python3 .claude/scripts/gdd-fix-plan.py --ledger design/gdd/gdd-cross-review-2026-12-14.json
    python3 .claude/scripts/gdd-fix-plan.py --ledger design/gdd/gdd-cross-review-2026-12-14.json --root .
    python3 .claude/scripts/gdd-fix-plan.py --ledger design/gdd/gdd-cross-review-2026-12-14.json --json
    python3 .claude/scripts/gdd-fix-plan.py --ledger design/gdd/gdd-cross-review-2026-12-14.json --out /tmp/opencode/gdd-fix-plan.md

Exit codes: 0 plan written, 1 unreadable ledger or refusing to overwrite.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKIP_STATUSES = {"fixed", "resolved", "waived"}
SEVERITY_RANK = {"blocking": 0, "warning": 1, "info": 2}
NOTHING_TO_FIX = "Nothing to fix: no open findings remain."
UNASSIGNED = "(unassigned)"
NONE_WORDS = {"none", "n/a", "na", "no dependencies", "nothing", "tbd", "[to be designed]"}
DEPENDENCIES_SOURCE = {
    "ledger": "from the ledger",
    "gdds": "derived from the GDDs",
    "none": "none declared",
}
# Checklist names for the /review-all-gdds phases 2-4, keyed by check id.
CHECK_NAMES = {
    "2a": "Dependency Bidirectionality",
    "2b": "Rule Contradictions",
    "2c": "Stale References",
    "2d": "Data and Tuning Knob Ownership Conflicts",
    "2e": "Formula Compatibility",
    "2f": "Acceptance Criteria Cross-Check",
    "3a": "Progression Loop Competition",
    "3b": "Player Attention Budget",
    "3c": "Dominant Strategy Detection",
    "3d": "Economic Loop Analysis",
    "3e": "Difficulty Curve Consistency",
    "3f": "Pillar Alignment",
    "3g": "Player Fantasy Coherence",
    "4a": "Identify Key Multi-System Moments",
    "4b": "Walk Through Each Scenario",
    "4c": "Flag Scenario Issues",
}
CHECK_RANGES = {"2": "abcdef", "3": "abcdefg", "4": "abc"}
MISSING_SIGNALS = re.compile(
    r"missing|absent|undefined|unspecified|not specified|incomplete|placeholder|"
    r"no rule|never says|silent|empty|to be designed",
    re.IGNORECASE,
)
CONTRADICTION_SIGNALS = re.compile(
    r"contradict|conflict|inconsisten|mismatch|disagree|differ|drift|stale|"
    r"wrong value|duplicate|ownership|override",
    re.IGNORECASE,
)


def normalize_space(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def normalize_gdd(value: object) -> str:
    """Reduce a GDD reference to its file name (``design/gdd/combat.md`` -> ``combat.md``)."""
    text = str(value or "").strip().strip("`*_[]")
    if not text:
        return ""
    link = re.search(r"\[([^\]]+)\]\(([^)]+)\)", text)
    if link:
        text = link.group(2)
    return Path(text).name.strip()


def dependency_key(text: object) -> str:
    value = normalize_gdd(text).lower()
    value = re.sub(r"\.md\b", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def load_ledger(path: Path) -> tuple[dict, list]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"gdd-fix-plan: cannot read ledger {path}: {error}") from error
    if not isinstance(data, dict):
        raise SystemExit(f"gdd-fix-plan: {path} is not a JSON object")
    findings = data.get("findings")
    return data, findings if isinstance(findings, list) else []


def parse_headings(lines: list[str]) -> list[tuple[str, int, int]]:
    """Collect (heading text, line number, level), ignoring headings inside code fences."""
    headings: list[tuple[str, int, int]] = []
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
            headings.append((match.group(2).strip(), index, len(match.group(1))))
    return headings


def heading_key(text: str) -> str:
    value = re.sub(r"^(?:section\s+)?[A-Za-z0-9][.)]\s+", "", text.strip(), flags=re.IGNORECASE)
    value = re.sub(r"^section\s+[A-Za-z0-9]+\s*[:.-]?\s*", "", value, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", value.split(":", 1)[0]).strip().lower()


def find_section(lines: list[str], name: str) -> list[str]:
    """Return the body of the first section whose heading matches ``name``."""
    headings = parse_headings(lines)
    for position, (text, line, level) in enumerate(headings):
        if heading_key(text) != heading_key(name):
            continue
        end = len(lines) + 1
        for _other_text, other_line, other_level in headings[position + 1:]:
            if other_line > line and other_level <= level:
                end = other_line
                break
        return lines[line:end - 1]
    return []


def parse_dependency_entries(lines: list[str]) -> list[set[str]]:
    entries: list[set[str]] = []
    for line in lines:
        match = re.match(r"^\s*(?:[-*+]|\d+\.)\s+(.+)$", line)
        if not match:
            continue
        raw = match.group(1).strip()
        if not raw or raw.lower() in NONE_WORDS:
            continue
        keys: set[str] = set()
        link = re.search(r"\[([^\]]+)\]\(([^)]+)\)", raw)
        if link:
            keys.add(dependency_key(link.group(1)))
            keys.add(dependency_key(Path(link.group(2)).stem))
        label = re.split(r"\s*(?:\(|:|\u2013|\u2014)", raw, maxsplit=1)[0]
        keys.add(dependency_key(label))
        keys.discard("")
        if keys:
            entries.append(keys)
    return entries


def derive_dependencies(root: Path) -> dict[str, list[str]]:
    """Read each GDD's Dependencies section into ``{gdd: [gdd, ...]}``."""
    gdd_dir = root / "design/gdd"
    if not gdd_dir.is_dir():
        return {}
    files = sorted(
        path
        for path in gdd_dir.glob("*.md")
        if path.is_file() and not path.name.startswith("gdd-cross-review-")
    )
    known = {dependency_key(path.stem): path.name for path in files}
    dependencies: dict[str, list[str]] = {}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        found: list[str] = []
        for keys in parse_dependency_entries(find_section(lines, "Dependencies")):
            exact = sorted(known[key] for key in keys if key in known)
            if exact:
                found.append(exact[0])
                continue
            candidates = [
                (len(stem), filename)
                for key in keys
                for stem, filename in known.items()
                if filename != path.name and re.search(rf"\b{re.escape(stem)}\b", key)
            ]
            if candidates:
                found.append(max(candidates)[1])
        dependencies[path.name] = sorted(set(found) - {path.name})
    return {name: targets for name, targets in dependencies.items() if targets}


def resolve_dependencies(ledger: dict, root: Path) -> tuple[dict[str, list[str]], str]:
    raw = ledger.get("dependencies")
    dependencies: dict[str, list[str]] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            source = normalize_gdd(key)
            if not source:
                continue
            values = value if isinstance(value, (list, tuple)) else [value]
            targets = [normalize_gdd(item) for item in values]
            dependencies[source] = sorted({target for target in targets if target and target != source})
    if dependencies:
        return dependencies, "ledger"
    derived = derive_dependencies(root)
    return derived, "gdds" if derived else "none"


def check_code(finding: dict) -> str:
    text = str(finding.get("check") or "").strip().lower()
    match = re.search(r"(?<![0-9a-z])([234])([a-z])(?![0-9a-z])", text)
    if not match or match.group(2) not in CHECK_RANGES[match.group(1)]:
        return ""
    return match.group(1) + match.group(2)


def re_run_label(finding: dict) -> str:
    code = check_code(finding)
    if code:
        return f"{code} {CHECK_NAMES[code]}"
    return "the full review pass (the finding has no check code)"


def finding_gdds(finding: dict) -> list[str]:
    names: list[str] = []
    anchors = finding.get("anchors")
    if isinstance(anchors, list):
        for anchor in anchors:
            if isinstance(anchor, dict):
                names.append(normalize_gdd(anchor.get("file")))
    gdds = finding.get("gdds")
    if isinstance(gdds, list):
        names.extend(normalize_gdd(item) for item in gdds)
    return unique([name for name in names if name])


def finding_anchors(finding: dict) -> list[dict]:
    anchors: list[dict] = []
    raw = finding.get("anchors")
    if not isinstance(raw, list):
        return anchors
    for anchor in raw:
        if not isinstance(anchor, dict):
            continue
        file = normalize_gdd(anchor.get("file"))
        quote = normalize_space(anchor.get("quote"))
        try:
            line = int(anchor.get("line") or 0)
        except (TypeError, ValueError):
            line = 0
        if file or quote:
            anchors.append({"file": file, "line": line, "quote": quote})
    return anchors


def reviews_open(finding: dict) -> int:
    try:
        return max(1, int(finding.get("reviews_open", 1)))
    except (TypeError, ValueError):
        return 1


def related_gdds(finding: dict, owner: str, dependencies: dict[str, list[str]], reverse: dict[str, list[str]]) -> list[str]:
    explicit = [name for name in finding_gdds(finding) if name != owner]
    if explicit:
        return explicit
    neighbors = list(dependencies.get(owner, [])) + sorted(reverse.get(owner, []))
    return unique([name for name in neighbors if name != owner])


def suggested_action(finding: dict, owner: str, related: list[str]) -> tuple[str, str]:
    text = " ".join(
        normalize_space(finding.get(key))
        for key in ("title", "quote", "detail", "note", "category")
    )
    others = ", ".join(related) if related else "the other GDDs named in the finding"
    if MISSING_SIGNALS.search(text):
        return (
            "add the missing rule",
            f"Write the rule {owner} is missing, then re-check {others} against it.",
        )
    if related or CONTRADICTION_SIGNALS.search(text):
        return (
            "reconcile two values",
            f"Pick the owning value in {owner}, update {others}, and re-check the shared knob.",
        )
    return (
        "edit the owning GDD",
        f"Revise {owner} where the finding points; no second GDD is named.",
    )


def upstream_order(dependencies: dict[str, list[str]], owners: list[str]) -> tuple[list[str], list[str]]:
    """Topologically sort upstream first (a GDD others depend on comes before them)."""
    unassigned = [owner for owner in owners if owner == UNASSIGNED]
    nodes = {owner for owner in owners if owner != UNASSIGNED} | set(dependencies)
    for targets in dependencies.values():
        nodes.update(targets)
    pending = {node: set(dependencies.get(node, ())) for node in nodes}
    remaining = set(nodes)
    order: list[str] = []
    unresolved: list[str] = []
    while remaining:
        ready = sorted(node for node in remaining if not pending.get(node))
        if not ready:
            unresolved = sorted(remaining)
            order.extend(unresolved)
            break
        for node in ready:
            order.append(node)
            remaining.discard(node)
            for deps in pending.values():
                deps.discard(node)
    return [node for node in order if node in owners] + unassigned, unresolved


def build_plan(ledger_path: Path, root: Path) -> dict:
    ledger, findings = load_ledger(ledger_path)
    dependencies, source = resolve_dependencies(ledger, root)
    reverse: dict[str, list[str]] = {}
    for source_gdd, targets in dependencies.items():
        for target in targets:
            reverse.setdefault(target, []).append(source_gdd)
    for value in reverse.values():
        value.sort()

    items: list[dict] = []
    skipped = 0
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        status = str(finding.get("status", "open") or "open").lower()
        if status in SKIP_STATUSES:
            skipped += 1
            continue
        severity = str(finding.get("severity", "warning") or "warning").lower()
        names = finding_gdds(finding)
        owner = names[0] if names else UNASSIGNED
        related = related_gdds(finding, owner, dependencies, reverse)
        action, detail = suggested_action(finding, owner, related)
        items.append(
            {
                "id": str(finding.get("id") or f"F{index + 1:02d}"),
                "severity": severity,
                "title": normalize_space(finding.get("title")) or "(untitled finding)",
                "status": status,
                "reviews_open": reviews_open(finding),
                "check": check_code(finding),
                "re_run": re_run_label(finding),
                "section": normalize_space(finding.get("section")),
                "anchors": finding_anchors(finding),
                "related_gdds": related,
                "suggested_action": action,
                "suggested_action_detail": detail,
                "_owner": owner,
                "_index": index,
            }
        )

    owners = unique([item["_owner"] for item in items])
    fix_order, unresolved = upstream_order(dependencies, owners)
    by_owner: dict[str, list[dict]] = {}
    for item in items:
        by_owner.setdefault(item["_owner"], []).append(item)
    groups: list[dict] = []
    for gdd in fix_order:
        group_items = sorted(
            by_owner.get(gdd, []),
            key=lambda item: (
                SEVERITY_RANK.get(item["severity"], len(SEVERITY_RANK)),
                -item["reviews_open"],
                item["_index"],
            ),
        )
        for item in group_items:
            del item["_owner"]
            del item["_index"]
        groups.append(
            {
                "gdd": gdd,
                "depends_on": list(dependencies.get(gdd, [])),
                "depended_on_by": list(reverse.get(gdd, [])),
                "items": group_items,
            }
        )

    blocking = sum(1 for item in items if item["severity"] == "blocking")
    warning = sum(1 for item in items if item["severity"] == "warning")
    plan = {
        "ledger": str(ledger_path),
        "date": normalize_space(ledger.get("date")),
        "verdict": normalize_space(ledger.get("verdict")),
        "counts": {
            "open": len(items),
            "blocking": blocking,
            "warning": warning,
            "info": len(items) - blocking - warning,
            "skipped": skipped,
        },
        "dependencies_source": source,
        "dependencies": dependencies,
        "fix_order": fix_order,
        "unresolved": unresolved,
        "groups": groups,
    }
    if not items:
        plan["message"] = NOTHING_TO_FIX
    return plan


def render_markdown(plan: dict) -> str:
    counts = plan["counts"]
    lines = ["# Cross-GDD fix plan", "", f"- Ledger: `{plan['ledger']}`"]
    meta = [value for value in (plan["date"], f"verdict {plan['verdict']}" if plan["verdict"] else "") if value]
    if meta:
        lines.append("- " + " · ".join(meta))
    lines.append(
        f"- Open: {counts['open']} ({counts['blocking']} blocking, "
        f"{counts['warning']} warning, {counts['info']} info) · "
        f"Skipped: {counts['skipped']} (fixed/resolved/waived)"
    )
    lines.append(f"- Dependencies: {DEPENDENCIES_SOURCE.get(plan['dependencies_source'], plan['dependencies_source'])}")
    if plan["fix_order"]:
        lines.append("- Fix order (upstream first): " + " → ".join(plan["fix_order"]))
    if plan["unresolved"]:
        lines.append(
            "- No upstream end (dependency cycle): " + ", ".join(plan["unresolved"])
        )
    lines.append("")
    if not plan["groups"]:
        lines += [
            plan["message"],
            "",
            "> The planner only reads the ledger and the GDDs; it never edits a GDD.",
            "",
        ]
        return "\n".join(lines)
    for position, group in enumerate(plan["groups"], 1):
        lines.append(f"## {position}. {group['gdd']}")
        if group["depended_on_by"]:
            lines.append(f"- Depended on by: {', '.join(group['depended_on_by'])}")
        if group["depends_on"]:
            lines.append(f"- Depends on: {', '.join(group['depends_on'])}")
        lines.append("")
        for item in group["items"]:
            reviews = item["reviews_open"]
            plural = "s" if reviews != 1 else ""
            lines.append(
                f"- [ ] **{item['id']} · {item['severity']} · "
                f"open {reviews} review{plural}** {item['title']}"
            )
            if item["section"]:
                lines.append(f"  - Section: {item['section']}")
            for anchor in item["anchors"]:
                where = f"`{anchor['file']}:{anchor['line']}`" if anchor["line"] else f"`{anchor['file']}`"
                quote = f" \"{anchor['quote']}\"" if anchor["quote"] else ""
                lines.append(f"  - Anchor: {where}{quote}")
            lines.append(
                "  - Related GDDs to re-check: "
                + (", ".join(item["related_gdds"]) if item["related_gdds"] else "none")
            )
            lines.append(f"  - Re-run: {item['re_run']}")
            lines.append(
                f"  - Suggested action: **{item['suggested_action']}** — "
                f"{item['suggested_action_detail']}"
            )
        lines.append("")
    lines += [
        "> The planner only reads the ledger and the GDDs. It never edits a GDD:",
        "> work the groups top to bottom (upstream first), then re-run the review.",
        "",
    ]
    return "\n".join(lines)


def protected_paths(root: Path, ledger_path: Path) -> set[Path]:
    paths = {ledger_path.resolve()}
    gdd_dir = root / "design/gdd"
    if gdd_dir.is_dir():
        paths.update(path.resolve() for path in gdd_dir.glob("*.md"))
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Turn a cross-GDD review ledger into an ordered, per-GDD fix plan."
    )
    parser.add_argument("--ledger", required=True, help="cross-GDD review ledger JSON")
    parser.add_argument("--root", default=".", help="project root used to derive dependencies")
    parser.add_argument("--json", action="store_true", help="emit the plan as JSON")
    parser.add_argument("--out", help="write the plan to this file instead of stdout")
    args = parser.parse_args(argv)

    ledger_path = Path(args.ledger).resolve()
    if not ledger_path.is_file():
        raise SystemExit(f"gdd-fix-plan: no such ledger: {ledger_path}")
    root = Path(args.root).resolve()
    plan = build_plan(ledger_path, root)

    out = Path(args.out).resolve() if args.out else None
    if out is not None and out in protected_paths(root, ledger_path):
        raise SystemExit(f"gdd-fix-plan: refusing to overwrite {out} (GDD or ledger)")

    rendered = (
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n"
        if args.json
        else render_markdown(plan)
    )
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
