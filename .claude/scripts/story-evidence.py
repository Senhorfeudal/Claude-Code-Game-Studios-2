#!/usr/bin/env python3
"""Assemble the /story-done Phase 4 Test Evidence block from disk, read-only.

Phase 4 asks for the block the Phase 7 report carries (Required / Found /
Same-seed run) plus the gaps behind it. Built by hand it means re-reading the
story, globbing the evidence folder, opening the sign-off doc, finding the
newest smoke report and dating everything against git, and a hand-built block
can claim evidence that is not on disk. This script does those reads once.

What it reads, all under --root:
    the story        Type, ## Test Evidence paths, ## Files, Completion Notes
    project.yaml     qa.level (explicit, else modes.rigor) and testing.strict
                     (project.local.yaml first for testing.strict)
    test evidence    the declared test file(s), else tests/unit/ or
                     tests/integration/ searched for the story slug: exists,
                     size, mtime
    evidence folder  production/qa/evidence/<story-slug>/: every image with its
                     date, stamp.txt, and the <story-slug>-evidence.md sign-off
                     rows ([x] Approved vs pending)
    smoke reports    the newest production/qa/smoke-*.md and its date
    grow evidence    production/qa/evidence/grow-*/ when the game is grown, and
                     the Same-seed run line from the checkpoint (when its
                     Current task names this story) or the Completion Notes
    git              the newest commit touching any path in ## Files

It emits the exact block

    ### Test Evidence
    **Required**: ...
    **Found**: YES ... | NO - BLOCKING | NO - ADVISORY
    **Same-seed run**: ...

plus one row per observation:
    MISSING [BLOCKING|ADVISORY]  what the story's type requires and is not there
    STALE                        captured evidence older than the newest commit
                                 touching ## Files (a test file is code, not a
                                 capture, so its age is reported but never STALE)
    BLOCKING / ADVISORY / NOT ASSESSED / INFO   same-seed and git observations

It observes only: it never writes the story or the evidence. --out writes the
digest itself, and only under /tmp/opencode.

Usage:
    python3 .claude/scripts/story-evidence.py --story production/epics/core/story-001.md
    python3 .claude/scripts/story-evidence.py --story production/epics/core/story-001.md --root . --json
    python3 .claude/scripts/story-evidence.py --story production/epics/core/story-001.md --out /tmp/opencode/story-001-evidence.md

Exit codes: 0 read (gaps are rows, not the exit), 1 a BLOCKING row with
--strict, 2 usage error, unreadable story, or --out outside /tmp/opencode.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
TEST_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".mjs", ".cpp", ".h", ".py", ".lua", ".rs", ".go"}
PATH_TOKEN = re.compile(r"[\w./<>-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h|py|lua|rs|go|md)\b")
HEADING = re.compile(r"^(#+)\s+(.*)$")
ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
STAMP_LINE = re.compile(r"^Reviewed-Content-Hash:\s+(.+?)\s+[^ ]+$")
SIGNOFF = re.compile(r"\[([ xX])\]\s*Approved", re.IGNORECASE)
SAMESEED = re.compile(r"\*{0,2}Same-seed run\*{0,2}:\s*(.+)", re.IGNORECASE)
CURRENT_TASK = re.compile(r"\*{0,2}Current task\*{0,2}:\s*(.+)", re.IGNORECASE)
SMOKE_DATE = re.compile(r"smoke-(\d{4}-\d{2}-\d{2})")
SEPARATOR_CELL = re.compile(r"^:?-{2,}:?$")
TYPE_KEYS = {
    "logic": "logic",
    "integration": "integration",
    "visual/feel": "visual",
    "visual": "visual",
    "ui": "ui",
    "config/data": "config",
    "config": "config",
}
TYPE_LABELS = {
    "logic": "Logic unit test",
    "integration": "Integration test",
    "visual": "Visual/Feel screenshot and sign-off",
    "ui": "UI screenshot",
    "config": "Config/Data smoke report",
}
DEFAULT_GATE = {"logic": True, "integration": True, "visual": True, "ui": True, "config": False}
CHECKPOINT_START = "<!-- CHECKPOINT -->"
CHECKPOINT_END = "<!-- /CHECKPOINT -->"
OUT_ROOT = Path("/tmp/opencode")


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def norm_path(value: object) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip()


def rel(path: Path, root: Path) -> str:
    try:
        return norm_path(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return norm_path(path)


def section(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading whose text starts with name, same level."""
    start = level = None
    for number, line in enumerate(lines):
        match = HEADING.match(line)
        if not match:
            continue
        if start is None:
            normalized = normalize(re.sub(r"[^A-Za-z0-9 ]+", " ", match.group(2)))
            if normalized.startswith(normalize(name)):
                start, level = number + 1, len(match.group(1))
            continue
        if len(match.group(1)) <= level:
            return lines[start:number]
    return lines[start:] if start is not None else None


