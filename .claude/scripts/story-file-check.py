#!/usr/bin/env python3
"""Validate one written story file against the story template and skill rules.

/create-stories writes stories from `.claude/docs/templates/story.md`. A
half-filled template, a placeholder bracket, an out-of-range acceptance-criteria
count or a Ready story whose ADR is still Proposed all read as a finished story
until a later skill trips over them. This checker catches them at Phase 7, when
the fix is cheap, and reports file:line rows instead of a prose verdict.

Checks:
- Required header fields exist and are not template placeholders: GDD,
  Requirement, ADR (or N/A with a reason), ADR Version, Manifest Version,
  Engine, Risk, Type, Estimate, Status.
- No template bracket is left anywhere in the file (checkboxes, links and code
  indexes are not placeholders).
- Acceptance Criteria are checklist items and their count fits the granularity:
  coarse 5-10, balanced 2-4, fine 1.
- Requirement is a TR id (or `Brief ...` at minimal); the ADR file exists under
  docs/architecture/ and a `Status: Ready` story whose ADR is not Accepted is an
  error.
- Test Evidence exists when qa.level requires it for the story's type; a
  Visual/Feel or UI story names its retained screenshot under
  production/qa/evidence/.
- Dependencies paths exist when they name a file.
- Files paths sit under the engine's code/test roots when they resolve; with no
  engine set, `src/` and `tests/` are guesses and are errors.

Usage:
    python3 .claude/scripts/story-file-check.py --story production/epics/combat/story-001-hitbox.md
    python3 .claude/scripts/story-file-check.py --story PATH --granularity fine --qa-level minimal
    python3 .claude/scripts/story-file-check.py --story PATH --json --strict

Exit codes: 0 clean, 1 errors with --strict (warnings never fail).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TYPES = ("Logic", "Integration", "Visual/Feel", "UI", "Config/Data")
RISKS = ("LOW", "MEDIUM", "HIGH", "NOT ASSESSED")
ESTIMATES = ("S", "M", "L")
AC_RANGE = {"coarse": (5, 10), "balanced": (2, 4), "fine": (1, 1)}
FRAMEWORK_DIRS = {
    ".claude", ".git", "production", "design", "docs", "tests",
    "studio-tests", "prototypes", "tools", "node_modules", "dist",
}
FIELD_MARK = re.compile(r"\*\*([^*]+?)\*\*:\s*")
BRACKET = re.compile(r"\[[^\]\n]*\]")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TR_VALID = re.compile(r"^TR-[A-Za-z0-9][A-Za-z0-9_-]*-[0-9]+$")
TR_UNKNOWN = re.compile(r"^TR-[A-Za-z0-9][A-Za-z0-9_-]*-\?\?\?$")
TEST_FILE = re.compile(r"[\w./-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|py|lua|gdscript)\b")
PATH_TOKEN = re.compile(r"[\w./-]+\.(?:md|gd|cs|ts|tsx|js|mjs|cpp|h|py|lua|gdscript)\b")
CHECKBOX = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s*(.*)$")
TOP_BULLET = re.compile(r"^[-*]\s+")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def placeholder_tokens(text: str) -> list[str]:
    """Template brackets in a value; checkboxes, links and code indexes are not."""
    tokens: list[str] = []
    for match in BRACKET.finditer(text):
        token = match.group(0)
        if token in ("[ ]", "[x]", "[X]"):
            continue
        after = text[match.end():match.end() + 1]
        before = text[match.start() - 1:match.start()] if match.start() else ""
        if after in ("(", "["):
            continue
        if before and (before.isalnum() or before in "_)]"):
            continue
        content = token[1:-1].strip()
        if content.lower().startswith(("code root unset", "test root unset")):
            continue
        tokens.append(token)
    return tokens


def na_reason(text: str) -> str:
    match = re.match(r"^N/?A\b(.*)$", text, re.IGNORECASE)
    if not match:
        return ""
    return match.group(1).strip(" :—-()[]")


def parse_fields(lines: list[str]) -> dict[str, tuple[str, int]]:
    """Field name -> (value, line), from the header and Context before the first ---."""
    fields: dict[str, tuple[str, int]] = {}
    for number, line in enumerate(lines, 1):
        if re.match(r"^---\s*$", line):
            break
        matches = list(FIELD_MARK.finditer(line))
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
            value = line[start:end].strip().strip("|").strip()
            fields.setdefault(match.group(1).strip().lower(), (value, number))
    return fields


def get_field(
    fields: dict[str, tuple[str, int]], *names: str
) -> tuple[str, int] | None:
    for name in names:
        if name in fields:
            return fields[name]
    return None


def section(lines: list[str], name: str) -> dict | None:
    inside = False
    level = 0
    found: dict | None = None
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            if inside and len(heading.group(1)) <= level:
                inside = False
            normalized = normalize(heading.group(2)).lower()
            if normalized == name.lower() or normalized.startswith(name.lower() + " "):
                found = {"line": number, "entries": []}
                inside, level = True, len(heading.group(1))
            continue
        if inside and found is not None:
            found["entries"].append((number, line))
    return found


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


def clean_scalar(value: str) -> str:
    text = value.strip().strip("'\"")
    if not text or text.lower() in ("~", "null"):
        return ""
    if text.startswith("[") and text.endswith("]"):
        return ""
    return text


def yaml_scalar(text: str, keys: tuple[str, ...]) -> str:
    """Read one scalar by key path from the small YAML subset project.yaml uses."""
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if tuple(item for _, item in stack) == keys and value:
            return clean_scalar(value)
    return ""


def engine_row(root: Path, engine: str) -> dict[str, str]:
    path = root / ".claude/engines/engines.tsv"
    if not engine or not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return {}
    header = [cell.strip() for cell in lines[0].split("\t")]
    for line in lines[1:]:
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        row = dict(zip(header, cells, strict=False))
        name = row.get("engine", "").strip().lower()
        wanted = engine.strip().lower()
        if name == wanted or (name == "unreal" and wanted.startswith("unreal")):
            return row
    return {}


def resolve_roots(root: Path) -> dict:
    text = ""
    config = root / "project.yaml"
    if config.is_file():
        text = config.read_text(encoding="utf-8", errors="replace")
    engine = yaml_scalar(text, ("engine", "name"))
    row = engine_row(root, engine)
    code = yaml_scalar(text, ("engine", "code_root")) or clean_scalar(row.get("code_root", ""))
    test = yaml_scalar(text, ("engine", "test_root")) or clean_scalar(row.get("test_root", ""))
    return {"engine": engine, "code_root": code, "test_root": test}


def under(path: str, root: str) -> bool:
    """Is path under root? A <Module> segment in root matches any one segment."""
    path = norm_path(path)
    root = norm_path(root).rstrip("/")
    if not root or not path:
        return False
    if root == ".":
        return path.split("/")[0] not in FRAMEWORK_DIRS
    root_parts = [part for part in root.split("/") if part]
    path_parts = [part for part in path.split("/") if part]
    if len(path_parts) < len(root_parts):
        return False
    for expected, actual in zip(root_parts, path_parts, strict=False):
        if expected.startswith("<") and expected.endswith(">"):
            continue
        if expected != actual:
            return False
    return True


def path_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for match in PATH_TOKEN.finditer(text):
        token = match.group(0)
        if "[" in token or "]" in token or "://" in token:
            continue
        if token.startswith(".") or token in (".md", ".gd"):
            continue
        tokens.append(token)
    return tokens


def evidence_required(story_type: str, qa_level: str) -> bool:
    if story_type in ("Visual/Feel", "UI"):
        return True
    if qa_level == "minimal":
        return False
    if story_type in ("Logic", "Integration"):
        return True
    return qa_level == "full"


def check_requirement(value: str, line: int, add) -> None:
    text = value.strip().strip("`")
    if text.startswith("Brief "):
        if not text[len("Brief "):].strip():
            add("error", "requirement", "Brief requirement names no feature or system", line)
        return
    for part in re.split(r"[\s,;]+", text):
        part = part.strip("`")
        if not part or "[" in part:
            continue
        if TR_VALID.match(part):
            continue
        if TR_UNKNOWN.match(part):
            add("warning", "tr-unknown", f"TR id has no registry match: {part}", line)
            continue
        add("error", "tr-format", f"Requirement is not a TR id or a brief reference: {part}", line)


def check_adr(value: str, line: int, story_status: str | None, root: Path, add) -> None:
    text = value.strip().strip("`")
    match = re.search(r"ADR[-_ ]?(\d{3,4})", text, re.IGNORECASE)
    if not match:
        if text.upper().startswith("N/A") and na_reason(text):
            return
        add("error", "adr", f"ADR is neither an ADR id nor N/A with a reason: {text or '(empty)'}", line)
        return
    adr = f"ADR-{int(match.group(1)):04d}"
    files = adr_files(root)
    if adr not in files:
        add("error", "adr-missing", f"{adr} has no file under docs/architecture/", line)
        return
    status = adr_status(files[adr]) or "NO STATUS"
    if status != "Accepted" and story_status == "Ready":
        add(
            "error",
            "adr-not-accepted",
            f"Status: Ready but {adr} is {status}; the story must be Blocked",
            line,
        )


def check_acceptance(lines: list[str], granularity: str, add) -> int:
    found = section(lines, "Acceptance Criteria")
    if found is None:
        add("error", "ac-missing", "no Acceptance Criteria section", 1)
        return 0
    criteria = 0
    for number, line in found["entries"]:
        checkbox = CHECKBOX.match(line)
        if checkbox:
            criteria += 1
            if not checkbox.group(1).strip():
                add("error", "ac-empty", "acceptance criterion has no text", number)
            continue
        if TOP_BULLET.match(line):
            add(
                "error",
                "ac-format",
                f"acceptance criterion is not a checklist item: {line.strip()[:80]}",
                number,
            )
    low, high = AC_RANGE[granularity]
    if not low <= criteria <= high:
        add(
            "error",
            "ac-count",
            f"{criteria} acceptance criteria outside the {granularity} range {low}-{high}",
            found["line"],
        )
    return criteria


def check_test_evidence(lines: list[str], story_type: str, qa_level: str, add) -> None:
    found = section(lines, "Test Evidence")
    required = evidence_required(story_type, qa_level)
    if found is None:
        if required:
            add("error", "test-evidence-missing", f"no Test Evidence section for {story_type} at qa.level {qa_level}", 1)
        return
    if not required:
        return
    text = "\n".join(line for _, line in found["entries"])
    if story_type in ("Visual/Feel", "UI"):
        if "production/qa/evidence/" not in text:
            add(
                "error",
                "test-evidence-screenshot",
                f"{story_type} story names no retained screenshot under production/qa/evidence/",
                found["line"],
            )
        return
    if story_type in ("Logic", "Integration"):
        if not TEST_FILE.search(text):
            add("error", "test-evidence", f"{story_type} story names no test file in Test Evidence", found["line"])
        return
    if not PATH_TOKEN.search(text):
        add("error", "test-evidence", "Config/Data story at qa.level full names no evidence path", found["line"])


def check_dependencies(lines: list[str], root: Path, story_dir: Path, add) -> None:
    found = section(lines, "Dependencies")
    if found is None:
        add("warning", "dependencies-missing", "no Dependencies section (may say None, but is never omitted)", 1)
        return
    for number, line in found["entries"]:
        for token in path_tokens(line):
            if (root / token).exists() or (story_dir / token).exists():
                continue
            add("error", "dependency-missing", f"dependency path not found: {token}", number)


def check_files(lines: list[str], roots: dict, add) -> None:
    found = section(lines, "Files")
    if found is None:
        add("warning", "files-missing", "no Files section", 1)
        return
    code, test = roots["code_root"], roots["test_root"]
    resolved = bool(code or test)
    warned = False
    for number, line in found["entries"]:
        for token in path_tokens(line):
            token = token.lstrip("./")
            if resolved:
                if under(token, code) or under(token, test):
                    continue
                add(
                    "error",
                    "files-root",
                    f"{token} is outside the code/test roots "
                    f"({code or '(none)'} / {test or '(none)'})",
                    number,
                )
            elif token.split("/")[0] in ("src", "tests"):
                add(
                    "error",
                    "files-guess",
                    f"{token} is a src/ or tests/ guess: no engine is set",
                    number,
                )
            elif not warned:
                add(
                    "warning",
                    "files-root",
                    "code/test roots unresolved (no engine set): "
                    "only src/ and tests/ guesses are checked",
                    number,
                )
                warned = True


def check_story(story_path: Path, granularity: str, qa_level: str, root: Path) -> dict:
    lines = story_path.read_text(encoding="utf-8", errors="replace").splitlines()
    fields = parse_fields(lines)
    problems: list[dict] = []

    def add(severity: str, check: str, message: str, line: int = 1) -> None:
        problems.append(
            {"severity": severity, "check": check, "message": message, "line": line}
        )

    placeholder_lines: set[int] = set()

    def field(*names: str, label: str) -> str | None:
        entry = get_field(fields, *names)
        if entry is None:
            add("error", "header-missing", f"header field missing: {label}")
            return None
        text, line = entry
        text = text.strip()
        if not text:
            add("error", "header-empty", f"{label} is empty", line)
            return None
        if placeholder_tokens(text):
            add("error", "header-placeholder", f"{label} is still a template placeholder: {text}", line)
            placeholder_lines.add(line)
            return None
        return text

    field("gdd", label="GDD")
    requirement = field("requirement", label="Requirement")
    if requirement is not None:
        check_requirement(requirement, fields["requirement"][1], add)
    adr = field("adr governing implementation", "adr", label="ADR Governing Implementation")
    adr_version = field("adr version", label="ADR Version")
    if adr_version is not None:
        if adr_version.upper().startswith("N/A"):
            if not na_reason(adr_version):
                add("error", "adr-version", "ADR Version is N/A without a reason", fields["adr version"][1])
        elif adr_version.lower() != "unversioned" and not DATE.match(adr_version):
            add(
                "error",
                "adr-version",
                f"ADR Version is not a date, unversioned or N/A: {adr_version}",
                fields["adr version"][1],
            )
    manifest = field("manifest version", label="Manifest Version")
    if manifest is not None:
        if manifest.upper().startswith("N/A"):
            if not na_reason(manifest):
                add("error", "manifest-version", "Manifest Version is N/A without a reason", fields["manifest version"][1])
        elif not DATE.match(manifest):
            add("error", "manifest-version", f"Manifest Version is not a date: {manifest}", fields["manifest version"][1])
    field("engine", label="Engine")
    risk = field("risk", label="Risk")
    if risk is not None and not any(risk.upper().startswith(value) for value in RISKS):
        add("error", "risk", f"Risk is not LOW/MEDIUM/HIGH/NOT ASSESSED: {risk}", fields["risk"][1])
    story_type = field("type", label="Type")
    if story_type is not None and story_type not in TYPES:
        add("error", "type", f"Type is not one of {', '.join(TYPES)}: {story_type}", fields["type"][1])
    estimate = field("estimate", label="Estimate")
    if estimate is not None and estimate.upper() not in ESTIMATES:
        add("error", "estimate", f"Estimate is not S/M/L: {estimate}", fields["estimate"][1])
    status_text = field("status", label="Status")
    story_status: str | None = None
    if status_text is not None:
        story_status = status_text.split()[0].strip("`*")
        if story_status not in ("Ready", "Blocked"):
            add("error", "status", f"Status is not Ready or Blocked: {status_text}", fields["status"][1])
            story_status = None
        elif story_status == "Blocked" and "BLOCKED:" not in status_text:
            add("warning", "status-reason", "Blocked status names no BLOCKED: reason", fields["status"][1])
    if adr is not None:
        check_adr(adr, fields.get("adr governing implementation", fields.get("adr", ("", 1)))[1], story_status, root, add)

    seen: set[tuple[int, str]] = set()
    in_fence = False
    for number, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or number in placeholder_lines:
            continue
        for token in placeholder_tokens(line):
            if (number, token) in seen:
                continue
            seen.add((number, token))
            add("error", "placeholder", f"template bracket left: {token}", number)

    criteria = check_acceptance(lines, granularity, add)
    check_test_evidence(lines, story_type or "", qa_level, add)
    check_dependencies(lines, root, story_path.resolve().parent, add)
    check_files(lines, resolve_roots(root), add)

    return {
        "story": str(story_path),
        "granularity": granularity,
        "qa_level": qa_level,
        "type": story_type or "",
        "status": story_status or "",
        "criteria": criteria,
        "problems": problems,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a written story file.")
    parser.add_argument("--story", required=True)
    parser.add_argument("--granularity", choices=("coarse", "balanced", "fine"), default="balanced")
    parser.add_argument("--qa-level", choices=("minimal", "standard", "full"), default="standard")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    story = Path(args.story)
    if not story.is_file():
        raise SystemExit(f"story-file-check: story file not found: {story}")
    root = Path(args.root).resolve()
    data = check_story(story, args.granularity, args.qa_level, root)
    counts = {"error": 0, "warning": 0}
    for problem in data["problems"]:
        counts[problem["severity"]] += 1
    data["counts"] = counts

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        if data["problems"]:
            print(f"story-file-check: {counts['error']} error, {counts['warning']} warning")
        else:
            print(
                f"story-file-check: OK "
                f"({data['type'] or '?'}, {data['status'] or '?'}, {data['criteria']} AC)"
            )
        for problem in data["problems"]:
            print(
                f"{problem['severity'].upper():8} {problem['check']}: "
                f"{problem['message']} [{data['story']}:{problem['line']}]"
            )
    if args.strict and counts["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
