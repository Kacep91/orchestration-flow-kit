"""Deterministic checks for the tracked native Pi overlay."""

from __future__ import annotations

import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PI = ROOT / ".pi"

ROLE_SPECS = {
    "explorer": ("openai-codex/gpt-5.6-luna", "high", False),
    "luna-fast-worker": ("openai-codex/gpt-5.6-luna", "high", True),
    "luna-worker": ("openai-codex/gpt-5.6-luna", "xhigh", True),
    "code-reviewer": ("openai-codex/gpt-5.6-sol", "high", False),
    "simple-code-reviewer": ("openai-codex/gpt-5.6-sol", "low", False),
    "premortem": ("openai-codex/gpt-5.6-sol", "high", False),
}

SUPPORTED_FRONTMATTER = {
    "description",
    "display_name",
    "tools",
    "model",
    "thinking",
    "max_turns",
    "prompt_mode",
    "inherit_context",
    "run_in_background",
    "enabled",
    "locked",
}

EXPECTED_FILES = {
    ".pi/AGENTS.md",
    ".pi/README.md",
    ".pi/settings.json",
    ".pi/subagents.json",
    *{f".pi/agents/{role}.md" for role in ROLE_SPECS},
    ".pi/skills/code-reviewer/SKILL.md",
    ".pi/skills/handoff/SKILL.md",
    ".pi/skills/systematic-debugging/SKILL.md",
    ".pi/skills/technical-premortem/SKILL.md",
    ".pi/skills/writing-plans/SKILL.md",
}


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise AssertionError(f"missing frontmatter: {path}")
    raw = text.split("---", 2)[1]
    values: dict[str, str] = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([a-z_]+):\s*(.*)", line)
        if match is None:
            raise AssertionError(f"unsupported frontmatter syntax in {path}: {line}")
        values[match.group(1)] = match.group(2)
    return values


class PiOverlayTests(unittest.TestCase):
    def test_native_overlay_inventory_has_no_obsolete_chains_or_script_copies(self) -> None:
        for relative in sorted(EXPECTED_FILES):
            self.assertTrue((ROOT / relative).is_file(), relative)

        self.assertFalse(any((PI / "chains").glob("*")))
        self.assertFalse((PI / "scripts").exists())
        for skill in (PI / "skills").iterdir():
            self.assertFalse((skill / "scripts").exists(), skill)
        self.assertFalse((ROOT / ".codex" / "skills").exists())

    def test_current_package_and_runtime_settings_are_separate(self) -> None:
        settings = json.loads((PI / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            settings,
            {"packages": ["npm:@gotgenes/pi-subagents@21.4.0"]},
        )

        runtime = json.loads((PI / "subagents.json").read_text(encoding="utf-8"))
        self.assertEqual(
            runtime,
            {
                "maxConcurrent": 5,
                "abortAllOnInterrupt": False,
                "midRunUpdates": True,
            },
        )

    def test_roles_use_only_supported_current_frontmatter(self) -> None:
        for role, (model, thinking, writes) in ROLE_SPECS.items():
            path = PI / "agents" / f"{role}.md"
            values = frontmatter(path)
            self.assertLessEqual(set(values), SUPPORTED_FRONTMATTER, role)
            self.assertNotIn("name", values, role)
            self.assertNotIn("acceptance", values, role)
            self.assertNotIn("acceptanceRole", values, role)
            self.assertEqual(values["model"], model, role)
            self.assertEqual(values["thinking"], thinking, role)
            self.assertEqual(values["prompt_mode"], "replace", role)
            self.assertEqual(values["run_in_background"], "true", role)
            self.assertEqual(values["locked"], "[model, thinking]", role)

            tools = {tool.strip() for tool in values["tools"].split(",")}
            if writes:
                self.assertTrue({"bash", "edit", "write"} <= tools, role)
            else:
                self.assertTrue({"bash", "edit", "write"}.isdisjoint(tools), role)

    def test_native_dispatch_and_waiting_match_current_tool_api(self) -> None:
        policy = (PI / "AGENTS.md").read_text(encoding="utf-8")
        for marker in (
            'subagent_type: "explorer"',
            'run_in_background: true',
            'get_subagent_result({ agent_id: "<id>", wait: true })',
            "ask_parent",
            "notify_parent",
            "steer_subagent",
            "ofk.worker-result.v2",
        ):
            self.assertIn(marker, policy)
        self.assertNotIn("subagent_wait", policy)
        self.assertNotIn("/run-chain", policy)

    def test_review_routes_keep_root_schemas_canonical(self) -> None:
        overlay = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(PI.rglob("*"))
            if path.is_file()
        )
        self.assertIn("simple-code-reviewer", overlay)
        self.assertIn("code-reviewer", overlay)
        self.assertIn("premortem", overlay)
        self.assertIn("run_pi_worker.py", overlay)
        self.assertIn("check_review_usage.py", overlay)
        self.assertIn("native subagent completion", overlay.lower())
        self.assertNotIn("native chain success", overlay.lower())

        schema = ROOT / "skills/code-reviewer/references/review-lane-result.v1.schema.json"
        worker_validator = ROOT / "skills/writing-plans/scripts/validate_worker_result.py"
        self.assertTrue(schema.is_file())
        self.assertTrue(worker_validator.is_file())

    def test_overlay_is_portable_and_documents_the_migration(self) -> None:
        overlay = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(PI.rglob("*"))
            if path.is_file()
        )
        self.assertNotIn("/Users/", overlay)
        self.assertNotIn("/home/", overlay)
        self.assertNotIn("api_key", overlay.lower())
        self.assertNotIn("access_token", overlay.lower())
        self.assertIn("@gotgenes/pi-subagents", overlay)
        self.assertIn("does not load `.pi/chains`", overlay)
        self.assertIn(".pi/subagents.json", overlay)

    def test_top_level_docs_name_the_current_pi_layout(self) -> None:
        for relative in ("README.md", "README.ru.md"):
            document = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn(".pi/subagents.json", document, relative)
            self.assertNotIn("`.pi/chains/`", document, relative)

    def test_bilingual_docs_keep_detailed_flow_diagrams(self) -> None:
        for relative in (
            "README.md",
            "README.ru.md",
            "docs/ORCHESTRATION.en.md",
            "docs/ORCHESTRATION.md",
        ):
            document = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("```mermaid", document, relative)
            self.assertIn("flowchart", document, relative)
            for marker in (
                "flow_mode",
                "task.json",
                "worker-result.v2",
                "inventory",
                "checks",
                "fast",
                "guarded",
                "strict",
            ):
                self.assertIn(marker, document, f"{relative}: {marker}")


if __name__ == "__main__":
    unittest.main()
