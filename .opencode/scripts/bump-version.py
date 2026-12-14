#!/usr/bin/env python3
"""Bump the framework version in every file that carries it.

One command replaces the hand edit that used to miss a file (the 1.8.0 release
shipped with update-check.sh still on 1.7.0):

    python3 .opencode/scripts/bump-version.py 1.8.2 [--date YYYY-MM-DD] [--dry-run]

Updated in one pass:
  - project.yaml                 framework.version and framework.last_upgraded
  - README.md                    "Current release: **vX.Y.Z** (YYYY-MM-DD)"
  - .claude/hooks/update-check.sh UPDATE_CHECK_VERSION="X.Y.Z"
  - CHANGELOG.md                 inserts "## [X.Y.Z] - YYYY-MM-DD" right after
                                 "## [Unreleased]" (skipped if it already exists)

It never runs git. Review the diff, then commit, tag and push yourself; the
script prints the next steps. Every pattern must match exactly once, so a file
that changed shape fails loudly instead of being half-updated.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def replace_once(text: str, pattern: str, replacement: str, what: str) -> str:
    new, count = re.subn(pattern, replacement, text, flags=re.M)
    if count != 1:
        raise SystemExit(f"bump-version: expected exactly one {what}, found {count}")
    return new


def as_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def bump(root: Path, version: str, date: str, dry_run: bool) -> list[str]:
    project = root / "project.yaml"
    readme = root / "README.md"
    update_check = root / ".claude/hooks/update-check.sh"
    changelog = root / "CHANGELOG.md"
    for path in (project, readme, update_check, changelog):
        if not path.is_file():
            raise SystemExit(f"bump-version: {path} not found")

    project_text = project.read_text(encoding="utf-8")
    match = re.search(r"^  version: (\d+\.\d+\.\d+)$", project_text, flags=re.M)
    if not match:
        raise SystemExit("bump-version: no framework version in project.yaml")
    current = match.group(1)
    if as_tuple(version) <= as_tuple(current):
        raise SystemExit(
            f"bump-version: {version} is not newer than the current {current}"
        )

    changes = []

    new = replace_once(
        project_text,
        r"^  version: \d+\.\d+\.\d+$",
        f"  version: {version}",
        "framework version in project.yaml",
    )
    new = replace_once(
        new,
        r"^  last_upgraded: \d{4}-\d{2}-\d{2}$",
        f"  last_upgraded: {date}",
        "last_upgraded in project.yaml",
    )
    changes.append((project, new))

    readme_text = readme.read_text(encoding="utf-8")
    new = replace_once(
        readme_text,
        r"Current release: \*\*v\d+\.\d+\.\d+\*\* \(\d{4}-\d{2}-\d{2}\)",
        f"Current release: **v{version}** ({date})",
        "current release line in README.md",
    )
    changes.append((readme, new))

    update_text = update_check.read_text(encoding="utf-8")
    new = replace_once(
        update_text,
        r'^UPDATE_CHECK_VERSION="\d+\.\d+\.\d+"$',
        f'UPDATE_CHECK_VERSION="{version}"',
        "UPDATE_CHECK_VERSION in update-check.sh",
    )
    changes.append((update_check, new))

    changelog_text = changelog.read_text(encoding="utf-8")
    if f"## [{version}]" in changelog_text:
        print(f"changelog: ## [{version}] already present, not inserted")
    else:
        new = replace_once(
            changelog_text,
            r"^## \[Unreleased\]$",
            f"## [Unreleased]\n\n## [{version}] \u2014 {date}",
            "## [Unreleased] heading in CHANGELOG.md",
        )
        changes.append((changelog, new))

    for path, text in changes:
        rel = path.relative_to(root)
        if dry_run:
            print(f"dry-run: would update {rel}")
        else:
            path.write_text(text, encoding="utf-8")
            print(f"updated {rel}")
    return [str(path.relative_to(root)) for path, _ in changes]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="new version, x.y.z (must be newer than the current one)")
    parser.add_argument(
        "--date",
        default=dt.date.today().isoformat(),
        help="release date, YYYY-MM-DD (default: today)",
    )
    parser.add_argument(
        "--root", default=str(ROOT), help="repository root (default: this repo)"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show what would change without writing"
    )
    args = parser.parse_args(argv)

    if not SEMVER.match(args.version):
        raise SystemExit(f"bump-version: not an x.y.z version: {args.version}")
    try:
        dt.date.fromisoformat(args.date)
    except ValueError:
        raise SystemExit(f"bump-version: not a YYYY-MM-DD date: {args.date}") from None

    bump(Path(args.root).resolve(), args.version, args.date, args.dry_run)
    print()
    print("Next steps:")
    print(f"  git add -A && git commit -m \"release {args.version}\"")
    print(f"  git tag v{args.version}")
    print("  git push origin main --tags")
    print(f"  then create the GitHub release from the ## [{args.version}] CHANGELOG section")
    return 0


if __name__ == "__main__":
    sys.exit(main())
