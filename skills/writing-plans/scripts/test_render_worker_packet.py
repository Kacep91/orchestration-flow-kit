#!/usr/bin/env python3
"""Focused tests for the contract-only worker packet renderer."""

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
REPO_ROOT = ROOT.parents[2]
CLI = ROOT / "render_worker_packet.py"


class WorkerPacketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="worker-packet-test-")
        self.root = Path(self.temp_dir.name)
        self.contract_path = self.root / "contract.json"
        self.approved_path = self.root / "approved-contract.json"
        self.retry_input = self.root / "retry.json"
        self.initial_output = self.root / "initial.md"
        self.retry_output = self.root / "retry.md"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def package(self, package_id: str, *, owner: str = "luna-worker") -> dict[str, object]:
        return {
            "id": package_id,
            "owner": owner,
            "objective": f"Implement {package_id}",
            "scope": {
                "write_allowlist": [
                    "skills/writing-plans/scripts/render_worker_packet.py",
                    "skills/writing-plans/scripts/task_contract.py",
                ],
                "read_context": ["skills/writing-plans/scripts/validate_worker_result.py"],
                "non_scope": ["dependencies"],
            },
            "contracts": ["The approved contract is authoritative"],
            "steps": ["read the packet", "implement the change", "run the checks"],
            "evidence": ["approved plan"],
            "validation": [
                {"id": f"CHK-{package_id}-B", "command": "python3 -B b_check.py"},
                {"id": f"CHK-{package_id}-A", "command": "python3 -B a_check.py"},
            ],
        }

    def contract_payload(self) -> dict[str, object]:
        return {
            "schema": "ofk.task-contract.v1",
            "task_id": "contract-only-test",
            "revision": 1,
            "goal": "Render contract-bound worker packets",
            "assumptions": ["The standard library is available"],
            "acceptance_criteria": [{"id": "AC-1", "text": "Packets bind to one revision"}],
            "non_scope": ["automatic retries"],
            "packages": [
                self.package("P1"),
                self.package("P2", owner="luna-fast-worker"),
            ],
        }

    def retry_payload(self, *, owner: str = "luna-worker") -> dict[str, object]:
        return {
            "owner": owner,
            "fingerprint": "contract-only-test|check|assertion|renderer",
            "latest_validation_evidence": ["test_renderer.py: FAIL at identity check"],
            "changed_diff": "--- a/old\n+++ b/new\n@@\n-old\n+new\n",
            "revised_hypothesis": "The canonical packet comparison needs to run before publication",
            "consecutive_count": 1,
        }

    def write_json(self, path: Path, value: object) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_contracts(self, value: dict[str, object] | None = None) -> None:
        value = self.contract_payload() if value is None else value
        self.write_json(self.contract_path, value)
        self.write_json(self.approved_path, value)

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-B", str(CLI), *args],
            text=True,
            capture_output=True,
            env=environment,
            cwd=REPO_ROOT,
        )

    def contract_args(self, package_id: str = "P1") -> tuple[str, ...]:
        return (
            "--contract",
            str(self.contract_path),
            "--approved-contract",
            str(self.approved_path),
            "--package-id",
            package_id,
        )

    def test_initial_render_projects_normalized_packages_and_keeps_declared_check_order(self) -> None:
        self.write_contracts()

        packet = renderer.render_contract_initial(self.contract_path, self.approved_path, "P1")

        self.assertTrue(packet.startswith("Protocol: ofk.worker-result.v1\n\n"))
        self.assertIn('"task_id": "contract-only-test"', packet)
        self.assertIn('"revision": 1', packet)
        self.assertIn('"package_id": "P1"', packet)
        self.assertIn("- Owner: luna-worker", packet)
        for entry in self.package("P1")["validation"]:
            self.assertEqual(packet.count(entry["id"]), 1)
            self.assertEqual(packet.count(entry["command"]), 1)
        self.assertNotIn("### Validation", packet)
        self.assertLess(packet.index("CHK-P1-B"), packet.index("CHK-P1-A"))
        self.assertNotIn("legacy", packet.lower())

    def test_two_packages_share_one_approved_revision_without_package_approval(self) -> None:
        self.write_contracts()

        first = renderer.render_contract_initial(self.contract_path, self.approved_path, "P1")
        second = renderer.render_contract_initial(self.contract_path, self.approved_path, "P2")

        self.assertIn('"package_id": "P1"', first)
        self.assertIn('"package_id": "P2"', second)
        self.assertIn('"revision": 1', first)
        self.assertIn('"revision": 1', second)
        self.assertNotIn("approval", first.lower())
        self.assertNotIn("approval", second.lower())
        self.assertNotEqual(first, second)

    def test_cli_requires_contract_inputs_and_rejects_old_input_source(self) -> None:
        self.write_contracts()

        missing_approved = self.run_cli(
            "initial",
            "--contract",
            str(self.contract_path),
            "--package-id",
            "P1",
            "--output",
            str(self.initial_output),
        )
        self.assertNotEqual(missing_approved.returncode, 0)
        self.assertIn("--approved-contract", missing_approved.stderr)
        self.assertFalse(self.initial_output.exists())

        old_input = self.root / "old-input.json"
        self.write_json(old_input, {"owner": "luna-worker"})
        rejected = self.run_cli(
            "initial",
            "--input",
            str(old_input),
            *self.contract_args(),
            "--output",
            str(self.initial_output),
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("--input", rejected.stderr)
        self.assertFalse(self.initial_output.exists())

    def test_same_revision_contract_mutation_is_rejected_before_output(self) -> None:
        original = self.contract_payload()
        self.write_contracts(original)
        self.initial_output.write_text("previous packet\n", encoding="utf-8")
        before = self.initial_output.read_bytes()

        mutated = self.contract_payload()
        mutated["goal"] = "Mutated without a revision bump"
        self.write_json(self.contract_path, mutated)
        rejected = self.run_cli(
            "initial",
            *self.contract_args(),
            "--output",
            str(self.initial_output),
        )

        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("do not match", rejected.stderr)
        self.assertEqual(self.initial_output.read_bytes(), before)

    def test_retry_renders_contract_result_header_after_exact_canonical_match(self) -> None:
        self.write_contracts()
        self.initial_output.write_text(
            renderer.render_contract_initial(self.contract_path, self.approved_path, "P1"),
            encoding="utf-8",
        )
        self.write_json(self.retry_input, self.retry_payload())

        result = self.run_cli(
            "retry",
            *self.contract_args(),
            "--retry-input",
            str(self.retry_input),
            "--initial-package",
            str(self.initial_output),
            "--output",
            str(self.retry_output),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        retry = self.retry_output.read_text(encoding="utf-8")
        self.assertTrue(retry.startswith("Protocol: ofk.worker-result.v1\n\n"))
        self.assertIn('"task_id": "contract-only-test"', retry)
        self.assertIn('"package_id": "P1"', retry)
        self.assertIn("## Retry Delta", retry)
        self.assertIn("## Check IDs", retry)
        for entry in self.package("P1")["validation"]:
            self.assertEqual(retry.count(entry["id"]), 1)
            self.assertEqual(retry.count(entry["command"]), 1)
        self.assertIn("Failure Fingerprint", retry)
        self.assertNotIn("### Objective", retry)

    def test_retry_rejects_foreign_identity_and_content_without_replacing_output(self) -> None:
        self.write_contracts()
        canonical = renderer.render_contract_initial(self.contract_path, self.approved_path, "P1")
        foreign_package = renderer.render_contract_initial(self.contract_path, self.approved_path, "P2")
        self.write_json(self.retry_input, self.retry_payload())

        for name, content in (
            ("foreign-package", foreign_package),
            ("foreign-task", canonical.replace('"contract-only-test"', '"other-task"', 1)),
            ("foreign-revision", canonical.replace('"revision": 1', '"revision": 2', 1)),
            ("foreign-owner", canonical.replace("- Owner: luna-worker", "- Owner: luna-fast-worker", 1)),
            ("changed-content", canonical + "\n"),
        ):
            with self.subTest(name=name):
                initial = self.root / f"{name}.md"
                output = self.root / f"{name}-retry.md"
                initial.write_text(content, encoding="utf-8")
                output.write_text("previous retry\n", encoding="utf-8")
                before = output.read_bytes()
                result = self.run_cli(
                    "retry",
                    *self.contract_args(),
                    "--retry-input",
                    str(self.retry_input),
                    "--initial-package",
                    str(initial),
                    "--output",
                    str(output),
                )

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("canonical", result.stderr)
                self.assertEqual(output.read_bytes(), before)

    def test_retry_rejects_foreign_retry_owner_and_requires_retry_input(self) -> None:
        self.write_contracts()
        self.initial_output.write_text(
            renderer.render_contract_initial(self.contract_path, self.approved_path, "P1"),
            encoding="utf-8",
        )
        missing = self.run_cli(
            "retry",
            *self.contract_args(),
            "--initial-package",
            str(self.initial_output),
            "--output",
            str(self.retry_output),
        )
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("--retry-input", missing.stderr)

        self.write_json(self.retry_input, self.retry_payload(owner="other-worker"))
        rejected = self.run_cli(
            "retry",
            *self.contract_args(),
            "--retry-input",
            str(self.retry_input),
            "--initial-package",
            str(self.initial_output),
            "--output",
            str(self.retry_output),
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("owner", rejected.stderr)
        self.assertFalse(self.retry_output.exists())

    def test_atomic_write_failure_preserves_existing_output_and_cleans_temp(self) -> None:
        self.initial_output.write_text("accepted previous packet\n", encoding="utf-8")
        before = self.initial_output.read_bytes()
        with mock.patch.object(renderer.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                renderer.atomic_write(self.initial_output, "new packet\n")
        self.assertEqual(self.initial_output.read_bytes(), before)
        self.assertEqual(list(self.root.glob(f".{self.initial_output.name}.*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
