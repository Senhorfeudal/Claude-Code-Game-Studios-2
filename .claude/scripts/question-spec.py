#!/usr/bin/env python3
"""Format and validate a question-card spec into the `ask` tool payload.

The question widget takes one question per call: a short header, a plain-text
question and 2 to 4 options (up to 8 when `multiple` is true, which the widget
renders as a multiselect). Hand-writing that payload is where malformed calls
come from: a header over 30 characters, one option, two options with the same
label, two questions in one call, or a token pasted into the text. This script
turns a JSON spec into the exact `questions: [{header, question, options,
multiple}]` payload and names the rule that fails.

Usage:
    python3 .claude/scripts/question-spec.py --spec spec.json
    python3 .claude/scripts/question-spec.py --spec - --check
    python3 .claude/scripts/question-spec.py --spec spec.json --check --json
    python3 .claude/scripts/question-spec.py --spec spec.json --fallback pt
    python3 .claude/scripts/question-spec.py --lint - --strict < draft.txt

`--fallback LANG` prints the numbered-text form used when the widget is
unavailable (pt, en, es or fr; default en) instead of the payload. `--lint`
checks a drafted plain-text question (`Header: question`, then
`N. label - description` lines) and reports the line and rule it breaks.

Spec:
    {"header": "Engine", "question": "Which engine?",
     "options": [{"label": "Web", "description": "Browser/Android"}],
     "multiple": false}

A copied payload wrapper {"questions": [<one question>]} is accepted so an
existing call can be checked directly; any other length is rejected.

Exit codes: 0 valid, 1 invalid or unreadable spec, or lint findings with
`--strict`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HEADER_MAX = 30
OPTIONS_MIN = 2
OPTIONS_MAX = 4
# The `ask` tool schema accepts up to 8 options; past 4 only with `multiple`,
# because the widget renders that as a multiselect instead of a choice list.
OPTIONS_MAX_MULTIPLE = 8
QUESTION_KEYS = ("header", "question", "options", "multiple")

# Final free-text line of the numbered fallback, in the user's language. The
# wording follows the question-watchdog fallback strings.
FALLBACK_ANSWER = {
    "pt": "Ou escreva sua própria resposta.",
    "en": "Or type your own answer.",
    "es": "O escribe tu propia respuesta.",
    "fr": "Ou écrivez votre propre réponse.",
}

# Draft lint (--lint): the plain text a model is about to send, shaped as one
# `Header: question` line followed by `N. label - description` option lines.
OPTION_LINE = re.compile(r"^\s*(\d+)[.)]\s+(.+)$")
DESCRIPTION_SEPARATOR = re.compile(r"\s+(?:-|–|—)\s+|\s*:\s+")
MULTIPLE_NOTE = re.compile(r"(?i)\bmultiple\b|\bmultiselect\b|\bmulti-select\b|múltipl|\bplusieurs\b")
RAW_TOOL_JSON = re.compile(
    r'"(?:questions?|options?|header|label|description|multiple)"\s*:|\[\s*\{'
)
TOOL_MARKUP = re.compile(r"<\s*(?:tool|invoke|parameter)\b", re.IGNORECASE)

# Heuristics for pasted credentials, not a substitute for a secret scanner: a
# bare word like "password" is fine, an assigned value or a token format is
# not. The first matching rule per field is reported.
SECRET_RULES = (
    ("private-key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("api-key", re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE)),
    (
        "credential",
        re.compile(
            r"\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret"
            r"|password|passwd|pwd)\b\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
    ),
    ("long-hex", re.compile(r"\b[0-9a-fA-F]{32,}\b")),
    ("long-token", re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")),
)


def _error(rule: str, message: str) -> dict[str, str]:
    return {"rule": rule, "message": message}


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def load(source: str) -> tuple[dict | None, list[dict[str, str]]]:
    """Read the spec from a file or stdin."""
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    except OSError as error:
        return None, [_error("spec-file", f"cannot read {source}: {error}")]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        return None, [_error("json-syntax", f"spec is not valid JSON: {error}")]
    if not isinstance(data, dict):
        return None, [_error("spec-object", "spec must be a JSON object")]
    return data, []


def _question_from_spec(spec: dict) -> tuple[dict | None, list[dict[str, str]]]:
    """Unwrap the single question, or name why the spec is not one question."""
    errors: list[dict[str, str]] = []
    if "questions" not in spec:
        return spec, errors
    for key in sorted(set(spec) - {"questions"}):
        errors.append(_error("unknown-field", f"unexpected field outside `questions`: {key}"))
    questions = spec["questions"]
    if not isinstance(questions, list):
        return None, errors + [
            _error("one-question", "`questions` must be an array holding exactly one question")
        ]
    if len(questions) != 1:
        errors.append(
            _error(
                "one-question",
                f"exactly one question per call, got {len(questions)}; ask the next one after the answer",
            )
        )
        return None, errors
    question = questions[0]
    if not isinstance(question, dict):
        return None, errors + [_error("spec-object", "the question must be a JSON object")]
    return question, errors


def _secret_rule(value: str) -> str | None:
    for rule, pattern in SECRET_RULES:
        if value and pattern.search(value):
            return rule
    return None


def _check_secrets(value: str, field: str, errors: list[dict[str, str]]) -> None:
    rule = _secret_rule(value)
    if rule:
        errors.append(
            _error(
                "secret-like",
                f"{field} looks like it contains a secret ({rule}); "
                "never put keys, tokens or passwords in a question",
            )
        )


def validate(spec: dict) -> tuple[dict | None, list[dict[str, str]]]:
    """Return the `ask` payload, or the named rule violations."""
    question, errors = _question_from_spec(spec)
    if question is None:
        return None, errors

    for key in sorted(set(question) - set(QUESTION_KEYS)):
        errors.append(_error("unknown-field", f"unexpected field in the question: {key}"))

    header = _text(question.get("header"))
    if not 1 <= len(header) <= HEADER_MAX:
        errors.append(
            _error("header-length", f"header must be 1-{HEADER_MAX} characters, got {len(header)}")
        )

    text = _text(question.get("question"))
    if not text:
        errors.append(_error("question-empty", "question must be a non-empty string"))

    multiple = question.get("multiple", False)
    if not isinstance(multiple, bool):
        errors.append(_error("multiple-type", "`multiple` must be a boolean"))
        multiple = False

    raw_options = question.get("options")
    options: list[dict[str, str]] = []
    if not isinstance(raw_options, list):
        errors.append(
            _error("options-count", f"options must be an array of {OPTIONS_MIN}-{OPTIONS_MAX} entries")
        )
    else:
        limit = OPTIONS_MAX_MULTIPLE if multiple else OPTIONS_MAX
        if not OPTIONS_MIN <= len(raw_options) <= limit:
            expected = (
                f"{OPTIONS_MIN}-{limit}"
                if multiple
                else f"{OPTIONS_MIN}-{OPTIONS_MAX} (up to {OPTIONS_MAX_MULTIPLE} only with `multiple: true`)"
            )
            errors.append(_error("options-count", f"expected {expected} options, got {len(raw_options)}"))
        labels: dict[str, int] = {}
        for index, option in enumerate(raw_options, 1):
            if not isinstance(option, dict):
                errors.append(
                    _error("option-label", f"option {index} must be an object with label and description")
                )
                continue
            label = _text(option.get("label"))
            description = _text(option.get("description"))
            if not label:
                errors.append(_error("option-label", f"option {index} has no label"))
            else:
                key = label.casefold()
                if key in labels:
                    errors.append(
                        _error(
                            "duplicate-label",
                            f"options {labels[key]} and {index} share the label {label!r}",
                        )
                    )
                else:
                    labels[key] = index
            if not description:
                errors.append(
                    _error("option-description", f"option {index} ({label or '?'}) has no description")
                )
            options.append({"label": label, "description": description})

    _check_secrets(header, "header", errors)
    _check_secrets(text, "question", errors)
    for index, option in enumerate(options, 1):
        _check_secrets(option["label"], f"option {index} label", errors)
        _check_secrets(option["description"], f"option {index} description", errors)

    if errors:
        return None, errors
    payload = {
        "questions": [
            {
                "header": header,
                "question": text,
                "options": options,
                "multiple": multiple,
            }
        ]
    }
    return payload, []


def fallback_text(payload: dict, lang: str) -> str:
    """Render the numbered-text fallback used when the widget is unavailable."""
    question = payload["questions"][0]
    lines = [f"{question['header']}: {question['question']}"]
    lines.extend(
        f"{index}. {option['label']}" for index, option in enumerate(question["options"], 1)
    )
    lines.append(FALLBACK_ANSWER[lang])
    return "\n".join(lines)


def _finding(rule: str, line: int, message: str) -> dict[str, str | int]:
    return {"rule": rule, "line": line, "message": message}


def _question_line(content: list[tuple[int, str]]) -> tuple[int, str] | None:
    """Pick the header/question line: first `?` line, then first `Key:` line."""
    candidates = [(index, line) for index, line in content if not OPTION_LINE.match(line)]
    for index, line in candidates:
        if line.rstrip().endswith("?"):
            return index, line
    for index, line in candidates:
        if ":" in line:
            return index, line
    if candidates:
        return candidates[0]
    return content[0] if content else None


def lint_text(text: str) -> list[dict[str, str | int]]:
    """Report the rules a drafted plain-text question breaks; never rewrites it."""
    findings: list[dict[str, str | int]] = []
    content = [(index, line) for index, line in enumerate(text.splitlines(), 1) if line.strip()]
    question = _question_line(content)
    if question is None:
        return [_finding("empty-draft", 1, "the draft is empty; nothing to send")]

    question_index, question_line = question
    header, separator, _ = question_line.partition(":")
    header = header.strip()
    if not separator or not header:
        findings.append(
            _finding(
                "header-missing",
                question_index,
                "the question line needs a `Header: question` prefix",
            )
        )
    elif len(header) > HEADER_MAX:
        findings.append(
            _finding(
                "header-length",
                question_index,
                f"header must be 1-{HEADER_MAX} characters, got {len(header)}",
            )
        )

    for index, line in content:
        if index < question_index and not OPTION_LINE.match(line):
            findings.append(
                _finding(
                    "reasoning-before-question",
                    index,
                    "prose before the question line; ask with no reasoning first",
                )
            )

    question_marks = [
        (index, line)
        for index, line in content
        if not OPTION_LINE.match(line) and line.rstrip().endswith("?")
    ]
    for index, _ in question_marks[1:]:
        findings.append(
            _finding(
                "multiple-questions",
                index,
                "more than one question in the draft; ask one per call",
            )
        )

    options: list[tuple[int, str, str]] = []
    for index, line in content:
        if index <= question_index:
            continue
        match = OPTION_LINE.match(line)
        if not match:
            continue
        body = match.group(2).strip()
        separator_match = DESCRIPTION_SEPARATOR.search(body)
        if separator_match:
            label = body[: separator_match.start()].strip()
            description = body[separator_match.end() :].strip()
        else:
            label, description = body, ""
        options.append((index, label, description))

    multiple_note = MULTIPLE_NOTE.search(text) is not None
    limit = OPTIONS_MAX_MULTIPLE if multiple_note else OPTIONS_MAX
    if not OPTIONS_MIN <= len(options) <= limit:
        if len(options) > OPTIONS_MAX_MULTIPLE:
            message = f"never more than {OPTIONS_MAX_MULTIPLE} options, got {len(options)}"
        elif len(options) > OPTIONS_MAX:
            message = (
                f"{len(options)} options need an explicit multiple note; "
                f"{OPTIONS_MIN}-{OPTIONS_MAX} otherwise"
            )
        else:
            message = f"expected {OPTIONS_MIN}-{limit} visible options, got {len(options)}"
        findings.append(_finding("options-count", question_index, message))

    labels: dict[str, int] = {}
    for index, label, description in options:
        if not label:
            findings.append(_finding("option-label", index, "option has no label"))
        else:
            key = label.casefold()
            if key in labels:
                findings.append(
                    _finding(
                        "duplicate-label",
                        index,
                        f"option reuses the label {label!r} from line {labels[key]}",
                    )
                )
            else:
                labels[key] = index
        if not description:
            findings.append(
                _finding("option-description", index, f"option {label or '?'} has no description")
            )

    for index, line in content:
        raw = RAW_TOOL_JSON.search(line)
        if raw:
            findings.append(
                _finding(
                    "raw-tool-json",
                    index,
                    f"raw tool JSON in the draft ({raw.group(0)!r}); send the widget call, not its payload",
                )
            )
        markup = TOOL_MARKUP.search(line)
        if markup:
            findings.append(
                _finding(
                    "tool-markup",
                    index,
                    f"tool-call markup in the draft ({markup.group(0)!r}); call the tool instead",
                )
            )
        secret = _secret_rule(line)
        if secret:
            findings.append(
                _finding(
                    "secret-like",
                    index,
                    f"line looks like it contains a secret ({secret}); "
                    "never put keys, tokens or passwords in a question",
                )
            )
    return findings


def lint_command(text: str, as_json: bool, strict: bool) -> int:
    if text == "-":
        text = sys.stdin.read()
    findings = lint_text(text)
    if as_json:
        print(json.dumps({"ok": not findings, "findings": findings}, indent=2, ensure_ascii=False))
    elif findings:
        for finding in findings:
            print(f"ERROR {finding['rule']} line {finding['line']}: {finding['message']}")
    else:
        print("OK: no lint findings")
    return 1 if strict and findings else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Format, validate and lint question-card input for the `ask` tool."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", metavar="FILE", help="JSON spec file, or - for stdin")
    source.add_argument(
        "--lint", metavar="TEXT", help="lint a drafted question as plain text, or - for stdin"
    )
    parser.add_argument(
        "--check", action="store_true", help="validate only; exit 1 on errors instead of printing the payload"
    )
    parser.add_argument(
        "--json", action="store_true", help="with --check or --lint, print the result as JSON"
    )
    parser.add_argument(
        "--strict", action="store_true", help="with --lint, exit 1 when the draft has findings"
    )
    parser.add_argument(
        "--fallback",
        nargs="?",
        const="en",
        choices=("pt", "en", "es", "fr"),
        metavar="LANG",
        help="print the numbered-text fallback instead of the payload (pt, en, es, fr; default en)",
    )
    args = parser.parse_args(argv)

    if args.lint is not None:
        return lint_command(args.lint, args.json, args.strict)

    spec, errors = load(args.spec)
    payload = None
    if spec is not None:
        payload, more = validate(spec)
        errors.extend(more)

    if args.check:
        if args.json:
            print(json.dumps({"ok": payload is not None, "errors": errors}, indent=2, ensure_ascii=False))
        elif payload is not None:
            question = payload["questions"][0]
            print(f"OK: 1 question, header {question['header']!r}, {len(question['options'])} option(s)")
        else:
            for error in errors:
                print(f"ERROR {error['rule']}: {error['message']}")
        return 0 if payload is not None else 1

    if payload is None:
        for error in errors:
            print(f"ERROR {error['rule']}: {error['message']}", file=sys.stderr)
        return 1
    if args.fallback:
        print(fallback_text(payload, args.fallback))
        return 0
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
