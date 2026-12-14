#!/usr/bin/env python3
"""Generate a failing test-file skeleton for a /dev-story story.

A story's Test Evidence names the test file, but the file usually does not exist
when the brief goes to the programmer. This script reads the story (Type,
Acceptance Criteria, Test Evidence path, TR id), resolves the engine and its
roots from project.yaml and .claude/engines/engines.tsv, and renders one failing
test stub per acceptance criterion, so the first run cannot pass silently. It
prints a unified diff and writes nothing unless --write is given.

Generated style per engine (the test file's suffix must agree with the engine):
    Godot (GDScript, .gd)   `extends GdUnitTestSuite`, one `func test_...()` per
                           AC, body `assert(false, "TODO: ...")` between
                           Arrange/Act/Assert sections
    Unity (C#, .cs)        NUnit `[Test]` methods in a `[System]Tests` class,
                           body `Assert.Fail("TODO: ...")`
    Unreal (C++, .cpp)     one IMPLEMENT_SIMPLE_AUTOMATION_TEST per AC with a
                           unique `F...Test` class and test name
                           `<Project>.<System>.<Scenario>`, body AddError +
                           `return false`
    Web (TS, .ts/.tsx/.js)  Vitest `.test.ts` (`it(...)`) or Playwright
                           `.spec.ts` (`test(...)`), body `expect(false).toBe(true)`

The engine's naming line is read from .claude/rules/test-standards.md when that
file is under --root; its file pattern only produces a warning when the Test
Evidence basename does not match it. With no engine in project.yaml the engine
is inferred from the test file suffix, and a suffix/engine mismatch is an error
rather than a guess.

Feel criteria (timing, weight, "feels ...") get the same stub plus a marked
section at the end of the file: only the feel half of a Visual/Feel criterion is
DEFERRED to /team-qa, and the marker keeps that decision visible.

Usage:
    python3 .claude/scripts/dev-story-scaffold.py --story production/epics/core/story-001.md
    python3 .claude/scripts/dev-story-scaffold.py --story PATH --json
    python3 .claude/scripts/dev-story-scaffold.py --story PATH --write
    python3 .claude/scripts/dev-story-scaffold.py --story PATH --write --force

Exit codes: 0 a diff (or a written file), 1 a story, engine, Test Evidence or
write refusal error.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

TEST_SUFFIXES = {".gd", ".cs", ".ts", ".tsx", ".js", ".mjs", ".cpp", ".h"}
SUFFIX_ENGINE = {
    ".gd": "Godot",
    ".cs": "Unity",
    ".ts": "Web",
    ".tsx": "Web",
    ".js": "Web",
    ".mjs": "Web",
    ".cpp": "Unreal",
    ".h": "Unreal",
}
DEFAULT_NAMING = {
    "Godot": {"files": ["[system]_[feature]_test.gd"], "test": "test_[scenario]_[expected]"},
    "Unity": {"files": ["[System]Tests.cs"], "test": "[Scenario]_[Expected]"},
    "Unreal": {"files": ["F[System][Scenario]Test"], "test": "<Project>.[System].[Scenario]"},
    "Web": {"files": ["[module].test.ts", "[system].spec.ts"], "test": "[scenario] [expected]"},
}
HEADING = re.compile(r"^(#+)\s+(.*)$")
CHECKBOX = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s*(.*)$")
FIELD = re.compile(
    r"\*{0,2}(Type|Status|Layer)\*{0,2}:\s*([A-Za-z][A-Za-z/ -]*)", re.IGNORECASE
)
PATH_TOKEN = re.compile(r"[\w./<>-]+\.(?:gd|cs|ts|tsx|js|mjs|cpp|h)\b")
TR = re.compile(r"\bTR-[A-Za-z0-9][A-Za-z0-9_-]*-\d+\b")
FEEL = re.compile(
    r"\b(feel|feels|feeling|timing|weight|smooth|snappy|responsive|juicy|juice"
    r"|impact|polish|satisfying)\b",
    re.IGNORECASE,
)


def normalize(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def display_path(path: Path, root: Path) -> str:
    try:
        return norm_path(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return norm_path(path)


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
        row = dict(zip(header, line.split("\t"), strict=False))
        name = row.get("engine", "").strip().lower()
        wanted = engine.strip().lower()
        if name == wanted or (name == "unreal" and wanted.startswith("unreal")):
            return row
    return {}


def canonical_engine(name: str) -> str:
    value = (name or "").strip().lower()
    if not value:
        return ""
    for known in ("Godot", "Unity", "Unreal", "Web"):
        if value.startswith(known.lower()):
            return known
    return name.strip()


def resolve_roots(root: Path) -> dict[str, str]:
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
        return True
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
        match = FIELD.search(line)
        if match and match.group(1).lower() == name.lower():
            return normalize(match.group(2))
    return ""


def evidence_paths(text: str) -> list[str]:
    """Concrete test paths in Test Evidence; template brackets are skipped."""
    paths: list[str] = []

    def add(token: str) -> None:
        token = norm_path(token)
        if not token or any(char in token for char in "[]<>"):
            return
        if Path(token).suffix.lower() in TEST_SUFFIXES and token not in paths:
            paths.append(token)

    for span in re.findall(r"`([^`]+)`", text):
        if " " not in span:
            add(span)
    if paths:
        return paths
    for token in PATH_TOKEN.findall(text):
        add(token)
    return paths


def parse_story(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    criteria: list[str] = []
    for line in section(lines, "Acceptance Criteria") or []:
        match = CHECKBOX.match(line)
        if match and match.group(1).strip():
            criteria.append(normalize(match.group(1)))
    evidence = "\n".join(section(lines, "Test Evidence") or [])
    title = ""
    for line in lines:
        match = re.match(r"^#\s+(.*)$", line)
        if match:
            title = match.group(1).strip()
            break
    return {
        "path": norm_path(path),
        "title": title,
        "type": header_field(lines, "Type"),
        "criteria": criteria,
        "test_paths": evidence_paths(evidence),
        "trs": list(dict.fromkeys(TR.findall(text))),
    }


def naming_for(root: Path, engine: str) -> dict:
    fallback = dict(DEFAULT_NAMING[engine])
    result = {"files": list(fallback["files"]), "test": fallback["test"]}
    result["source"] = "defaults"
    rules = root / ".claude/rules/test-standards.md"
    if not rules.is_file():
        return result
    tokens: list[str] = []
    for line in rules.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^\s*-\s+\*\*([A-Za-z/ ]+)", line)
        if not match or not match.group(1).strip().lower().startswith(engine.lower()):
            continue
        tokens = re.findall(r"`([^`]+)`", line)
        break
    if not tokens:
        return result
    if engine == "Godot":
        files = [token for token in tokens if token.endswith(".gd")] or result["files"]
        test = next((token for token in tokens if token.startswith("test_")), result["test"])
    elif engine == "Unity":
        class_token = next((token for token in tokens if "Test" in token), "")
        files = [class_token if class_token.endswith(".cs") else class_token + ".cs"]
        files = files if class_token else result["files"]
        test = next((token for token in tokens if token != class_token), result["test"])
    elif engine == "Unreal":
        files = [next((token for token in tokens if token.startswith("F")), result["files"][0])]
        test = next((token for token in tokens if token.startswith("<")), result["test"])
    else:
        files = [
            token for token in tokens if token.endswith((".ts", ".tsx", ".js", ".mjs"))
        ] or result["files"]
        test = next(
            (token for token in tokens if token.startswith(("[scenario", "'[scenario"))),
            result["test"],
        )
    return {"files": files, "test": test, "source": ".claude/rules/test-standards.md"}


def naming_display(naming: dict) -> str:
    return f"{' or '.join(naming['files'])} · {naming['test']}"


def naming_warning(test_path: str, naming: dict) -> str:
    tails: list[str] = []
    for pattern in naming["files"]:
        if "]" not in pattern or "." not in pattern:
            continue
        tail = pattern[pattern.rfind("]") + 1:]
        if "." in tail and tail not in tails:
            tails.append(tail)
    name = Path(test_path).name
    if tails and not any(name.endswith(tail) for tail in tails):
        return (
            f"test file name {name} does not match the naming tail "
            f"{' or '.join(tails)} ({naming['source']})"
        )
    return ""


def words(text: str) -> list[str]:
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>\[\]()]", " ", text)
    return re.findall(r"[A-Za-z0-9]+", text)


def snake(text: str, limit: int = 60) -> str:
    value = "_".join(word.lower() for word in words(text))[:limit].rstrip("_")
    return value or "criterion"


def pascal(text: str, limit: int = 60) -> str:
    value = "".join(word[:1].upper() + word[1:] for word in words(text))[:limit]
    return value or "Criterion"


def plain(text: str, limit: int = 90) -> str:
    value = normalize(re.sub(r"[`*_#>]", "", text))[:limit].rstrip()
    return (value or "criterion").replace("'", "\\'")


def godot_name(text: str, index: int) -> str:
    return "test_" + snake(text)


def csharp_name(text: str, index: int) -> str:
    name = pascal(text)
    return name if name[:1].isalpha() else "Ac" + name


def unreal_name(text: str, index: int) -> str:
    return pascal(text, 40)


def web_name(text: str, index: int) -> str:
    return plain(text)


NAMERS = {
    "Godot": godot_name,
    "Unity": csharp_name,
    "Unreal": unreal_name,
    "Web": web_name,
}


def unique_rows(criteria: list[str], engine: str) -> list[tuple[int, str, str]]:
    namer = NAMERS[engine]
    used: set[str] = set()
    rows: list[tuple[int, str, str]] = []
    for index, text in enumerate(criteria, 1):
        base = namer(text, index)
        name = base
        suffix = 2
        while name in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add(name)
        rows.append((index, text, name))
    return rows


def comment_header(mark: str, story: dict, engine: str, naming: dict, test_path: str) -> list[str]:
    tr = story["trs"][0] if story["trs"] else ""
    return [
        f"{mark} Test scaffold for {story['path']}",
        f"{mark} TR: {tr or 'none in the story'}",
        f"{mark} Engine: {engine} · test file: {test_path}",
        f"{mark} Naming: {naming_display(naming)}",
        f"{mark} Every stub below fails until its TODO becomes a real test; the",
        f"{mark} programmer writes the real Arrange/Act/Assert after this scaffold.",
        "",
    ]


def deferred(mark: str, story: dict) -> list[str]:
    feel = [
        (index, text)
        for index, text in enumerate(story["criteria"], 1)
        if FEEL.search(text)
    ]
    if story["type"].lower() != "visual/feel" and not feel:
        return []
    lines = ["", f"{mark} --- Deferred feel criteria (verified by /team-qa playtest, not here) ---"]
    if feel:
        lines += [f"{mark} AC-{index}: {text}" for index, text in feel]
    else:
        lines.append(f"{mark} none detected: every criterion got a stub; move the feel half here")
    return lines


def render_godot(
    story: dict, naming: dict, test_path: str, rows: list[tuple[int, str, str]]
) -> str:
    lines = comment_header("#", story, "Godot", naming, test_path)
    lines += ["extends GdUnitTestSuite", ""]
    for index, text, name in rows:
        lines += [
            f"# AC-{index}: {text}",
            f"func {name}() -> void:",
            "    # Arrange",
            "",
            "    # Act",
            "",
            "    # Assert",
            f'    assert(false, "TODO: AC-{index} not implemented")',
            "",
        ]
    lines += deferred("#", story)
    return "\n".join(lines).rstrip("\n") + "\n"


def csharp_class(test_path: str) -> str:
    stem = re.sub(r"[_-]?tests?$", "", Path(test_path).stem, flags=re.IGNORECASE)
    name = pascal(stem) or "Story"
    return name if name.endswith("Tests") else name + "Tests"


def render_unity(
    story: dict, naming: dict, test_path: str, rows: list[tuple[int, str, str]]
) -> str:
    lines = comment_header("//", story, "Unity", naming, test_path)
    lines += ["using NUnit.Framework;", "", f"public class {csharp_class(test_path)}", "{"]
    for index, text, name in rows:
        lines += [
            f"    // AC-{index}: {text}",
            "    [Test]",
            f"    public void {name}()",
            "    {",
            "        // Arrange",
            "",
            "        // Act",
            "",
            "        // Assert",
            f'        Assert.Fail("TODO: AC-{index} not implemented");',
            "    }",
            "",
        ]
    lines += ["}"]
    lines += deferred("//", story)
    return "\n".join(lines).rstrip("\n") + "\n"


def render_web(
    story: dict, naming: dict, test_path: str, rows: list[tuple[int, str, str]]
) -> str:
    lines = comment_header("//", story, "Web", naming, test_path)
    name = Path(test_path).name
    playwright = name.endswith((".spec.ts", ".spec.tsx", ".spec.js"))
    stem = Path(test_path).stem
    if playwright:
        lines += ["import { expect, test } from '@playwright/test';", "", f"test.describe('{stem}', () => {{"]
        for index, text, test_name in rows:
            lines += [
                f"  // AC-{index}: {text}",
                f"  test('{test_name}', async ({{ page }}) => {{",
                "    // Arrange",
                "    await page.goto('/');",
                "",
                "    // Act",
                "",
                "    // Assert",
                f"    expect(false).toBe(true); // TODO: AC-{index} not implemented",
                "  });",
                "",
            ]
        lines += ["});"]
    else:
        lines += ["import { describe, expect, it } from 'vitest';", "", f"describe('{stem}', () => {{"]
        for index, text, test_name in rows:
            lines += [
                f"  // AC-{index}: {text}",
                f"  it('{test_name}', () => {{",
                "    // Arrange",
                "",
                "    // Act",
                "",
                "    // Assert",
                f"    expect(false).toBe(true); // TODO: AC-{index} not implemented",
                "  });",
                "",
            ]
        lines += ["});"]
    lines += deferred("//", story)
    return "\n".join(lines).rstrip("\n") + "\n"


def unreal_project(root: Path) -> str:
    uprojects = sorted(root.glob("*.uproject"))
    if len(uprojects) == 1:
        return pascal(uprojects[0].stem) or "Project"
    return "Project"


def unreal_system(story: dict) -> str:
    tr = story["trs"][0] if story["trs"] else ""
    parts = tr.split("-")
    if len(parts) >= 3:
        return pascal(parts[1]) or "Story"
    stem = re.sub(r"^story-\d+-?", "", Path(story["path"]).stem, flags=re.IGNORECASE)
    return pascal(stem) or "Story"


def render_unreal(
    story: dict,
    naming: dict,
    test_path: str,
    rows: list[tuple[int, str, str]],
    root: Path,
) -> str:
    lines = comment_header("//", story, "Unreal", naming, test_path)
    lines += ['#include "Misc/AutomationTest.h"', "", "#if WITH_DEV_AUTOMATION_TESTS", ""]
    project = unreal_project(root)
    system = unreal_system(story)
    for index, text, scenario in rows:
        test_class = f"F{system}{scenario}Test"
        test_name = f"{project}.{system}.{scenario}"
        lines += [
            f"// AC-{index}: {text}",
            f'IMPLEMENT_SIMPLE_AUTOMATION_TEST({test_class}, "{test_name}",',
            "    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)",
            "",
            f"bool {test_class}::RunTest(const FString& Parameters)",
            "{",
            "    // Arrange",
            "",
            "    // Act",
            "",
            "    // Assert",
            f'    AddError(TEXT("TODO: AC-{index} not implemented"));',
            "    return false;",
            "}",
            "",
        ]
    lines += ["#endif"]
    lines += deferred("//", story)
    return "\n".join(lines).rstrip("\n") + "\n"


def render(story: dict, engine: str, naming: dict, test_path: str, root: Path) -> str:
    rows = unique_rows(story["criteria"], engine)
    if engine == "Godot":
        return render_godot(story, naming, test_path, rows)
    if engine == "Unity":
        return render_unity(story, naming, test_path, rows)
    if engine == "Unreal":
        return render_unreal(story, naming, test_path, rows, root)
    return render_web(story, naming, test_path, rows)


def unified(path: str, old: str | None, new: str) -> str:
    old_lines = old.splitlines(keepends=True) if old is not None else []
    new_lines = new.splitlines(keepends=True)
    fromfile = path if old is not None else "/dev/null"
    return "".join(difflib.unified_diff(old_lines, new_lines, fromfile=fromfile, tofile=path))


def fail(message: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"error": message}, indent=2))
    print(f"dev-story-scaffold: {message}", file=sys.stderr)
    raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a failing test-file scaffold for a /dev-story story."
    )
    parser.add_argument("--story", required=True, help="story file")
    parser.add_argument("--root", default=".", help="project root (default: current directory)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", action="store_true", help="write the test file under the test root")
    parser.add_argument(
        "--force", action="store_true", help="overwrite an existing test file with --write"
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    story_path = Path(args.story)
    if not story_path.is_file():
        fail(f"story not found: {args.story}", args.json)
    story = parse_story(story_path)
    story_display = display_path(story_path, root)
    story["path"] = story_display
    if not story["test_paths"]:
        fail(
            "no Test Evidence path: the story names no test file to scaffold "
            "(a Visual/Feel or UI story may only name a screenshot)",
            args.json,
        )
    test_path = story["test_paths"][0]
    if Path(test_path).is_absolute() or ".." in Path(test_path).parts:
        fail(f"Test Evidence path must be project-relative without ..: {test_path}", args.json)
    suffix = Path(test_path).suffix.lower()
    if suffix not in TEST_SUFFIXES:
        fail(f"unsupported test file extension: {suffix or '(none)'} ({test_path})", args.json)

    roots = resolve_roots(root)
    engine = canonical_engine(roots["engine"])
    inferred = SUFFIX_ENGINE[suffix]
    warnings: list[str] = []
    if not engine:
        engine = inferred
        warnings.append(
            f"no engine.name in project.yaml: inferred {engine} from the {suffix} test file"
        )
    elif engine not in DEFAULT_NAMING:
        fail(f"unsupported engine: {engine}", args.json)
    elif engine != inferred:
        fail(
            f"engine {engine} does not match the {suffix} test file (that is a {inferred} "
            f"test; only Godot GDScript, Unity C#, Unreal C++ and Web TS are scaffolded)",
            args.json,
        )

    naming = naming_for(root, engine)
    warning = naming_warning(test_path, naming)
    if warning:
        warnings.append(warning)

    content = render(story, engine, naming, test_path, root)
    target = root / test_path
    old = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else None
    diff = unified(test_path, old, content)
    error = ""
    written = False
    if args.write:
        if not roots["test_root"]:
            error = f"test root unresolved for engine {engine}: cannot write {test_path}"
        elif not under(test_path, roots["test_root"]):
            error = f"{test_path} is outside the test root {roots['test_root']}"
        elif old is not None and not args.force:
            error = f"{test_path} already exists: pass --force to overwrite it"
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written = True

    rows = unique_rows(story["criteria"], engine)
    if args.json:
        print(
            json.dumps(
                {
                    "story": story_display,
                    "type": story["type"],
                    "tr": story["trs"][0] if story["trs"] else "",
                    "engine": engine,
                    "test_root": roots["test_root"],
                    "test_path": test_path,
                    "exists": old is not None,
                    "written": written,
                    "forced": bool(args.force and written and old is not None),
                    "error": error,
                    "warnings": warnings,
                    "criteria": [
                        {"id": f"AC-{index}", "text": text, "test": name}
                        for index, text, name in rows
                    ],
                    "diff": diff,
                },
                indent=2,
            )
        )
    else:
        print(
            f"dev-story-scaffold: {story_display} · {story['type'] or '?'} · "
            f"{engine} · {test_path}"
        )
        for item in warnings:
            print(f"WARNING {item}")
        print(("new file: " if old is None else "diff: ") + test_path)
        print(diff, end="")
        if not diff:
            print("(no changes)")
        if error:
            print(f"dev-story-scaffold: {error}", file=sys.stderr)
        elif written:
            print(f"Wrote {test_path}")
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
