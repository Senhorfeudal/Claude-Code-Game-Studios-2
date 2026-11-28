"""Guardrails for the keyless provider layer and the web/Android smoke check."""

import json
import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/keyless-no-tools/index.ts"
PLUGIN_README = ROOT / "plugins/keyless-no-tools/README.md"
SYNC = ROOT / ".opencode/scripts/sync-system-layer.py"
SMOKE = ROOT / ".opencode/scripts/smoke-web-android.py"
CONFIG = pathlib.Path(os.environ.get("OPENCODE_SYSTEM_CONFIG", "/etc/opencode/opencode.json"))
EXPECTED_LANES = {"kilo-free": 10, "ovh": 3, "vlm": 2, "pollinations": 1}


class KeylessPluginTests(unittest.TestCase):
    def test_plugin_adapts_tool_less_and_rate_limited_lanes(self):
        text = PLUGIN.read_text(encoding="utf-8")
        for needle in (
            "id: 'keyless-no-tools'",
            "NO_TOOLS_SYSTEM",
            "Do not delegate to subagents",
            "OVH_FALLBACK_SYSTEM",
            "kilo-auto/free or openrouter/free",
            "ctx.session.hook(",
            "'retry'",
            "{ providerID: 'ovh' }",
            "event.decision = { retry: true, delay: 1000 }",
            "stripTools(event)",
            "shortSystem(event)",
        ):
            self.assertIn(needle, text, f"missing plugin guardrail: {needle}")

    def test_sync_script_copies_repo_plugins(self):
        text = SYNC.read_text(encoding="utf-8")
        self.assertIn("def sync_plugins(", text)
        self.assertIn('sync_plugins(ROOT / "plugins", SYSTEM / "plugins")', text)

    def test_provider_tiers_are_documented(self):
        text = PLUGIN_README.read_text(encoding="utf-8")
        for lane in EXPECTED_LANES:
            self.assertIn(f"`{lane}`", text)
        self.assertIn("Tiers", text)
        self.assertIn("inherit", text)

    def test_smoke_reports_not_assessed_without_a_browser(self):
        text = SMOKE.read_text(encoding="utf-8")
        self.assertIn("playwright.sync_api", text)
        self.assertIn("NOT ASSESSED", text)
        self.assertIn("__SMOKE__", text)
        self.assertIn("capacitorBridgeStub", text)


class KeylessProviderConfigTests(unittest.TestCase):
    @unittest.skipUnless(CONFIG.is_file(), "system config not present on this machine")
    def test_required_keyless_lanes_have_no_credentials(self):
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        providers = data.get("providers", {})
        for lane, count in EXPECTED_LANES.items():
            self.assertIn(lane, providers, f"missing keyless lane: {lane}")
            models = providers[lane].get("models", {})
            self.assertEqual(len(models), count, f"model count drifted for {lane}")

        secrets = []

        def walk(node, path=""):
            if isinstance(node, dict):
                for key, value in node.items():
                    if str(key).lower().replace("_", "") in {"apikey", "token", "password", "secret"}:
                        secrets.append(f"{path}/{key}")
                    walk(value, f"{path}/{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    walk(value, f"{path}/{index}")

        walk(data)
        self.assertEqual(secrets, [], f"keyless config contains credentials: {secrets}")
        text = CONFIG.read_text(encoding="utf-8")
        self.assertNotIn("qwen/qwen3.8-27b", text, "key-gated model must stay excluded")


class CredentialHygieneTests(unittest.TestCase):
    def test_push_helper_reads_token_from_environment_only(self):
        helper = ROOT / ".opencode/scripts/git-push-with-token.sh"
        text = helper.read_text(encoding="utf-8")
        self.assertIn("GITHUB_TOKEN", text)
        self.assertIn("credential.helper", text)
        self.assertNotIn("ghp_", text)

    def test_docs_do_not_store_tokens(self):
        for rel in (
            "README.md",
            ".opencode/OPENCODE-PORT.md",
            "docs/OPENCODE-PORT-REPORT.md",
            "plugins/keyless-no-tools/README.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("ghp_", text, f"possible token in {rel}")


if __name__ == "__main__":
    unittest.main()
