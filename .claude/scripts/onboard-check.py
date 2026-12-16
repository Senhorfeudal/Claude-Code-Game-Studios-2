#!/usr/bin/env python3
"""Check an onboarding document against what /onboard promises.

/onboard drafts a document from the project (onboard-context.py), adds a role
checklist (onboard-checklist.py) and saves it. This checker validates the
result before it is presented: the required sections are there, every path it
names exists, every recommended /skill is installed, the Read / Run / Know
checklist is present and its NOT FOUND items are repeated under Questions to
Ask, no template placeholder is left, and the date is fresh.

Rows carry the document line they come from; a document-level row prints "-".
Two checks are deliberately lenient, because the document is supposed to name
gaps: a path or /skill on a line already marked MISSING / NOT FOUND, or under
Questions to Ask / NOT FOUND, is not a claim that it exists. A bare filename
that exists somewhere in the project also counts (documents name conventions
such as `SKILL.md`).

Usage:
    python3 .claude/scripts/onboard-check.py --doc /tmp/opencode/onboard-programmer.md
    python3 .claude/scripts/onboard-check.py --doc draft.md --root . --json
    python3 .claude/scripts/onboard-check.py --doc draft.md --strict

Exit codes: 0 no blocking problem (errors still print without --strict), 1 the
document has errors and --strict was given, 2 a usage error or an unreadable
document.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

MAX_AGE_DAYS = 60
FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#+)\s+(.*)$")
BACKTICK = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
SKILL_REF = re.compile(r"^/([a-z][a-z0-9-]*)$")
ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
SKIP_WALK = {".git", "node_modules", "dist", "build", "venv", ".venv", "__pycache__", "test-results"}

# The six promises of the skill, each with the heading names that satisfy it.
SECTION_GROUPS = (
    ("project state", ("project summary", "current state of your area")),
    ("how to run", ("commands", "how to run")),
    ("your role", ("your role",)),
    ("where things live", ("project architecture", "key directories", "key files")),
    ("questions to ask", ("questions to ask",)),
    ("next steps", ("first tasks", "next steps")),
)
CHECKLIST_GROUPS = ("read", "run", "know")
NOT_FOUND_MARK = re.compile(r"\b(MISSING|NOT FOUND)\b")
# Single-segment /words that are filesystem prefixes, not skill names.
NON_SKILL_SLASHES = {
    "tmp", "root", "usr", "etc", "home", "bin", "var", "opt", "proc", "sys", "dev",
}
PATH_EXTENSIONS = {
    ".md", ".yaml", ".yml", ".json", ".txt", ".gd", ".cs", ".ts", ".tsx", ".js",
    ".mjs", ".py", ".sh", ".toml", ".cfg", ".ini", ".html", ".css", ".scss",
    ".png", ".jpg", ".jpeg", ".svg", ".wav", ".ogg", ".mp3", ".ttf", ".godot",
    ".tscn", ".tres", ".import", ".uproject", ".sln", ".csproj", ".gdshader",
    ".lua", ".xml",
}


def normalize(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"^\d+[.)]?\s*", "", text)
    text = re.sub(r"[^a-z0-9 /-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_sections(lines: list[str]) -> dict[str, list[tuple[int, str]]]:
    sections: dict[str, list[tuple[int, str]]] = {}
    current = ""
    for number, line in enumerate(lines, 1):
        match = HEADING.match(line)
        if match:
            current = normalize(match.group(2))
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append((number, line))
    return sections


def content_lines(lines: list[str]):
    """Yield (line number, line) outside fenced code blocks."""
    fenced = False
    for number, line in enumerate(lines, 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            yield number, line


def file_names(root: Path) -> set[str]:
    names: set[str] = set()
    for _, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_WALK]
        names.update(filenames)
    return names


def inline_targets(line: str) -> list[str]:
    targets = list(BACKTICK.findall(line))
    for target in LINK.findall(line):
        targets.append(target.split("#", 1)[0])
    return [target.strip() for target in targets if target.strip()]


def is_path(token: str, root: Path, top_level: set[str]) -> bool:
    if not token or " " in token or "://" in token:
        return False
    if token.startswith(("http://", "https://", "mailto:", "#", "${")):
        return False
    if any(char in token for char in "*?<>|{}"):
        return False
    path = Path(token)
    if path.suffix.lower() in PATH_EXTENSIONS:
        return True
    if token.endswith("/"):
        return True
    if "/" in token:
        first = token.split("/", 1)[0]
        return first in (".", "..") or first in top_level
    return False


def finding(severity: str, check: str, line: int | None, message: str) -> dict:
    return {"severity": severity, "check": check, "line": line, "message": message}


def error(check: str, line: int | None, message: str) -> dict:
    return finding("ERROR", check, line, message)


def warning(check: str, line: int | None, message: str) -> dict:
    return finding("WARNING", check, line, message)


def check_sections(sections: dict[str, list[tuple[int, str]]]) -> list[dict]:
    findings = []
    headings = set(sections)
    for label, alternatives in SECTION_GROUPS:
        if not any(name in headings for name in alternatives):
            expected = " / ".join(alternatives)
            findings.append(error("section", None, f"required section missing: {label} (expected {expected})"))
    return findings


def check_paths(root: Path, lines: list[str]) -> list[dict]:
    findings = []
    top_level = {entry.name for entry in root.iterdir()} if root.is_dir() else set()
    names = file_names(root)
    in_questions = False
    in_not_found = False
    for number, line in content_lines(lines):
        match = HEADING.match(line)
        if match:
            heading = normalize(match.group(2))
            in_questions = "questions" in heading
            in_not_found = heading == "not found"
            continue
        if in_questions or in_not_found or NOT_FOUND_MARK.search(line):
            continue
        for token in inline_targets(line):
            if not is_path(token, root, top_level):
                continue
            path = Path(token)
            target = path if path.is_absolute() else root / token
            if target.exists():
                continue
            if "/" not in token and token in names:
                continue
            findings.append(error("path", number, f"path does not exist: `{token}`"))
    return findings


def check_skills(root: Path, lines: list[str]) -> list[dict]:
    findings = []
    in_questions = False
    in_not_found = False
    for number, line in content_lines(lines):
        match = HEADING.match(line)
        if match:
            heading = normalize(match.group(2))
            in_questions = "questions" in heading
            in_not_found = heading == "not found"
            continue
        if in_questions or in_not_found or NOT_FOUND_MARK.search(line):
            continue
        for token in BACKTICK.findall(line):
            skill = SKILL_REF.match(token.strip())
            if not skill:
                continue
            name = skill.group(1)
            if name in NON_SKILL_SLASHES:
                continue
            if not (root / ".claude/skills" / name / "SKILL.md").is_file():
                findings.append(error("skill", number, f"recommended skill does not exist: `/{name}`"))
    return findings


def check_checklist(sections: dict[str, list[tuple[int, str]]]) -> list[dict]:
    findings = []
    for group in CHECKLIST_GROUPS:
        if group not in sections:
            findings.append(error("checklist", None, f"role checklist section missing: {group.title()} (Read / Run / Know)"))

    questions = "\n".join(
        line for heading, entries in sections.items() if "questions" in heading
        for _, line in entries
    )
    seen: set[str] = set()
    for group in CHECKLIST_GROUPS:
        for number, line in sections.get(group, []):
            if not NOT_FOUND_MARK.search(line):
                continue
            token = next(iter(BACKTICK.findall(line)), "")
            if not token or token in seen:
                continue
            seen.add(token)
            key = token.lstrip("/")
            if token in questions or key in questions:
                continue
            findings.append(
                error(
                    "not-found",
                    number,
                    f"NOT FOUND item is not repeated under Questions to Ask: `{token}`",
                )
            )
    return findings


def is_placeholder(content: str) -> bool:
    content = content.strip()
    if content in {"N", "TODO", "TBD"}:
        return True
    if "..." in content or "…" in content:
        return True
    if re.fullmatch(r"[A-Z][a-z]+(?:/[A-Z][a-z]+)+", content):
        return True
    return bool(re.fullmatch(r"[a-z][a-z0-9 _./-]*", content))


def check_placeholders(lines: list[str]) -> list[dict]:
    findings = []
    for number, line in enumerate(lines, 1):
        for match in re.finditer(r"\[([^\]]+)\]", line):
            content = match.group(1)
            if content.strip() in ("", "x", "X"):
                continue
            rest = line[match.end():]
            if rest.startswith(("(", ":", "[")):
                continue
            if is_placeholder(content):
                findings.append(error("placeholder", number, f"template placeholder left: [{content}]"))
        for match in re.finditer(r"\{\{[^}]+\}\}", line):
            findings.append(error("placeholder", number, f"template placeholder left: {match.group(0)}"))
    return findings


def check_date(doc: Path, text: str) -> list[dict]:
    dated: list[tuple[date, int | None]] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in ISO_DATE.finditer(line):
            try:
                dated.append((date.fromisoformat(match.group(1)), number))
            except ValueError:
                continue
    for match in ISO_DATE.finditer(doc.name):
        try:
            dated.append((date.fromisoformat(match.group(1)), None))
        except ValueError:
            continue
    if not dated:
        return [warning("date", None, "no date found (add `Date: YYYY-MM-DD`)")]
    newest, line = max(dated)
    age = (date.today() - newest).days
    if age > MAX_AGE_DAYS:
        return [
            warning(
                "date",
                line,
                f"document date {newest.isoformat()} is {age} days old (limit {MAX_AGE_DAYS}); refresh the onboarding",
            )
        ]
    return []


def check(doc: Path, root: Path, text: str) -> list[dict]:
    lines = text.splitlines()
    sections = parse_sections(lines)
    findings = []
    findings.extend(check_sections(sections))
    findings.extend(check_paths(root, lines))
    findings.extend(check_skills(root, lines))
    findings.extend(check_checklist(sections))
    findings.extend(check_placeholders(lines))
    findings.extend(check_date(doc, text))
    return findings


def render_text(doc: Path, findings: list[dict], strict: bool) -> str:
    errors = sum(1 for item in findings if item["severity"] == "ERROR")
    warnings = len(findings) - errors
    lines = [f"onboard-check: {errors} error(s), {warnings} warning(s) in {doc}"]
    if not findings:
        lines.append("OK      -  no problems found")
    for item in findings:
        number = str(item["line"]) if item["line"] is not None else "-"
        lines.append(f"{item['severity']:<7} {number:>4}  {item['message']}")
    if errors and not strict:
        lines.append("Re-run with --strict to exit 1 on the errors above.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check an onboarding document.")
    parser.add_argument("--doc", required=True, help="the onboarding document to validate")
    parser.add_argument("--root", default=".", help="project root the document describes (default: .)")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 when there are errors")
    args = parser.parse_args(argv)

    doc = Path(args.doc).expanduser()
    if not doc.is_absolute():
        doc = Path.cwd() / doc
    doc = doc.resolve()
    if not doc.is_file():
        raise SystemExit(f"onboard-check: document not found: {args.doc}")
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"onboard-check: root is not a directory: {args.root}")

    text = doc.read_text(encoding="utf-8", errors="replace")
    findings = check(doc, root, text)
    errors = sum(1 for item in findings if item["severity"] == "ERROR")
    warnings = len(findings) - errors
    exit_code = 1 if args.strict and errors else 0
    if args.json:
        print(
            json.dumps(
                {
                    "doc": str(doc),
                    "root": str(root),
                    "strict": args.strict,
                    "findings": findings,
                    "summary": {"errors": errors, "warnings": warnings, "exit_code": exit_code},
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(render_text(doc, findings, args.strict))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
