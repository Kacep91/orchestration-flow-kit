#!/usr/bin/env python3
"""One compact deterministic fast/guarded lifecycle check."""

from __future__ import annotations

import json
import os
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

import flow_stage  # noqa: E402
import update_review_packet as handoff  # noqa: E402
import validate_review_lane_result as review_validator  # noqa: E402
import validate_worker_result as worker_validator  # noqa: E402


class OrchestrationLifecycleTests(unittest.TestCase):
    def test_task_packet_result_inventory_handoff_and_advisory_gate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="orchestration-e2e-") as directory:
            root = Path(directory)
            task_path = root / "task.json"
            stage_dir = root / "stage"
            baseline_path = stage_dir / "baseline.json"
            packet_path = stage_dir / "worker.packet.md"
            result_path = root / "worker.result.json"
            actual_path = stage_dir / "actual-files0"
            accepted_path = stage_dir / "accepted.json"
            diff_path = stage_dir / "current.diff"
            telemetry_path = stage_dir / "stage.jsonl"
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
            (root / "README.md").write_text("before\n", encoding="utf-8")
            previous_cwd = Path.cwd()
            os.chdir(root)
            self.addCleanup(os.chdir, previous_cwd)

            started = flow_stage.start_stage(
                task_path,
                "P1",
                baseline_path,
                packet_path,
                telemetry_path,
            )
            self.assertEqual(started["command"], "start")
            self.assertIn("Flow Mode: guarded", packet_path.read_text(encoding="utf-8"))
            self.assertIn(
                "known-independent read-only tool calls",
                packet_path.read_text(encoding="utf-8"),
            )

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
            (root / "README.md").write_text("after\n", encoding="utf-8")
            finished = flow_stage.finish_stage(
                task_path,
                "P1",
                baseline_path,
                diff_path,
                actual_path,
                result_path,
                telemetry_path,
                accepted_path,
            )
            self.assertEqual(finished["command"], "finish")
            self.assertEqual(finished["result_status"], "passed")
            self.assertEqual(json.loads(accepted_path.read_text())["actual_changed_files"], ["README.md"])
            events = [json.loads(line) for line in telemetry_path.read_text().splitlines()]
            self.assertEqual([event["event"] for event in events], ["start", "finish"])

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
                "mode": "ordinary",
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
                    "route": "opencode",
                    "lanes": {
                        "sol": {"report": report},
                        "deepseek": {
                            "report": {
                                **report,
                                "lane": "deepseek",
                            },
                            "metadata": {
                                "status": "success",
                                "exit_code": 0,
                                "output_published": True,
                                "model": "opencode-go/deepseek-v4-pro",
                                "response": {
                                    "api": "pi-messages",
                                    "provider": "opencode-go",
                                    "model": "deepseek-v4-pro",
                                    "stopReason": "stop",
                                },
                            },
                        },
                    },
                }
            )
            self.assertEqual(gate["status"], "accepted")

            fast = review_validator.validate_group(
                {
                    "task_id": "e2e-task",
                    "revision": 4,
                    "mode": "fast",
                    "lanes": {"sol": {"report": {**report, "mode": "simple"}}},
                }
            )
            self.assertEqual(fast["status"], "accepted")


if __name__ == "__main__":
    unittest.main()
