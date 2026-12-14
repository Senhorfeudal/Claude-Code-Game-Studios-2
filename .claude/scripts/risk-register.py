#!/usr/bin/env python3
"""Persistent accepted-risk register for /gate-check.

When the user accepts CONCERNS at a gate, the risk is written to the gate
ledger's `accepted_risks`, but that only carries forward while the matching
ledger item stays open. A risk that outlives its item, or crosses several
gates, would silently disappear. This register is the durable record: every
accepted risk gets a stable id and a review date, and later gates surface it
until someone closes it with a reason.

Register path: `production/gate-checks/accepted-risks.json`

Schema:

    {
      "risks": [
        {
          "id": "RISK-<gate>-<nn>",        # stable, never reused
          "gate": "<phase>",               # e.g. pre-production
          "item": "<ledger item id>",       # the CONCERNS item it came from
          "risk": "<what the user accepted>",
          "accepted": "YYYY-MM-DD",
          "review_by": "YYYY-MM-DD",
          "owner": "<name>",
          "status": "open|mitigated|expired|closed",
          "closed_in": "<reference>: <reason>"
        }
      ]
    }

Ids are stable (`RISK-<gate>-<nn>`) and never reused, even after a risk is
closed. A risk is never deleted: `close` keeps the entry and records where and
why in `closed_in`. `expire` only flags an `open` risk whose `review_by` is in
the past; it never deletes or closes it.

Usage:
    python3 .claude/scripts/risk-register.py add --gate pre-production \\
        --item GATE-2026-12-14-I03 --risk "architecture docs incomplete" \\
        --review-days 30 --owner "lead"
    python3 .claude/scripts/risk-register.py list --open
    python3 .claude/scripts/risk-register.py list --json
    python3 .claude/scripts/risk-register.py expire
    python3 .claude/scripts/risk-register.py carry --gate production
    python3 .claude/scripts/risk-register.py close RISK-pre-production-01 \\
        --reason "ADRs written" --in "production gate 2027-01-10"

Exit codes: 0 done, 1 unreadable register or unknown risk id, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

REGISTER = "production/gate-checks/accepted-risks.json"
STATUSES = ("open", "mitigated", "expired", "closed")
PHASE_ORDER = (
    "systems-design",
    "technical-setup",
    "pre-production",
    "production",
    "polish",
    "release",
)
CARRY_PRIORITY = {"expired": 0, "open": 1, "mitigated": 2}


def normalize_gate(value: str) -> str:
    """Phase name as used in ids and filters: lowercase, dash-separated."""
    gate = value.strip().lower().replace("_", "-")
    return "-".join(part for part in gate.replace("→", "-").split() if part)


def parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise SystemExit(
            f"risk-register: {label} must be YYYY-MM-DD, got {value!r}"
        ) from error


def register_path(root: Path) -> Path:
    return root / REGISTER


def load_register(root: Path) -> list[dict]:
    path = register_path(root)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SystemExit(f"risk-register: cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SystemExit(f"risk-register: {path} is not valid JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("risks", []), list):
        raise SystemExit(f"risk-register: {path} must hold a 'risks' list")
    return [risk for risk in data.get("risks", []) if isinstance(risk, dict)]


def save_register(root: Path, risks: list[dict]) -> None:
    path = register_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"risks": risks}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def next_id(risks: list[dict], gate: str) -> str:
    """Next free RISK-<gate>-<nn>; closed ids still count, so none is reused."""
    prefix = f"RISK-{gate}-"
    highest = 0
    for risk in risks:
        risk_id = str(risk.get("id", ""))
        if not risk_id.startswith(prefix):
            continue
        suffix = risk_id[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1:02d}"


def counts(risks: list[dict]) -> dict:
    result = {status: 0 for status in STATUSES}
    for risk in risks:
        status = str(risk.get("status", "open"))
        result[status] = result.get(status, 0) + 1
    result["total"] = len(risks)
    result["not_closed"] = len(risks) - result["closed"]
    return result


def review_is_past(review_by: object, today: date) -> bool:
    try:
        return date.fromisoformat(str(review_by)) < today
    except ValueError:
        return False


def risk_line(risk: dict) -> str:
    status = str(risk.get("status", "open"))
    parts = [
        f"{risk.get('id', '?')} [{status}]",
        (
            f"{risk.get('gate', '?')} · {risk.get('item', 'no item')} · "
            f"{risk.get('risk', 'no description')}"
        ),
        f"review by {risk.get('review_by', 'unset')}",
        f"owner {risk.get('owner', 'unassigned')}",
    ]
    if risk.get("closed_in"):
        parts.append(f"closed: {risk['closed_in']}")
    return "- " + " · ".join(parts)


def command_add(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    gate = normalize_gate(args.gate)
    if not gate:
        raise SystemExit("risk-register: --gate must not be empty")
    if not args.item.strip():
        raise SystemExit("risk-register: --item must not be empty")
    if not args.risk.strip():
        raise SystemExit("risk-register: --risk must not be empty")
    if args.review_days < 0:
        raise SystemExit("risk-register: --review-days must be 0 or more")
    today = parse_date(args.today, "--today") if args.today else date.today()
    review_by = today + timedelta(days=args.review_days)
    risks = load_register(root)

    duplicate = next(
        (
            risk
            for risk in risks
            if str(risk.get("status")) != "closed"
            and risk.get("gate") == gate
            and risk.get("item") == args.item
            and str(risk.get("risk", "")).strip().lower()
            == args.risk.strip().lower()
        ),
        None,
    )
    if duplicate is not None:
        print(
            f"Already registered as {duplicate['id']} "
            f"({duplicate.get('status')}); nothing added."
        )
        return 0

    entry = {
        "id": next_id(risks, gate),
        "gate": gate,
        "item": args.item,
        "risk": args.risk.strip(),
        "accepted": today.isoformat(),
        "review_by": review_by.isoformat(),
        "owner": args.owner,
        "status": "open",
        "closed_in": "",
    }
    risks.append(entry)
    save_register(root, risks)
    print(
        f"Added {entry['id']} · review by {entry['review_by']} "
        f"· owner {entry['owner']}"
    )
    return 0


def command_list(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    risks = load_register(root)
    if args.open:
        risks = [risk for risk in risks if risk.get("status") != "closed"]
    summary = counts(risks)

    if args.json:
        print(
            json.dumps(
                {"counts": summary, "risks": risks}, indent=2, ensure_ascii=False
            )
        )
        return 0

    print(
        f"Accepted-risk register: {summary['total']} entr(y/ies) · "
        f"{summary['not_closed']} not closed "
        f"({summary['open']} open, {summary['expired']} expired, "
        f"{summary['mitigated']} mitigated, {summary['closed']} closed)"
    )
    for risk in risks:
        print(risk_line(risk))
    if not risks:
        print("- none")
    return 0


def command_expire(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    today = parse_date(args.today, "--today") if args.today else date.today()
    risks = load_register(root)
    expired = []
    for risk in risks:
        if risk.get("status") != "open":
            continue
        if review_is_past(risk.get("review_by"), today):
            risk["status"] = "expired"
            expired.append(str(risk.get("id", "?")))
    if expired:
        save_register(root, risks)
    print(
        f"Expired {len(expired)} risk(s) past review_by ({today.isoformat()})."
    )
    for risk_id in expired:
        print(f"- {risk_id}")
    return 0


def gate_reaches(accepted_gate: object, target: str) -> bool:
    """A risk accepted at an earlier phase still applies to the target gate."""
    accepted = normalize_gate(str(accepted_gate or ""))
    if accepted == target:
        return True
    if accepted in PHASE_ORDER and target in PHASE_ORDER:
        return PHASE_ORDER.index(accepted) <= PHASE_ORDER.index(target)
    return False


def carry_key(risk: dict) -> tuple:
    status = str(risk.get("status", "open"))
    return (
        CARRY_PRIORITY.get(status, 3),
        str(risk.get("review_by", "")),
        str(risk.get("id", "")),
    )


def command_carry(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    risks = load_register(root)
    active = [risk for risk in risks if risk.get("status") != "closed"]
    target = normalize_gate(args.gate) if args.gate else ""
    if target:
        active = [risk for risk in active if gate_reaches(risk.get("gate"), target)]
    active.sort(key=carry_key)

    where = f" into {target}" if target else ""
    expired = sum(1 for risk in active if risk.get("status") == "expired")
    print(
        f"Carried{where}: {len(active)} accepted risk(s) still open "
        f"({expired} expired)"
    )
    for risk in active:
        print(risk_line(risk))
    if not active:
        print("- none")
    if expired:
        print(
            f"WARNING: {expired} expired risk(s) need re-review (or closing with "
            "a reason) before this gate's verdict."
        )
    return 0


def command_close(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    risks = load_register(root)
    entry = next((risk for risk in risks if risk.get("id") == args.id), None)
    if entry is None:
        raise SystemExit(f"risk-register: no risk with id {args.id}")
    if entry.get("status") == "closed":
        print(
            f"{entry['id']} is already closed: {entry.get('closed_in') or 'no record'}"
        )
        return 0
    if not args.reason.strip():
        raise SystemExit("risk-register: --reason must not be empty")
    reference = args.in_ or date.today().isoformat()
    entry["status"] = "mitigated" if args.mitigated else "closed"
    entry["closed_in"] = f"{reference}: {args.reason.strip()}"
    save_register(root, risks)
    print(f"{entry['status'].capitalize()} {entry['id']}: {entry['closed_in']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Persistent accepted-risk register for /gate-check."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add_parser = sub.add_parser("add", help="register an accepted risk")
    add_parser.add_argument("--gate", required=True, help="phase, e.g. pre-production")
    add_parser.add_argument("--item", required=True, help="ledger item id")
    add_parser.add_argument("--risk", required=True, help="what was accepted")
    add_parser.add_argument("--review-days", type=int, default=30)
    add_parser.add_argument("--owner", default="unassigned")
    add_parser.add_argument("--root", default=".")
    add_parser.add_argument(
        "--today", help="override today's date (replay/testing), YYYY-MM-DD"
    )

    list_parser = sub.add_parser("list", help="show the register")
    list_parser.add_argument("--root", default=".")
    list_parser.add_argument("--json", action="store_true")
    list_parser.add_argument("--open", action="store_true", help="hide closed risks")

    expire_parser = sub.add_parser(
        "expire", help="mark open risks whose review_by is past as expired"
    )
    expire_parser.add_argument("--root", default=".")
    expire_parser.add_argument("--today", help="override today's date, YYYY-MM-DD")

    carry_parser = sub.add_parser(
        "carry", help="risks still open for the gate about to run, expired first"
    )
    carry_parser.add_argument("--gate")
    carry_parser.add_argument("--root", default=".")

    close_parser = sub.add_parser(
        "close", help="close (or mitigate) a risk with a reason; never deletes it"
    )
    close_parser.add_argument("id")
    close_parser.add_argument("--reason", required=True)
    close_parser.add_argument("--in", dest="in_", help="gate, date or reference")
    close_parser.add_argument(
        "--mitigated", action="store_true", help="mark mitigated instead of closed"
    )
    close_parser.add_argument("--root", default=".")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "add": command_add,
        "list": command_list,
        "expire": command_expire,
        "carry": command_carry,
        "close": command_close,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
