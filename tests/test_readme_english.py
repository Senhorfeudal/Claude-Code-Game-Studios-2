"""Keep README.md English-only.

The port's README used to mix English and Portuguese prose in the AI TEAM
section. Code, commands, paths and IDs may be language-neutral, but every
sentence must be English. Run with:

    python3 -m unittest discover -s tests -p test_readme_english.py -v
"""

import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = ROOT / "README.md"

# Phrases and words that belong to the old Portuguese sections. "Portuguese"
# itself is an English word and is allowed (the no-signal language default).
PORTUGUESE_MARKERS = (
    "manual de uso",
    "O que acontece",
    "Idioma do usuário",
    "Opções do comando",
    "Mapa de setores",
    "Arquivos criados",
    "Vereditos e problemas",
    "Antes de começar",
    "Início rápido",
    "Gate de configuração",
    "Fila de trabalho",
    "Tipo de projeto",
    "suas palavras exatas",
    "não",
    "você",
    "jogo",
    "jogos",
    "ferramenta",
    "setor",
    "setores",
    "pergunta",
    "resposta",
    "arquivo",
    "pasta",
    "idioma",
    "versão",
    "próximo",
    "abaixo",
    "após",
    "equipe",
    "comando",
)


class ReadmeLanguageTests(unittest.TestCase):
    def test_readme_has_no_portuguese_prose(self):
        text = README.read_text(encoding="utf-8").lower()
        offenders = []
        for marker in PORTUGUESE_MARKERS:
            if re.search(r"(?<![\w-])" + re.escape(marker.lower()) + r"(?![\w-])", text):
                offenders.append(marker)
        self.assertEqual(offenders, [], f"Portuguese left in README: {offenders}")

    def test_ai_team_manual_heading_is_english(self):
        text = README.read_text(encoding="utf-8")
        self.assertIn("## AI TEAM — user manual", text)
        self.assertNotIn("manual de uso", text)

    def test_release_state_is_current(self):
        text = README.read_text(encoding="utf-8")
        config = yaml.safe_load((ROOT / "project.yaml").read_text(encoding="utf-8"))
        version = str(config["framework"]["version"])
        self.assertRegex(
            text,
            rf"Current release: \*\*v{re.escape(version)}\*\* \(\d{{4}}-\d{{2}}-\d{{2}}\)",
            "the README release line does not match project.yaml",
        )


if __name__ == "__main__":
    unittest.main()
