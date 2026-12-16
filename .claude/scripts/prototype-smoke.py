#!/usr/bin/env python3
"""Deterministic smoke check for a built prototype.

/prototype builds a browser game in prototypes/<name>/ and hands it over; this
script checks the page before that handover, the same way every time. It never
judges whether the game is fun, only whether the page is whole and boots.

Checks:
    index      index.html exists in the prototype folder.
    asset      every local src=/href= the page references exists. http(s), //,
               data:, #, mailto:, tel:, javascript: and blob: are not local.
               A path starting with / is read from the prototype folder, as a
               static server rooted there would serve it.
    script     no empty <script> tag: one with neither src nor inline code.
    stamp      bash review-receipts.sh hash <each built file>, written to
               production/qa/evidence/prototype-<slug>/stamp.txt. Written
               whenever the page's static checks pass.
    boot       page-shot.sh on the page, its screenshot at
               production/qa/evidence/prototype-<slug>/boot.png. No browser
               tool (page-shot.sh absent, or no browser found) is
               NOT ASSESSED, never a pass. A shot with uncaught errors is an
               ERROR.
    ledger     when production/prototypes/<slug>.json exists, the boot
               screenshot is recorded in it with prototype-ledger.py.

The boot check uses page-shot.sh on the local file URL, so no server is
started; --file-access is passed when the page has a module script. If a
server is ever added here, it must be stopped in a finally, on every path.

Usage:
    python3 .claude/scripts/prototype-smoke.py --dir prototypes/pixel-heist
    python3 .claude/scripts/prototype-smoke.py --slug pixel-heist --json --strict

Exit codes: 0 done, whatever the verdict, without --strict; 1 with --strict
and an error; 1 a missing prototype folder; 2 usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

EVIDENCE_DIR = "production/qa/evidence"
LEDGER_DIR = "production/prototypes"
IGNORED_PREFIXES = (
    "http:",
    "https:",
    "//",
    "data:",
    "#",
    "mailto:",
    "tel:",
    "javascript:",
    "blob:",
)
TAG_REF = re.compile(
    r"""(?:src|href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""", re.IGNORECASE
)
SCRIPT_TAG = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
MODULE_SCRIPT = re.compile(r"""type\s*=\s*["']?module""", re.IGNORECASE)


def slug(name: str) -> str:
    """Kebab-case id, the same one prototype-ledger.py uses in its file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("prototype-smoke: the prototype slug has no usable characters")
    return value


def display(root: Path, path: Path) -> str:
    """Project-relative path for output, absolute only when outside the root."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def find_script(root: Path, name: str) -> Path | None:
    """The project's copy first, then the global OpenCode install's."""
    local = root / ".claude/scripts" / name
    if local.is_file():
        return local
    config = Path(os.environ.get("OPENCODE_CONFIG_DIR") or Path.home() / ".config/opencode")
    global_copy = config / ".claude/scripts" / name
    return global_copy if global_copy.is_file() else None


def resolve_folder(root: Path, dir_arg: str | None, slug_arg: str | None) -> tuple[Path, str]:
    if dir_arg is not None:
        folder = Path(dir_arg)
        if not folder.is_absolute():
            folder = root / folder
        folder = folder.resolve()
        if not folder.is_dir():
            raise SystemExit(f"prototype-smoke: no such prototype folder: {dir_arg}")
        return folder, slug(folder.name)
    name = slug(slug_arg or "")
    folder = (root / "prototypes" / name).resolve()
    if not folder.is_dir():
        raise SystemExit(
            f"prototype-smoke: no prototype folder at prototypes/{name} (pass --dir)"
        )
    return folder, name


def references(html: str) -> list[str]:
    """Local paths the page loads, in document order, without repeats."""
    found: list[str] = []
    for match in TAG_REF.finditer(html):
        value = next(group for group in match.groups() if group is not None).strip()
        if not value or value.lower().startswith(IGNORED_PREFIXES):
            continue
        path = re.split(r"[?#]", value, maxsplit=1)[0]
        if not path:
            continue
        path = unquote(path)
        if path not in found:
            found.append(path)
    return found


def local_path(folder: Path, reference: str) -> Path:
    if reference.startswith("/"):
        return folder / reference.lstrip("/")
    return folder / reference


def built_files(folder: Path, index: Path, local_refs: list[str]) -> list[Path]:
    """index.html and every referenced local file that exists, without repeats."""
    files = [index.resolve()]
    for reference in local_refs:
        target = local_path(folder, reference)
        if target.is_file():
            resolved = target.resolve()
            if resolved not in files:
                files.append(resolved)
    return files


def check_page(folder: Path) -> tuple[Path | None, str, list[dict], list[str]]:
    """The static checks: index, assets, script tags."""
    checks: list[dict] = []
    index = folder / "index.html"
    if not index.is_file():
        checks.append({"id": "index", "status": "error", "message": "no index.html"})
        return None, "", checks, []
    checks.append({"id": "index", "status": "pass", "message": "index.html"})
    html = index.read_text(encoding="utf-8", errors="replace")
    local_refs = references(html)

    missing = [ref for ref in local_refs if not local_path(folder, ref).exists()]
    for reference in missing:
        checks.append({"id": "asset", "status": "error", "message": f"missing asset: {reference}"})
    if not missing:
        checks.append(
            {
                "id": "asset",
                "status": "pass",
                "message": f"{len(local_refs)} local asset(s) exist",
            }
        )

    empty = 0
    for match in SCRIPT_TAG.finditer(html):
        attrs, body = match.group(1), match.group(2)
        if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE) or body.strip():
            continue
        empty += 1
    if empty:
        checks.append(
            {"id": "script", "status": "error", "message": f"{empty} empty script tag(s)"}
        )
    else:
        checks.append({"id": "script", "status": "pass", "message": "no empty script tag"})
    return index, html, checks, local_refs


