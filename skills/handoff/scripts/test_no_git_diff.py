#!/usr/bin/env python3
"""Focused tests for the deterministic no-Git baseline/diff CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import no_git_diff as diff_tool


ROOT = Path(__file__).resolve().parent
CLI = ROOT / "no_git_diff.py"


class NoGitDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="no-git-diff-test-")
        self.root = Path(self.temp_dir.name)
        self.baseline = self.root / "baseline.json"
        self.output = self.root / "current.diff"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def run_cli(
        self,
        operation: str,
        paths: list[str],
        *,
        output: Path | None = None,
        changed_output: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-B", str(CLI), operation, "--baseline", "baseline.json"]
        if output is not None:
            command.extend(("--output", output.name))
        if changed_output is not None:
            command.extend(("--changed-files0", changed_output.name))
        for path in paths:
            command.extend(("--target", path))
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            command,
            cwd=self.root,
            text=True,
            capture_output=True,
            env=environment,
        )

    def capture(self, paths: list[str]) -> None:
        result = self.run_cli("capture", paths)
        self.assertEqual(result.returncode, 0, result.stderr)

    def build(self, paths: list[str], *, output: Path | None = None) -> None:
        result = self.run_cli("build", paths, output=output or self.output)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_modify_add_delete_are_emitted_in_path_order_and_unchanged_is_omitted(self) -> None:
        (self.root / "z-modified.txt").write_text("old\n", encoding="utf-8")
        (self.root / "a-deleted.txt").write_text("gone\n", encoding="utf-8")
        (self.root / "m-unchanged.txt").write_text("same\n", encoding="utf-8")
        paths = ["z-modified.txt", "a-deleted.txt", "m-unchanged.txt", "b-added.txt"]
        self.capture(paths)

        (self.root / "z-modified.txt").write_text("new\n", encoding="utf-8")
        (self.root / "a-deleted.txt").unlink()
        (self.root / "b-added.txt").write_text("added\n", encoding="utf-8")
        self.build(list(reversed(paths)))

        diff = self.output.read_text(encoding="utf-8")
        headers = {
            "a-deleted.txt": "--- a/a-deleted.txt",
            "b-added.txt": "--- /dev/null\n+++ b/b-added.txt",
            "z-modified.txt": "--- a/z-modified.txt",
        }
        positions = [diff.index(headers[path]) for path in sorted(headers)]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("@@ -1 +1 @@\n-old\n+new\n", diff)
        self.assertIn("@@ -0,0 +1 @@\n+added\n", diff)
        self.assertIn("@@ -1 +0,0 @@\n-gone\n", diff)
        self.assertNotIn("m-unchanged.txt", diff)

    def test_build_emits_nul_delimited_changed_inventory(self) -> None:
        (self.root / "changed.txt").write_text("before\n", encoding="utf-8")
        (self.root / "same.txt").write_text("same\n", encoding="utf-8")
        self.capture(["changed.txt", "same.txt", "created.txt"])
        (self.root / "changed.txt").write_text("after\n", encoding="utf-8")
        (self.root / "created.txt").write_text("created\n", encoding="utf-8")

        inventory = self.root / "changed-files0"
        result = self.run_cli(
            "build",
            ["same.txt", "created.txt", "changed.txt"],
            output=self.output,
            changed_output=inventory,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            inventory.read_bytes(), b"changed.txt\0created.txt\0"
        )

    def test_empty_presence_transitions_have_exact_zero_line_evidence(self) -> None:
        created = "--- /dev/null\n+++ b/empty-created.txt\n@@ -0,0 +0,0 @@\n"
        deleted = "--- a/empty-deleted.txt\n+++ /dev/null\n@@ -0,0 +0,0 @@\n"
        self.assertEqual(
            diff_tool._unified_file_diff("empty-created.txt", False, None, True, ""),
            created,
        )
        self.assertEqual(
            diff_tool._unified_file_diff("empty-deleted.txt", True, "", False, None),
            deleted,
        )
        self.assertEqual(diff_tool._unified_file_diff("empty.txt", True, "", True, ""), "")

    def test_cli_emits_empty_file_creation_and_deletion_but_omits_unchanged_empty(self) -> None:
        (self.root / "empty-deleted.txt").write_bytes(b"")
        (self.root / "empty-unchanged.txt").write_bytes(b"")
        paths = ["empty-unchanged.txt", "empty-created.txt", "empty-deleted.txt"]
        self.capture(paths)
        (self.root / "empty-deleted.txt").unlink()
        (self.root / "empty-created.txt").write_bytes(b"")

        self.build(paths)

        self.assertEqual(
            self.output.read_text(encoding="utf-8"),
            "".join(
                (
                    "--- /dev/null\n+++ b/empty-created.txt\n@@ -0,0 +0,0 @@\n",
                    "--- a/empty-deleted.txt\n+++ /dev/null\n@@ -0,0 +0,0 @@\n",
                )
            ),
        )

    def test_unchanged_targets_are_validated_but_publish_an_empty_diff(self) -> None:
        (self.root / "unchanged.txt").write_text("same\n", encoding="utf-8")
        self.capture(["unchanged.txt"])
        self.output.write_bytes(b"previous diff")

        self.build(["unchanged.txt"])

        self.assertEqual(self.output.read_bytes(), b"")

    def test_build_is_deterministic_even_when_declaration_order_changes(self) -> None:
        (self.root / "z.txt").write_text("z\n", encoding="utf-8")
        (self.root / "a.txt").write_text("a\n", encoding="utf-8")
        paths = ["z.txt", "a.txt"]
        self.capture(paths)
        (self.root / "z.txt").write_text("changed\n", encoding="utf-8")

        self.build(paths)
        first = self.output.read_bytes()
        self.build(list(reversed(paths)))
        self.assertEqual(self.output.read_bytes(), first)

    def test_capture_records_missing_targets_and_build_detects_path_drift(self) -> None:
        self.capture(["future.txt"])
        baseline = json.loads(self.baseline.read_text(encoding="utf-8"))
        self.assertEqual(baseline["targets"][0]["path"], "future.txt")
        self.assertFalse(baseline["targets"][0]["exists"])
        self.assertIsNone(baseline["targets"][0]["content"])
        self.output.write_bytes(b"old output")

        result = self.run_cli("build", ["other.txt"], output=self.output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("path-set drift", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"old output")

    def test_rejects_empty_duplicate_directory_binary_and_non_utf8_targets(self) -> None:
        result = self.run_cli("capture", [])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("target list must not be empty", result.stderr)
        self.assertFalse(self.baseline.exists())

        result = self.run_cli("capture", ["same.txt", "same.txt"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate target path", result.stderr)

        (self.root / "directory").mkdir()
        result = self.run_cli("capture", ["directory"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("directory", result.stderr)

        (self.root / "binary.bin").write_bytes(b"text\x00bytes")
        result = self.run_cli("capture", ["binary.bin"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("binary", result.stderr)

        (self.root / "invalid.txt").write_bytes(b"\xff")
        result = self.run_cli("capture", ["invalid.txt"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("UTF-8", result.stderr)

    def test_rejects_malformed_baseline_without_replacing_existing_diff(self) -> None:
        (self.root / "file.txt").write_text("before\n", encoding="utf-8")
        self.capture(["file.txt"])
        self.output.write_bytes(b"previous diff")
        self.baseline.write_text('{"format":"wrong"}', encoding="utf-8")

        result = self.run_cli("build", ["file.txt"], output=self.output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("malformed baseline", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"previous diff")

    def test_rejects_binary_current_target_without_replacing_diff(self) -> None:
        (self.root / "file.txt").write_text("before\n", encoding="utf-8")
        self.capture(["file.txt"])
        self.output.write_bytes(b"previous diff")

        (self.root / "file.txt").write_bytes(b"now\x00binary")
        result = self.run_cli("build", ["file.txt"], output=self.output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("binary", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"previous diff")

    def test_rejects_unsafe_publication_paths(self) -> None:
        (self.root / "file.txt").write_text("text\n", encoding="utf-8")
        result = self.run_cli("capture", ["file.txt", "baseline.json"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("overwrite", result.stderr)
        self.assertFalse(self.baseline.exists())

        self.capture(["file.txt"])
        result = self.run_cli("build", ["file.txt"], output=self.root / "file.txt")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("overwrite", result.stderr)
        self.assertEqual((self.root / "file.txt").read_text(encoding="utf-8"), "text\n")

    def test_atomic_publication_failure_leaves_existing_output_and_no_temp_file(self) -> None:
        (self.root / "file.txt").write_text("before\n", encoding="utf-8")
        self.capture(["file.txt"])
        (self.root / "file.txt").write_text("after\n", encoding="utf-8")
        self.output.write_bytes(b"old diff")

        with mock.patch.object(diff_tool.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(diff_tool.NoGitDiffError):
                diff_tool.build_diff(["file.txt"], self.baseline, self.output)

        self.assertEqual(self.output.read_bytes(), b"old diff")
        self.assertEqual(list(self.root.glob(f".{self.output.name}.*")), [])

    def test_cli_alias_and_no_traceback(self) -> None:
        (self.root / "file.txt").write_text("before\n", encoding="utf-8")
        self.capture(["file.txt"])
        (self.root / "file.txt").write_text("after\n", encoding="utf-8")
        result = self.run_cli("diff", ["file.txt"], output=self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("--- a/file.txt\n+++ b/file.txt\n", self.output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
