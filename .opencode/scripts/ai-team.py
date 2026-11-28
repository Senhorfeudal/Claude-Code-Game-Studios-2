#!/usr/bin/env python3
"""AI TEAM: real sector sessions, team-skill delegation, president consolidation.

The main chat is the first session in the project; its id is read from
OPENCODE_SESSION_ID and stored in production/ai-team/state.json. Each sector
gets its own OpenCode session, where the configured team skill delegates its
specialist passes to subagents. Results are written to production/ai-team/
results/ and read back into the main chat by the /ai-team skill.

Set CCGS_PROJECT_DIR to operate on another checkout. Only modes.rigor=full is
supported. Commands:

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
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("CCGS_PROJECT_DIR", Path(__file__).resolve().parents[2]))
WORK = ROOT / "production/ai-team"
PLAN = WORK / "plan.json"
STATE = WORK / "state.json"
BRIEF = WORK / "brief.md"
SECTORS = ROOT / ".opencode/config/ai-team-sectors.json"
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
    project = yaml.safe_load((ROOT / "project.yaml").read_text(encoding="utf-8")) or {}
    return str((project.get("modes") or {}).get("rigor", "minimal"))


def require_full() -> None:
    value = rigor()
    if value != "full":
        raise SystemExit(
            f"AI TEAM requires modes.rigor=full (found {value!r}). "
            "Set it with /project-settings modes.rigor=full."
        )


def sector_map() -> dict[str, Any]:
    return json.loads(SECTORS.read_text(encoding="utf-8"))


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


def cmd_plan(args: argparse.Namespace) -> None:
    require_full()
    mapping = sector_map()
    if args.kind not in mapping["kinds"]:
        raise SystemExit(f"unknown kind {args.kind!r}; use game or software")
    available = mapping["kinds"][args.kind]
    wanted = [s.strip() for s in args.sectors.split(",")] if args.sectors else list(available)
    unknown = [s for s in wanted if s not in available]
    if unknown:
        raise SystemExit(f"unknown sectors: {unknown}; available: {list(available)}")
    for sector in wanted:
        skill = available[sector]["team_skill"]
        agent = available[sector]["lead_agent"]
        if not (ROOT / ".opencode/commands" / f"{skill}.md").is_file():
            raise SystemExit(f"sector {sector}: missing command {skill}")
        if not (ROOT / ".opencode/agents" / f"{agent}.md").is_file():
            raise SystemExit(f"sector {sector}: missing agent {agent}")
    brief = resolve_brief(args.brief)
    plan = {
        "runID": datetime.now(timezone.utc).strftime("ai-team-%Y%m%dT%H%M%SZ"),
        "kind": args.kind,
        "rigor": rigor(),
        "projectDirectory": str(ROOT),
        "mainSessionID": os.environ.get("OPENCODE_SESSION_ID"),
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
    print(f"PLAN {plan['runID']} — {args.kind}, {len(wanted)} sectors")
    for sector in plan["sectors"]:
        print(f"  {sector['id']}: /{sector['team_skill']} (lead {sector['lead_agent']})")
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
    require_full()
    plan = read_json(PLAN)
    state = read_json(STATE)
    brief = BRIEF.read_text(encoding="utf-8") if BRIEF.is_file() else resolve_brief(None)
    failures: list[str] = []
    for sector in plan["sectors"]:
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
    plan.add_argument("--sectors", help="comma-separated sector ids; default: all for the kind")
    plan.set_defaults(func=cmd_plan)

    run = sub.add_parser("run")
    run.add_argument("--dry-run", action="store_true")
    run.set_defaults(func=cmd_run)

    for name, func in (("report", cmd_report), ("status", cmd_status)):
        cmd = sub.add_parser(name)
        cmd.set_defaults(func=func)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