def write_stamp(root: Path, built: list[Path], stamp: Path) -> dict:
    receipts = find_script(root, "review-receipts.sh")
    if receipts is None:
        return {"id": "stamp", "status": "not_assessed", "message": "review-receipts.sh not found"}
    names = [display(root, path) for path in built]
    try:
        result = subprocess.run(
            ["bash", str(receipts), "hash", *names],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return {"id": "stamp", "status": "not_assessed", "message": "review-receipts.sh timed out"}
    if result.returncode != 0 or not result.stdout.strip():
        why = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else (
            f"review-receipts.sh exit {result.returncode}"
        )
        return {"id": "stamp", "status": "not_assessed", "message": f"no stamp: {why}"}
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(result.stdout, encoding="utf-8")
    return {"id": "stamp", "status": "pass", "message": display(root, stamp)}


def run_boot(
    root: Path, index: Path, shot: Path, needs_file_access: bool
) -> dict:
    page_shot = find_script(root, "page-shot.sh")
    if page_shot is None:
        return {"id": "boot", "status": "not_assessed", "message": "no browser tool"}
    try:
        which = subprocess.run(
            ["bash", str(page_shot), "--which"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return {"id": "boot", "status": "not_assessed", "message": "no browser tool"}
    if which.returncode != 0:
        return {"id": "boot", "status": "not_assessed", "message": "no browser tool"}

    args = [
        "bash",
        str(page_shot),
        str(index),
        str(shot),
        "--root",
        str(root),
        "--once",
    ]
    if needs_file_access:
        args.append("--file-access")
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return {"id": "boot", "status": "error", "message": "the boot check timed out"}

    rows = [line.split("\t") for line in result.stdout.splitlines() if line.strip()]
    not_assessed = next(
        (row[1] for row in rows if row[0] == "not_assessed" and len(row) > 1), ""
    )
    uncaught = next(
        (int(row[1]) for row in rows if row[0] == "uncaught" and len(row) > 1 and row[1].isdigit()),
        0,
    )
    console = [row[2] for row in rows if row[0] == "console" and len(row) > 2]
    shot_row = next((row for row in rows if row[0] == "shot"), None)

    if result.returncode == 3:
        if "no browser found" in not_assessed:
            message = "no browser tool"
        else:
            message = not_assessed or "the browser could not take a picture"
        return {"id": "boot", "status": "not_assessed", "message": message}
    if result.returncode != 0 or shot_row is None or len(shot_row) < 2 or shot_row[1] in ("", "-"):
        why = not_assessed or (console[0] if console else f"page-shot exit {result.returncode}")
        return {"id": "boot", "status": "error", "message": f"the page did not boot: {why}"}
    if not shot.is_file():
        return {
            "id": "boot",
            "status": "error",
            "message": "page-shot reported a shot that is not on disk",
        }
    if uncaught:
        detail = f": {console[0]}" if console else ""
        return {
            "id": "boot",
            "status": "error",
            "message": f"{uncaught} uncaught error(s) at boot{detail}",
        }
    return {"id": "boot", "status": "pass", "message": display(root, shot)}


def record_ledger(root: Path, name: str, shot: Path) -> dict | None:
    ledger_file = root / LEDGER_DIR / f"{name}.json"
    if not ledger_file.is_file():
        return None
    script = find_script(root, "prototype-ledger.py")
    if script is None:
        return {"id": "ledger", "status": "not_assessed", "message": "prototype-ledger.py not found"}
    try:
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "record",
                "--slug",
                name,
                "--evidence",
                display(root, shot),
                "--root",
                str(root),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return {"id": "ledger", "status": "not_assessed", "message": "prototype-ledger.py timed out"}
    if result.returncode != 0:
        why = result.stderr.strip().splitlines()[0] if result.stderr.strip() else (
            f"prototype-ledger.py exit {result.returncode}"
        )
        return {"id": "ledger", "status": "not_assessed", "message": f"evidence not recorded: {why}"}
    return {
        "id": "ledger",
        "status": "pass",
        "message": f"evidence recorded in {display(root, ledger_file)}",
    }


def smoke_verdict(checks: list[dict]) -> str:
    """FAIL on any error; NOT ASSESSED unless the page booted; else PASS."""
    if any(check["status"] == "error" for check in checks):
        return "FAIL"
    boot = next((check for check in checks if check["id"] == "boot"), None)
    if boot is None or boot["status"] != "pass":
        return "NOT ASSESSED"
    return "PASS"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic smoke check for a built prototype.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dir", help="the prototype folder, for example prototypes/pixel-heist")
    group.add_argument("--slug", help="the prototype slug: its folder is prototypes/<slug>")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on an error")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"prototype-smoke: no such project root: {args.root}")
    folder, name = resolve_folder(root, args.dir, args.slug)

    index, html, checks, local_refs = check_page(folder)
    evidence: list[str] = []
    stamp_written: str | None = None
    ledger_written: str | None = None

    if index is not None and not any(check["status"] == "error" for check in checks):
        evidence_dir = root / EVIDENCE_DIR / f"prototype-{name}"
        stamp = evidence_dir / "stamp.txt"
        stamp_check = write_stamp(root, built_files(folder, index, local_refs), stamp)
        checks.append(stamp_check)
        if stamp_check["status"] == "pass":
            stamp_written = display(root, stamp)

        shot = evidence_dir / "boot.png"
        boot_check = run_boot(root, index, shot, bool(MODULE_SCRIPT.search(html)))
        checks.append(boot_check)
        if boot_check["status"] == "pass":
            evidence.append(display(root, shot))
            ledger_check = record_ledger(root, name, shot)
            if ledger_check is not None:
                checks.append(ledger_check)
                if ledger_check["status"] == "pass":
                    ledger_written = display(root, root / LEDGER_DIR / f"{name}.json")
    else:
        checks.append(
            {
                "id": "boot",
                "status": "not_assessed",
                "message": "not run: the page has errors",
            }
        )

    verdict = smoke_verdict(checks)
    evidence_dir = display(root, root / EVIDENCE_DIR / f"prototype-{name}")
    if args.json:
        print(
            json.dumps(
                {
                    "slug": name,
                    "dir": display(root, folder),
                    "checks": checks,
                    "verdict": verdict,
                    "evidence": evidence,
                    "evidence_dir": evidence_dir,
                    "stamp": stamp_written,
                    "ledger": ledger_written,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"prototype-smoke: {name} ({display(root, folder)})")
        for check in checks:
            status = check["status"].upper().replace("_", " ")
            print(f"  {check['id']:8} {status:12} {check['message']}")
        print(f"SMOKE: {verdict}")

    if args.strict and verdict == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
