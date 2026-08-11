"""Deterministic checks for the portable Codex overlay."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ROLES = {
    "browser-tester",
    "code-reviewer",
    "docs-reader",
    "docs-updater",
    "explorer",
    "luna-fast-worker",
    "luna-worker",
    "premortem-reviewer",
    "simple-code-reviewer",
}


class CodexOverlayTests(unittest.TestCase):
    def test_roles_live_under_codex_home_overlay(self) -> None:
        self.assertTrue((ROOT / ".codex" / "AGENTS.md").is_file())
        role_dir = ROOT / ".codex" / "agents"
        actual_roles = {path.stem for path in role_dir.glob("*.toml")}
        self.assertEqual(actual_roles, EXPECTED_ROLES)
        self.assertEqual(list((ROOT / "agents").glob("*.toml")), [])

        for role in sorted(EXPECTED_ROLES):
            with self.subTest(role=role):
                path = role_dir / f"{role}.toml"
                with path.open("rb") as stream:
                    parsed = tomllib.load(stream)
                self.assertEqual(parsed["name"], role)

    def test_config_is_valid_minimal_and_sanitized(self) -> None:
        config_path = ROOT / ".codex" / "config.toml"
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)

        self.assertEqual(
            set(config),
            {
                "model",
                "model_reasoning_effort",
                "plan_mode_reasoning_effort",
                "service_tier",
                "personality",
                "approvals_reviewer",
                "agents",
                "features",
                "memories",
            },
        )
        self.assertEqual(
            {key: config[key] for key in (
                "model",
                "model_reasoning_effort",
                "plan_mode_reasoning_effort",
                "service_tier",
                "personality",
                "approvals_reviewer",
            )},
            {
                "model": "gpt-5.6-sol",
                "model_reasoning_effort": "medium",
                "plan_mode_reasoning_effort": "medium",
                "service_tier": "default",
                "personality": "pragmatic",
                "approvals_reviewer": "user",
            },
        )
        self.assertEqual(
            config["agents"],
            {
                "enabled": True,
                "max_concurrent_threads_per_session": 10,
                "max_depth": 1,
            },
        )
        self.assertEqual(
            config["features"],
            {
                "steer": True,
                "hooks": True,
                "prevent_idle_sleep": True,
                "terminal_resize_reflow": True,
                "mentions_v2": False,
                "goals": True,
                "memories": False,
                "chronicle": False,
                "js_repl": False,
                "multi_agent_v2": {
                    "enabled": False,
                    "tool_namespace": "agents",
                    "hide_spawn_agent_metadata": False,
                },
            },
        )
        self.assertEqual(
            config["memories"],
            {"generate_memories": False, "use_memories": False},
        )
        for forbidden in ("projects", "mcp_servers", "plugins", "auth", "hooks"):
            self.assertNotIn(forbidden, config)

    def test_overlay_has_no_private_paths_credentials_or_copied_skills(self) -> None:
        private_path = re.compile(r"/Users/|/home/|[A-Za-z]:\\")
        credential_field = re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|cookie|mcp_servers?)\s*="
        )
        files = [path for path in (ROOT / ".codex").rglob("*") if path.is_file()]
        self.assertTrue(files)
        for path in files:
            content = path.read_text(encoding="utf-8")
            self.assertIsNone(private_path.search(content), path)
            self.assertIsNone(credential_field.search(content), path)

        self.assertFalse((ROOT / ".codex" / "skills").exists())
        self.assertTrue((ROOT / "skills" / "writing-plans" / "scripts").is_dir())

    def test_browser_role_documents_bounded_accessibility_smoke(self) -> None:
        role = (ROOT / ".codex" / "agents" / "browser-tester.toml").read_text(
            encoding="utf-8"
        )
        skill = (ROOT / "skills" / "playwriter" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        for document in (role, skill):
            self.assertIn("accessibility", document.lower())
            self.assertIn("NOT APPLICABLE", document)
            self.assertIn("accessible", document.lower())


if __name__ == "__main__":
    unittest.main()
