#!/usr/bin/env python3
"""Evidence checks for /gate-check artifacts: existence is not adequacy.

`artifact-check.sh` answers "does the file exist". This script answers "does it
say anything true": GDDs that are still skeletons, a cross-GDD review whose
verdict blocks (or that ran one pass only), a smoke report older than the code
it describes or claiming a passing suite the tree contradicts, ADRs missing
required sections, sprint plans pointing at stories that do not exist, and the
playtest count.

Severities map to the gate's own vocabulary: `blocking` -> Blocker,
`not-assessed` -> NOT ASSESSED item, `warning` -> CONCERNS, `info` -> note.
The script observes; the skill applies the workflow tier and the verdict.

Usage:
    python3 .claude/scripts/gate-evidence.py
    python3 .claude/scripts/gate-evidence.py --json
    python3 .claude/scripts/gate-evidence.py --strict
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

NON_SYSTEM_GDD = re.compile(
    r"^(game-concept|systems-index|game-pillars|gdd-cross-review-.*|gameplay-tags"
    r"|fixture-swap-ledger|entity-registry|sound-bible)\.md$"
)
TEST_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".mjs", ".cpp", ".h", ".lua"}
ENGINE_CODE_ROOT = {"godot": "src", "web": "src", "unity": "Assets", "unreal": "Source"}
FRAMEWORK_DIRS = {"docs", ".claude", ".github", "design", "production", "tests", "studio-tests"}
TEST_ROOTS = {
    "godot": ("tests/unit", "tests/integration"),
    "web": ("tests/unit", "tests/integration"),
    "unity": ("Assets/Tests",),
    "unreal": ("Source",),
}


def read_engine(root: Path) -> tuple[str, str]:
    path = root / "project.yaml"
    if not path.is_file():
        return "", ""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        import yaml  # noqa: PLC0415 - optional dependency, the regex fallback covers its absence

        data = yaml.safe_load(text) or {}
        engine = data.get("engine") or {}
        return str(engine.get("name") or ""), str(engine.get("code_root") or "")
    except Exception:
        name = code_root = ""
        in_engine = False
        for line in text.splitlines():
            if re.match(r"^engine:\s*$", line):
                in_engine = True
                continue
            if in_engine and re.match(r"^\S", line):
                break
            if in_engine:
                match = re.match(r"^\s+(name|code_root):\s*(\S+)", line)
                if match:
                    if match.group(1) == "name":
                        name = match.group(2).strip("'\"")
                    else:
                        code_root = match.group(2).strip("'\"")
        return name, code_root


def resolve_code_root(root: Path) -> tuple[Path | None, str]:
    engine_name, configured = read_engine(root)
    engine_key = engine_name.strip().lower()
    if configured and configured not in ("~", "null", "None"):
        if configured.startswith(("/", "..")) or configured == "..":
            return None, f"engine.code_root is not a relative path: {configured}"
        candidate = root / configured
        if not candidate.is_dir():
            return None, f"engine.code_root does not exist: {configured}"
        if configured.split("/")[0] in FRAMEWORK_DIRS:
            return None, f"engine.code_root points at a framework folder: {configured}"
        return candidate, f"engine.code_root={configured}"
    if engine_key in ENGINE_CODE_ROOT:
        candidate = root / ENGINE_CODE_ROOT[engine_key]
        if candidate.is_dir():
            return candidate, f"{engine_name} → {ENGINE_CODE_ROOT[engine_key]}"
    present = [name for name in ("src", "Assets", "Source") if (root / name).is_dir()]
    if len(present) == 1:
        return root / present[0], f"derived from the tree: {present[0]}"
    return None, "unresolved"


def engine_key(root: Path) -> str:
    name, _ = read_engine(root)
    key = name.strip().lower()
    return key if key in TEST_ROOTS else "web"


def test_roots(root: Path) -> tuple[list[Path], list[Path]]:
    key = engine_key(root)
    roots = [root / relative for relative in TEST_ROOTS.get(key, TEST_ROOTS["web"])]
    test_files: list[Path] = []
    for test_root in roots:
        if not test_root.is_dir():
            continue
        for path in test_root.rglob("*"):
            if not path.is_file() or path.suffix not in TEST_SUFFIXES:
                continue
            if key == "unreal" and not any(part.lower() == "tests" for part in path.parts):
                continue
            test_files.append(path)
    return [item for item in roots if item.is_dir()], test_files


def last_commit_timestamp(root: Path, relative: str) -> int | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "--", relative],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return int(value) if value.isdigit() else None


class Evidence:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.findings: list[dict] = []

    def add(self, check: str, severity: str, message: str, file: str = "", line: int = 0) -> None:
        self.findings.append(
            {"check": check, "severity": severity, "file": file, "line": line, "message": message}
        )

    # GDDs ---------------------------------------------------------------
    def check_gdds(self) -> None:
        directory = self.root / "design/gdd"
        for path in sorted(directory.glob("*.md")):
            if NON_SYSTEM_GDD.match(path.name):
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            headings = [
                (number, len(match.group(1)), match.group(2).strip())
                for number, line in enumerate(lines, 1)
                if (match := re.match(r"^(#+)\s+(.*)$", line))
            ]
            sections = [heading for heading in headings if heading[1] >= 2]
            placeholders: list[tuple[int, str]] = []
            for index, (number, level, title) in enumerate(headings):
                if level < 2:
                    continue
                end = len(lines) + 1
                for next_number, next_level, _ in headings[index + 1:]:
                    if next_level <= level:
                        end = next_number
                        break
                body = [
                    line.strip()
                    for line in lines[number:end - 1]
                    if line.strip() and not line.strip().startswith("#")
                ]
                if body and all(line == "[To be designed]" for line in body):
                    placeholders.append((number, title))
            if not sections:
                self.add("gdd-empty", "not-assessed", "GDD has no sections", path.name)
            elif len(placeholders) == len(sections):
                self.add(
                    "gdd-placeholder", "not-assessed",
                    "GDD is a skeleton: every section is [To be designed]",
                    path.name, placeholders[0][0] if placeholders else 1,
                )
            else:
                for number, title in placeholders:
                    self.add(
                        "gdd-placeholder", "warning",
                        f"section '{title}' holds only [To be designed]",
                        path.name, number,
                    )

    # Cross-GDD review ---------------------------------------------------
    def check_cross_review(self) -> None:
        reports = sorted((self.root / "design/gdd").glob("gdd-cross-review-*.md"))
        if not reports:
            self.add("cross-review", "info", "no cross-GDD review report found")
            return
        newest = reports[-1]
        text = newest.read_text(encoding="utf-8", errors="replace")
        flat = re.sub(r"\s+", " ", text)
        match = re.search(r"Verdict:\s*(PASS|CONCERNS|FAIL|NOT ASSESSED)", flat, re.IGNORECASE)
        if not match:
            self.add("cross-review", "not-assessed", "report has no verdict line", newest.name)
        else:
            verdict = match.group(1).upper()
            severity = {"FAIL": "blocking", "NOT ASSESSED": "not-assessed", "CONCERNS": "warning"}.get(verdict)
            if severity:
                self.add("cross-review", severity, f"cross-GDD review verdict is {verdict}", newest.name)
        focus = re.search(r"^Focus:\s*(.+)$", text, re.MULTILINE)
        if focus and "only" in focus.group(1).lower():
            self.add("cross-review", "warning", f"report ran one pass only: {focus.group(1).strip()}", newest.name)
        reviewed = re.search(r"GDDs Reviewed:\s*(\d+)\s*of\s*(\d+)", flat)
        if reviewed and int(reviewed.group(1)) < int(reviewed.group(2)):
            self.add(
                "cross-review", "warning",
                f"reviewed {reviewed.group(1)} of {reviewed.group(2)} GDDs",
                newest.name,
            )
        json_path = newest.with_suffix(".json")
        if json_path.is_file():
            try:
                ledger = json.loads(json_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.add("cross-review", "warning", "ledger JSON is not valid JSON", json_path.name)
            else:
                ledger_verdict = str(ledger.get("verdict", "")).upper()
                if match and ledger_verdict and ledger_verdict != match.group(1).upper():
                    self.add(
                        "cross-review", "warning",
                        f"markdown verdict {match.group(1).upper()} disagrees with ledger {ledger_verdict}",
                        newest.name,
                    )

    # Smoke report -------------------------------------------------------
    def check_smoke(self) -> None:
        reports = sorted((self.root / "production/qa").glob("smoke-*.md"))
        if not reports:
            self.add("smoke", "info", "no smoke report found")
            return
        newest = reports[-1]
        text = newest.read_text(encoding="utf-8", errors="replace")
        found_date = re.search(r"(20\d{2})-(\d{2})-(\d{2})", text)
        code_root, reason = resolve_code_root(self.root)
        test_dirs, test_files = test_roots(self.root)
        if not found_date:
            self.add("smoke", "warning", "smoke report carries no date", newest.name)
        else:
            try:
                reported = date.fromisoformat(found_date.group(0))
            except ValueError:
                reported = None
            if reported and code_root is not None:
                relative = code_root.relative_to(self.root).as_posix()
                stamp = last_commit_timestamp(self.root, relative)
                if stamp:
                    committed = datetime.fromtimestamp(stamp).date()
                    if reported < committed:
                        self.add(
                            "smoke", "warning",
                            f"smoke report ({reported}) predates the newest commit on {relative} ({committed})",
                            newest.name,
                        )
            elif reported and (date.today() - reported).days > 30:
                self.add("smoke", "warning", f"smoke report is {30}+ days old ({reported})", newest.name)
        claims_pass = re.search(r"\b(?:pass(?:ed)?|aprovado|sucesso)\b", text, re.IGNORECASE)
        if claims_pass and not test_files:
            roots = ", ".join(path.relative_to(self.root).as_posix() for path in test_dirs)
            where = f"under {roots}" if roots else "under any known test root (none exists)"
            self.add(
                "smoke", "blocking",
                f"smoke report claims passing results, but no test files exist {where}",
                newest.name,
            )
        self.add(
            "smoke", "info",
            f"test roots: {', '.join(path.relative_to(self.root).as_posix() for path in test_dirs) or 'none'}, "
            f"{len(test_files)} test file(s); code root: {code_root.relative_to(self.root).as_posix() if code_root else reason}",
            newest.name,
        )

    # ADRs ---------------------------------------------------------------
    def check_adrs(self) -> None:
        directory = self.root / "docs/architecture"
        if not directory.is_dir():
            self.add("adr", "info", "no docs/architecture/ directory")
            return
        adrs = [
            path for path in sorted(directory.rglob("*.md"))
            if path.name.lower().startswith("adr")
        ]
        required = ("Status", "Summary", "Engine Compatibility", "Context", "Decision", "Consequences")
        accepted = 0
        for path in adrs:
            text = path.read_text(encoding="utf-8", errors="replace")
            for section in required:
                if not re.search(rf"^#+\s+.*{re.escape(section)}", text, re.MULTILINE | re.IGNORECASE):
                    self.add("adr", "warning", f"missing required section: {section}", path.name)
            status = re.search(r"^#+\s+Status\s*(.*)$", text, re.MULTILINE | re.IGNORECASE)
            if status and "[" in status.group(1):
                self.add("adr", "warning", "Status is still the template placeholder", path.name)
            elif status and re.search(r"Accepted", status.group(1), re.IGNORECASE):
                accepted += 1
        self.add("adr", "info", f"{len(adrs)} ADR(s), {accepted} Accepted")

    # Sprint plans -------------------------------------------------------
    def check_sprint_plans(self) -> None:
        plans = sorted((self.root / "production/sprints").glob("*.md"))
        if not plans:
            self.add("sprint-plan", "info", "no sprint plan found")
            return
        for plan in plans:
            text = plan.read_text(encoding="utf-8", errors="replace")
            for reference in sorted(set(re.findall(r"`?((?:production/epics/)[\w./-]+\.md)`?", text))):
                if not (self.root / reference).is_file():
                    self.add("sprint-plan", "warning", f"references a missing story: {reference}", plan.name)
        self.add("sprint-plan", "info", f"{len(plans)} sprint plan(s)")

    # Playtests ----------------------------------------------------------
    def check_playtests(self) -> None:
        sessions = sorted((self.root / "production/qa/playtests").glob("*.md"))
        dates = []
        for session in sessions:
            found = re.search(r"(20\d{2}-\d{2}-\d{2})", session.read_text(encoding="utf-8", errors="replace"))
            if found:
                dates.append(found.group(1))
        self.add(
            "playtest", "info",
            f"{len(sessions)} playtest session(s)"
            + (f", newest {max(dates)}" if dates else ""),
        )

    def run(self) -> list[dict]:
        for check in (
            self.check_gdds,
            self.check_cross_review,
            self.check_smoke,
            self.check_adrs,
            self.check_sprint_plans,
            self.check_playtests,
        ):
            check()
        return self.findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evidence checks for /gate-check artifacts.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on blocking, 2 on not-assessed")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    findings = Evidence(root).run()
    counts = defaultdict(int)
    for finding in findings:
        counts[finding["severity"]] += 1

    if args.json:
        print(json.dumps({"root": str(root), "counts": dict(counts), "findings": findings}, indent=2))
    else:
        print(
            f"gate-evidence: {len(findings)} findings "
            f"({counts.get('blocking', 0)} blocking, {counts.get('not-assessed', 0)} not-assessed, "
            f"{counts.get('warning', 0)} warning, {counts.get('info', 0)} info)"
        )
        for finding in findings:
            where = finding["file"]
            if where and finding["line"]:
                where = f"{where}:{finding['line']}"
            print(
                f"{finding['severity'].upper():12} {finding['check']} "
                f"{where + ': ' if where else ''}{finding['message']}"
            )

    if args.strict:
        if counts.get("blocking"):
            return 1
        if counts.get("not-assessed"):
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
