#!/usr/bin/env python3
"""Structural checks for the Pi policy tree (read-only, no agents, no models).

Proves only structure: links and anchors resolve, route tables match profile
frontmatter, removed files are not referenced, DeepSeek has no review lane.
It says nothing about whether the rules are good; review owns meaning.

    python3 -B test_policy_structure.py [--policy-root /abs/pi/agent]
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("PI_POLICY_ROOT") or Path(__file__).resolve().parents[3])
POLICY_FILES = [
    "AGENTS.md",
    "skills/writing-plans/SKILL.md",
    "skills/handoff/SKILL.md",
    "skills/claude-review/SKILL.md",
    "skills/claude-review/references/nonzero-exit-diagnosis.md",
    "skills/claude-review/references/opt-in-image-packets.md",
    "skills/code-reviewer/SKILL.md",
    "skills/code-reviewer/references/quality-lens.md",
    "skills/test-writer/SKILL.md",
]
REMOVED = [
    "writing-plans/references/tests-and-baseline.md",
    "writing-plans/references/author-routes.md",
    "writing-plans/references/acceptance-verification.md",
    "writing-plans/references/recovery.md",
    "#native-test-authorship",
    "#parallel-code-and-test-evidence",
    "#review-route-and-group-selection",
    "#предварительный-glm-проход",
    "#glm-go-repair-screening",
    "test_review_policy.py",
]
LINK = re.compile(r"\]\(([^)\s]+)\)")
PROFILE_LINK = re.compile(r"(?<!\\)\[`([^`]+)`\]\(([^)]+)\)")
MODEL_ID = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+$")
ABS_PATH = re.compile(r"(/Users/[^\s`'\")]+?\.md)(#[\w-]+)?")
EXPECTED_AUTHOR_ROLES = {
    "Main session": [],
    "Implementation": ["worker"],
    "Complex implementation": ["super-worker"],
    "Simple scouting": ["fast-explorer"],
    "Code research": ["explorer"],
    "Deep code research": ["hard-explorer"],
    "Plan draft": ["Plan"],
    "Plan draft review": ["plan-reviewer"],
    "Docs": ["docs-reader", "docs-updater"],
    "Tests only": ["test-worker"],
    "Explicit Astra implementation": ["astra-worker"],
    "Plan simplicity advice": ["plan-simplicity"],
    "Blocker advice": ["astra-resolver"],
    "General-purpose": ["general-purpose"],
}
EXPECTED_REVIEW_TIERS = {
    "Light": ["simple-code-reviewer"],
    "Medium": [],
    "Strong": ["astra-reviewer"],
    "Plan artifact": [],
}


def slug(heading: str) -> str:
    text = heading.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s", "-", text)


def anchors(path: Path) -> set[str]:
    found = set()
    for line in path.read_text().splitlines():
        match = re.match(r"#{1,6}\s+(.*)", line)
        if match:
            found.add(slug(match.group(1)))
    return found


def listed(value: str) -> set[str]:
    """A one-line frontmatter list such as ``[model, thinking]`` as a set."""
    return {part.strip() for part in value.strip("[]").split(",") if part.strip()}


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text()
    if not text.startswith("---"):
        return {}
    block = text.split("---", 2)[1]
    return {k.strip(): v.strip() for k, v in (line.split(":", 1) for line in block.splitlines() if ":" in line)}


def profiles() -> list[Path]:
    return sorted(p for p in (ROOT / "agents").glob("*.md"))


def table_rows(text: str, header_word: str) -> list[list[str]]:
    rows, inside = [], False
    for line in text.splitlines():
        if line.startswith("|") and header_word in line:
            inside = True
            continue
        if inside:
            if not line.startswith("|"):
                break
            if set(line.replace("|", "").strip()) <= {"-", " "}:
                continue
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


class Links(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self) -> None:
        for name in POLICY_FILES:
            source = ROOT / name
            for target in LINK.findall(source.read_text()):
                if re.match(r"[a-z]+:", target):
                    continue
                file_part, _, anchor = target.partition("#")
                resolved = (source.parent / file_part).resolve() if file_part else source
                with self.subTest(file=name, link=target):
                    self.assertTrue(resolved.exists(), f"{name}: missing link target {target}")
                    if anchor and resolved.suffix == ".md":
                        self.assertIn(anchor, anchors(resolved), f"{name}: missing anchor {target}")

    def test_absolute_paths_in_profiles_exist(self) -> None:
        for profile in profiles():
            for path, anchor in ABS_PATH.findall(profile.read_text()):
                with self.subTest(profile=profile.name, path=path):
                    target = Path(path)
                    self.assertTrue(target.exists(), f"{profile.name}: missing {path}")
                    if anchor:
                        self.assertIn(anchor[1:], anchors(target))

    def test_removed_files_and_anchors_are_not_referenced(self) -> None:
        texts = {name: (ROOT / name).read_text() for name in POLICY_FILES}
        texts.update({f"agents/{p.name}": p.read_text() for p in profiles()})
        for name, text in texts.items():
            for removed in REMOVED:
                with self.subTest(file=name, removed=removed):
                    self.assertNotIn(removed, text)
        for removed in REMOVED[:4]:
            self.assertFalse((ROOT / "skills" / removed).exists(), f"{removed} should be gone")


class Routes(unittest.TestCase):
    def check_profile_rows(self, rows: list[list[str]], expected: dict[str, list[str]],
                           source: str) -> None:
        self.assertTrue(rows, f"{source}: route table not found")
        roles = [row[0] for row in rows]
        self.assertCountEqual(roles, expected, f"{source}: unexpected role rows {roles}")
        all_models = sorted({frontmatter(p).get("model", "").strip()
                             for p in sorted((ROOT / "agents").glob("*.md"))} - {""})
        for row in rows:
            role = row[0]
            cell = " ".join(row[1:])
            self.assertNotIn("<!--", cell, f"{source}/{role}: commented link in table cell")
            links = PROFILE_LINK.findall(cell)
            names = [name for name, _ in links]
            self.assertCountEqual(names, expected[role],
                                  f"{source}/{role}: profiles {names} != {expected[role]}")
            remainder = PROFILE_LINK.sub("", cell)
            if (source, role) == ("handoff", "Plan artifact"):
                remainder = remainder.replace("`incomplete`", "", 1)
            if (source, role) == ("writing-plans", "Main session"):
                remainder = remainder.replace("`extensions/fast-explorer-router.ts`", "", 1)
            self.assertNotIn("`", remainder,
                             f"{source}/{role}: backticks outside profile links in {cell!r}")
            for model in all_models:
                self.assertNotIn(model, cell,
                                 f"{source}/{role}: model ID {model} must not be duplicated in the table")
            for name, target in links:
                path = ROOT / "agents" / f"{name}.md"
                self.assertEqual(target, f"../../agents/{name}.md",
                                 f"{source}/{role}: wrong link target for {name}: {target}")
                self.assertTrue(path.exists(), f"{source}/{role}: missing profile {name}")
                model = frontmatter(path).get("model", "").strip()
                self.assertTrue(model, f"{source}/{role}: {name} has empty frontmatter model")
                self.assertRegex(model, MODEL_ID,
                                 f"{source}/{role}: {name} model {model!r} is not a model ID")

    def test_author_table_matches_profiles(self) -> None:
        text = (ROOT / "skills/writing-plans/SKILL.md").read_text()
        self.assertIn("| Role | Profile |", text, "writing-plans: author table header changed")
        rows = table_rows(text, "Profile")
        self.check_profile_rows(rows, EXPECTED_AUTHOR_ROLES, "writing-plans")

    def test_review_table_matches_profiles_and_excludes_deepseek(self) -> None:
        text = (ROOT / "skills/handoff/SKILL.md").read_text()
        self.assertIn("| Tier | Lane(s) |", text, "handoff: review table header changed")
        rows = table_rows(text, "Lane")
        self.check_profile_rows(rows, EXPECTED_REVIEW_TIERS, "handoff")
        self.assertNotIn("deepseek", " ".join(" ".join(r) for r in rows).lower())
        for name in ("simple-code-reviewer", "code-reviewer", "astra-reviewer", "code-reviewer-prepass",
                     "simplicity-review-prepass"):
            self.assertTrue((ROOT / "agents" / f"{name}.md").exists(), name)

    def test_deepseek_routes_are_the_exact_test_general_and_prepass_set(self) -> None:
        """DeepSeek has four jobs: tests-only authorship, general-purpose work and two advisory mini-reviews.

        The tests-only author runs low; general-purpose runs high on OpenCode Go
        with model and thinking locked; the general mini-review runs high and the
        simplification one max, both read-only, with model, effort and context
        inheritance locked. None is a canonical reviewer, so canonical route
        tables never name them.
        """
        go_model = "opencode-go/deepseek-v4.1-flash"
        cc_model = "command-code/deepseek/deepseek-v4.1-flash"
        with_deepseek = sorted(p.name for p in profiles()
                               if "deepseek" in frontmatter(p).get("model", "").lower())
        self.assertEqual(with_deepseek, ["code-reviewer-prepass.md", "general-purpose.md",
                                         "simplicity-review-prepass.md", "test-worker.md"])
        general = frontmatter(ROOT / "agents/general-purpose.md")
        self.assertEqual((general.get("model"), general.get("thinking")), (go_model, "high"))
        self.assertIn("model", listed(general.get("locked", "")))
        self.assertIn("thinking", listed(general.get("locked", "")))
        author = frontmatter(ROOT / "agents/test-worker.md")
        self.assertEqual((author.get("model"), author.get("thinking")), (cc_model, "low"))
        self.assertEqual(author.get("inherit_context"), "false")
        self.assertIn("thinking", listed(author.get("locked", "")))
        self.assertIn("inherit_context", listed(author.get("locked", "")))
        for name, model, effort in (("code-reviewer-prepass.md", go_model, "high"),
                                    ("simplicity-review-prepass.md", go_model, "max")):
            prepass = frontmatter(ROOT / "agents" / name)
            with self.subTest(profile=name):
                self.assertEqual((prepass.get("model"), prepass.get("thinking")), (model, effort))
                self.assertEqual(prepass.get("inherit_context"), "false")
                self.assertEqual(listed(prepass.get("locked", "")), {"model", "thinking", "inherit_context"})
                self.assertFalse({"write", "edit", "bash"} & listed(prepass.get("tools", "")),
                                 f"{name}: the advisory mini-review must be read-only")
        review_rows = " ".join(" ".join(row) for row in
                               table_rows((ROOT / "skills/handoff/SKILL.md").read_text(), "Lane"))
        self.assertNotIn("test-worker", review_rows)
        self.assertNotIn("code-reviewer-prepass", review_rows)
        self.assertNotIn("simplicity-review-prepass", review_rows)
        for name in ("simple-code-reviewer", "code-reviewer", "astra-reviewer"):
            self.assertNotIn("deepseek", frontmatter(ROOT / "agents" / f"{name}.md").get("model", "").lower(),
                             f"{name} is a canonical reviewer and must not use DeepSeek")

    def test_automation_drops_fast_modes_glm_5_4_and_kimi(self) -> None:
        """Subscription quota is spent on ordinary DeepSeek and GLM 5.3 lines only.

        The owner removed Fast/Ultrafast launches, GLM 5.4, Kimi and premortem from
        automation. Plan drafts use Sol 6.2 high; the draft-only plan-reviewer uses
        OpenCode Go GLM 5.3 max by default. Any reappearance is a routing error.
        """
        for profile in profiles():
            model = frontmatter(profile).get("model", "")
            with self.subTest(profile=profile.name):
                self.assertNotRegex(model, r"-(?:ultra)?fast\b", f"{profile.name}: Fast modes are removed")
                self.assertNotIn("glm-5.4", model.lower(), f"{profile.name}: GLM 5.4 is removed")
                self.assertNotIn("kimi", model.lower(), f"{profile.name}: Kimi is removed")
                self.assertFalse(profile.name.startswith("premortem"),
                                 f"{profile.name}: premortem profiles are removed")
        self.assertFalse((ROOT / "skills/technical-premortem").exists(),
                         "the premortem skill is removed")
        expected = {
            "Plan": ("openai-codex/gpt-6.2-sol", "high"),
            "plan-simplicity": ("openai-codex/gpt-6.3-astra", "medium"),
            "astra-resolver": ("openai-codex/gpt-6.3-astra", "medium"),
            "architecture-review-prepass": ("openai-codex/gpt-6.3-astra", "medium"),
            "general-purpose": ("opencode-go/deepseek-v4.1-flash", "high"),
            "plan-reviewer": ("opencode-go/glm-5.3", "max"),
        }
        for name, (model, thinking) in expected.items():
            fm = frontmatter(ROOT / "agents" / f"{name}.md")
            with self.subTest(profile=name):
                self.assertEqual((fm.get("model"), fm.get("thinking")), (model, thinking))

    def test_astra_worker_locks_model_thinking_and_context(self) -> None:
        fm = frontmatter(ROOT / "agents/astra-worker.md")
        self.assertEqual((fm.get("model"), fm.get("thinking")), ("openai-codex/gpt-6.3-astra", "medium"))
        self.assertEqual(fm.get("inherit_context"), "false")
        self.assertEqual(listed(fm.get("locked", "")), {"model", "thinking", "inherit_context"})


class Content(unittest.TestCase):
    def test_test_worker_uses_the_general_test_writer_skill(self) -> None:
        profile = (ROOT / "agents/test-worker.md").read_text()
        self.assertIn("../skills/test-writer/SKILL.md", profile)

    def test_owner_decisions_section_is_named_consistently(self) -> None:
        for name in ("AGENTS.md", "skills/writing-plans/SKILL.md", "agents/worker.md", "agents/super-worker.md",
                     "agents/test-worker.md", "skills/handoff/SKILL.md"):
            self.assertIn("## Решения владельца", (ROOT / name).read_text(), name)

    def test_premortem_is_removed_everywhere(self) -> None:
        self.assertFalse((ROOT / "skills/technical-premortem").exists(),
                         "premortem skill directory must be gone")
        texts = {name: (ROOT / name).read_text() for name in POLICY_FILES}
        texts.update({f"agents/{p.name}": p.read_text() for p in profiles()})
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertNotIn("premortem", text.lower(), f"{name}: premortem must not be referenced")

    def test_read_only_profiles_carry_the_codemode_ban(self) -> None:
        for profile in profiles():
            fm = frontmatter(profile)
            tools = fm.get("tools", "")
            if "codemode" in tools and "write" not in tools and "edit" not in tools:
                with self.subTest(profile=profile.name):
                    self.assertIn("models.*", profile.read_text())


def main(argv: list[str]) -> None:
    global ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy-root")
    args, rest = parser.parse_known_args(argv)
    if args.policy_root:
        ROOT = Path(args.policy_root).resolve()
    unittest.main(argv=[sys.argv[0], *rest])


if __name__ == "__main__":
    main(sys.argv[1:])
