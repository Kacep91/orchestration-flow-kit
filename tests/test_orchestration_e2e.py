#!/usr/bin/env python3
"""One compact deterministic fast/guarded lifecycle check."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
for relative in (
    "skills/writing-plans/scripts",
    "skills/handoff/scripts",
    "skills/code-reviewer/scripts",
):
    sys.path.insert(0, str(ROOT / relative))

import render_worker_packet as packet_renderer  # noqa: E402
import update_review_packet as handoff  # noqa: E402
import validate_review_lane_result as review_validator  # noqa: E402
import validate_worker_result as worker_validator  # noqa: E402


class OrchestrationLifecycleTests(unittest.TestCase):
    def test_task_packet_result_inventory_handoff_and_advisory_gate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="orchestration-e2e-") as directory:
            root = Path(directory)
            task_path = root / "task.json"
            packet_path = root / "worker.packet.md"
            result_path = root / "worker.result.json"
            actual_path = root / "actual-files0"
            accepted_path = root / "accepted.json"
            diff_path = root / "current.diff"
            reviewer_packet = root / "reviewer.task.md"
            task = {
                "schema": "ofk.task.v2",
                "task_id": "e2e-task",
                "revision": 4,
                "flow_mode": "guarded",
                "approval": "OWNER_OVERRIDE",
                "goal": "Prove the bounded lifecycle",
                "package": {
                    "id": "P1",
                    "owner": "luna-worker",
                    "write_allowlist": ["README.md"],
                },
                "checks": [{"id": "C1", "command": "python3 -B -m unittest"}],
            }
            task_path.write_text(json.dumps(task), encoding="utf-8")

            packet_renderer.render_to_path("initial", task_path, "P1", packet_path)
            self.assertIn("Flow Mode: guarded", packet_path.read_text(encoding="utf-8"))

            result = {
                "schema": "ofk.worker-result.v2",
                "task_id": "e2e-task",
                "revision": 4,
                "package_id": "P1",
                "status": "passed",
                "actual_changed_files": ["README.md"],
                "delivered_behavior": "The lifecycle keeps task identity intact",
                "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
                "assumptions": [],
                "residual_risks": [],
                "unrelated_failures": [],
                "warnings": [],
            }
            result_path.write_text(json.dumps(result), encoding="utf-8")
            actual_path.write_bytes(b"README.md\0")
            accepted = worker_validator.validate_result(task_path, result_path, "P1", actual_path)
            worker_validator._atomic_emit(accepted_path, accepted)
            self.assertEqual(json.loads(accepted_path.read_text())["actual_changed_files"], ["README.md"])

            diff_path.write_text("--- a/README.md\n+++ b/README.md\n", encoding="utf-8")
            handoff.update_structured_packet(
                reviewer_packet,
                task_path,
                accepted_path,
                diff_path,
                {
                    "Relevant Contracts And Callers": "worker validator contract",
                    "Browser Evidence": "NOT APPLICABLE",
                    "Known Gaps And Risks": "Missing fact: NONE",
                },
            )
            self.assertIn("README.md", reviewer_packet.read_text(encoding="utf-8"))

            report = {
                "schema": review_validator.SCHEMA,
                "kind": "code_review",
                "task_id": "e2e-task",
                "revision": 4,
                "round": 1,
                "mode": "simple",
                "lane": "sol",
                "findings": [],
                "verdict": "APPROVED",
            }
            gate = review_validator.validate_group(
                {
                    "task_id": "e2e-task",
                    "revision": 4,
                    "round": 1,
                    "mode": "guarded",
                    "route": "native",
                    "lanes": {"sol": {"report": report}},
                }
            )
            self.assertEqual(gate["status"], "accepted")

            fast = review_validator.validate_group(
                {"task_id": "e2e-task", "revision": 4, "mode": "fast"}
            )
            self.assertEqual(fast["status"], "accepted")


if __name__ == "__main__":
    unittest.main()