def header_field(lines: list[str], name: str) -> str:
    for line in lines[:40]:
        match = re.search(
            rf"\*{{0,2}}{re.escape(name)}\*{{0,2}}:\s*([A-Za-z][A-Za-z/ -]*)", line, re.IGNORECASE
        )
        if match:
            return match.group(1).strip()
    return ""


def extract_path(text: str) -> str:
    quoted = re.findall(r"`([^`]+)`", text)
    candidate = quoted[0] if quoted else text
    for token in re.split(r"[\s,;]+", candidate.strip().strip("`")):
        token = token.strip("`'\"()[]{}.,;:")
        if "/" in token or "." in token:
            return norm_path(token)
    return ""


def story_files(lines: list[str]) -> list[str] | None:
    block = section(lines, "Files")
    if block is None:
        return None
    items: list[str] = []
    for line in block:
        match = ITEM.match(line)
        if not match:
            continue
        path = extract_path(match.group(1))
        if path and path not in items:
            items.append(path)
    return items


def test_paths(lines: list[str]) -> list[str] | None:
    block = section(lines, "Test Evidence")
    if block is None:
        return None
    paths: list[str] = []
    for token in PATH_TOKEN.findall("\n".join(block)):
        if "[" in token or "]" in token or token.startswith("."):
            continue
        if Path(token).suffix.lower() in TEST_SUFFIXES and token not in paths:
            paths.append(token)
    return paths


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
            return value.strip().strip("'\"")
    return ""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def resolve_qa_level(root: Path) -> tuple[str, str]:
    text = read_text(root / "project.yaml")
    explicit = yaml_scalar(text, ("qa", "level"))
    if explicit in ("minimal", "standard", "full"):
        return explicit, "project.yaml"
    rigor = yaml_scalar(text, ("modes", "rigor"))
    if rigor not in ("minimal", "standard", "full"):
        rigor = "minimal"
    return rigor, f"rigor:{rigor}"


def bool_value(value: str, default: bool) -> bool:
    lowered = value.strip().lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    return default


def gate_for(root: Path, key: str, qa_level: str) -> tuple[str, str]:
    """BLOCKING or ADVISORY for this story type, and where the level came from."""
    sources = (("project.local.yaml", read_text(root / "project.local.yaml")),
               ("project.yaml", read_text(root / "project.yaml")))
    for label, text in sources:
        if not text:
            continue
        value = yaml_scalar(text, ("testing", "strict", key))
        if value:
            return ("BLOCKING" if bool_value(value, DEFAULT_GATE[key]) else "ADVISORY"), label
    for label, text in sources:
        if not text:
            continue
        value = yaml_scalar(text, ("testing", "strict"))
        if value:
            return ("BLOCKING" if bool_value(value, DEFAULT_GATE[key]) else "ADVISORY"), label
    if key == "config" and qa_level == "full":
        return "BLOCKING", "qa.level full"
    return ("BLOCKING" if DEFAULT_GATE[key] else "ADVISORY"), "default"


def type_key(story_type: str) -> str:
    return TYPE_KEYS.get(normalize(story_type), "")


def waived(key: str, qa_level: str) -> bool:
    return key in ("logic", "integration", "config") and qa_level == "minimal"


