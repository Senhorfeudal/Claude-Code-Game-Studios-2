#!/usr/bin/env python3
"""AI TEAM: real sector sessions, team-skill delegation, president consolidation.

The main chat is the first session in the project; its id is read from
OPENCODE_SESSION_ID and stored in production/ai-team/state.json. Each sector
gets its own OpenCode session, where the configured team skill delegates its
specialist passes to subagents. Results are written to production/ai-team/
results/ and read back into the main chat by the /ai-team skill.

Set CCGS_PROJECT_DIR to operate on another checkout. All rigor modes are
supported; a missing project.yaml falls back to minimal defaults and the
packaged sector map. By default the planner selects only the sectors the brief
needs, capped at three sessions; use --sectors all --max-sectors 9 to override.

    python3 .opencode/scripts/ai-team.py plan --kind game --brief @design/game-brief.md
    python3 .opencode/scripts/ai-team.py run
    python3 .opencode/scripts/ai-team.py report
    python3 .opencode/scripts/ai-team.py status
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("CCGS_PROJECT_DIR", PACKAGE_ROOT))
WORK = ROOT / "production/ai-team"
PLAN = WORK / "plan.json"
STATE = WORK / "state.json"
BRIEF = WORK / "brief.md"
SECTORS = ROOT / ".opencode/config/ai-team-sectors.json"
CONFIG_CANDIDATES = (
    SECTORS,
    PACKAGE_ROOT / ".opencode/config/ai-team-sectors.json",
    PACKAGE_ROOT / "config/ai-team-sectors.json",
    Path("/etc/opencode/config/ai-team-sectors.json"),
)
BASE = os.environ.get("OPENCODE_BASE_URL", "http://127.0.0.1:4097").rstrip("/")


def api(path: str, *, method: str = "GET", body: object | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    user = os.environ.get("OPENCODE_SERVER_USERNAME", "opencode")
    password = os.environ.get("OPENCODE_SERVER_PASSWORD", "")
    if not password:
        secret = Path("/root/.oc-builtin/server.password")
        if secret.is_file():
            password = secret.read_text(encoding="utf-8").strip()
    if password:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        request.add_header("Authorization", "Basic " + token)
    with urllib.request.urlopen(request, timeout=120) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def rigor() -> str:
    path = ROOT / "project.yaml"
    if not path.is_file():
        return "minimal"
    project = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str((project.get("modes") or {}).get("rigor", "minimal"))


def config_path() -> Path:
    return next((path for path in CONFIG_CANDIDATES if path.is_file()), CONFIG_CANDIDATES[-1])


def setup_note() -> str:
    missing = []
    if not (ROOT / "project.yaml").is_file():
        missing.append("project.yaml (defaults: modes.rigor=minimal, automation=collaborative)")
    if not SECTORS.is_file():
        missing.append(f"{SECTORS.relative_to(ROOT)} (using {config_path()})")
    return "Workspace defaults applied: " + "; ".join(missing) if missing else ""


def sector_map() -> dict[str, Any]:
    return json.loads(config_path().read_text(encoding="utf-8"))


def definition_exists(relative: str) -> bool:
    """A sector definition may use the repo layout or the native system layout."""
    native = relative.split("/", 1)[1] if relative.startswith(".opencode/") else relative
    bases = (ROOT, PACKAGE_ROOT, Path("/etc/opencode"))
    return any(
        (base / candidate).is_file()
        for base in bases
        for candidate in (relative, native)
    )


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"missing {path.relative_to(ROOT)} — run the plan command first")
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_brief(raw: str | None) -> str:
    if raw and raw.startswith("@"):
        path = Path(raw[1:])
        if not path.is_absolute():
            path = ROOT / path
        return path.read_text(encoding="utf-8")
    if raw:
        return raw
    for candidate in ("design/game-brief.md", "design/software-brief.md"):
        path = ROOT / candidate
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return "No written brief found. Work from the project files and mark assumptions UNVERIFIED."


def select_sectors(
    mapping: dict[str, Any], kind: str, brief: str, requested: str | None, limit: int
) -> tuple[list[str], dict[str, Any]]:
    """Choose only the sectors the project needs; never default to all sectors."""
    rules = mapping["selection"]
    available = mapping["kinds"][kind]
    reasons: dict[str, str] = {}
    explicit = requested and requested != "auto"
    if explicit:
        wanted = [s.strip() for s in requested.split(",") if s.strip()]
        if requested == "all":
            wanted = list(available)
        unknown = [s for s in wanted if s not in available]
        if unknown:
            raise SystemExit(f"unknown sectors: {unknown}; available: {list(available)}")
        for sector in wanted:
            reasons[sector] = "explicit"
        mode = "explicit"
    else:
        wanted = []
        for sector in rules[kind]["always"]:
            if sector in available and sector not in wanted:
                wanted.append(sector)
                reasons[sector] = "always required"
        for sector in rules[kind]["default_core"]:
            if sector in available and sector not in wanted:
                wanted.append(sector)
                reasons[sector] = "default core"
        lowered = brief.lower()
        for sector, words in rules[kind]["keywords"].items():
            if sector in wanted:
                continue
            matched = []
            for word in words:
                if re.search(rf"\b(?:no|not|without)\s+{re.escape(word)}\b", lowered):
                    continue
                if word in lowered:
                    matched.append(word)
            if matched:
                reasons[sector] = f"brief keyword: {matched[0]}"
                if len(wanted) < limit:
                    wanted.append(sector)
                else:
                    reasons[sector] = "brief keyword, skipped by device cap"
        mode = "auto"

    if len(wanted) > limit:
        for sector in wanted[limit:]:
            reasons[sector] = "skipped by device cap"
        wanted = wanted[:limit]

    skipped = [
        {"id": sector, "reason": reasons.get(sector, "not selected")}
        for sector in available
        if sector not in wanted
    ]
    selection = {
        "mode": mode,
        "maxSectors": limit,
        "selectedReasons": {sector: reasons.get(sector, "selected") for sector in wanted},
        "skipped": skipped,
    }
    return wanted, selection


def cmd_plan(args: argparse.Namespace) -> None:
    mapping = sector_map()
    if args.kind not in mapping["kinds"]:
        raise SystemExit(f"unknown kind {args.kind!r}; use game or software")
    available = mapping["kinds"][args.kind]
    brief = resolve_brief(args.brief)
    limit = args.max_sectors or int(mapping["selection"]["max_sectors"])
    if limit < 1:
        raise SystemExit("--max-sectors must be at least 1")
    wanted, selection = select_sectors(mapping, args.kind, brief, args.sectors, limit)
    for sector in wanted:
        skill = available[sector]["team_skill"]
        agent = available[sector]["lead_agent"]
        if not definition_exists(f".opencode/commands/{skill}.md"):
            raise SystemExit(f"sector {sector}: missing command {skill}")
        if not definition_exists(f".opencode/agents/{agent}.md"):
            raise SystemExit(f"sector {sector}: missing agent {agent}")
    plan = {
        "runID": datetime.now(timezone.utc).strftime("ai-team-%Y%m%dT%H%M%SZ"),
        "kind": args.kind,
        "rigor": rigor(),
        "projectDirectory": str(ROOT),
        "mainSessionID": os.environ.get("OPENCODE_SESSION_ID"),
        "selection": selection,
        "sectors": [{"id": s, **available[s]} for s in wanted],
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    WORK.mkdir(parents=True, exist_ok=True)
    BRIEF.write_text(brief, encoding="utf-8")
    write_json(PLAN, plan)
    write_json(STATE, {
        "runID": plan["runID"],
        "mainSessionID": plan["mainSessionID"],
        "sessions": {},
    })
    print(
        f"PLAN {plan['runID']} — {args.kind}, {len(wanted)} sectors "
        f"(mode {selection['mode']}, cap {limit}, rigor {plan['rigor']})"
    )
    note = setup_note()
    if note:
        print(f"NOTE {note}")
    for sector in plan["sectors"]:
        reason = selection["selectedReasons"][sector["id"]]
        print(
            f"  {sector['id']}: /{sector['team_skill']} "
            f"(lead {sector['lead_agent']}, {reason})"
        )
    if selection["skipped"]:
        print("skipped:")
        for item in selection["skipped"]:
            print(f"  {item['id']}: {item['reason']}")
    print(f"brief: {BRIEF.relative_to(ROOT)}")


def sector_prompt(plan: dict[str, Any], sector: dict[str, Any], brief: str) -> str:
    return (
        f"AI TEAM sector run {plan['runID']}.\n"
        f"Project kind: {plan['kind']}. Sector: {sector['id']}.\n"
        f"Load the `{sector['team_skill']}` skill now and follow its phases.\n"
        "Delegation mode: this is an AI TEAM sector session, not the user's main "
        "chat. The team skill's inline rule is suspended for this run: delegate "
        "each named specialist pass to the matching subagent with the `subagent` "
        "tool, collect each return, and use them as evidence. Do not call the "
        "question tool here. Return decisions, conflicts and open questions to "
        "the president. Do not write game or software files; only report findings "
        "and proposals.\n"
        f"Sector focus: {sector['focus']}\n"
        "Project brief / context:\n"
        "---\n" + brief[:12000] + "\n---\n"
    )


def collect_session(sector_id: str, session_id: str) -> Path:
    payload = api(f"/api/session/{session_id}/message") or {}
    texts: list[str] = []
    for message in payload.get("data", []):
        if message.get("type") != "assistant":
            continue
        for part in message.get("content", []):
            if part.get("type") == "text" and part.get("text"):
                texts.append(part["text"])
    body = "\n\n".join(texts).strip() or "NOT ASSESSED — no assistant result was returned."
    target = WORK / "results" / f"{sector_id}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"# AI TEAM result — {sector_id}\n\nSession: `{session_id}`\n\n{body}\n",
        encoding="utf-8",
    )
    return target


def cmd_run(args: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    brief = BRIEF.read_text(encoding="utf-8") if BRIEF.is_file() else resolve_brief(None)
    pause = args.pause_seconds
    if pause is None:
        pause = float(sector_map()["selection"]["pause_seconds"])
    failures: list[str] = []
    print(f"RUN {plan['runID']} — {len(plan['sectors'])} sectors, pause {pause}s")
    for index, sector in enumerate(plan["sectors"]):
        if index and pause > 0 and not args.dry_run:
            time.sleep(pause)
        sid = sector["id"]
        entry = state["sessions"].get(sid, {})
        session_id = entry.get("sessionID")
        if args.dry_run:
            print(f"DRY-RUN {sid}: would create/reuse session and run /{sector['team_skill']}")
            continue
        try:
            if not session_id:
                created = api("/api/session", method="POST", body={
                    "title": f"AI TEAM — {sid}",
                    "agent": sector["lead_agent"],
                    "location": {"directory": str(ROOT)},
                    "metadata": {
                        "ai-team": {
                            "runID": plan["runID"],
                            "sector": sid,
                            "kind": plan["kind"],
                        }
                    },
                })
                session_id = (created or {}).get("data", {}).get("id")
                if not session_id:
                    raise RuntimeError("session creation returned no id")
            api(
                f"/api/session/{session_id}/command",
                method="POST",
                body={"name": sector["team_skill"], "text": sector_prompt(plan, sector, brief)},
            )
            api(f"/api/experimental/session/{session_id}/wait", method="POST", body={})
            result = collect_session(sid, session_id)
            state["sessions"][sid] = {
                "sessionID": session_id,
                "teamSkill": sector["team_skill"],
                "leadAgent": sector["lead_agent"],
                "status": "COMPLETE",
                "result": str(result.relative_to(ROOT)),
            }
            print(f"COMPLETE {sid}: {result.relative_to(ROOT)}")
        except Exception as error:  # keep other sectors running on a phone
            state["sessions"][sid] = {
                "sessionID": session_id,
                "teamSkill": sector["team_skill"],
                "leadAgent": sector["lead_agent"],
                "status": "FAIL",
                "error": str(error)[:500],
            }
            failures.append(sid)
            print(f"FAIL {sid}: {error}", file=sys.stderr)
        write_json(STATE, state)
    if failures:
        print("FAILED sectors: " + ", ".join(failures), file=sys.stderr)
        raise SystemExit(1)


def cmd_report(_: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    lines = [
        f"# AI TEAM consolidated result — {plan['runID']}",
        "",
        f"Kind: {plan['kind']} · Rigor: {plan['rigor']} · Main session: "
        f"`{state.get('mainSessionID') or 'UNKNOWN'}`",
        "",
        f"Sectors run: {len(plan['sectors'])} · Mode: "
        f"{plan.get('selection', {}).get('mode', 'explicit')} · Cap: "
        f"{plan.get('selection', {}).get('maxSectors', 'n/a')}",
        "",
        "| Sector | Team skill | Status | Result |",
        "|---|---|---|---|",
    ]
    for sector in plan["sectors"]:
        sid = sector["id"]
        entry = state["sessions"].get(sid, {})
        lines.append(
            f"| {sid} | /{sector['team_skill']} | {entry.get('status', 'NOT ASSESSED')} "
            f"| `{entry.get('result', 'NOT ASSESSED')}` |"
        )
    skipped = plan.get("selection", {}).get("skipped", [])
    if skipped:
        lines.extend(["", "Skipped sectors (not orchestrated):", ""])
        for item in skipped:
            lines.append(f"- `{item['id']}` — {item['reason']}")
    lines.extend(["", "Read each result file before answering questions or approving writes.", ""])
    print("\n".join(lines))


def cmd_status(_: argparse.Namespace) -> None:
    plan = read_json(PLAN)
    state = read_json(STATE)
    print(f"{plan['runID']} — {plan['kind']} — main {state.get('mainSessionID') or 'UNKNOWN'}")
    for sector in plan["sectors"]:
        entry = state["sessions"].get(sector["id"], {})
        print(f"{sector['id']:16} {entry.get('status', 'NOT ASSESSED'):14} {entry.get('sessionID', '-')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--kind", choices=("game", "software"), required=True)
    plan.add_argument("--brief", help="brief text or @path; defaults to existing design brief")
    plan.add_argument(
        "--sectors",
        default="auto",
        help="auto (default), 'all', or comma-separated sector ids",
    )
    plan.add_argument(
        "--max-sectors",
        type=int,
        help="device cap; default from ai-team-sectors.json (3)",
    )
    plan.set_defaults(func=cmd_plan)

    run = sub.add_parser("run")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument(
        "--pause-seconds",
        type=float,
        help="pause between sectors; default from ai-team-sectors.json (2)",
    )
    run.set_defaults(func=cmd_run)

    for name, func in (("report", cmd_report), ("status", cmd_status)):
        cmd = sub.add_parser(name)
        cmd.set_defaults(func=func)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
