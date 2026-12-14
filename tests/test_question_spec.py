"""Payload shape and named rules for the question-card formatter.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_question_spec.py -v
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/question-spec.py"
VALID = {
    "header": "Engine",
    "question": "Which engine should this project use?",
    "options": [
        {"label": "Web (Recommended)", "description": "Browser/Android, no local install"},
        {"label": "Godot 4", "description": "GDScript/C#, 2D and 3D"},
    ],
}
FALLBACK_ANSWER = {
    "pt": "Ou escreva sua própria resposta.",
    "en": "Or type your own answer.",
    "es": "O escribe tu propia respuesta.",
    "fr": "Ou écrivez votre propre réponse.",
}


def run(spec, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--spec", "-", *args],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=30,
    )


def check(spec) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(spec, "--check", "--json")
    return result, json.loads(result.stdout or "{}")


def lint(text: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--lint", "-", *args],
        input=text,
        capture_output=True,
        text=True,
        timeout=30,
    )


def lint_json(text: str, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = lint(text, "--json", *args)
    return result, json.loads(result.stdout or "{}")


CLEAN_DRAFT = """\
Engine: Which engine should this project use?
1. Web (Recommended) - Browser/Android, no local install
2. Godot 4 - GDScript/C#, 2D and 3D
"""


class QuestionSpecTests(unittest.TestCase):
    def test_valid_spec_emits_the_ask_payload(self):
        result = run(VALID)
        self.assertEqual(result.returncode, 0, result.stderr)
        question = json.loads(result.stdout)["questions"][0]
        self.assertEqual(
            question,
            {
                "header": "Engine",
                "question": "Which engine should this project use?",
                "options": VALID["options"],
                "multiple": False,
            },
        )

    def test_header_too_long(self):
        result, data = check({**VALID, "header": "x" * 31})
        self.assertEqual(result.returncode, 1)
        self.assertIn("header-length", {error["rule"] for error in data["errors"]})

    def test_single_option_is_rejected(self):
        result, data = check({**VALID, "options": VALID["options"][:1]})
        self.assertEqual(result.returncode, 1)
        self.assertIn("options-count", {error["rule"] for error in data["errors"]})

    def test_duplicate_labels_are_rejected(self):
        options = [VALID["options"][0], {**VALID["options"][1], "label": VALID["options"][0]["label"]}]
        result, data = check({**VALID, "options": options})
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate-label", {error["rule"] for error in data["errors"]})

    def test_multiple_questions_are_rejected(self):
        result, data = check({"questions": [VALID, VALID]})
        self.assertEqual(result.returncode, 1)
        self.assertIn("one-question", {error["rule"] for error in data["errors"]})

    def test_secret_looking_text_is_rejected(self):
        result, data = check({**VALID, "question": "Use api_key=sk-live-1234567890abcdef"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("secret-like", {error["rule"] for error in data["errors"]})

    def test_single_question_wrapper_is_accepted(self):
        result = run({"questions": [VALID]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(json.loads(result.stdout)["questions"]), 1)

    def test_eight_options_are_allowed_only_with_multiple(self):
        options = [
            {"label": f"Option {index}", "description": f"Choice {index}"} for index in range(1, 9)
        ]
        result, data = check({**VALID, "options": options})
        self.assertEqual(result.returncode, 1)
        self.assertIn("options-count", {error["rule"] for error in data["errors"]})
        result = run({**VALID, "options": options, "multiple": True})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["questions"][0]["multiple"])

    def test_fallback_in_each_language(self):
        for lang, answer in FALLBACK_ANSWER.items():
            with self.subTest(lang=lang):
                result = run(VALID, "--fallback", lang)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual(lines[0], "Engine: Which engine should this project use?")
                self.assertEqual(lines[1], "1. Web (Recommended)")
                self.assertEqual(lines[2], "2. Godot 4")
                self.assertEqual(lines[-1], answer)

    def test_fallback_defaults_to_english(self):
        result = run(VALID, "--fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], FALLBACK_ANSWER["en"])

    def test_fallback_rejects_an_invalid_spec(self):
        result = run({**VALID, "options": VALID["options"][:1]}, "--fallback", "en")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR options-count", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_fallback_has_no_tool_json_or_markdown_table(self):
        for lang in FALLBACK_ANSWER:
            with self.subTest(lang=lang):
                text = run(VALID, "--fallback", lang).stdout
                self.assertNotIn("{", text)
                self.assertNotIn("[", text)
                self.assertNotIn("|", text)

    def test_fallback_never_exceeds_eight_options(self):
        options = [
            {"label": f"Option {index}", "description": f"Choice {index}"} for index in range(1, 9)
        ]
        result = run({**VALID, "options": options, "multiple": True}, "--fallback", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        numbered = [line for line in result.stdout.splitlines() if line[:1].isdigit()]
        self.assertEqual(len(numbered), 8)

    def test_lint_accepts_a_clean_draft(self):
        result, data = lint_json(CLEAN_DRAFT, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["findings"], [])

    def test_lint_flags_raw_tool_json(self):
        draft = '''Engine: Which engine?
"questions": [{"header": "Engine"}]
'''
        _, data = lint_json(draft)
        self.assertIn("raw-tool-json", {finding["rule"] for finding in data["findings"]})

    def test_lint_flags_reasoning_before_the_question(self):
        draft = """The project already chose an engine.

