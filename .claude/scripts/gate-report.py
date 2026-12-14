#!/usr/bin/env python3
"""Render the /gate-check markdown report from its JSON ledger.

The Section 5 report and the ledger are two views of the same checklist, and a
hand-written report drifts from the JSON the moment an item changes. This
script renders the report from the ledger (plus optional gate-evidence
findings) so the two cannot disagree: each artifact and quality line carries
its item's status and evidence, Blockers are every required fail / NOT
ASSESSED item, Recommendations are the CONCERNS items, and the verdict is the
computed one, never a softer draft typed by hand.

Usage:
    python3 .claude/scripts/gate-report.py --ledger production/gate-checks/gate-production-2026-12-14.json
    python3 .claude/scripts/gate-report.py --ledger gate.json --evidence gate-evidence.json
    python3 .claude/scripts/gate-report.py --ledger gate.json --json
    python3 .claude/scripts/gate-report.py --ledger gate.json --out production/gate-checks/gate-production-2026-12-14.md

Without `--out` the report only goes to stdout. `--out` is used only after the
user approved the write; the script itself cannot know about that approval.

Exit codes: 0 rendered, 3 the ledger declares PASS but the items compute another
verdict (the mismatch is printed to stderr and nothing is rendered), 1 unreadable
input.
"""

from __future__ import annotations

import argparse
import json
import sys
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
PHASE_TRANSITIONS = {
    "systems-design": ("Concept", "Systems Design"),
    "technical-setup": ("Systems Design", "Technical Setup"),
    "pre-production": ("Technical Setup", "Pre-Production"),
    "production": ("Pre-Production", "Production"),
    "polish": ("Production", "Polish"),
    "release": ("Polish", "Release"),
}
STATUS_LABELS = {
    "pass": "PASS",
    "fail": "FAILED",
    "concerns": "CONCERNS",
    "not-assessed": "NOT ASSESSED",
    "manual": "MANUAL CHECK NEEDED",
    "na": "N/A",
}
VERDICT_NOTES = {
    "PASS": "All required artifacts present, all quality checks passing",
    "CONCERNS": (
        "Minor gaps exist but can be addressed during the next stage — the stage "
        "advances only if the user explicitly accepts them (Section 6)"
    ),
    "FAIL": "Critical blockers must be resolved before advancing",
    "NOT ASSESSED": (
        "One or more required checks could not be run at all — the Blockers "
        "section names which, and why"
    ),
}
CHAIN_NOTE = "5 questions checked — verdict [unchanged | revised from X to Y]"


