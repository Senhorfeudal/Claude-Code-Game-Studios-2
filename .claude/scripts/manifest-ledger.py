#!/usr/bin/env python3
"""Control manifest ledger for /create-control-manifest.

docs/architecture/control-manifest-ledger.json is the machine view of
docs/architecture/control-manifest.md: every rule the manifest states, with its
layer, kind and source, plus its lifecycle. A regeneration can then say what
changed since the last manifest instead of silently replacing it.

Ledger schema:

    {
      "manifest_version": "2026-12-14",
      "date": "2026-12-14",
      "engine": "Godot 4.4",
      "adrs_covered": ["ADR-0003", "ADR-0005"],
      "rules": [
        {
          "id": "FOUND-REQ-01",
          "layer": "foundation",
          "kind": "required",
          "text": "Load scenes through SceneRouter.",
          "source": "ADR-0003",
          "source_ref": "docs/architecture/adr-0003-scene-router.md#decision",
          "status": "active"
        }
      ]
    }

`kind` is required|forbidden|guardrail|naming|api|library|global; `source` is an
`ADR-NNNN` id or a preference/engine file; `status` is active|removed. A rule's
identity is its `id`, falling back to `kind|layer|normalized text`.

Usage:
    python3 .claude/scripts/manifest-ledger.py diff docs/architecture/control-manifest-ledger.next.json --write
    python3 .claude/scripts/manifest-ledger.py diff new.json --previous old.json --json
    python3 .claude/scripts/manifest-ledger.py status

diff classifies each rule as new / changed (text or source differs) / persisting,
and each rule that disappeared as removed. A removed rule whose source ADR now
reads Superseded or Deprecated is `REMOVED (source superseded)`; any other is
`REMOVED (unexplained)`. Without --previous the previous ledger is
control-manifest-ledger.json in NEW.json's directory. --write stores the
classification in NEW.json, carries `first_seen`, and keeps removed rules with
`status: removed`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LEDGER = "docs/architecture/control-manifest-ledger.json"
ADR_SOURCE = re.compile(r"ADR[-_ ]?(\d{3,4})", re.IGNORECASE)
EXPLAINED_STATUSES = {"superseded", "deprecated"}
LAYER_ORDER = ("foundation", "core", "feature", "presentation", "global")
TRANSITIONS = ("new", "changed", "persisting", "removed")


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def rule_key(rule: dict) -> str:
    identifier = normalize(rule.get("id"))
    if identifier:
        return f"id:{identifier}"
    return "text:" + "|".join(normalize(rule.get(key)) for key in ("kind", "layer", "text"))


def display_id(rule: dict) -> str:
    return str(rule.get("id") or rule_key(rule))


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"manifest-ledger: {path} is not a JSON object")
    data.setdefault("rules", [])
    return data


def prepare(ledger: dict) -> dict:
    date = str(ledger.get("date") or ledger.get("manifest_version") or "")
    for rule in ledger["rules"]:
        rule.setdefault("layer", "global")
        rule.setdefault("kind", "global")
        rule.setdefault("status", "active")
        rule.setdefault("first_seen", date)
    return ledger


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


def adr_statuses(root: Path) -> dict[str, str]:
    return {adr: adr_status(path) for adr, path in adr_files(root).items()}


def workspace_root(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.parent.name == "architecture" and resolved.parent.parent.name == "docs":
        return resolved.parents[2]
    return Path.cwd()


def removal_reason(rule: dict, statuses: dict[str, str]) -> str:
    text = f"{rule.get('source', '')} {rule.get('source_ref', '')}"
    match = ADR_SOURCE.search(text)
    if match:
        adr = f"ADR-{int(match.group(1)):04d}"
        if statuses.get(adr, "").lower() in EXPLAINED_STATUSES:
            return "source superseded"
    return "unexplained"


def layer_name(rule: dict) -> str:
    return normalize(rule.get("layer")) or "global"


def layer_order(layers: dict) -> list[str]:
    known = [layer for layer in LAYER_ORDER if layer in layers]
    return known + sorted(layer for layer in layers if layer not in LAYER_ORDER)


def summary_text(rule: dict, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", str(rule.get("text", ""))).strip()
    if len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    source = str(rule.get("source", "")).strip()
    return f"{text} ({source})" if source else text


def rule_summary(rule: dict) -> dict:
    keys = ("id", "layer", "kind", "transition", "first_seen", "status", "removed_reason")
    return {key: rule[key] for key in keys if rule.get(key) is not None}


def diff(new_path: Path, previous_path: Path | None, write: bool, as_json: bool) -> int:
    new = prepare(load(new_path))
    if previous_path is None:
        candidate = new_path.parent / Path(LEDGER).name
        if candidate.is_file() and candidate.resolve() != new_path.resolve():
            previous_path = candidate
    previous = prepare(load(previous_path)) if previous_path and previous_path.is_file() else None
    date = str(new.get("date") or new.get("manifest_version") or "")
    statuses = adr_statuses(workspace_root(new_path))
    prev_map = {rule_key(rule): rule for rule in (previous or {}).get("rules", [])}
    counts: dict[str, int] = defaultdict(int)
    removed_counts: dict[str, int] = defaultdict(int)
    layers: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    lines: dict[str, list[str]] = defaultdict(list)
    seen: set[str] = set()
    history = [rule for rule in new["rules"] if normalize(rule.get("status")) == "removed"]
    active_rules = [rule for rule in new["rules"] if normalize(rule.get("status")) != "removed"]
    current = len(active_rules)

    for rule in active_rules:
        key = rule_key(rule)
        seen.add(key)
        prior = prev_map.get(key)
        rule["status"] = "active"
        if prior is None:
            transition = "new"
        else:
            rule["first_seen"] = prior.get("first_seen") or rule.get("first_seen") or date
            if normalize(rule.get("text")) != normalize(prior.get("text")) or normalize(
                rule.get("source")
            ) != normalize(prior.get("source")):
                transition = "changed"
            else:
                transition = "persisting"
        rule["transition"] = transition
        counts[transition] += 1
        layer = layer_name(rule)
        layers[layer][transition] += 1
        if transition != "persisting":
            lines[transition].append(
                f"{transition.upper():9} {display_id(rule)} [{layer}] {summary_text(rule)}"
            )

    removed: list[dict] = []
    for key, prior in prev_map.items():
        if key in seen:
            continue
        entry = dict(prior)
        reason = removal_reason(entry, statuses)
        entry.update(status="removed", transition="removed", removed_reason=reason, last_seen=date)
        removed.append(entry)
        counts["removed"] += 1
        removed_counts[reason] += 1
        layer = layer_name(entry)
        layers[layer]["removed"] += 1
        layers[layer]["superseded" if reason == "source superseded" else "unexplained"] += 1

    result = {
        "previous": str(previous_path) if previous_path else None,
        "counts": {key: counts.get(key, 0) for key in TRANSITIONS},
        "removed": {
            "source superseded": removed_counts.get("source superseded", 0),
            "unexplained": removed_counts.get("unexplained", 0),
        },
        "layers": {layer: dict(stats) for layer, stats in layers.items()},
        "rules": [rule_summary(rule) for rule in active_rules]
        + [rule_summary(entry) for entry in removed],
    }

    if write:
        history_keys = {rule_key(rule) for rule in history}
        new["rules"] = active_rules + [
            entry for entry in removed if rule_key(entry) not in history_keys
        ] + history
        new_path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print(f"## Control manifest ledger diff vs {previous_path.name if previous_path else 'none'}")
        print(
            f"Rules: {len(prev_map)} previous · {current} now · "
            f"NEW {counts.get('new', 0)} · CHANGED {counts.get('changed', 0)} · "
            f"REMOVED {counts.get('removed', 0)} · PERSISTING {counts.get('persisting', 0)}"
        )
        for entry in removed:
            label = (
                "REMOVED (source superseded)"
                if entry["removed_reason"] == "source superseded"
                else "REMOVED (unexplained)"
            )
            print(f"{label:28} {display_id(entry)} [{layer_name(entry)}] {summary_text(entry)}")
        for transition in ("changed", "new"):
            for line in lines[transition]:
                print(line)
        if counts.get("persisting"):
            print(f"PERSISTING {counts['persisting']} rule(s) unchanged")
        print("Per layer:")
        for layer in layer_order(layers):
            stats = layers[layer]
            active = stats.get("new", 0) + stats.get("changed", 0) + stats.get("persisting", 0)
            print(
                f"- {layer}: {active} active · new {stats.get('new', 0)} · "
                f"changed {stats.get('changed', 0)} · removed {stats.get('removed', 0)} "
                f"({stats.get('superseded', 0)} superseded, "
                f"{stats.get('unexplained', 0)} unexplained) · "
                f"persisting {stats.get('persisting', 0)}"
            )
        if write:
            print(f"Wrote {new_path}")
    return 0


def status(root: Path, as_json: bool) -> int:
    path = root / LEDGER
    if not path.is_file():
        raise SystemExit(f"manifest-ledger: no {LEDGER} found under {root}")
    ledger = prepare(load(path))
    statuses = adr_statuses(root)
    active: dict[str, int] = defaultdict(int)
    removed: list[dict] = []
    for rule in ledger["rules"]:
        if normalize(rule.get("status")) == "removed":
            removed.append({**rule, "removed_reason": removal_reason(rule, statuses)})
        else:
            active[layer_name(rule)] += 1
    total = sum(active.values())
    superseded = [rule for rule in removed if rule["removed_reason"] == "source superseded"]
    unexplained = [rule for rule in removed if rule["removed_reason"] == "unexplained"]

    if as_json:
        print(
            json.dumps(
                {
                    "ledger": str(path),
                    "manifest_version": ledger.get("manifest_version"),
                    "engine": ledger.get("engine"),
                    "layers": {layer: active[layer] for layer in layer_order(active)},
                    "active": total,
                    "removed": {
                        "source superseded": [display_id(rule) for rule in superseded],
                        "unexplained": [display_id(rule) for rule in unexplained],
                    },
                },
                indent=2,
            )
        )
        return 0

    print(f"Ledger: {path}")
    print(
        f"Manifest {ledger.get('manifest_version', '?')} · engine {ledger.get('engine', '?')}"
    )
    print("Active rules per layer:")
    for layer in layer_order(active):
        print(f"- {layer}: {active[layer]}")
    print(f"Total active: {total}")
    print(f"REMOVED (source superseded): {len(superseded)}")
    print(f"REMOVED (unexplained): {len(unexplained)}")
    for rule in unexplained:
        print(f"- {display_id(rule)} [{layer_name(rule)}] {summary_text(rule)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Control manifest ledger operations for /create-control-manifest."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    diff_parser = sub.add_parser("diff", help="classify rules against the previous manifest ledger")
    diff_parser.add_argument("ledger")
    diff_parser.add_argument("--previous")
    diff_parser.add_argument("--write", action="store_true")
    diff_parser.add_argument("--json", action="store_true")

    status_parser = sub.add_parser("status", help="active rules per layer and unexplained removals")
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
    return status(Path(args.root).resolve(), args.json)


if __name__ == "__main__":
    sys.exit(main())