Engine: Which engine?
1. Web - browser
2. Godot - 2D
"""
        _, data = lint_json(draft)
        reasoning = [
            finding for finding in data["findings"] if finding["rule"] == "reasoning-before-question"
        ]
        self.assertEqual([finding["line"] for finding in reasoning], [1])

    def test_lint_flags_too_many_options(self):
        draft = """Engine: Which engine?
1. A - a
2. B - b
3. C - c
4. D - d
5. E - e
"""
        _, data = lint_json(draft)
        self.assertIn("options-count", {finding["rule"] for finding in data["findings"]})

    def test_lint_flags_duplicate_labels(self):
        draft = """Engine: Which engine?
1. Web - browser
2. Web - also browser
"""
        _, data = lint_json(draft)
        self.assertIn("duplicate-label", {finding["rule"] for finding in data["findings"]})

    def test_lint_flags_xml_tool_markup(self):
        draft = (
            "Engine: Which engine?\n" + "<in" + 'voke name="ask">'
            + "\n1. Web - browser\n2. Godot - 2D\n"
        )
        _, data = lint_json(draft)
        self.assertIn("tool-markup", {finding["rule"] for finding in data["findings"]})

    def test_lint_strict_controls_the_exit_code(self):
        draft = "Engine: Which?\n1. Web - browser\n"
        self.assertEqual(lint(draft).returncode, 0)
        self.assertEqual(lint(draft, "--strict").returncode, 1)

    def test_lint_flags_header_problems(self):
        long_header = "x" * 31 + ": Which engine?\n1. Web - browser\n2. Godot - 2D\n"
        _, data = lint_json(long_header)
        self.assertIn("header-length", {finding["rule"] for finding in data["findings"]})
        _, data = lint_json("Which engine?\n1. Web - browser\n2. Godot - 2D\n")
        self.assertIn("header-missing", {finding["rule"] for finding in data["findings"]})

    def test_lint_flags_secret_looking_content(self):
        draft = "Engine: Which?\n1. Web - api_key=sk-live-1234567890abcdef\n2. Godot - 2D\n"
        _, data = lint_json(draft)
        self.assertIn("secret-like", {finding["rule"] for finding in data["findings"]})

    def test_lint_flags_multiple_questions(self):
        draft = """Engine: Which engine?
1. Web - browser
2. Godot - 2D
Name: Which name?
1. A - first
2. B - second
"""
        _, data = lint_json(draft)
        self.assertIn("multiple-questions", {finding["rule"] for finding in data["findings"]})

    def test_lint_allows_eight_options_with_a_multiple_note(self):
        options = "\n".join(f"{index}. Option {index} - choice {index}" for index in range(1, 9))
        draft = f"Engine: Pick any (multiple)\n{options}\n"
        result, data = lint_json(draft)
        self.assertEqual(data["findings"], [])
        self.assertEqual(result.returncode, 0)

    def test_lint_flags_missing_option_description(self):
        draft = "Engine: Which?\n1. Web\n2. Godot - 2D\n"
        _, data = lint_json(draft)
        self.assertIn("option-description", {finding["rule"] for finding in data["findings"]})


if __name__ == "__main__":
    unittest.main()
