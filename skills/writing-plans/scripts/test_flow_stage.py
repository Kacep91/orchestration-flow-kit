#!/usr/bin/env python3
"""Focused tests for the deterministic stage facade."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "skills" / "handoff" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "writing-plans" / "scripts"))

import flow_stage  # noqa: E402


class FlowStageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="flow-stage-test-")
        self.root = Path(self.temp_dir.name)
        self.previous_cwd = Path.cwd()
        os.chdir(self.root)
        self.contract = self.root / "task.json"
        self.baseline = self.root / "stage" / "baseline.json"
        self.packet = self.root / "stage" / "worker.md"
        self.diff = self.root / "stage" / "current.diff"
        self.actual = self.root / "stage" / "actual-files0"
        self.result = self.root / "result.json"
        self.accepted = self.root / "stage" / "accepted.json"
        self.telemetry = self.root / "stage" / "telemetry.jsonl"
        (self.root / "README.md").write_text("before\n", encoding="utf-8")
        self.contract.write_text(
            json.dumps(
                {
                    "schema": "ofk.task.v2",
                    "task_id": "stage-test",
                    "revision": 1,
                    "goal": "exercise the stage facade",
                    "package": {
                        "id": "P1",
                        "owner": "luna-worker",
                        "write_allowlist": ["README.md"],
                        "objective": "exercise the stage facade",
                        "scope": {
                            "write_allowlist": ["README.md"],
                            "read_context": ["task.json"],
                            "non_scope": ["services"],
                        },
                        "contracts": ["one deterministic bundle"],
                        "steps": ["start", "finish"],
                        "evidence": ["focused test"],
                    },
                    "checks": [{"id": "C1", "command": "python3 -B -c 'pass'"}],
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        os.chdir(self.previous_cwd)
        self.temp_dir.cleanup()

    def test_start_returns_context_packet_baseline_and_one_telemetry_event(self) -> None:
        bundle = flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )

        self.assertEqual(bundle["schema"], flow_stage.SCHEMA)
        self.assertEqual(bundle["command"], "start")
        self.assertEqual(bundle["stage"], "implement")
        self.assertFalse((self.root / "SHOULD_NOT_EXIST").exists())
        self.assertEqual(bundle["context"]["task"]["task_id"], "stage-test")
        self.assertFalse(bundle["context"]["repository"]["available"])
        self.assertEqual(bundle["baseline"]["targets"], ["README.md"])
        self.assertTrue(self.baseline.is_file())
        packet = self.packet.read_text(encoding="utf-8")
        self.assertIn("known-independent read-only", packet)
        self.assertEqual(bundle["packet"]["worker_prompt"], packet)
        events = [json.loads(line) for line in self.telemetry.read_text().splitlines()]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "start")
        self.assertEqual(events[0]["stage"], "implement")
        self.assertIn("recorded_at", events[0])

    def test_finish_builds_diff_inventory_and_canonical_result(self) -> None:
        task = json.loads(self.contract.read_text(encoding="utf-8"))
        task["checks"] = [{"id": "C1", "command": "printf 'checked\\n' >> README.md"}]
        self.contract.write_text(json.dumps(task), encoding="utf-8")
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        (self.root / "README.md").write_text("after\n", encoding="utf-8")
        self.result.write_text(
            json.dumps(
                {
                    "schema": "ofk.worker-result.v2",
                    "task_id": "stage-test",
                    "revision": 1,
                    "package_id": "P1",
                    "status": "passed",
                    "actual_changed_files": ["README.md"],
                    "delivered_behavior": "stage artifacts are validated",
                    "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
                    "assumptions": [],
                    "residual_risks": [],
                    "unrelated_failures": [],
                    "warnings": [],
                }
            ),
            encoding="utf-8",
        )

        bundle = flow_stage.finish_stage(
            self.contract,
            "P1",
            self.baseline,
            self.diff,
            self.actual,
            self.result,
            self.telemetry,
            self.accepted,
        )

        self.assertEqual(bundle["command"], "finish")
        self.assertEqual(bundle["stage"], "implement")
        self.assertEqual(bundle["result_status"], "passed")
        self.assertEqual(bundle["inventory"]["actual_changed_files"], ["README.md"])
        self.assertIn("+after", self.diff.read_text(encoding="utf-8"))
        self.assertIn("+checked", self.diff.read_text(encoding="utf-8"))
        self.assertEqual(self.actual.read_bytes(), b"README.md\0")
        self.assertEqual(json.loads(self.accepted.read_text())["schema"], "ofk.worker-result.v2")
        events = [json.loads(line) for line in self.telemetry.read_text().splitlines()]
        self.assertEqual([event["event"] for event in events], ["start", "finish"])
        self.assertEqual([event["stage"] for event in events], ["implement", "implement"])
        self.assertEqual(events[-1]["checks"][0]["exit_code"], 0)
        self.assertIn("exit_code=0", json.loads(self.accepted.read_text())["checks"][0]["evidence"])

    def test_finish_replaces_not_run_worker_checks_with_authoritative_pass(self) -> None:
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        self.result.write_text(
            json.dumps(
                {
                    "schema": "ofk.worker-result.v2",
                    "task_id": "stage-test",
                    "revision": 1,
                    "package_id": "P1",
                    "status": "passed",
                    "actual_changed_files": [],
                    "delivered_behavior": "worker left the check pending",
                    "checks": [{"id": "C1", "status": "not_run", "evidence": "finish owns the check"}],
                    "assumptions": [],
                    "residual_risks": [],
                    "unrelated_failures": [],
                    "warnings": [],
                }
            ),
            encoding="utf-8",
        )

        finished = flow_stage.finish_stage(
            self.contract,
            "P1",
            self.baseline,
            self.diff,
            self.actual,
            self.result,
            self.telemetry,
            self.accepted,
        )

        self.assertEqual(finished["result_status"], "passed")
        accepted = json.loads(self.accepted.read_text(encoding="utf-8"))
        self.assertEqual(accepted["checks"][0]["status"], "pass")
        self.assertIn("command=", accepted["checks"][0]["evidence"])

    def test_finish_rejects_missing_or_changed_start_contract(self) -> None:
        with self.assertRaisesRegex(flow_stage.StageError, "start event not found"):
            flow_stage.finish_stage(
                self.contract,
                "P1",
                self.baseline,
                self.diff,
                self.actual,
                self.result,
                self.telemetry,
                self.accepted,
            )

        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        task = json.loads(self.contract.read_text(encoding="utf-8"))
        task["goal"] = "changed after stage start"
        self.contract.write_text(json.dumps(task), encoding="utf-8")
        with self.assertRaisesRegex(flow_stage.StageError, "contract digest mismatch"):
            flow_stage.finish_stage(
                self.contract,
                "P1",
                self.baseline,
                self.diff,
                self.actual,
                self.result,
                self.telemetry,
                self.accepted,
            )

    def test_failed_check_records_finish_telemetry_without_publishing(self) -> None:
        task = json.loads(self.contract.read_text(encoding="utf-8"))
        task["checks"] = [
            {"id": "C1", "command": "printf 'checked\\n' > README.md; printf 'boom\\n' >&2; exit 7"}
        ]
        self.contract.write_text(json.dumps(task), encoding="utf-8")
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        self.result.write_text("{}", encoding="utf-8")

        with self.assertRaisesRegex(flow_stage.StageError, "failed or timed out"):
            flow_stage.finish_stage(
                self.contract,
                "P1",
                self.baseline,
                self.diff,
                self.actual,
                self.result,
                self.telemetry,
                self.accepted,
            )

        self.assertFalse(self.accepted.exists())
        self.assertFalse(self.diff.exists())
        self.assertFalse(self.actual.exists())
        events = [json.loads(line) for line in self.telemetry.read_text().splitlines()]
        self.assertEqual(events[-1]["event"], "finish")
        self.assertEqual(events[-1]["status"], "failed")
        self.assertEqual(events[-1]["checks"][0]["exit_code"], 7)
        self.assertIn("boom", events[-1]["checks"][0]["stderr_excerpt"])

    def test_timed_out_check_records_none_exit_code(self) -> None:
        task = json.loads(self.contract.read_text(encoding="utf-8"))
        task["checks"] = [{"id": "C1", "command": "python3 -c 'import time; time.sleep(1)'"}]
        self.contract.write_text(json.dumps(task), encoding="utf-8")
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        self.result.write_text("{}", encoding="utf-8")

        with mock.patch.object(flow_stage, "CHECK_TIMEOUT_SECONDS", 0.01):
            with self.assertRaisesRegex(flow_stage.StageError, "failed or timed out"):
                flow_stage.finish_stage(
                    self.contract,
                    "P1",
                    self.baseline,
                    self.diff,
                    self.actual,
                    self.result,
                    self.telemetry,
                    self.accepted,
                )

        event = json.loads(self.telemetry.read_text(encoding="utf-8").splitlines()[-1])
        self.assertTrue(event["checks"][0]["timed_out"])
        self.assertIsNone(event["checks"][0]["exit_code"])

    def test_cli_emits_one_json_bundle_without_command_execution(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            status = flow_stage.main(
                [
                    "start",
                    "--contract",
                    str(self.contract),
                    "--package-id",
                    "P1",
                    "--baseline",
                    str(self.baseline),
                    "--packet",
                    str(self.packet),
                    "--telemetry",
                    str(self.telemetry),
                ]
            )
        self.assertEqual(status, 0)
        bundle = json.loads(output.getvalue())
        self.assertEqual(bundle["command"], "start")
        self.assertEqual(bundle["stage"], "implement")

    def test_script_entrypoint_resolves_canonical_handoff_module(self) -> None:
        process = subprocess.run(
            [sys.executable, "-B", str(Path(flow_stage.__file__)), "--help"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)

    def test_start_returns_one_git_snapshot_when_available(self) -> None:
        process = subprocess.run(
            ["git", "init", "-q"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)

        bundle = flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry, "specify"
        )

        repository = bundle["context"]["repository"]
        self.assertTrue(repository["available"])
        self.assertEqual(repository["root"], str(self.root.resolve()))
        self.assertEqual(repository["cwd"], str(self.root.resolve()))
        self.assertTrue(repository["dirty"])
        self.assertIn("README.md", repository["dirty_paths"])
        self.assertEqual(bundle["stage"], "specify")

    def test_finish_reports_new_foreign_worktree_paths_as_advisory(self) -> None:
        process = subprocess.run(
            ["git", "init", "-q"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        (self.root / "preexisting.txt").write_text("foreign\n", encoding="utf-8")
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        (self.root / "new-foreign.txt").write_text("unexpected\n", encoding="utf-8")
        self.result.write_text(
            json.dumps(
                {
                    "schema": "ofk.worker-result.v2",
                    "task_id": "stage-test",
                    "revision": 1,
                    "package_id": "P1",
                    "status": "passed",
                    "actual_changed_files": [],
                    "delivered_behavior": "no package target changed",
                    "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
                    "assumptions": [],
                    "residual_risks": [],
                    "unrelated_failures": [],
                    "warnings": [],
                }
            ),
            encoding="utf-8",
        )

        bundle = flow_stage.finish_stage(
            self.contract,
            "P1",
            self.baseline,
            self.diff,
            self.actual,
            self.result,
            self.telemetry,
            self.accepted,
        )
        self.assertEqual(bundle["result_status"], "passed")
        self.assertTrue(bundle["foreign_changes"]["advisory"])
        self.assertEqual(bundle["foreign_changes"]["new_paths"], ["new-foreign.txt"])
        events = [json.loads(line) for line in self.telemetry.read_text().splitlines()]
        self.assertEqual(events[-1]["foreign_changes"]["new_paths"], ["new-foreign.txt"])

    def test_finish_reports_head_movement_as_advisory(self) -> None:
        process = subprocess.run(
            ["git", "init", "-q"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        for name, value in (("user.email", "test@example.com"), ("user.name", "Test")):
            process = subprocess.run(
                ["git", "config", name, value],
                cwd=self.root,
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
        process = subprocess.run(
            ["git", "add", "README.md"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        process = subprocess.run(
            ["git", "commit", "-qm", "baseline"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        flow_stage.start_stage(
            self.contract, "P1", self.baseline, self.packet, self.telemetry
        )
        (self.root / "foreign-commit.txt").write_text("foreign\n", encoding="utf-8")
        process = subprocess.run(
            ["git", "add", "foreign-commit.txt"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        process = subprocess.run(
            ["git", "commit", "-qm", "foreign"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.result.write_text(
            json.dumps(
                {
                    "schema": "ofk.worker-result.v2",
                    "task_id": "stage-test",
                    "revision": 1,
                    "package_id": "P1",
                    "status": "passed",
                    "actual_changed_files": [],
                    "delivered_behavior": "no package target changed",
                    "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
                    "assumptions": [],
                    "residual_risks": [],
                    "unrelated_failures": [],
                    "warnings": [],
                }
            ),
            encoding="utf-8",
        )

        bundle = flow_stage.finish_stage(
            self.contract,
            "P1",
            self.baseline,
            self.diff,
            self.actual,
            self.result,
            self.telemetry,
            self.accepted,
        )
        self.assertTrue(bundle["foreign_changes"]["advisory"])
        self.assertTrue(bundle["foreign_changes"]["head_moved"])
        self.assertEqual(bundle["foreign_changes"]["new_paths"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