def load_json(path: Path, what: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SystemExit(f"gate-report: cannot read {what} {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SystemExit(f"gate-report: {what} {path} is not valid JSON: {error}") from error


def load_ledger(path: Path) -> dict:
    data = load_json(path, "ledger")
    if not isinstance(data, dict):
        raise SystemExit(f"gate-report: {path} is not a JSON object")
    items = data.setdefault("items", [])
    if not isinstance(items, list):
        raise SystemExit(f"gate-report: {path}: 'items' is not a list")
    date = data.get("date", "")
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise SystemExit(f"gate-report: {path}: item {index} is not an object")
        item.setdefault("id", f"GATE-{date}-I{index:02d}")
        item.setdefault("kind", "artifact")
        item.setdefault("status", "manual")
        item.setdefault("required", True)
        item.setdefault("first_seen", date)
        item.setdefault("runs_open", 0)
    return data


def load_evidence(path: Path) -> list[dict]:
    data = load_json(path, "evidence")
    if isinstance(data, list):
        findings = data
    elif isinstance(data, dict):
        findings = data.get("findings", [])
    else:
        raise SystemExit(f"gate-report: {path} is not a findings object or list")
    if not isinstance(findings, list):
        raise SystemExit(f"gate-report: {path}: 'findings' is not a list")
    return [finding for finding in findings if isinstance(finding, dict)]


def effective_verdict(ledger: dict) -> dict:
    """Apply the skill's precedence: FAIL > CONCERNS > NOT ASSESSED > PASS."""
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
    if has_fail:
        verdict = "FAIL"
    elif has_concerns:
        verdict = "CONCERNS"
    elif required_unknown:
        verdict = "NOT ASSESSED"
    else:
        verdict = "PASS"
    return {
        "verdict": verdict,
        "override_allowed": verdict == "CONCERNS" and not required_unknown,
        "unknown_required": [item.get("name", item["id"]) for item in required_unknown],
        "declared": str(ledger.get("verdict", "")).upper() or None,
    }


def resolved_verdict(ledger: dict) -> dict:
    """Use the ledger's stored computed verdict when present, else recompute it."""
    computed = ledger.get("computed")
    if isinstance(computed, dict) and str(computed.get("verdict", "")).upper() in VERDICT_ORDER:
        resolved = effective_verdict(ledger)
        resolved.update(computed)
        resolved["verdict"] = str(computed["verdict"]).upper()
        return resolved
    return effective_verdict(ledger)


def declared_verdict(ledger: dict) -> str | None:
    value = str(ledger.get("verdict", "")).strip().upper()
    return value or None


def verdict_mismatch(ledger: dict, computed: dict) -> str | None:
    declared = declared_verdict(ledger)
    if declared == "PASS" and computed["verdict"] != "PASS":
        return (
            f"MISMATCH: the ledger declares PASS but the items compute "
            f"{computed['verdict']} (override "
            f"{'allowed' if computed.get('override_allowed') else 'not allowed'})"
        )
    return None


def all_items(ledger: dict) -> list[dict]:
    items = [dict(item) for item in ledger["items"]]
    directors = ledger.get("directors") or {}
    for name, verdict in sorted((str(key), value) for key, value in directors.items()):
        raw = str(verdict).strip()
        items.append(
            {
                "id": f"DIR-{name}",
                "kind": "director",
                "name": f"Director {name}",
                "status": DIRECTOR_VERDICTS.get(raw.upper(), "manual"),
                "required": True,
                "evidence": f"verdict {raw or 'none'}",
            }
        )
    return items


def counts(items: list[dict]) -> tuple[int, int]:
    required = [item for item in items if item.get("required", True)]
    passing = [
        item for item in required if str(item.get("status", "")).lower() in ITEM_PASS
    ]
    return len(passing), len(required)


def item_line(item: dict) -> str:
    status = str(item.get("status", "manual")).lower()
    required = bool(item.get("required", True))
    if status in ITEM_PASS:
        marker = "x"
    elif status == "fail":
        marker = " "
    elif status == "concerns":
        marker = "!"
    elif required:
        marker = "?"
    else:
        marker = "-"
    name = str(item.get("name") or item.get("id") or "unnamed item")
    path = str(item.get("path") or "").strip()
    evidence = str(item.get("evidence") or "").strip()
    label = STATUS_LABELS.get(status, status.upper() or "UNKNOWN")
    line = f"- [{marker}] {name}"
    if path and path not in name:
        line += f" (`{path}`)"
    if status in ITEM_PASS:
        if evidence:
            line += f" — {evidence}"
    else:
        line += f" — {label}"
        if evidence:
            line += f": {evidence}"
    if not required:
        line += " (not required)"
    return line


def blocker_items(items: list[dict]) -> list[dict]:
    blocking = [
        item
        for item in items
        if item.get("required", True)
        and str(item.get("status", "")).lower() in (ITEM_FAIL | ITEM_UNKNOWN)
    ]
    return sorted(
        blocking,
        key=lambda item: 0 if str(item.get("status", "")).lower() in ITEM_FAIL else 1,
    )


def blocker_line(number: int, item: dict) -> str:
    status = str(item.get("status", "")).lower()
    label = STATUS_LABELS.get(status, status.upper() or "UNKNOWN")
    if status in ITEM_UNKNOWN and "NOT ASSESSED" not in label:
        label = f"NOT ASSESSED ({label})"
    name = str(item.get("name") or item.get("id") or "unnamed item")
    evidence = str(item.get("evidence") or "").strip()
    path = str(item.get("path") or "").strip()
    detail = evidence or (f"`{path}`" if path and path not in name else "")
    line = f"{number}. **{name}** [{label}]"
    if detail:
        line += f" — {detail}"
    return line


def recommendation_items(items: list[dict]) -> list[dict]:
    result = []
    for item in items:
        status = str(item.get("status", "")).lower()
        if status == "concerns" or (
            not item.get("required", True) and status not in ITEM_PASS
        ):
            result.append(item)
    return result


def recommendation_line(item: dict) -> str:
    status = str(item.get("status", "")).lower()
    label = STATUS_LABELS.get(status, status.upper() or "UNKNOWN")
    name = str(item.get("name") or item.get("id") or "unnamed item")
    evidence = str(item.get("evidence") or "").strip()
    line = f"- **{name}** [{label}]"
    if not item.get("required", True):
        line += " (not required)"
    if evidence:
        line += f" — {evidence}"
    return line


def evidence_lines(findings: list[dict]) -> list[str]:
    order = {"blocking": 0, "not-assessed": 1, "warning": 2, "info": 3}
    selected = [
        finding
        for finding in findings
        if str(finding.get("severity", "")).lower() in ("blocking", "not-assessed", "warning")
    ]
    selected.sort(key=lambda finding: order.get(str(finding.get("severity", "")).lower(), 9))
    lines = []
    for finding in selected:
        where = str(finding.get("file") or "")
        if where and finding.get("line"):
            where = f"{where}:{finding['line']}"
        lines.append(
            f"- Evidence [{str(finding.get('severity', '')).lower()}] "
            f"{finding.get('check', 'check')}: {finding.get('message', '')}"
            + (f" ({where})" if where else "")
        )
    return lines


def transition_label(ledger: dict) -> str:
    explicit = str(ledger.get("transition") or "").strip()
    if explicit:
        return explicit
    gate = str(ledger.get("gate") or "").strip()
    if "→" in gate or "->" in gate:
        return gate
    pair = PHASE_TRANSITIONS.get(gate.lower())
    if pair:
        return f"{pair[0]} → {pair[1]}"
    return gate.title() if gate else "Unknown gate"


def diff_lines(ledger: dict) -> list[str]:
    block = ledger.get("ledger")
    if not isinstance(block, dict):
        return [
            "No ledger diff recorded (run `gate-ledger.py diff <ledger> --write`)."
        ]
    raw_counts = block.get("counts") or {}
    counts_row = {
        key: raw_counts.get(key, 0) for key in ("new", "recurring", "reopened", "resolved")
    }
    lines = [
        "NEW {new} · RECURRING {recurring} · REOPENED {reopened} · RESOLVED {resolved}".format(
            **counts_row
        )
    ]
    previous = block.get("previous")
    if previous:
        lines.append(f"Compared with: `{previous}`")
    else:
        lines.append("First gate for this transition.")
    for item in ledger["items"]:
        transition = str(item.get("transition") or "").lower()
        if transition not in ("new", "recurring", "reopened", "resolved"):
            continue
        lines.append(
            f"- {transition.upper():9} {item.get('id', '')} "
            f"[{item.get('status', '')}] {item.get('name', '')} "
            f"(open {item.get('runs_open', 0)} run(s))"
        )
    carried = [
        risk
        for risk in ledger.get("accepted_risks") or []
        if isinstance(risk, dict) and risk.get("still_open")
    ]
    if carried:
        lines.append(f"- {len(carried)} previously accepted risk(s) still open")
    return lines


def risk_line(risk: dict) -> str:
    label = str(risk.get("risk") or risk.get("item") or "accepted risk")
    item = str(risk.get("item") or "")
    accepted = str(risk.get("accepted") or risk.get("date") or "date not recorded")
    state = "still open" if risk.get("still_open") else "closed"
    suffix = f" (`{item}`)" if item and item not in label else ""
    return f"- {label}{suffix} — accepted by the user, {accepted} [{state}]"


def build_report(ledger: dict, ledger_path: str, findings: list[dict]) -> dict:
    items = all_items(ledger)
    artifacts = [
        item for item in items if str(item.get("kind", "artifact")) == "artifact"
    ]
    quality = [
        item for item in items if str(item.get("kind", "artifact")) != "artifact"
    ]
    computed = resolved_verdict(ledger)
    return {
        "gate": ledger.get("gate", ""),
        "transition": transition_label(ledger),
        "date": ledger.get("date", ""),
        "ledger": ledger_path,
        "artifacts": {
            "present": counts(artifacts)[0],
            "required": counts(artifacts)[1],
            "items": artifacts,
        },
        "quality": {
            "passing": counts(quality)[0],
            "required": counts(quality)[1],
            "items": quality,
        },
        "ledger_diff": ledger.get("ledger"),
        "diff_lines": diff_lines(ledger),
        "blockers": blocker_items(items),
        "recommendations": recommendation_items(items),
        "evidence": findings,
        "verdict": computed["verdict"],
        "declared": declared_verdict(ledger),
        "override_allowed": bool(computed.get("override_allowed")),
        "accepted_risks": [
            risk
            for risk in ledger.get("accepted_risks") or []
            if isinstance(risk, dict)
        ],
        "chain_of_verification": CHAIN_NOTE,
    }


def render_markdown(report: dict) -> str:
    lines = [
        f"## Gate Check: {report['transition']}",
        "",
        f"**Date**: {report['date']}",
        "**Checked by**: gate-check skill",
        f"**Ledger**: {report['ledger']}",
        "",
        (
            f"### Required Artifacts: {report['artifacts']['present']}"
            f"/{report['artifacts']['required']} present"
        ),
    ]
    lines += [item_line(item) for item in report["artifacts"]["items"]] or [
        "- No artifact items recorded."
    ]
    lines += [
        "",
        (
            f"### Quality Checks: {report['quality']['passing']}"
            f"/{report['quality']['required']} passing"
        ),
    ]
    lines += [item_line(item) for item in report["quality"]["items"]] or [
        "- No quality items recorded."
    ]
    lines += ["", "### Ledger Diff"] + report["diff_lines"]
    lines += ["", "### Blockers"]
    if report["blockers"]:
        lines += [
            blocker_line(number, item)
            for number, item in enumerate(report["blockers"], 1)
        ]
    else:
        lines.append("None.")
    lines += ["", "### Recommendations"]
    recommendations = [
        recommendation_line(item) for item in report["recommendations"]
    ] + evidence_lines(report["evidence"])
    lines += recommendations or ["- None."]
    verdict = report["verdict"]
    lines += [
        "",
        f"### Verdict: {verdict}",
        f"- **{verdict}**: {VERDICT_NOTES.get(verdict, '')}",
    ]
    if report["accepted_risks"]:
        lines += ["", "### Accepted Risks"]
        lines += [risk_line(risk) for risk in report["accepted_risks"]]
    lines += ["", f"### Chain-of-Verification: {report['chain_of_verification']}"]
    return "\n".join(lines) + "\n"


def item_summary(item: dict) -> dict:
    keys = (
        "id",
        "kind",
        "name",
        "status",
        "required",
        "evidence",
        "path",
        "runs_open",
        "transition",
    )
    return {key: item[key] for key in keys if key in item}


def json_report(report: dict) -> dict:
    return {
        "gate": report["gate"],
        "transition": report["transition"],
        "date": report["date"],
        "ledger": report["ledger"],
        "artifacts": {
            "present": report["artifacts"]["present"],
            "required": report["artifacts"]["required"],
            "items": [item_summary(item) for item in report["artifacts"]["items"]],
        },
        "quality": {
            "passing": report["quality"]["passing"],
            "required": report["quality"]["required"],
            "items": [item_summary(item) for item in report["quality"]["items"]],
        },
        "ledger_diff": report["ledger_diff"],
        "blockers": [item_summary(item) for item in report["blockers"]],
        "recommendations": [
            item_summary(item) for item in report["recommendations"]
        ],
        "evidence": report["evidence"],
        "verdict": {
            "declared": report["declared"],
            "computed": report["verdict"],
            "override_allowed": report["override_allowed"],
        },
        "accepted_risks": report["accepted_risks"],
        "chain_of_verification": report["chain_of_verification"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render the /gate-check markdown report from its JSON ledger."
    )
    parser.add_argument(
        "--ledger", required=True, help="gate ledger JSON written by gate-ledger.py"
    )
    parser.add_argument(
        "--evidence", help="optional gate-evidence.py --json output"
    )
    parser.add_argument(
        "--out",
        help="write the report to this file instead of stdout (only after the write is approved)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit the structured report as JSON"
    )
    args = parser.parse_args(argv)

    ledger = load_ledger(Path(args.ledger))
    computed = resolved_verdict(ledger)
    mismatch = verdict_mismatch(ledger, computed)
    if mismatch:
        print(mismatch, file=sys.stderr)
        return 3

    findings = load_evidence(Path(args.evidence)) if args.evidence else []
    report = build_report(ledger, args.ledger, findings)
    if args.json:
        text = json.dumps(json_report(report), indent=2, ensure_ascii=False) + "\n"
    else:
        text = render_markdown(report)

    if args.out:
        out = Path(args.out)
        if out.parent != Path("."):
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"Wrote {out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
