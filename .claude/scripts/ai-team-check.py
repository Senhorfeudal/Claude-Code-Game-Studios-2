#!/usr/bin/env python3
"""Validate an AI TEAM run from the files it actually produced.

AI TEAM keeps its run state under `production/ai-team/`: the project profile,
the prototype gate, the plan and queue, the per-sector results and the decision
log. This checker reads those files instead of trusting the chat summary, so a
run cannot be declared COMPLETE on prose alone. It validates:

- `profile.md` exists and carries every required field (orientation, type,
  genre/domain, style, platform, engine/stack) before any batch is planned;
- the prototype verdict is one of PROCEED/PIVOT/KILL, and PROCEED precedes any
  team batch (a plan created before the verdict is flagged);
- every sector in `plan.json` maps to an existing skill in `.claude/skills/`
  (or the `.opencode/skills/` port) or agent in `.claude/agents/`;
- every sector marked COMPLETE in `state.json` has a result file, and a batch
  marked COMPLETE has no sector still pending;
- `decisions.json` has no two open decisions with the same question and
  different choices (a CONTRADICTION);
- the profile's engine/stack is a real engine row from
  `.claude/engines/engines.tsv` (or a known software stack), not a placeholder.

Rows carry file:line where the file has one: a missing file has no line, and
JSON problems point at the entry that caused them. `--json` prints the rows as
data. `--strict` exits 1 on errors; warnings and info never fail the run. A
workspace with no AI TEAM artifacts is reported as info, not as an error. The
checker never edits anything.

Usage:
    python3 .claude/scripts/ai-team-check.py --root .
    python3 .claude/scripts/ai-team-check.py --root . --strict --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve()
PACKAGE_ROOT = SCRIPT_PATH.parents[2]

WORK = "production/ai-team"
PROFILE_MD = f"{WORK}/profile.md"
PROFILE_JSON = f"{WORK}/profile.json"
PLAN = f"{WORK}/plan.json"
STATE = f"{WORK}/state.json"
PROTOTYPE = f"{WORK}/prototype-state.json"
DECISIONS = f"{WORK}/decisions.json"
RESULTS = f"{WORK}/results"
ENGINES_TSV = ".claude/engines/engines.tsv"

VERDICTS = ("PROCEED", "PIVOT", "KILL")
DONE_STATUSES = ("COMPLETE", "FAIL")
ENGINE_ROWS_FALLBACK = ("Web", "Godot", "Unity", "Unreal")
PLACEHOLDERS = {
    "", "-", "--", "...", "…", "n/a", "na", "none", "nothing", "null", "tbd",
    "todo", "pending", "unverified", "unknown", "placeholder", "to be configured",
    "not set", "no engine", "no stack", "none yet",
}
SOFTWARE_STACKS = {
    "typescript", "javascript", "python", "node", "nodejs", "rust", "golang", "go",
    "java", "kotlin", "swift", "csharp", "c#", ".net", "dotnet", "php", "ruby",
    "flutter", "dart", "react", "next", "nextjs", "vue", "svelte", "angular",
    "django", "flask", "fastapi", "rails", "spring", "express", "postgres",
    "postgresql", "sqlite", "mysql", "mongodb", "electron", "tauri", "expo",
}

# Field name -> accepted labels in profile.md, in the order the skill asks them.
PROFILE_FIELDS = {
    "orientation": ("orientation",),
    "type": ("game type", "app/tool type", "type"),
    "genre/domain": ("genre", "domain"),
    "style": ("style", "ui style"),
    "platform": ("platform",),
    "engine/stack": ("engine", "stack"),
}
FIELD_LINE = re.compile(r"^([A-Za-z][A-Za-z/ ]*?):\s*(.*)$")
KIND_LINE = re.compile(r"^#\s+AI TEAM profile\s*[—-]\s*(\w+)", re.IGNORECASE)


def filled(value: str) -> bool:
    """A value that is neither empty nor a template placeholder."""
    text = value.strip().strip("*_` ")
    if text.lower() in PLACEHOLDERS:
        return False
    return not (text.startswith("[") and text.endswith("]")) and not (
        text.startswith("<") and text.endswith(">")
    )


def decision_key(text: str) -> str:
    return " ".join(text.split()).casefold()


class Checker:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.issues: list[dict[str, Any]] = []

    # -- helpers -----------------------------------------------------------
    def add(
        self,
        severity: str,
        check: str,
        message: str,
        path: Path | None = None,
        line: int = 0,
    ) -> None:
        file = ""
        if path is not None:
            try:
                file = path.relative_to(self.root).as_posix()
            except ValueError:
                file = path.as_posix()
        self.issues.append(
            {"severity": severity, "check": check, "message": message, "file": file, "line": line}
        )

    def rel(self, relative: str) -> Path:
        return self.root / relative

    def read(self, relative: str) -> str | None:
        path = self.rel(relative)
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8", errors="replace")

    def load_json(self, relative: str) -> Any:
        path = self.rel(relative)
        text = self.read(relative)
        if text is None:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            self.add("error", "json", f"{relative} is not valid JSON: {exc.msg}", path, exc.lineno)
            return None

    def line_of(self, path: Path, needle: str) -> int:
        if not path.is_file():
            return 0
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        return 0

    def definition_exists(self, relative: str) -> bool:
        native = relative.replace(".claude/", ".opencode/", 1)
        return any((self.root / candidate).is_file() for candidate in (relative, native))

    def has_run_state(self) -> bool:
        artifacts = (PROFILE_MD, PROFILE_JSON, PLAN, STATE, PROTOTYPE, DECISIONS)
        if any(self.rel(item).is_file() for item in artifacts):
            return True
        results = self.rel(RESULTS)
        return results.is_dir() and any(results.glob("*.md"))

    # -- entry point -------------------------------------------------------
    def run(self) -> None:
        if not self.has_run_state():
            self.add("info", "run", "no AI TEAM run state found (nothing to validate)")
            return
        kind, fields = self.check_profile()
        plan = self.load_json(PLAN)
        state = self.load_json(STATE)
        prototype = self.load_json(PROTOTYPE)
        self.check_prototype(prototype, fields, plan, state)
        self.check_sectors(plan)
        self.check_batches(state)
        self.check_results(state)
        self.check_decisions()
        self.check_engine(kind, fields)

    # -- profile -----------------------------------------------------------
    def parse_profile(self) -> tuple[str, dict[str, tuple[str, int]]]:
        text = self.read(PROFILE_MD) or ""
        kind = ""
        fields: dict[str, tuple[str, int]] = {}
        for number, line in enumerate(text.splitlines(), 1):
            kind_match = KIND_LINE.match(line)
            if kind_match:
                kind = kind_match.group(1).lower()
                continue
            match = FIELD_LINE.match(line.strip())
            if match:
                fields.setdefault(match.group(1).strip().lower(), (match.group(2).strip(), number))
        return kind, fields

    def check_profile(self) -> tuple[str, dict[str, tuple[str, int]]]:
        path = self.rel(PROFILE_MD)
        if self.read(PROFILE_MD) is None:
            planned = self.rel(PLAN).is_file() or self.rel(STATE).is_file()
            self.add(
                "error" if planned else "warning",
                "profile",
                f"{PROFILE_MD} not found; the project profile is required before batches",
                path,
            )
            return "", {}
        kind, fields = self.parse_profile()
        if not kind:
            self.add("warning", "profile", "profile.md does not name the project kind", path, 1)
        for name, labels in PROFILE_FIELDS.items():
            entry = next((fields[label] for label in labels if label in fields), None)
            if entry is None:
                self.add(
                    "error", "profile-field",
                    f"missing required field: {name} (one of {', '.join(labels)})",
                    path,
                )
                continue
            value, line = entry
            if not filled(value):
                self.add(
                    "error", "profile-field",
                    f"{name} is empty or a placeholder: {value or '(empty)'}",
                    path, line,
                )
        return kind, fields

    # -- engine / stack ----------------------------------------------------
    def engine_rows(self) -> set[str]:
        candidates = (self.rel(ENGINES_TSV), PACKAGE_ROOT / ENGINES_TSV)
        for path in candidates:
            if not path.is_file():
                continue
            rows = set()
            for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines()
            ):
                if number == 0 or not line.strip():
                    continue
                rows.add(line.split("\t")[0].strip().lower())
            if rows:
                return rows
        return {name.lower() for name in ENGINE_ROWS_FALLBACK}

    def check_engine(self, kind: str, fields: dict[str, tuple[str, int]]) -> None:
        entry = fields.get("engine") or fields.get("stack")
        if entry is None:
            return  # missing field already reported
        value, line = entry
        if not filled(value):
            return  # placeholder already reported
        tokens = {token for token in re.split(r"[^a-z0-9+#.]+", value.lower()) if token}
        rows = self.engine_rows()
        known_engine = any(
            token == row or (row == "unreal" and token.startswith("unreal"))
            for token in tokens
            for row in rows
        ) or bool(tokens & {"browser", "html5", "javascript", "typescript"})
        if kind == "software":
            if not (known_engine or tokens & SOFTWARE_STACKS):
                self.add(
                    "warning", "engine",
                    f"engine/stack not recognized as a real stack: {value}",
                    self.rel(PROFILE_MD), line,
                )
        elif not known_engine:
            self.add(
                "error", "engine",
                f"engine is not an engine row ({', '.join(sorted(rows))}): {value}",
                self.rel(PROFILE_MD), line,
            )

    # -- prototype gate ----------------------------------------------------
    def prototype_verdict(
        self, prototype: Any, fields: dict[str, tuple[str, int]]
    ) -> tuple[str, int]:
        if isinstance(prototype, dict):
            verdict = str(prototype.get("verdict") or "").upper()
            if verdict:
                return verdict, self.line_of(self.rel(PROTOTYPE), '"verdict"')
        entry = fields.get("prototype verdict")
        if entry:
            return entry[0].upper(), entry[1]
        text = self.read(PROFILE_MD) or ""
        for number, line in enumerate(text.splitlines(), 1):
            match = re.search(r"\b(PROCEED|PIVOT|KILL)\b", line)
            if match and "prototype" in line.lower():
                return match.group(1), number
        return "", 0

    @staticmethod
    def batches_from(plan: Any, state: Any) -> list[tuple[int, str]]:
        batches: list[tuple[int, str]] = []
        for source in (plan, state):
            if not isinstance(source, dict):
                continue
            for fallback, batch in enumerate(source.get("batches") or [], 1):
                if not isinstance(batch, dict):
                    continue
                index = int(batch.get("index") or fallback)
                if index not in {item[0] for item in batches}:
                    batches.append((index, str(batch.get("status") or "PENDING")))
        return batches

    def check_prototype(
        self,
        prototype: Any,
        fields: dict[str, tuple[str, int]],
        plan: Any,
        state: Any,
    ) -> None:
        verdict, line = self.prototype_verdict(prototype, fields)
        proto_path = self.rel(PROTOTYPE)
        plan_path = self.rel(PLAN)
        if verdict and verdict not in VERDICTS:
            self.add(
                "error", "prototype",
                f"prototype verdict must be one of {'/'.join(VERDICTS)}: got {verdict}",
                proto_path, line,
            )
            verdict = ""
        batches = self.batches_from(plan, state)
        if not verdict:
            if batches:
                self.add(
                    "error", "prototype",
                    "team batches are planned but the prototype has no verdict (PROCEED required)",
                    proto_path if proto_path.is_file() else plan_path, line,
                )
            else:
                self.add("info", "prototype", "no prototype verdict yet; the prototype gate has not run")
            return
        if verdict != "PROCEED" and batches:
            pending = [str(index) for index, status in batches if status in ("PENDING", "IN_PROGRESS")]
            scope = f" (batch {', '.join(pending)} pending)" if pending else ""
            self.add(
                "error", "prototype",
                f"prototype verdict is {verdict}; PROCEED is required before team batches{scope}",
                proto_path, line,
            )
        if verdict == "PROCEED" and isinstance(prototype, dict) and isinstance(plan, dict):
            created = str(plan.get("createdAt") or "")
            decided = str(prototype.get("verdictAt") or "")
            if created and decided and created < decided:
                self.add(
                    "error", "prototype-order",
                    f"plan was created before the PROCEED verdict ({created} < {decided})",
                    plan_path, self.line_of(plan_path, '"createdAt"'),
                )

    # -- sectors -----------------------------------------------------------
    def check_sectors(self, plan: Any) -> None:
        plan_path = self.rel(PLAN)
        sectors = [
            sector
            for sector in (plan or {}).get("sectors") or []
            if isinstance(sector, dict) and sector.get("id")
        ] if isinstance(plan, dict) else []
        if not sectors:
            if self.rel(STATE).is_file() and not plan_path.is_file():
                self.add(
                    "warning", "plan",
                    "state.json exists but plan.json is missing; sectors cannot be mapped",
                    plan_path,
                )
            return
        for sector in sectors:
            sid = str(sector["id"])
            line = self.line_of(plan_path, f'"id": "{sid}"')
            skill = sector.get("team_skill")
            agent = sector.get("lead_agent")
            if skill and not self.definition_exists(f".claude/skills/{skill}/SKILL.md"):
                self.add(
                    "error", "sector-skill",
                    f"sector {sid}: team skill {skill} not found in .claude/skills/",
                    plan_path, line,
                )
            if agent and not self.definition_exists(f".claude/agents/{agent}.md"):
                self.add(
                    "error", "sector-agent",
                    f"sector {sid}: lead agent {agent} not found in .claude/agents/",
                    plan_path, line,
                )
            if not skill and not agent:
                self.add(
                    "error", "sector-owner",
                    f"sector {sid} has neither a team skill nor a lead agent",
                    plan_path, line,
                )

    # -- queue and results -------------------------------------------------
    def result_exists(self, entry: dict[str, Any], sector: str) -> bool:
        recorded = entry.get("result")
        candidates = [self.rel(RESULTS) / f"{sector}.md"]
        if recorded:
            candidates.insert(0, self.root / str(recorded))
        return any(path.is_file() for path in candidates)

    def check_batches(self, state: Any) -> None:
        if not isinstance(state, dict):
            return
        state_path = self.rel(STATE)
        sectors = state.get("sectors") or {}
        for fallback, batch in enumerate(state.get("batches") or [], 1):
            if not isinstance(batch, dict):
                continue
            index = batch.get("index", fallback)
            if str(batch.get("status") or "PENDING") != "COMPLETE":
                continue
            line = self.line_of(state_path, f'"index": {index}')
            for sid in batch.get("sectors") or []:
                entry = sectors.get(sid) or {}
                status = entry.get("status")
                if status not in DONE_STATUSES:
                    self.add(
                        "error", "batch-incomplete",
                        f"batch {index} is COMPLETE but sector {sid} is {status or 'missing'}",
                        state_path, line,
                    )
                elif status == "FAIL":
                    self.add(
                        "warning", "batch-fail",
                        f"batch {index} is COMPLETE but sector {sid} is FAIL",
                        state_path, line,
                    )

    def check_results(self, state: Any) -> None:
        if not isinstance(state, dict) or not isinstance(state.get("sectors"), dict):
            return
        state_path = self.rel(STATE)
        for sid, entry in sorted(state["sectors"].items()):
            if not isinstance(entry, dict) or entry.get("status") != "COMPLETE":
                continue
            if self.result_exists(entry, sid):
                continue
            recorded = entry.get("result") or f"{RESULTS}/{sid}.md"
            self.add(
                "error", "missing-result",
                f"sector {sid} is marked COMPLETE but no result file exists ({recorded})",
                state_path, self.line_of(state_path, f'"{sid}"'),
            )

    # -- decision log ------------------------------------------------------
    def check_decisions(self) -> None:
        path = self.rel(DECISIONS)
        if not path.is_file():
            return
        data = self.load_json(DECISIONS)
        if data is None:
            return
        entries = data.get("decisions") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            self.add("error", "decisions", "decisions.json has no decisions list", path)
            return
        groups: dict[str, list[dict[str, Any]]] = {}
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("status", "open") != "open":
                continue
            groups.setdefault(decision_key(str(entry.get("question", ""))), []).append(entry)
        for question, group in groups.items():
            choices = {decision_key(str(entry.get("choice", ""))) for entry in group}
            if len(choices) < 2:
                continue
            ids = ", ".join(str(entry.get("id", "?")) for entry in group)
            values = " vs ".join(str(entry.get("choice", "")) for entry in group)
            first = group[1]
            self.add(
                "error", "contradiction",
                f"open decisions disagree on {question!r}: {ids} ({values})",
                path, self.line_of(path, f'"id": "{first.get("id")}"'),
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an AI TEAM run from its production/ai-team files."
    )
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 on errors")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"ai-team-check: root not found: {root}")
    checker = Checker(root)
    checker.run()

    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in checker.issues:
        counts[issue["severity"]] = counts.get(issue["severity"], 0) + 1

    if args.json:
        print(json.dumps(
            {"root": root.as_posix(), "counts": counts, "issues": checker.issues},
            indent=2,
        ))
    else:
        print(
            f"ai-team-check: {counts['error']} error, {counts['warning']} warning "
            f"({root.as_posix()})"
        )
        for issue in checker.issues:
            where = issue["file"]
            if where and issue["line"]:
                where = f"{where}:{issue['line']}"
            print(
                f"{issue['severity'].upper():8} {issue['check']:18} "
                f"{where + ': ' if where else ''}{issue['message']}"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
