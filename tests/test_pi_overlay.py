"""Deterministic checks for the tracked native Pi overlay."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


EXPECTED_FILES = {
    ".pi/AGENTS.md",
    ".pi/README.md",
    ".pi/agents/code-reviewer.md",
    ".pi/agents/simple-code-reviewer.md",
    ".pi/agents/explorer.md",
    ".pi/agents/luna-fast-worker.md",
    ".pi/agents/luna-worker.md",
    ".pi/agents/premortem.md",
    ".pi/chains/fast-code-review.chain.json",
    ".pi/chains/guarded-code-review.chain.json",
    ".pi/chains/strict-code-review.chain.json",
    ".pi/chains/strict-premortem.chain.json",
    ".pi/skills/code-reviewer/SKILL.md",
    ".pi/skills/handoff/SKILL.md",
    ".pi/skills/systematic-debugging/SKILL.md",
    ".pi/skills/technical-premortem/SKILL.md",
    ".pi/skills/writing-plans/SKILL.md",
    ".pi/settings.json",
}


class PiOverlayTests(unittest.TestCase):
    def test_native_overlay_files_and_no_script_copy(self) -> None:
        for relative in sorted(EXPECTED_FILES):
            self.assertTrue((ROOT / relative).is_file(), relative)

        self.assertFalse((ROOT / ".pi" / "scripts").exists())
        for skill in (
            "code-reviewer",
            "handoff",
            "systematic-debugging",
            "technical-premortem",
            "writing-plans",
        ):
            self.assertFalse((ROOT / ".pi" / "skills" / skill / "scripts").exists())
        self.assertFalse((ROOT / ".codex" / "skills").exists())

    def test_project_settings_are_minimal_and_sanitized(self) -> None:
        settings = json.loads((ROOT / ".pi" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(settings), {"packages", "subagents"})
        self.assertEqual(settings["packages"], ["npm:pi-subagents@0.40.0"])
        self.assertEqual(
            settings["subagents"],
            {
                "projectRootResolution": "git-root",
                "asyncByDefault": True,
                "fleetView": False,
                "globalConcurrencyLimit": 5,
                "agentOverrides": {
                    "explorer": {
                        "model": "openai-codex/gpt-5.6-luna",
                        "thinking": "high",
                        "acceptanceRole": "read-only",
                    },
                    "luna-fast-worker": {
                        "model": "openai-codex/gpt-5.6-luna",
                        "thinking": "high",
                        "acceptanceRole": "writer",
                    },
                    "luna-worker": {
                        "model": "openai-codex/gpt-5.6-luna",
                        "thinking": "xhigh",
                        "acceptanceRole": "writer",
                    },
                    "code-reviewer": {
                        "model": "openai-codex/gpt-5.6-sol",
                        "thinking": "high",
                        "acceptanceRole": "read-only",
                    },
                    "simple-code-reviewer": {
                        "model": "openai-codex/gpt-5.6-sol",
                        "thinking": "low",
                        "acceptanceRole": "read-only",
                    },
                    "premortem": {
                        "model": "openai-codex/gpt-5.6-sol",
                        "thinking": "high",
                        "acceptanceRole": "read-only",
                    },
                },
            },
        )

        overlay = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ROOT / ".pi").rglob("*")
            if path.is_file()
        )
        self.assertNotIn("/Users/", overlay)
        self.assertNotIn("/home/", overlay)
        self.assertNotIn("api_key =", overlay.lower())
        self.assertNotIn("access_token =", overlay.lower())

    def test_saved_chains_use_native_roles_and_expected_lanes(self) -> None:
        fast = self._load_chain("fast-code-review.chain.json")
        fast_step = fast["chain"][0]
        self.assertEqual(fast_step["agent"], "simple-code-reviewer")
        self.assertEqual(fast_step["as"], "sol")
        self.assertEqual(fast_step["model"], "openai-codex/gpt-5.6-sol:low")
        self.assertIn("mode simple", fast_step["task"])

        guarded = self._load_chain("guarded-code-review.chain.json")
        self.assertEqual(guarded["name"], "guarded-code-review")
        self.assertEqual(len(guarded["chain"]), 1)
        guarded_steps = guarded["chain"][0]["parallel"]
        self.assertEqual(guarded["chain"][0]["concurrency"], 2)
        self.assertEqual({step["as"] for step in guarded_steps}, {"sol", "deepseek"})
        self.assertEqual(
            next(step for step in guarded_steps if step["as"] == "sol")["model"],
            "openai-codex/gpt-5.6-sol:high",
        )
        self.assertEqual(
            next(step for step in guarded_steps if step["as"] == "deepseek")["model"],
            "opencode-go/deepseek-v4-pro:max",
        )
        for step in guarded_steps:
            self.assertIn("mode ordinary", step["task"])

        strict = self._load_chain("strict-code-review.chain.json")
        strict_steps = strict["chain"][0]["parallel"]
        self.assertEqual(strict["chain"][0]["concurrency"], 3)
        self.assertFalse(strict["chain"][0]["failFast"])
        self.assertEqual(
            {step["as"] for step in strict_steps}, {"sol", "deepseek", "glm"}
        )
        self.assertEqual(
            {step["agent"] for step in strict_steps}, {"code-reviewer"}
        )
        self.assertEqual(
            next(step for step in strict_steps if step["as"] == "deepseek")["model"],
            "opencode-go/deepseek-v4-pro:max",
        )
        self.assertEqual(
            next(step for step in strict_steps if step["as"] == "glm")["model"],
            "opencode-go/glm-5.2:max",
        )
        for step in strict_steps:
            self.assertIn("mode strong", step["task"])

        premortem = self._load_chain("strict-premortem.chain.json")
        premortem_steps = premortem["chain"][0]["parallel"]
        self.assertEqual(
            {step["as"] for step in premortem_steps}, {"sol", "deepseek"}
        )
        self.assertEqual(
            {step["agent"] for step in premortem_steps}, {"premortem"}
        )
        for step in premortem_steps:
            self.assertIn("mode premortem", step["task"])

        for step in (*strict_steps, *premortem_steps, *guarded_steps, fast_step):
            self.assertEqual(
                step["outputSchema"],
                "skills/code-reviewer/references/review-lane-result.v1.schema.json",
            )
            self.assertTrue((ROOT / step["outputSchema"]).is_file())
            self.assertNotIn("/Users/", step["outputSchema"])

    def test_overlay_documents_simplified_modes_and_v2_result(self) -> None:
        overlay = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((ROOT / ".pi").rglob("*"))
            if path.is_file()
        )
        self.assertIn("fast", overlay)
        self.assertIn("guarded", overlay)
        self.assertIn("strict", overlay)
        self.assertIn("ofk.worker-result.v2", overlay)
        self.assertIn("stage-start context bundle", overlay)
        self.assertIn("dependent calls, writes, and checks", overlay)
        self.assertNotIn("ofk.worker-result.v1", overlay)
        self.assertNotIn("run_pi_worker.py", overlay)
        self.assertNotIn("mandatory paired", overlay.lower())
        self.assertNotIn("review for every", overlay.lower())
        self.assertIn("skills/writing-plans/scripts", overlay)

        writing = (ROOT / ".pi" / "skills" / "writing-plans" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        handoff = (ROOT / ".pi" / "skills" / "handoff" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("flow_stage.py finish", writing)
        self.assertIn("canonical actual inventory", handoff)

    def test_standard_explorer_is_the_default_discovery_role(self) -> None:
        policy = (ROOT / ".pi" / "AGENTS.md").read_text(encoding="utf-8")
        normalized_policy = " ".join(policy.split())
        explorer = (ROOT / ".pi" / "agents" / "explorer.md").read_text(
            encoding="utf-8"
        )

        self.assertIn('agent: "explorer"', policy)
        self.assertIn("Never select `deepseek-explorer` automatically", policy)
        self.assertIn("Every nontrivial repository-dependent task", policy)
        self.assertIn("Sol autonomously chooses", policy)
        self.assertIn("Trust cited routine facts", policy)
        self.assertIn("do not repeat delegated searches", normalized_policy)
        self.assertIn("name: explorer", explorer)
        self.assertIn("model: openai-codex/gpt-5.6-luna", explorer)
        self.assertIn("default Pi role", explorer)
        self.assertFalse((ROOT / ".pi" / "agents" / "deepseek-explorer.md").exists())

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

    @staticmethod
    def _load_chain(name: str) -> dict:
        path = ROOT / ".pi" / "chains" / name
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise AssertionError(f"{name} must contain an object")
        return value


if __name__ == "__main__":
    unittest.main()
