#!/usr/bin/env python3
"""Focused tests for the single-task worker packet renderer."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import render_worker_packet as renderer


class WorkerPacketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="worker-packet-test-")
        self.root = Path(self.temp_dir.name)
        self.task = self.root / "task.json"
        self.packet = self.root / "worker.md"
        self.retry = self.root / "retry.json"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def task_payload(self, *, flow_mode: str = "fast") -> dict[str, object]:
        payload = {
            "schema": "ofk.task.v2",
            "task_id": "single-task",
            "revision": 4,
            "flow_mode": flow_mode,
            "goal": "Exercise the bounded worker flow",
            "package": {
                "id": "P1",
                "owner": "luna-worker",
                "write_allowlist": ["README.md"],
            },
            "checks": [{"id": "C1", "command": "python3 -B check.py"}],
        }
        if flow_mode != "fast":
            payload["approval"] = "OWNER_OVERRIDE"
        return payload

    def write_json(self, path: Path, value: object) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_initial_render_uses_one_task_and_defaults_fast(self) -> None:
        payload = self.task_payload()
        del payload["flow_mode"]
        self.write_json(self.task, payload)

        packet = renderer.render_contract_initial(self.task, "P1")

        self.assertTrue(packet.startswith("Protocol: ofk.worker-result.v2\n\n"))
        self.assertIn('"task_id": "single-task"', packet)
        self.assertIn('"actual_changed_files": [', packet)
        self.assertIn("- Flow Mode: fast", packet)
        self.assertIn("### Acceptance Criteria", packet)
        self.assertIn("AC-1: Exercise the bounded worker flow", packet)
        self.assertIn("### Evidence", packet)
        self.assertIn("C1: python3 -B check.py", packet)
        self.assertIn("batch the remaining known-independent read-only tool calls", packet)
        self.assertIn("dependent calls, writes, and checks sequential", packet)
        self.assertIn("do not reread them", packet)
        self.assertIn("- task.json", packet)
        self.assertIn("flow_stage.py finish` reruns every declared check", packet)
        self.assertNotIn(".tasks/plan.md", packet)
        self.assertNotIn("approved-contract", packet)

    def test_flow_mode_is_carried_without_review_ceremony(self) -> None:
        self.write_json(self.task, self.task_payload(flow_mode="guarded"))
        packet = renderer.render_contract_initial(self.task, "P1")
        self.assertIn("- Flow Mode: guarded", packet)

    def test_retry_has_no_worker_count_and_requires_canonical_initial_packet(self) -> None:
        self.write_json(self.task, self.task_payload())
        self.packet.write_text(renderer.render_contract_initial(self.task, "P1"), encoding="utf-8")
        self.write_json(
            self.retry,
            {
                "owner": "luna-worker",
                "fingerprint": "C1|assertion|check.py",
                "latest_validation_evidence": ["check.py: failed"],
                "changed_diff": "--- a/README.md\n+++ b/README.md\n",
                "revised_hypothesis": "The check used stale input",
            },
        )
        rendered = renderer.render_retry(self.task, "P1", self.retry, self.packet)
        self.assertIn("## Retry Delta", rendered)
        self.assertNotIn("consecutive_count", rendered)

        self.packet.write_text("foreign packet\n", encoding="utf-8")
        with self.assertRaisesRegex(renderer.PacketError, "canonical"):
            renderer.render_retry(self.task, "P1", self.retry, self.packet)

    def test_initial_and_retry_share_the_pure_initial_renderer(self) -> None:
        from unittest import mock

        self.write_json(self.task, self.task_payload())
        self.packet.write_text(renderer.render_contract_initial(self.task, "P1"), encoding="utf-8")
        self.write_json(
            self.retry,
            {
                "owner": "luna-worker",
                "fingerprint": "C1|assertion|check.py",
                "latest_validation_evidence": ["check.py: failed"],
                "diff_reference": "stage/current.diff",
                "revised_hypothesis": "The check used stale input",
            },
        )

        with mock.patch.object(
            renderer, "_render_initial_packet", wraps=renderer._render_initial_packet
        ) as render_initial:
            renderer.render_contract_initial(self.task, "P1")
            renderer.render_retry(self.task, "P1", self.retry, self.packet)

        self.assertEqual(render_initial.call_count, 2)

    def test_atomic_write_failure_preserves_existing_output(self) -> None:
        self.packet.write_text("accepted previous packet\n", encoding="utf-8")
        before = self.packet.read_bytes()
        from unittest import mock

        with mock.patch.object(renderer.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                renderer.atomic_write(self.packet, "new packet\n")
        self.assertEqual(self.packet.read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
