#!/usr/bin/env python3
"""Focused tests for the strict task-contract parser and normalizer."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest

import task_contract as contract


class TaskContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="task-contract-test-")
        self.root = Path(self.temp_dir.name)
        self.path = self.root / "contract.json"
        self._cwd = None

    def tearDown(self) -> None:
        if self._cwd is not None:
            os.chdir(self._cwd)
        self.temp_dir.cleanup()

    @contextmanager
    def in_root(self):
        previous = Path.cwd()
        os.chdir(self.root)
        try:
            yield
        finally:
            os.chdir(previous)

    def payload(self) -> dict[str, object]:
        return {
            "schema": "ofk.task-contract.v2",
            "task_id": "flow-contract-v1",
            "revision": 1,
            "flow_mode": "guarded",
            "approval": "OWNER_OVERRIDE",
            "goal": "Add a validated task contract",
            "assumptions": ["Python standard library is available"],
            "acceptance_criteria": [
                {"id": "AC-1", "text": "A valid package remains normalized"}
            ],
            "non_scope": ["No scheduler"],
            "packages": [self.package("P1"), self.package("P2", owner="luna-fast-worker")],
        }

    def package(self, package_id: str, *, owner: str = "luna-worker") -> dict[str, object]:
        return {
            "id": package_id,
            "owner": owner,
            "objective": f"Implement {package_id}",
            "scope": {
                "write_allowlist": [f"skills/{package_id}.py", "README.md"],
                "read_context": [".tasks/plan.md", ".codex/AGENTS.md"],
                "non_scope": ["Dependencies"],
            },
            "contracts": ["Preserve declared behavior"],
            "steps": ["Read code", "Run tests"],
            "evidence": ["Approved plan"],
            "validation": [{"id": f"CHK-{package_id}", "command": "python3 -B test.py"}],
        }

    def write_payload(self, value: object) -> None:
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def load(self, value: object | None = None) -> dict[str, object]:
        self.write_payload(self.payload() if value is None else value)
        with self.in_root():
            return contract.load_contract(self.path)

    def assert_invalid(self, update: dict[str, object], message: str | None = None) -> None:
        value = self.payload()
        value.update(update)
        with self.in_root(), self.assertRaises(contract.ContractError) as raised:
            self.load(value)
        if message is not None:
            self.assertIn(message, str(raised.exception))

    def test_valid_contract_is_normalized_and_preserves_declared_order(self) -> None:
        loaded = self.load()

        self.assertEqual(loaded["schema"], "ofk.task.v2")
        self.assertEqual(loaded["task_id"], "flow-contract-v1")
        self.assertEqual(loaded["revision"], 1)
        self.assertEqual([item["id"] for item in loaded["packages"]], ["P1", "P2"])  # type: ignore[index]
        self.assertEqual(loaded["packages"][0]["steps"], ["Read code", "Run tests"])  # type: ignore[index]

    def test_exact_top_level_fields_and_scalar_boundaries(self) -> None:
        self.assert_invalid({"extra": True}, "unknown contract key")
        for field in ("schema", "task_id", "revision", "goal", "assumptions", "acceptance_criteria", "non_scope", "packages"):
            value = self.payload()
            del value[field]
            with self.subTest(field=field), self.in_root(), self.assertRaises(contract.ContractError):
                self.load(value)

        self.assert_invalid({"schema": "ofk.task-contract.v0"}, "contract.schema")
        for flow_mode in ("", "unknown", None, 3):
            with self.subTest(flow_mode=flow_mode):
                self.assert_invalid({"flow_mode": flow_mode}, "flow_mode")
        for task_id in ("", " ", "-bad", "bad id", ".bad"):
            with self.subTest(task_id=task_id):
                self.assert_invalid({"task_id": task_id}, "contract.task_id")
        for revision in (0, -1, True, 1.0, "1"):
            with self.subTest(revision=revision):
                self.assert_invalid({"revision": revision}, "contract.revision")
        for goal in ("", " \t", None, 3):
            with self.subTest(goal=goal):
                self.assert_invalid({"goal": goal}, "contract.goal")
        self.assert_invalid({"goal": "contains\x00nul"}, "NUL")

    def test_string_array_types_empty_values_and_duplicates(self) -> None:
        for field in ("assumptions", "non_scope"):
            for invalid in ("not a list", [""] , ["one", "one"], [None]):
                with self.subTest(field=field, invalid=invalid):
                    self.assert_invalid({field: invalid}, f"contract.{field}")

        for field in ("assumptions", "non_scope"):
            value = self.payload()
            value[field] = []
            self.assertEqual(self.load(value)[field], [])

    def test_acceptance_criteria_are_nonempty_exact_and_unique(self) -> None:
        for criteria in (
            [],
            "not a list",
            [{"id": "AC-1"}],
            [{"id": "AC-1", "text": "ok", "extra": True}],
            [{"id": "AC-1", "text": "ok"}, {"id": "AC-1", "text": "again"}],
            [{"id": "bad id", "text": "ok"}],
            [{"id": "AC-1", "text": ""}],
        ):
            with self.subTest(criteria=criteria):
                self.assert_invalid({"acceptance_criteria": criteria}, "acceptance_criteria")

    def test_packages_require_one_or_more_unique_valid_packages(self) -> None:
        self.assert_invalid({"packages": []}, "contract.packages")
        self.assert_invalid({"packages": "not a list"}, "contract.packages")
        duplicate = self.package("P1")
        value = self.payload()
        value["packages"] = [duplicate, duplicate]
        with self.in_root(), self.assertRaisesRegex(contract.ContractError, "duplicate IDs"):
            self.load(value)

        for owner in ("", "other", "LUNA-WORKER", " luna-worker ", None):
            with self.subTest(owner=owner):
                value = self.payload()
                value["packages"] = [self.package("P1", owner=owner)]  # type: ignore[arg-type]
                with self.in_root(), self.assertRaisesRegex(contract.ContractError, "owner"):
                    self.load(value)

    def test_package_fields_scope_lists_and_validation_entries_are_strict(self) -> None:
        for field in ("id", "objective", "scope", "contracts", "steps", "evidence", "validation"):
            value = self.payload()
            package = dict(self.package("P1"))
            del package[field]
            value["packages"] = [package]
            with self.subTest(field=field), self.in_root(), self.assertRaises(contract.ContractError):
                self.load(value)

        for field in ("contracts", "steps", "evidence"):
            for invalid in ([], "not a list", [""], ["same", "same"], [None]):
                with self.subTest(field=field, invalid=invalid):
                    package = self.package("P1")
                    package[field] = invalid  # type: ignore[assignment]
                    value = self.payload()
                    value["packages"] = [package]
                    with self.in_root(), self.assertRaises(contract.ContractError):
                        self.load(value)

        for scope in (
            {},
            {"write_allowlist": [], "read_context": ["plan.md"], "non_scope": ["x"]},
            {"write_allowlist": ["a.py"], "read_context": [], "non_scope": ["x"]},
            {"write_allowlist": ["a.py"], "read_context": ["plan.md"], "non_scope": []},
            {"write_allowlist": ["a.py"], "read_context": ["plan.md"], "non_scope": ["x"], "extra": "no"},
        ):
            with self.subTest(scope=scope):
                package = self.package("P1")
                package["scope"] = scope
                value = self.payload()
                value["packages"] = [package]
                with self.in_root(), self.assertRaises(contract.ContractError):
                    self.load(value)

        for validation in (
            [],
            "not a list",
            [{"id": "CHK-1"}],
            [{"id": "CHK-1", "command": "run", "extra": True}],
            [{"id": "CHK-1", "command": "run"}, {"id": "CHK-1", "command": "again"}],
            [{"id": "bad id", "command": "run"}],
            [{"id": "CHK-1", "command": ""}],
        ):
            with self.subTest(validation=validation):
                package = self.package("P1")
                package["validation"] = validation
                value = self.payload()
                value["packages"] = [package]
                with self.in_root(), self.assertRaises(contract.ContractError):
                    self.load(value)

    def test_duplicate_json_keys_and_nonfinite_numbers_are_rejected(self) -> None:
        duplicate_cases = (
            '{"schema":"ofk.task-contract.v1","schema":"ofk.task-contract.v1"}',
            '{"schema":"ofk.task-contract.v1","task_id":"x","revision":1,"goal":"x",'
            '"assumptions":[],"acceptance_criteria":[],"non_scope":[],"packages":[],'
            '"packages":[]}',
        )
        for raw in duplicate_cases:
            with self.subTest(raw=raw):
                self.path.write_text(raw, encoding="utf-8")
                with self.in_root(), self.assertRaisesRegex(contract.ContractError, "duplicate JSON key"):
                    contract.load_contract(self.path)

        for raw in ('{"revision":NaN}', '{"revision":1e999}'):
            with self.subTest(raw=raw):
                self.path.write_text(raw, encoding="utf-8")
                with self.in_root(), self.assertRaises(contract.ContractError):
                    contract.load_contract(self.path)

    def test_write_allowlist_rejects_absolute_alias_glob_and_traversal_paths(self) -> None:
        invalid_paths = ("/tmp/out.py", "./file.py", "a/./file.py", "a/../file.py", "a//file.py", "a\\file.py", "*.py", "a[0].py")
        for path in invalid_paths:
            with self.subTest(path=path):
                package = self.package("P1")
                package["scope"] = dict(package["scope"])  # type: ignore[arg-type]
                package["scope"]["write_allowlist"] = [path]  # type: ignore[index]
                value = self.payload()
                value["packages"] = [package]
                with self.in_root(), self.assertRaises(contract.ContractError):
                    self.load(value)

        package = self.package("P1")
        package["scope"] = dict(package["scope"])  # type: ignore[arg-type]
        package["scope"]["write_allowlist"] = ["file.py", "file.py"]  # type: ignore[index]
        value = self.payload()
        value["packages"] = [package]
        with self.in_root(), self.assertRaisesRegex(contract.ContractError, "duplicate"):
            self.load(value)

    def test_write_allowlist_rejects_symlinked_parent_outside_root(self) -> None:
        outside = Path(self.temp_dir.name).parent / f"task-contract-outside-{os.getpid()}"
        outside.mkdir()
        try:
            os.symlink(outside, self.root / "escape")
            package = self.package("P1")
            package["scope"] = dict(package["scope"])  # type: ignore[arg-type]
            package["scope"]["write_allowlist"] = ["escape/file.py"]  # type: ignore[index]
            value = self.payload()
            value["packages"] = [package]
            with self.in_root(), self.assertRaisesRegex(contract.ContractError, "under the repository root"):
                self.load(value)
        finally:
            (self.root / "escape").unlink(missing_ok=True)
            outside.rmdir()

    def test_write_allowlist_rejects_external_final_component_symlink(self) -> None:
        outside = Path(self.temp_dir.name).parent / f"task-contract-final-outside-{os.getpid()}"
        outside.mkdir()
        try:
            target = outside / "file.py"
            target.touch()
            os.symlink(target, self.root / "escape.py")
            package = self.package("P1")
            package["scope"] = dict(package["scope"])  # type: ignore[arg-type]
            package["scope"]["write_allowlist"] = ["escape.py"]  # type: ignore[index]
            value = self.payload()
            value["packages"] = [package]
            with self.in_root(), self.assertRaisesRegex(contract.ContractError, "under the repository root"):
                self.load(value)
        finally:
            (self.root / "escape.py").unlink(missing_ok=True)
            (outside / "file.py").unlink(missing_ok=True)
            outside.rmdir()

    def test_contract_worktree_is_preferred_over_invocation_cwd(self) -> None:
        outside = Path(self.temp_dir.name).parent / f"task-contract-root-outside-{os.getpid()}"
        outside.mkdir()
        invocation_root = self.root / "invocation"
        invocation_root.mkdir()
        (self.root / ".git").mkdir()
        (invocation_root / ".git").mkdir()
        try:
            os.symlink(outside, self.root / "escape")
            package = self.package("P1")
            package["scope"] = dict(package["scope"])  # type: ignore[arg-type]
            package["scope"]["write_allowlist"] = ["escape/file.py"]  # type: ignore[index]
            value = self.payload()
            value["packages"] = [package]
            self.write_payload(value)
            previous = Path.cwd()
            os.chdir(invocation_root)
            try:
                with self.assertRaisesRegex(contract.ContractError, "under the repository root"):
                    contract.load_contract(self.path)
            finally:
                os.chdir(previous)
        finally:
            (self.root / "escape").unlink(missing_ok=True)
            (self.root / ".git").rmdir()
            (invocation_root / ".git").rmdir()
            invocation_root.rmdir()
            outside.rmdir()

    def test_contract_digest_uses_normalized_task_content(self) -> None:
        loaded = self.load()
        reordered = json.loads(json.dumps(loaded, sort_keys=True))
        self.assertEqual(contract.contract_digest(loaded), contract.contract_digest(reordered))
        changed = json.loads(json.dumps(loaded))
        changed["goal"] = "a different goal"
        self.assertNotEqual(contract.contract_digest(loaded), contract.contract_digest(changed))

    def test_find_package_requires_one_valid_match(self) -> None:
        loaded = self.load()
        self.assertEqual(contract.find_package(loaded, "P2")["owner"], "luna-fast-worker")
        for package_id in ("missing", "bad id", ""):
            with self.subTest(package_id=package_id), self.assertRaises(contract.ContractError):
                contract.find_package(loaded, package_id)

    def test_find_package_returns_the_normalized_package_without_projection(self) -> None:
        loaded = self.load()
        package = contract.find_package(loaded, "P1")

        self.assertEqual(package["owner"], "luna-worker")
        self.assertEqual(package["validation"], [{"id": "CHK-P1", "command": "python3 -B test.py"}])
        self.assertNotIn("package", package)
        self.assertNotIn("contract_package_to_legacy", contract.__all__)


if __name__ == "__main__":
    unittest.main(verbosity=2)