def stamp_time(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def path_info(path: Path, root: Path) -> dict:
    info: dict = {"path": rel(path, root), "exists": path.is_file()}
    if info["exists"]:
        stat = path.stat()
        info.update(size=stat.st_size, mtime=stamp_time(stat.st_mtime), mtime_epoch=stat.st_mtime)
    return info


def slug_tokens(stem: str) -> list[str]:
    parts = [part for part in re.split(r"[^a-z0-9]+", stem.lower()) if part]
    tokens = [stem.lower()]
    tokens.extend(part for part in parts if part != "story" and not part.isdigit())
    return [token for token in dict.fromkeys(tokens) if len(token) >= 3]


def find_test_fallback(root: Path, subdir: str, stem: str) -> list[Path]:
    directory = root / subdir
    if not directory.is_dir():
        return []
    tokens = slug_tokens(stem)
    found: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEST_SUFFIXES:
            continue
        name = path.stem.lower()
        if any(token in name for token in tokens):
            found.append(path)
    return found


def images_in(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        path for path in folder.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def signoff_rows(path: Path) -> list[dict]:
    lines = read_text(path).splitlines()
    block = section(lines, "Sign-Off")
    rows: list[dict] = []
    for line in block if block is not None else lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2 or all(SEPARATOR_CELL.match(cell.replace(" ", "")) for cell in cells):
            continue
        if cells[0].lower() in ("role", "#"):
            continue
        signature = cells[-1]
        match = SIGNOFF.search(signature)
        if not match and "deferred" not in signature.lower():
            continue
        rows.append({"role": cells[0], "approved": bool(match and match.group(1).lower() == "x")})
    return rows


def stamp_info(path: Path, root: Path) -> dict:
    info = path_info(path, root)
    info["stamped"] = 0
    if info["exists"]:
        info["stamped"] = sum(1 for line in read_text(path).splitlines() if STAMP_LINE.match(line))
    return info


def smoke_report(root: Path) -> dict | None:
    files = sorted((root / "production/qa").glob("smoke-*.md"))
    if not files:
        return None

    def key(path: Path) -> tuple[str, float]:
        match = SMOKE_DATE.search(path.name)
        return (match.group(1) if match else "", path.stat().st_mtime)

    newest = max(files, key=key)
    info = path_info(newest, root)
    match = SMOKE_DATE.search(newest.name)
    info["date"] = match.group(1) if match else stamp_time(newest.stat().st_mtime).split(" ")[0]
    return info


def playtest_records(root: Path, slug: str, story_rel: str) -> list[str]:
    directory = root / "production/qa/playtests"
    if not directory.is_dir():
        return []
    found: list[str] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".md", ".txt", ".json", ".yaml", ".yml"):
            continue
        text = read_text(path)
        if slug in path.name or slug in text or story_rel in text:
            found.append(rel(path, root))
    return found


def grow_folders(root: Path) -> list[Path]:
    evidence = root / "production/qa/evidence"
    if not evidence.is_dir():
        return []
    return sorted({path.parent for path in evidence.glob("grow-*/replay.args")})


def checkpoint_text(root: Path) -> str:
    text = read_text(root / "production/session-state/active.md")
    start = text.find(CHECKPOINT_START)
    end = text.find(CHECKPOINT_END)
    if start >= 0 and end > start:
        return text[start + len(CHECKPOINT_START):end]
    return text


def same_seed_line(root: Path, story_rel: str, slug: str, story_lines: list[str]) -> tuple[str, str]:
    checkpoint = checkpoint_text(root)
    task = CURRENT_TASK.search(checkpoint)
    if task and (slug in task.group(1) or story_rel in task.group(1)):
        match = SAMESEED.search(checkpoint)
        if match:
            return match.group(1).strip(), "checkpoint"
    notes = section(story_lines, "Completion Notes") or []
    match = SAMESEED.search("\n".join(notes))
    if match:
        return match.group(1).strip(), "Completion Notes"
    return "", ""


def git_paths(root: Path, files: list[str]) -> list[str]:
    paths: list[str] = []
    for value in files:
        path = Path(value)
        if path.is_absolute():
            try:
                value = norm_path(path.resolve().relative_to(root))
            except ValueError:
                continue
        value = norm_path(value)
        if value and value not in paths:
            paths.append(value)
    return paths


def newest_commit(root: Path, files: list[str]) -> tuple[dict | None, str]:
    if not files:
        return None, "no ## Files to date the evidence against"
    paths = git_paths(root, files)
    if not paths:
        return None, "no ## Files path inside the repository to date the evidence against"
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct%x09%h%x09%s", "--", *paths],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"git unavailable: {error}"
    if result.returncode != 0:
        return None, f"git unavailable: {result.stderr.strip() or f'git exited {result.returncode}'}"
    line = result.stdout.strip()
    if not line:
        return None, "no commit touches ## Files yet: the evidence cannot be dated against code"
    parts = line.split("\t", 2)
    commit = {"epoch": int(parts[0]), "hash": parts[1], "subject": parts[2] if len(parts) > 2 else ""}
    return commit, ""


def render_text(block: dict, rows: list[dict]) -> str:
    lines = [
        "### Test Evidence",
        f"**Required**: {block['required']}",
        f"**Found**: {block['found']}",
        f"**Same-seed run**: {block['same_seed']}",
    ]
    if rows:
        lines.append("")
    for row in rows:
        label = f"{row['kind']} [{row['gate']}]" if row["kind"] == "MISSING" and row["gate"] else row["kind"]
        lines.append(f"{label}: {row['message']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble the /story-done Phase 4 Test Evidence block.")
    parser.add_argument("--story", required=True, help="story file")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the digest here (only /tmp/opencode is allowed)")
    parser.add_argument("--strict", action="store_true", help="exit 1 on a BLOCKING row")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    story_path = Path(args.story)
    if not story_path.is_absolute() and not story_path.is_file():
        story_path = root / story_path
    if not story_path.is_file():
        print(f"story-evidence: story not found: {args.story}", file=sys.stderr)
        return 2
    out: Path | None = None
    if args.out:
        out = Path(args.out).resolve()
        if not out.is_relative_to(OUT_ROOT.resolve()):
            print(f"story-evidence: --out is restricted to {OUT_ROOT}: {args.out}", file=sys.stderr)
            return 2

    lines = story_path.read_text(encoding="utf-8", errors="replace").splitlines()
    slug = story_path.stem
    story_rel = rel(story_path, root)
    story_type = header_field(lines, "Type")
    key = type_key(story_type)
    qa_level, qa_source = resolve_qa_level(root)
    gate, gate_source = gate_for(root, key, qa_level) if key else ("ADVISORY", "no Type")
    files = story_files(lines)
    declared_tests = test_paths(lines) or []

    rows: list[dict] = []

    def add(kind: str, check: str, message: str, gate_value: str = "") -> None:
        rows.append({"kind": kind, "gate": gate_value, "check": check, "message": message})

    evidence_dir = root / "production/qa/evidence" / slug
    images = [path_info(path, root) for path in images_in(evidence_dir)]
    stamp = stamp_info(evidence_dir / "stamp.txt", root)
    signoff_path = root / "production/qa/evidence" / f"{slug}-evidence.md"
    signoff: dict = {"path": rel(signoff_path, root), "exists": signoff_path.is_file(), "rows": []}
    if signoff["exists"]:
        signoff["rows"] = signoff_rows(signoff_path)
    smoke = smoke_report(root)
    grows = [
        {
            "folder": rel(folder, root),
            "replay": rel(folder / "replay.args", root),
            "images": [path_info(path, root) for path in images_in(folder)],
        }
        for folder in grow_folders(root)
    ]
    same_seed, same_seed_source = same_seed_line(root, story_rel, slug, lines)

    test_files: list[dict] = []
    seen: set[str] = set()
    for value in declared_tests:
        path = Path(value) if Path(value).is_absolute() else root / value
        info = path_info(path, root)
        test_files.append(info)
        seen.add(info["path"])
    if key in ("logic", "integration") and not any(info["exists"] for info in test_files):
        subdir = "tests/unit" if key == "logic" else "tests/integration"
        for path in find_test_fallback(root, subdir, slug):
            info = path_info(path, root)
            if info["path"] not in seen:
                test_files.append(info)
                seen.add(info["path"])
    playtests = playtest_records(root, slug, story_rel) if key == "integration" else []

    required = ""
    found = ""
    if not key:
        required = "none declared (Story Type missing)"
        found = "NO \u2014 ADVISORY (Story Type not declared)"
        add("MISSING", "type", "Story Type not declared. Add `Type:` to the story header.", "ADVISORY")
    elif waived(key, qa_level):
        required = f"waived at qa.level {qa_level} ({TYPE_LABELS[key]})"
        found = "YES \u2014 waived at qa.level minimal"
    elif key == "logic":
        required = f"Logic unit test under tests/unit/ (qa.level {qa_level}, gate {gate})"
        existing = [info for info in test_files if info["exists"]]
        if existing:
            found = "YES \u2014 " + ", ".join(
                f"{info['path']} ({human_size(info['size'])}, {info['mtime']})" for info in existing
            )
        else:
            wanted = declared_tests[0] if declared_tests else "tests/unit/[system]/[story-slug]_test.[ext]"
            add("MISSING", "test", f"Logic unit test: no test file at {wanted} (or under tests/unit/)", gate)
            found = f"NO \u2014 {gate}"
    elif key == "integration":
        required = f"Integration test or playtest record (qa.level {qa_level}, gate {gate})"
        existing = [info for info in test_files if info["exists"]]
        if existing:
            found = "YES \u2014 " + ", ".join(
                f"{info['path']} ({human_size(info['size'])}, {info['mtime']})" for info in existing
            )
        elif playtests:
            found = "YES \u2014 " + ", ".join(playtests)
        else:
            add(
                "MISSING",
                "test",
                "Integration test: no test file under tests/integration/ and no playtest record "
                "naming this story in production/qa/playtests/",
                gate,
            )
            found = f"NO \u2014 {gate}"
    elif key == "ui":
        required = f"Retained screenshot of each screen touched (never waived, gate {gate})"
        if images:
            found = "YES \u2014 " + ", ".join(f"{info['path']} ({info['mtime']})" for info in images)
        else:
            add("MISSING", "screenshot", f"UI screenshot: no retained image in production/qa/evidence/{slug}/", gate)
            found = f"NO \u2014 {gate}"
    elif key == "visual":
        required = f"Retained screenshot + signed-off evidence doc (never waived, gate {gate})"
        parts: list[str] = []
        complete = True
        if images:
            parts.append("image(s): " + ", ".join(info["path"] for info in images))
        else:
            complete = False
            add(
                "MISSING",
                "screenshot",
                f"Visual/Feel screenshot: no retained image in production/qa/evidence/{slug}/",
                gate,
            )
        pending = [row for row in signoff["rows"] if not row["approved"]]
        if not signoff["exists"]:
            complete = False
            add(
                "MISSING",
                "signoff",
                f"Visual/Feel sign-off: no {slug}-evidence.md in production/qa/evidence/",
                gate,
            )
        elif not signoff["rows"]:
            complete = False
            add("MISSING", "signoff", f"Visual/Feel sign-off: {slug}-evidence.md has no sign-off row", gate)
        elif pending:
            complete = False
            add(
                "MISSING",
                "signoff",
                "Visual/Feel sign-off: not [x] Approved for "
                + ", ".join(row["role"] or "unnamed role" for row in pending),
                gate,
            )
        else:
            parts.append(f"{len(signoff['rows'])} sign-off row(s) approved")
        if complete:
            found = "YES \u2014 " + "; ".join(parts)
        else:
            found = f"NO \u2014 {gate}" + (f" ({'; '.join(parts)})" if parts else "")
    elif key == "config":
        required = f"Smoke check report production/qa/smoke-*.md (qa.level {qa_level}, gate {gate})"
        if smoke:
            found = f"YES \u2014 {smoke['path']} ({smoke['date']})"
        else:
            add("MISSING", "smoke", "Config/Data smoke report: no production/qa/smoke-*.md found. Run /smoke-check.", gate)
            found = f"NO \u2014 {gate}"

    if images and not stamp["exists"]:
        add(
            "INFO",
            "stamp",
            f"no stamp in {rel(evidence_dir, root)}/stamp.txt: whether the evidence is older than "
            "the code cannot be told by hash",
        )

    commit, commit_error = newest_commit(root, files or [])
    if files is None:
        add("INFO", "git", "no ## Files section: the evidence cannot be dated against code")
    elif commit_error:
        add("INFO", "git", commit_error)
    elif commit is not None:
        artifacts: list[tuple[str, dict]] = [("image", info) for info in images]
        if signoff["exists"]:
            artifacts.append(("sign-off", path_info(signoff_path, root)))
        if smoke:
            artifacts.append(("smoke", smoke))
        for label, artifact in artifacts:
            if artifact.get("mtime_epoch", 0) < commit["epoch"]:
                add(
                    "STALE",
                    label,
                    f"{artifact['path']} ({artifact['mtime']}) is older than the newest commit "
                    f"touching ## Files ({stamp_time(commit['epoch'])}, {commit['hash']})",
                )

    same_seed_block = "N/A (no grow evidence)"
    if grows:
        where = ", ".join(grow["folder"] for grow in grows)
        if not same_seed:
            same_seed_block = "NOT ASSESSED \u2014 not played after this story"
            add(
                "NOT ASSESSED",
                "same-seed",
                f"grow evidence exists ({where}) but no Same-seed run line was found: "
                "/dev-story [path] plays the run",
            )
        else:
            same_seed_block = re.sub(r"\s+", " ", same_seed).strip()
            upper = same_seed_block.upper()
            if upper.startswith("CHANGED, NOT ACCEPTED"):
                add(
                    "BLOCKING",
                    "same-seed",
                    f"same-seed run changed and was not accepted ({where}): fix it, then "
                    "/dev-story [path] plays the run again",
                )
            elif upper.startswith("NOT ASSESSED"):
                add("ADVISORY", "same-seed", f"same-seed run not assessed: {same_seed_block}")
            else:
                add("INFO", "same-seed", f"same-seed run: {same_seed_block} ({where})")

    blocking = sum(
        1
        for row in rows
        if (row["kind"] == "MISSING" and row["gate"] == "BLOCKING") or row["kind"] == "BLOCKING"
    )
    counts = {
        "missing": sum(1 for row in rows if row["kind"] == "MISSING"),
        "stale": sum(1 for row in rows if row["kind"] == "STALE"),
        "blocking": blocking,
        "advisory": sum(
            1
            for row in rows
            if (row["kind"] == "MISSING" and row["gate"] == "ADVISORY") or row["kind"] == "ADVISORY"
        ),
        "not_assessed": sum(1 for row in rows if row["kind"] == "NOT ASSESSED"),
        "info": sum(1 for row in rows if row["kind"] == "INFO"),
    }
    block = {"required": required, "found": found, "same_seed": same_seed_block}
    data = {
        "story": story_rel,
        "root": str(root),
        "slug": slug,
        "type": story_type,
        "type_key": key,
        "qa_level": {"value": qa_level, "source": qa_source},
        "gate": {"level": gate, "source": gate_source},
        "block": block,
        "test_files": test_files,
        "playtests": playtests,
        "images": images,
        "stamp": stamp,
        "signoff": signoff,
        "smoke": smoke,
        "grow": grows,
        "same_seed": {"line": same_seed, "source": same_seed_source},
        "commit": commit,
        "rows": rows,
        "counts": counts,
    }

    if args.out is not None:
        try:
            out.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) if args.json else render_text(block, rows),
                encoding="utf-8",
            )
        except OSError as error:
            print(f"story-evidence: cannot write {out}: {error}", file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_text(block, rows))
        if out is not None:
            print(f"\nWrote {out}")

    return 1 if args.strict and blocking else 0


if __name__ == "__main__":
    sys.exit(main())
