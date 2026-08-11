#!/usr/bin/env python3
"""Focused tests for the deterministic reviewer packet updater."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import update_review_packet as updater


ROOT = Path(__file__).resolve().parent
CLI = ROOT / "update_review_packet.py"


class ReviewPacketUpdaterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="review-packet-test-")
        self.root = Path(self.temp_dir.name)
        self.packet = self.root / "reviewer.task.md"
        self.updates = self.root / "updates.json"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_updates(self, value: object) -> None:
        self.updates.write_text(json.dumps(value), encoding="utf-8")

    def run_cli(self, *, updates: object | None = None, raw_updates: str | None = None) -> subprocess.CompletedProcess[str]:
        if raw_updates is not None:
            self.updates.write_text(raw_updates, encoding="utf-8")
        else:
            assert updates is not None
            self.write_updates(updates)
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-B", str(CLI), "--packet", str(self.packet), "--updates", str(self.updates)],
            text=True,
            capture_output=True,
            env=environment,
        )

    def initial_updates(self) -> dict[str, str]:
        return {name: f"body for {name}" for name in updater.SECTION_NAMES}

    def section_bodies(self) -> dict[str, bytes]:
        data = self.packet.read_bytes()
        parsed = updater.parse_packet(data)
        return {
            section.name: data[section.body_start : section.body_end]
            for section in parsed.sections
        }

    def test_initial_creation_has_title_and_ordered_sections(self) -> None:
        result = self.run_cli(updates=self.initial_updates())

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        data = self.packet.read_text(encoding="utf-8")
        self.assertTrue(data.startswith("# Reviewer Task\n"))
        positions = [data.index(f"## {name}") for name in updater.SECTION_NAMES]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(len(positions), 10)
        updater.parse_packet(data.encode("utf-8"))

    def test_incremental_single_and_multiple_section_updates(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)

        result = self.run_cli(updates={"Task Contract": "single update"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.section_bodies()["Task Contract"], b"single update")

        result = self.run_cli(
            updates={
                "Validation Ledger": "validation update",
                "Update Log": "log update",
            }
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        bodies = self.section_bodies()
        self.assertEqual(bodies["Validation Ledger"], b"validation update")
        self.assertEqual(bodies["Update Log"], b"log update")

    def test_nested_headings_are_preserved_when_another_section_updates(self) -> None:
        initial = self.initial_updates()
        initial["Validation Ledger"] = "### V-01 Skill validation\n- PASS"
        initial["Review Contract"] = "### Verdict details\n- read-only"
        self.assertEqual(self.run_cli(updates=initial).returncode, 0)
        before = self.section_bodies()

        result = self.run_cli(updates={"Task Contract": "updated contract"})

        self.assertEqual(result.returncode, 0, result.stderr)
        after = self.section_bodies()
        self.assertEqual(after["Validation Ledger"], before["Validation Ledger"])
        self.assertEqual(after["Review Contract"], before["Review Contract"])
        self.assertEqual(after["Task Contract"], b"updated contract")

    def test_untouched_sections_are_byte_for_byte_preserved(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        before = self.section_bodies()

        result = self.run_cli(updates={"Change Inventory": "changed inventory"})

        self.assertEqual(result.returncode, 0, result.stderr)
        after = self.section_bodies()
        for name in updater.SECTION_NAMES:
            if name != "Change Inventory":
                self.assertEqual(after[name], before[name], name)
        self.assertEqual(after["Change Inventory"], b"changed inventory")

    def test_current_diff_file_is_embedded_in_diff_fence(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        diff = b"--- a/example.txt\n+++ b/example.txt\n@@\n-old\n+new\n"
        diff_path = self.root / "change.diff"
        diff_path.write_bytes(diff)

        result = self.run_cli(updates={"Current Diff": {"file": str(diff_path)}})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.section_bodies()["Current Diff"],
            b"```diff\n" + diff + b"```",
        )

    def test_diff_fence_context_cannot_close_outer_fence(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        diff = b"diff --git a/example.txt b/example.txt\n ```\n ## nested diff text\n ```\n"
        diff_path = self.root / "fenced-context.diff"
        diff_path.write_bytes(diff)

        result = self.run_cli(updates={"Current Diff": {"file": str(diff_path)}})
        self.assertEqual(result.returncode, 0, result.stderr)
        embedded = self.section_bodies()["Current Diff"]
        self.assertTrue(embedded.startswith(b"````diff\n"))
        self.assertIn(b"\n ```\n ## nested diff text\n ```\n", embedded)

        result = self.run_cli(updates={"Change Inventory": "updated inventory"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.section_bodies()["Change Inventory"], b"updated inventory")
        updater.parse_packet(self.packet.read_bytes())

    def test_append_is_incremental_and_rejects_empty_or_initial_use(self) -> None:
        initial = self.initial_updates()
        initial["Update Log"] = "first entry"
        self.assertEqual(self.run_cli(updates=initial).returncode, 0)

        result = self.run_cli(updates={"Update Log": {"append": "second entry"}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.section_bodies()["Update Log"], b"first entry\nsecond entry")

        before = self.packet.read_bytes()
        result = self.run_cli(updates={"Update Log": {"append": "   "}})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("append value", result.stderr)
        self.assertEqual(self.packet.read_bytes(), before)

        self.packet.unlink()
        result = self.run_cli(
            updates={name: {"append": "entry"} if name == "Update Log" else "body" for name in updater.SECTION_NAMES}
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("only valid for an existing packet", result.stderr)
        self.assertFalse(self.packet.exists())

    def test_initial_creation_rejects_empty_and_whitespace_bodies(self) -> None:
        for name in updater.SECTION_NAMES:
            for body in ("", " \t\n"):
                with self.subTest(section=name, body=repr(body)):
                    initial = self.initial_updates()
                    initial[name] = body
                    result = self.run_cli(updates=initial)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("must not be empty or whitespace-only", result.stderr)
                    self.assertFalse(self.packet.exists())

    def test_incremental_erasure_is_rejected_and_old_packet_is_preserved(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        before = self.packet.read_bytes()

        for name in updater.SECTION_NAMES:
            for body in ("", " \t\n"):
                with self.subTest(section=name, body=repr(body)):
                    result = self.run_cli(updates={name: body})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("must not be empty or whitespace-only", result.stderr)
                    self.assertEqual(self.packet.read_bytes(), before)

    def test_empty_and_whitespace_diff_files_are_rejected_without_packet_change(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        before = self.packet.read_bytes()
        diff_path = self.root / "blank.diff"

        for content in (b"", b" \t\r\n"):
            with self.subTest(content=repr(content)):
                diff_path.write_bytes(content)
                result = self.run_cli(updates={"Current Diff": {"file": str(diff_path)}})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("diff file must not be empty or whitespace-only", result.stderr)
                self.assertEqual(self.packet.read_bytes(), before)

    def test_rejection_paths_are_concise_and_do_not_modify_existing_packet(self) -> None:
        incomplete = self.initial_updates()
        del incomplete["Review Contract"]
        result = self.run_cli(updates=incomplete)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("incomplete initial creation", result.stderr)
        self.assertFalse(self.packet.exists())

        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        original = self.packet.read_bytes()

        cases = [
            ({"Unknown Heading": "value"}, "unknown heading key"),
            ({"Task Contract": 7}, "must be a string"),
            ({"Current Diff": {"file": 7}}, "file value"),
            ({"Current Diff": {"file": str(self.root / "missing.diff")}}, "diff file not found"),
        ]
        for updates, message in cases:
            with self.subTest(message=message):
                result = self.run_cli(updates=updates)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.packet.read_bytes(), original)

        result = self.run_cli(raw_updates="{not json")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid updates JSON", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.packet.read_bytes(), original)

        malformed_packet = self.packet.read_bytes().replace(
            b"## Validation Ledger", b"## Task Contract", 1
        )
        self.packet.write_bytes(malformed_packet)
        result = self.run_cli(updates={"Task Contract": "replacement"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("section topology", result.stderr)

    def test_atomic_replace_failure_leaves_old_packet_unchanged(self) -> None:
        self.assertEqual(self.run_cli(updates=self.initial_updates()).returncode, 0)
        before = self.packet.read_bytes()
        self.write_updates({"Task Contract": "new body"})

        with mock.patch.object(updater.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                updater.update_packet(self.packet, self.updates)

        self.assertEqual(self.packet.read_bytes(), before)
        self.assertEqual(list(self.root.glob(f".{self.packet.name}.*")), [])

    def test_updates_can_be_read_from_stdin_without_closing_it(self) -> None:
        stream = io.StringIO(json.dumps({"Task Contract": "from stdin"}))
        with mock.patch.object(updater.sys, "stdin", stream):
            self.assertEqual(updater.read_updates(Path("-")), {"Task Contract": "from stdin"})
        self.assertFalse(stream.closed)

    def test_structured_projection_generates_machine_sections_and_appends_log(self) -> None:
        contract = {
            "schema": "ofk.task.v2",
            "task_id": "structured-task",
            "revision": 2,
            "flow_mode": "guarded",
            "approval": "OWNER_OVERRIDE",
            "goal": "Implement the package",
            "package": {
                "id": "P1",
                "owner": "luna-worker",
                "write_allowlist": ["z.txt", "a.txt"],
            },
            "checks": [{"id": "C1", "command": "python3 -B check.py"}],
        }
        result = {
            "schema": "ofk.worker-result.v2",
            "task_id": "structured-task",
            "revision": 2,
            "package_id": "P1",
            "status": "passed",
            "actual_changed_files": ["z.txt", "a.txt"],
            "delivered_behavior": "The package is complete",
            "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
            "assumptions": [],
            "residual_risks": [],
            "unrelated_failures": [],
            "warnings": [],
        }
        contract_path = self.root / "contract.json"
        result_path = self.root / "result.json"
        diff_path = self.root / "current.diff"
        contract_path.write_text(json.dumps(contract), encoding="utf-8")
        result_path.write_text(json.dumps(result), encoding="utf-8")
        diff_path.write_text(
            "--- a/a.txt\n+++ b/a.txt\n--- a/z.txt\n+++ b/z.txt\n",
            encoding="utf-8",
        )
        semantic = {
            "Relevant Contracts And Callers": "caller evidence",
            "Browser Evidence": "NOT APPLICABLE",
            "Known Gaps And Risks": "Missing fact: NONE",
        }

        updater.update_structured_packet(
            self.packet, contract_path, result_path, diff_path, semantic
        )
        bodies = self.section_bodies()
        self.assertIn('"flow_mode": "guarded"', bodies["Task Contract"].decode())
        self.assertEqual(bodies["Change Inventory"], b"a.txt\nz.txt")
        self.assertIn(b"```diff", bodies["Current Diff"])
        self.assertIn(b"caller evidence", bodies["Relevant Contracts And Callers"])

        updater.update_structured_packet(
            self.packet, contract_path, result_path, diff_path, semantic
        )
        self.assertIn(b"Structured handoff projection refreshed.", self.section_bodies()["Update Log"])

    def test_structured_projection_rejects_diff_inventory_mismatch(self) -> None:
        contract = {
            "schema": "ofk.task.v2",
            "task_id": "mismatch-task",
            "revision": 1,
            "flow_mode": "fast",
            "goal": "Check exact diff paths",
            "package": {
                "id": "P1",
                "owner": "luna-worker",
                "write_allowlist": ["README.md"],
            },
            "checks": [{"id": "C1", "command": "python3 -B check.py"}],
        }
        result = {
            "schema": "ofk.worker-result.v2",
            "task_id": "mismatch-task",
            "revision": 1,
            "package_id": "P1",
            "status": "passed",
            "actual_changed_files": ["README.md"],
            "delivered_behavior": "The inventory is canonical",
            "checks": [{"id": "C1", "status": "pass", "evidence": "passed"}],
            "assumptions": [],
            "residual_risks": [],
            "unrelated_failures": [],
            "warnings": [],
        }
        contract_path = self.root / "mismatch-contract.json"
        result_path = self.root / "mismatch-result.json"
        diff_path = self.root / "mismatch.diff"
        contract_path.write_text(json.dumps(contract), encoding="utf-8")
        result_path.write_text(json.dumps(result), encoding="utf-8")
        diff_path.write_text("--- a/other.txt\n+++ b/other.txt\n", encoding="utf-8")

        with self.assertRaisesRegex(updater.UpdateError, "diff paths disagree"):
            updater.update_structured_packet(
                self.root / "mismatch-packet.md",
                contract_path,
                result_path,
                diff_path,
                {
                    "Relevant Contracts And Callers": "none",
                    "Browser Evidence": "NOT APPLICABLE",
                    "Known Gaps And Risks": "none",
                },
            )


if __name__ == "__main__":
    unittest.main()
