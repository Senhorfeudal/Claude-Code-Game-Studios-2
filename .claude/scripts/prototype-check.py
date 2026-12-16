#!/usr/bin/env python3
"""Validate a prototype's closing report before it is presented.

/prototype ends on a card or a closing summary, and the card is the record when
there is no report. A closing that claims more than it shows is worse than one
that says less: a PROCEED with no screenshot, a verdict with no reason, a
question left pending, a file named that is not on disk. This checker reads the
report (or stdin) and rows what does not hold, with line numbers, so the skill
fixes it before the card goes out.

Report contract, matched case-insensitively (a heading or a `Key:` line):
    Pitch, Goal & fail state, Features, Build order
        the brief's parts, unless the report says it is a throwaway engine
        prototype (a line naming both "throwaway" and "prototype").
    Q: <question> and A: <answer>  (also Question:/Answer:, or question → answer)
        every question asked is answered: no [pending], no empty answer.
    Verdict: PROCEED|PIVOT|KILL - <reason>  (also Recommendation:)
        the reason is on the line or in a `Reason:` line after it.
        PIVOT's reason names what changes; KILL's names why.
    a path with a directory part, such as prototypes/<name>/index.html
        every path named exists (globs and placeholders are not paths).
    PROCEED, or a line claiming the prototype is playable/PASS/works
        needs a screenshot and stamp.txt under
        production/qa/evidence/prototype-<slug>/ (--slug is required then);
        otherwise it is an unverified claim.

With --slug the ledger production/prototypes/<slug>.json must exist, agree
with the report's verdict, and have an answer for every question in it.

Usage:
    python3 .claude/scripts/prototype-check.py --report /tmp/opencode/prototype-pixel-heist.md --slug pixel-heist --strict
    cat card.md | python3 .claude/scripts/prototype-check.py --report - --root .

Rows are ERROR or INFO. --strict exits 1 on an ERROR.

Exit codes: 0 done (errors without --strict), 1 with --strict and errors, 2
usage error (argparse).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = ("PROCEED", "PIVOT", "KILL")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
GENERIC_REASONS = {
    "",
    "kill",
    "killed",
    "drop it",
    "no",
    "none",
    "n/a",
    "tbd",
    "?",
    "...",
    "not fun",
}
KNOWN_SUFFIXES = {
    "html", "htm", "js", "mjs", "cjs", "css", "json", "jsonc", "json5", "md",
    "yaml", "yml", "py", "sh", "ts", "tsx", "gd", "cs", "cpp", "h", "lua",
    "png", "jpg", "jpeg", "webp", "gif", "tsv", "txt", "log", "csv", "wasm",
    "ogg", "mp3", "wav", "toml", "ini", "xml", "svg",
}
BRIEF_PARTS = (
    ("Pitch", (r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?pitch\b",)),
    ("Goal & fail state", (r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?goal\b", r"(?i)\bfail(?:ure)?\b")),
    ("Features", (r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?features\b",)),
    ("Build order", (r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?build order\b",)),
)
QUESTION = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:q|question)(?:\*\*)?\s*[:：]\s*(.*)$", re.I)
ANSWER = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:a|answer)(?:\*\*)?\s*[:：]\s*(.*)$", re.I)
VERDICT_LINE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:verdict|recommendation)(?:\*\*)?\s*:\s*(.*)$", re.I
)
VERDICT_WORD = re.compile(r"\b(PROCEED|PIVOT|KILL|NOT ASSESSED)\b")
REASON_LINE = re.compile(r"^\s*(?:\*\*)?reason(?:\*\*)?\s*:\s*(.*)$", re.I)
PIVOT_MARKERS = re.compile(
    r"\b(change|changes|changed|instead|try|next|keep|direction)\b|→|->", re.I
)
CLAIM = re.compile(r"\b(playable|pass|passed|works|working)\b", re.I)
PATH_TOKEN = re.compile(r"[A-Za-z0-9_@+~./-]*[A-Za-z0-9_@+-]\.[A-Za-z0-9]{1,8}")
PLACEHOLDER_ANSWER = re.compile(r"\[?\s*(?:pending|\?|tbd|todo|none)\s*\]?", re.I)


def finding(level: str, check: str, message: str, line: int | None = None) -> dict:
    return {"level": level, "check": check, "message": message, "line": line}


def slug(name: str) -> str:
    """Kebab-case id, the same one prototype-ledger.py uses in its file name."""
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not value:
        raise SystemExit("prototype-check: the prototype slug has no usable characters")
    return value


def line_of(text: str, needle: str) -> int | None:
    """The 1-based line holding a needle, for line-numbered rows."""
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return None


def check_brief(lines: list[str]) -> list[dict]:
    findings: list[dict] = []
    throwaway = next(
        (
            number
            for number, line in enumerate(lines, 1)
            if "throwaway" in line.lower() and "prototype" in line.lower()
        ),
        None,
    )
    if throwaway is not None:
        findings.append(
            finding("info", "brief", "throwaway prototype: the brief parts are not required", throwaway)
        )
        return findings
    text = "\n".join(lines)
    for part, patterns in BRIEF_PARTS:
        missing = [pattern for pattern in patterns if not re.search(pattern, text)]
        if missing:
            findings.append(
                finding("error", "brief", f"no {part} part (a heading or a '{part.split(' ')[0]}:' line)")
            )
    return findings


def check_questions(lines: list[str]) -> list[dict]:
    findings: list[dict] = []
    for number, line in enumerate(lines, 1):
        if "[pending]" in line.lower():
            findings.append(finding("error", "question", "a question is still [pending]", number))
        match = QUESTION.match(line)
        if not match:
            continue
        question = match.group(1).strip()
        if not question:
            findings.append(finding("error", "question", "a question line has no question", number))
            continue
        answer = ""
        parts = re.split(r"→|->", question, maxsplit=1)
        if len(parts) == 2:
            question, answer = parts[0].strip(), parts[1].strip()
        if not answer:
            for following in lines[number:]:
                if not following.strip():
                    continue
                answer_match = ANSWER.match(following)
                if answer_match:
                    answer = answer_match.group(1).strip()
                break
        if not answer or PLACEHOLDER_ANSWER.fullmatch(answer):
            findings.append(
                finding("error", "question", f"unanswered question: {question}", number)
            )
    return findings


def check_verdict(lines: list[str]) -> tuple[list[dict], str, int | None]:
    line_number = None
    value = ""
    for number, line in enumerate(lines, 1):
        match = VERDICT_LINE.match(line)
        if match:
            line_number, value = number, match.group(1).strip()
            break
    if line_number is None:
        return [finding("error", "verdict", "no 'Verdict: PROCEED|PIVOT|KILL' line")], "", None
    if value.startswith("["):
        return [finding("error", "verdict", "the verdict is still a placeholder", line_number)], "", line_number
    word = VERDICT_WORD.search(value)
    if not word:
        return (
            [finding("error", "verdict", "the verdict names no PROCEED, PIVOT or KILL", line_number)],
            "",
            line_number,
        )
    verdict = word.group(1)
    if verdict == "NOT ASSESSED":
        return (
            [
                finding(
                    "error",
                    "verdict",
                    "NOT ASSESSED is not a verdict: say nobody has played it and stop",
                    line_number,
                )
            ],
            "",
            line_number,
        )

    reason = value[word.end():].strip(" \t:-–—()[]")
    if not reason:
        for following in lines[line_number:]:
            if not following.strip():
                continue
            match = REASON_LINE.match(following)
            if match:
                reason = match.group(1).strip()
            break

    findings: list[dict] = []
    if not reason:
        findings.append(finding("error", "verdict", f"{verdict} has no reason", line_number))
    elif verdict == "PIVOT" and not PIVOT_MARKERS.search(reason):
        findings.append(finding("error", "verdict", "PIVOT does not name what changes", line_number))
    elif verdict == "KILL" and reason.strip(" .").lower() in GENERIC_REASONS:
        findings.append(finding("error", "verdict", "KILL does not name why", line_number))
    return findings, verdict, line_number


def check_claim(
    root: Path, name: str, lines: list[str], verdict: str, verdict_line: int | None
) -> list[dict]:
    claim_line = next(
        (number for number, line in enumerate(lines, 1) if CLAIM.search(line)), verdict_line
    )
    if verdict != "PROCEED" and claim_line is None:
        return []
    if not name:
        return [
            finding(
                "error",
                "evidence",
                "unverified claim: no --slug to locate production/qa/evidence/prototype-<slug>/",
                claim_line,
            )
        ]
    directory = root / "production/qa/evidence" / f"prototype-{name}"
    shots = (
        [path for path in directory.glob("*") if path.suffix.lower() in IMAGE_SUFFIXES]
        if directory.is_dir()
        else []
    )
    findings: list[dict] = []
    if not shots:
        findings.append(
            finding(
                "error",
                "evidence",
                f"unverified claim: no screenshot in production/qa/evidence/prototype-{name}/",
                claim_line,
            )
        )
    if not (directory / "stamp.txt").is_file():
        findings.append(
            finding(
                "error",
                "evidence",
                f"unverified claim: no stamp.txt in production/qa/evidence/prototype-{name}/",
                claim_line,
            )
        )
    return findings


def check_paths(root: Path, lines: list[str]) -> list[dict]:
    findings: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(lines, 1):
        for match in PATH_TOKEN.finditer(line):
            token = match.group(0)
            if token in seen or "/" not in token:
                continue
            if match.start() > 0 and line[match.start() - 1] in "/:":
                continue  # part of a URL or a longer path
            if any(char in token for char in "<>[]*?${}"):
                continue  # a placeholder or a glob, not a path
            suffix = token.rsplit(".", 1)[-1].lower()
            if suffix not in KNOWN_SUFFIXES:
                continue
            seen.add(token)
            candidate = Path(token)
            if not candidate.is_absolute():
                candidate = root / token
            if not candidate.exists():
                findings.append(finding("error", "path", f"named file does not exist: {token}", number))
    return findings


def check_ledger(
    root: Path, name: str, verdict: str, verdict_line: int | None
) -> list[dict]:
    if not name:
        return []
    path = root / "production/prototypes" / f"{name}.json"
    if not path.is_file():
        return [finding("error", "ledger", f"no ledger at production/prototypes/{name}.json")]
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return [finding("error", "ledger", f"the ledger is not valid JSON: {path}")]
    if not isinstance(data, dict):
        return [finding("error", "ledger", f"the ledger is not a JSON object: {path}")]

    findings: list[dict] = []
    ledger_verdict = str(data.get("verdict", "")).upper()
    if verdict and ledger_verdict != verdict:
        findings.append(
            finding(
                "error",
                "ledger",
                f"ledger verdict {ledger_verdict or '(none)'} does not match the report's {verdict}",
                verdict_line,
            )
        )
    for item in data.get("questions", []):
        question = str(item.get("question", ""))
        if not str(item.get("answer", "")).strip():
            findings.append(
                finding(
                    "error",
                    "ledger",
                    f"ledger question has no answer: {question}",
                    line_of(text, question) if question else None,
                )
            )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a prototype closing report.")
    parser.add_argument("--report", required=True, help="the card/closing reply, or - for stdin")
    parser.add_argument("--slug", help="the prototype slug: checks its ledger")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 on an error")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"prototype-check: no such project root: {args.root}")
    try:
        text = (
            sys.stdin.read()
            if args.report == "-"
            else Path(args.report).read_text(encoding="utf-8", errors="replace")
        )
    except OSError as error:
        raise SystemExit(f"prototype-check: cannot read {args.report}: {error.strerror}") from error
    name = slug(args.slug) if args.slug else ""
    lines = text.splitlines()

    findings = check_brief(lines)
    findings.extend(check_questions(lines))
    verdict_findings, verdict, verdict_line = check_verdict(lines)
    findings.extend(verdict_findings)
    findings.extend(check_claim(root, name, lines, verdict, verdict_line))
    findings.extend(check_paths(root, lines))
    findings.extend(check_ledger(root, name, verdict, verdict_line))

    counts = {
        level: sum(1 for item in findings if item["level"] == level)
        for level in ("error", "warning", "info")
    }
    if args.json:
        print(
            json.dumps(
                {
                    "report": args.report,
                    "slug": name,
                    "verdict": verdict,
                    "counts": counts,
                    "findings": findings,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(f"prototype-check: {args.report} (verdict {verdict or '?'})")
        for item in findings:
            where = f"line {item['line']}" if item["line"] else "line -"
            print(f"{item['level'].upper():7} {where:8} {item['check']}: {item['message']}")
        print(f"{counts['error']} error(s), {counts['warning']} warning(s), {counts['info']} info")
    return 1 if args.strict and counts["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
