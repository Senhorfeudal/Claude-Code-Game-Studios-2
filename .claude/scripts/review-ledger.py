#!/usr/bin/env python3
"""Cross-GDD review ledger: diff, status, gate summary and contradiction graph.

The /review-all-gdds report is written as markdown (human view) and JSON
(machine view). This script keeps the JSON honest across reviews: it assigns a
stable fingerprint per finding, classifies it as new / recurring / reopened /
resolved against the previous review, carries first_seen and an open-review
count, and can print the gate summary or a Mermaid graph with hubs and a fix
order.

Usage:
    python3 .claude/scripts/review-ledger.py diff design/gdd/gdd-cross-review-2026-12-14.json
    python3 .claude/scripts/review-ledger.py diff NEW.json --previous OLD.json --write
    python3 .claude/scripts/review-ledger.py status
    python3 .claude/scripts/review-ledger.py gate --strict
    python3 .claude/scripts/review-ledger.py graph --mermaid

Run diff before asking to write the report, and pass --write only after the
write approval: it rewrites the JSON with the enriched fields.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

SEVERITY_ORDER = {"blocking": 0, "warning": 1, "info": 2}
OPEN_STATUSES = {"open", "reopened"}
CLOSED_STATUSES = {"fixed", "resolved"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def fingerprint(finding: dict) -> str:
    """Stable identity of a finding across reviews."""
    key = "|".join(
        [
            finding.get("category") or finding.get("kind", ""),
            finding.get("check", ""),
            ",".join(sorted(str(item) for item in finding.get("gdds", []))),
            normalize(finding.get("title") or finding.get("message", "")),
        ]
    )
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"review-ledger: {path} is not a JSON object")
    data.setdefault("findings", [])
    return data


def latest(root: Path, exclude: Path | None = None) -> Path | None:
    candidates = sorted((root / "design/gdd").glob("gdd-cross-review-*.json"))
    if exclude is not None:
        candidates = [path for path in candidates if path.resolve() != exclude]
    return candidates[-1] if candidates else None


def prepare(ledger: dict) -> dict:
    date = ledger.get("date") or ""
    for index, finding in enumerate(ledger["findings"], 1):
        finding.setdefault("fingerprint", fingerprint(finding))
        finding.setdefault("id", f"GCR-{date}-F{index:02d}")
        finding.setdefault("status", "open")
        finding.setdefault("first_seen", date)
        finding.setdefault("last_seen", date)
        finding.setdefault("reviews_open", 1)
        finding.setdefault("gdds", [])
        finding.setdefault("severity", "warning")
    return ledger


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        try:
            root = new_path.resolve().parents[2]
        except IndexError:
            root = Path(".")
        previous_path = latest(root, exclude=new_path.resolve())
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    prev_map = {item["fingerprint"]: item for item in (previous or {}).get("findings", [])}
    date = new.get("date", "")

    counts = defaultdict(int)
    summary: list[str] = []
    seen: set[str] = set()
    for finding in new["findings"]:
        fp = finding["fingerprint"]
        seen.add(fp)
        prior = prev_map.get(fp)
        if prior is None:
            finding["transition"] = "new"
            finding["first_seen"] = finding.get("first_seen") or date
            finding["reviews_open"] = 1
        else:
            prior_status = str(prior.get("status", "open"))
            finding["first_seen"] = prior.get("first_seen") or date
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
            f"[{finding['severity']}] {finding.get('title', '')}"
            f" (open {finding['reviews_open']} review(s))"
        )

    resolved = []
    for fp, prior in prev_map.items():
        if fp in seen or prior.get("status") not in OPEN_STATUSES | {"open"}:
            continue
        entry = dict(prior)
        entry.update(
            status="resolved",
            transition="resolved",
            last_seen=date,
            resolved_in=date,
        )
        entry["history"] = list(prior.get("history", [])) + ["resolved"]
        new["findings"].append(entry)
        resolved.append(entry)
        counts["resolved"] += 1
        summary.append(
            f"RESOLVED  {entry['id']} [{entry['severity']}] {entry.get('title', '')}"
        )

    new["ledger"] = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")},
    }
    if write:
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps({"ledger": new["ledger"], "summary": summary}, indent=2))
    else:
        previous_label = previous_path.name if previous_path else "none"
        print(f"## Ledger diff vs {previous_label}")
        print(
            "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
                **{key: counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")}
            )
        )
        for line in summary:
            print(f"- {line}")
        if write:
            print(f"\nWrote {new_path}")
    return 0


def resolve_ledger(args: argparse.Namespace, root: Path) -> Path:
    if args.ledger:
        return Path(args.ledger)
    found = latest(root)
    if not found:
        raise SystemExit("review-ledger: no design/gdd/gdd-cross-review-*.json found")
    return found


def status(root: Path, as_json: bool) -> int:
    path = resolve_ledger(argparse.Namespace(ledger=None), root)
    ledger = prepare(load(path))
    open_findings = [
        item for item in ledger["findings"] if item["status"] not in CLOSED_STATUSES
    ]
    open_findings.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(item["severity"], 9),
            -int(item.get("reviews_open", 1)),
        )
    )
    if as_json:
        print(json.dumps({"ledger": str(path), "open": open_findings}, indent=2))
    else:
        print(f"Ledger: {path}  ({len(open_findings)} open)")
        for item in open_findings:
            print(
                f"- {item['id']} [{item['severity']}] {item.get('title', '')} "
                f"(open {item.get('reviews_open', 1)} review(s), status {item['status']})"
            )
    return 0


def gate(root: Path, args: argparse.Namespace) -> int:
    path = resolve_ledger(args, root)
    ledger = prepare(load(path))
    open_findings = [
        item for item in ledger["findings"] if item["status"] not in CLOSED_STATUSES
    ]
    blocking = sum(1 for item in open_findings if item["severity"] == "blocking")
    warning = sum(1 for item in open_findings if item["severity"] == "warning")
    verdict = "FAIL" if blocking else ("CONCERNS" if warning else "PASS")
    print(
        f"GATE: {verdict} ({blocking} blocking, {warning} warning) "
        f"from {path.name}"
    )
    if args.strict and blocking:
        return 1
    return 0


def graph(root: Path, args: argparse.Namespace) -> int:
    path = resolve_ledger(args, root)
    ledger = prepare(load(path))
    dependencies: dict[str, set[str]] = {
        key: set(value) for key, value in (ledger.get("dependencies") or {}).items()
    }
    findings: dict[str, int] = defaultdict(int)
    for item in ledger["findings"]:
        for gdd in item.get("gdds", []):
            findings[gdd] += 1
    nodes = set(dependencies) | set(findings) | {
        dep for deps in dependencies.values() for dep in deps
    }
    for node in nodes:
        dependencies.setdefault(node, set())

    def node_id(name: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", Path(name).stem)

    lines = ["graph LR"]
    for node in sorted(nodes):
        label = f"{node} ({findings.get(node, 0)})"
        lines.append(f'    {node_id(node)}["{label}"]')
    for source in sorted(dependencies):
        for target in sorted(dependencies[source]):
            lines.append(f"    {node_id(source)} --> {node_id(target)}")

    degree = defaultdict(int)
    for source, targets in dependencies.items():
        degree[source] += len(targets)
        for target in targets:
            degree[target] += 1
    hubs = sorted(nodes, key=lambda n: (-(degree[n] + findings.get(n, 0)), n))[:3]

    order: list[str] = []
    pending = {node: set(deps) for node, deps in dependencies.items()}
    remaining = set(nodes)
    while remaining:
        ready = sorted(
            (node for node in remaining if not pending.get(node)),
            key=lambda n: (-findings.get(n, 0), n),
        )
        if not ready:
            cycle = sorted(remaining, key=lambda n: (-findings.get(n, 0), n))
            lines.append(f"    %% CYCLE: {' -> '.join(cycle)}")
            ready = [cycle[0]]
        for node in ready:
            order.append(node)
            remaining.discard(node)
            for deps in pending.values():
                deps.discard(node)

    if args.mermaid:
        print("\n".join(lines))
        return 0
    print("```mermaid")
    print("\n".join(lines))
    print("```")
    print(f"Hubs: {', '.join(hubs) if hubs else 'none'}")
    print(f"FIX ORDER (upstream first): {' → '.join(order) if order else 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ledger operations for /review-all-gdds reports."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify findings against the previous review")
    diff_parser.add_argument("ledger", help="new ledger JSON")
    diff_parser.add_argument("--previous", help="previous ledger (default: latest)")
    diff_parser.add_argument("--write", action="store_true", help="rewrite the enriched JSON")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="list open findings of the latest ledger")
    status_parser.add_argument("--root", default=".")
    status_parser.add_argument("--json", action="store_true")

    gate_parser = sub.add_parser("gate", help="print the gate summary")
    gate_parser.add_argument("ledger", nargs="?")
    gate_parser.add_argument("--root", default=".")
    gate_parser.add_argument("--strict", action="store_true", help="exit 1 on blocking")

    graph_parser = sub.add_parser("graph", help="Mermaid graph, hubs and fix order")
    graph_parser.add_argument("ledger", nargs="?")
    graph_parser.add_argument("--root", default=".")
    graph_parser.add_argument("--mermaid", action="store_true", help="print only the block")

    args = parser.parse_args(argv)
    root = Path(getattr(args, "root", ".")).resolve()
    if args.command == "diff":
        return diff(
            Path(args.ledger).resolve(),
            Path(args.previous).resolve() if args.previous else None,
            args.write,
            args.json,
        )
    if args.command == "status":
        return status(root, args.json)
    if args.command == "gate":
        return gate(root, args)
    return graph(root, args)


if __name__ == "__main__":
    sys.exit(main())
