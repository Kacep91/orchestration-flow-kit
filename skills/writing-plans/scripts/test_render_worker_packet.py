#!/usr/bin/env python3
"""Focused tests for the deterministic worker packet renderer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import render_worker_packet as renderer


ROOT = Path(__file__).resolve().parent
CLI = ROOT / "render_worker_packet.py"


class WorkerPacketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="worker-packet-test-")
        self.root = Path(self.temp_dir.name)
        self.initial_input = self.root / "initial.json"
        self.initial_output = self.root / "worker.md"
        self.retry_input = self.root / "retry.json"
        self.retry_output = self.root / "retry.md"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def initial_payload(self) -> dict[str, object]:
        return {
            "package": {
                "validation": [
                    "python3 -B -m unittest discover",
                    "python3 quick_validate.py",
                ],
                "steps": ["read guidance", "implement renderer", "run checks"],
                "evidence": ["/z/evidence.md", "/a/plan.md"],
                "scope": {
                    "non_scope": ["provider changes", "dependencies"],
                    "read_context": ["/z/context.md", "/a/AGENTS.md"],
                    "write_allowlist": ["/z/scripts/*", "/a/SKILL.md"],
                },
                "contracts": ["retry is compact", "output is atomic"],
                "objective": "Render one bounded worker package",
                "id": "worker-packets",
            },
            "owner": "luna-worker",
        }

    def retry_payload(self) -> dict[str, object]:
        return {
            "owner": "luna-worker",
            "fingerprint": "worker-packets|unittest|assertion|renderer",
            "latest_validation_evidence": [
                "python3 quick_validate.py: PASS",
                "python3 -B -m unittest: FAIL at renderer",
            ],
            "changed_diff": "--- a/old\n+++ b/new\n@@\n-old\n+new\n",
            "revised_hypothesis": "The retry serializer needs a stable field order",
            "consecutive_count": 2,
        }

    def write_json(self, path: Path, value: object) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def run_cli(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-B", str(CLI), *args],
            text=True,
            capture_output=True,
            env=environment,
            cwd=cwd,
        )

    def test_initial_render_is_deterministic_and_sorts_only_unordered_lists(self) -> None:
        first = renderer.render_initial(self.initial_payload())
        reordered = self.initial_payload()
        reordered_package = dict(reversed(list(reordered["package"].items())))  # type: ignore[union-attr]
        reordered["package"] = reordered_package
        reordered_package["scope"] = dict(reversed(list(reordered_package["scope"].items())))  # type: ignore[index]
        second = renderer.render_initial(reordered)

        self.assertEqual(first, second)
        self.assertLess(first.index("/a/SKILL.md"), first.index("/z/scripts/*"))
        self.assertLess(first.index("/a/plan.md"), first.index("/z/evidence.md"))
        self.assertLess(
            first.index("python3 -B -m unittest discover"),
            first.index("python3 quick_validate.py"),
        )
        self.assertLess(first.index("read guidance"), first.index("implement renderer"))
        self.assertLess(first.index("implement renderer"), first.index("run checks"))
        self.assertNotIn("Waves", first)
        self.assertNotIn("Ledger", first)
        self.assertTrue(first.startswith(renderer.INITIAL_HEADER))

    def test_cli_initial_and_retry_are_end_to_end_and_retry_is_compact(self) -> None:
        self.write_json(self.initial_input, self.initial_payload())
        result = self.run_cli(
            "--mode",
            "initial",
            "--input",
            str(self.initial_input),
            "--output",
            str(self.initial_output),
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        self.write_json(self.retry_input, self.retry_payload())
        result = self.run_cli(
            "retry",
            "--input",
            str(self.retry_input),
            "--initial-package",
            str(self.initial_output),
            "--output",
            str(self.retry_output),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        retry = self.retry_output.read_text(encoding="utf-8")
        initial = self.initial_output.read_text(encoding="utf-8")
        self.assertLess(len(retry), len(initial))
        self.assertIn("Failure Fingerprint", retry)
        self.assertIn("Latest Validation Evidence", retry)
        self.assertIn("Changed Diff", retry)
        self.assertIn("Revised Hypothesis", retry)
        self.assertIn("Consecutive Count", retry)
        self.assertNotIn("### Scope", retry)
        self.assertNotIn("### Contracts", retry)
        self.assertNotIn("### Ordered Steps", retry)
        self.assertNotIn("Render one bounded worker package", retry)

    def test_diff_reference_is_supported_without_embedding_diff_content(self) -> None:
        payload = self.retry_payload()
        del payload["changed_diff"]
        payload["diff_reference"] = "/tmp/current.diff"
        rendered = renderer.render_retry(payload, expected_owner="luna-worker")
        self.assertIn("Reference: /tmp/current.diff", rendered)
        self.assertNotIn("```diff", rendered)

    def test_duplicate_unknown_empty_and_volatile_input_is_rejected(self) -> None:
        cases = [
            ('{"owner":"luna-worker","owner":"other"}', "duplicate JSON key"),
            (json.dumps({**self.initial_payload(), "waves": []}), "unknown initial key"),
            (json.dumps({**self.initial_payload(), "timestamp": "now"}), "volatile metadata"),
        ]
        for raw, message in cases:
            with self.subTest(message=message):
                self.initial_input.write_text(raw, encoding="utf-8")
                result = self.run_cli(
                    "initial",
                    "--input",
                    str(self.initial_input),
                    "--output",
                    str(self.initial_output),
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(self.initial_output.exists())

        empty = self.initial_payload()
        empty["package"]["objective"] = "   "  # type: ignore[index]
        with self.assertRaisesRegex(renderer.PacketError, "must not be empty"):
            renderer.render_initial(empty)

    def test_retry_rejects_scope_contract_replacement_and_bad_state(self) -> None:
        for update in (
            {**self.retry_payload(), "scope": {}},
            {**self.retry_payload(), "contracts": ["replacement"]},
            {**self.retry_payload(), "changed_diff": "diff", "diff_reference": "/tmp/diff"},
            {key: value for key, value in self.retry_payload().items() if key != "changed_diff"},
        ):
            with self.subTest(update=update):
                with self.assertRaises(renderer.PacketError):
                    renderer.render_retry(update, expected_owner="luna-worker")

        reset = self.retry_payload()
        reset["consecutive_count"] = 0
        with self.assertRaisesRegex(renderer.PacketError, "reset_reason"):
            renderer.render_retry(reset, expected_owner="luna-worker")

        mismatch = self.retry_payload()
        mismatch["owner"] = "other-worker"
        with self.assertRaisesRegex(renderer.PacketError, "does not match"):
            renderer.render_retry(mismatch, expected_owner="luna-worker")

    def test_atomic_write_failure_preserves_existing_output_and_cleans_temp(self) -> None:
        self.initial_output.write_text("accepted previous packet\n", encoding="utf-8")
        before = self.initial_output.read_bytes()
        with mock.patch.object(renderer.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                renderer.atomic_write(self.initial_output, "new packet\n")
        self.assertEqual(self.initial_output.read_bytes(), before)
        self.assertEqual(list(self.root.glob(f".{self.initial_output.name}.*")), [])

    def test_unit_rejects_hard_link_output_collision_without_changes(self) -> None:
        self.write_json(self.initial_input, self.initial_payload())
        output_alias = self.root / "input-alias.json"
        os.link(self.initial_input, output_alias)
        before = self.initial_input.read_bytes()

        with self.assertRaisesRegex(renderer.PacketError, "collides with input JSON"):
            renderer.render_to_path("initial", self.initial_input, output_alias)

        self.assertEqual(self.initial_input.read_bytes(), before)
        self.assertEqual(output_alias.read_bytes(), before)
        self.assertEqual(list(self.root.glob(f".{output_alias.name}.*")), [])

    def test_cli_rejects_relative_absolute_input_alias_without_changes(self) -> None:
        self.write_json(self.initial_input, self.initial_payload())
        before = self.initial_input.read_bytes()

        result = self.run_cli(
            "initial",
            "--input",
            self.initial_input.name,
            "--output",
            str(self.initial_input.resolve()),
            cwd=self.root,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("collides with input JSON", result.stderr)
        self.assertEqual(self.initial_input.read_bytes(), before)
        self.assertEqual(list(self.root.glob(f".{self.initial_input.name}.*")), [])

    def test_cli_retry_rejects_initial_package_alias_without_changes(self) -> None:
        self.initial_output.write_text(
            renderer.render_initial(self.initial_payload()),
            encoding="utf-8",
        )
        self.write_json(self.retry_input, self.retry_payload())
        initial_before = self.initial_output.read_bytes()
        retry_before = self.retry_input.read_bytes()

        result = self.run_cli(
            "--mode",
            "retry",
            "--input",
            str(self.retry_input.resolve()),
            "--initial-package",
            self.initial_output.name,
            "--output",
            str(self.initial_output.resolve()),
            cwd=self.root,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("collides with initial package", result.stderr)
        self.assertEqual(self.initial_output.read_bytes(), initial_before)
        self.assertEqual(self.retry_input.read_bytes(), retry_before)
        self.assertEqual(list(self.root.glob(f".{self.initial_output.name}.*")), [])

    def test_cli_validation_failure_does_not_replace_existing_retry_output(self) -> None:
        self.retry_output.write_text("accepted previous retry\n", encoding="utf-8")
        before = self.retry_output.read_bytes()
        self.write_json(self.retry_input, {**self.retry_payload(), "scope": {}})
        result = self.run_cli(
            "--mode",
            "retry",
            "--input",
            str(self.retry_input),
            "--initial-package",
            str(self.initial_output),
            "--output",
            str(self.retry_output),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.retry_output.read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
