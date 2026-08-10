#!/usr/bin/env python3
"""Focused tests for strict worker-result validation."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import validate_worker_result as validator


ROOT = Path(__file__).resolve().parent
CLI = ROOT / "validate_worker_result.py"


class WorkerResultTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="worker-result-test-")
        self.root = Path(self.temp_dir.name)
        self.contract_path = self.root / "contract.json"
        self.result_path = self.root / "result.json"
        self.write_json(self.contract_path, self.contract_payload())

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def contract_payload(self) -> dict[str, object]:
        return {
            "schema": "ofk.task-contract.v1",
            "task_id": "result-contract-test",
            "revision": 3,
            "goal": "Validate one worker result",
            "assumptions": [],
            "acceptance_criteria": [{"id": "AC-1", "text": "Results are strict"}],
            "non_scope": ["automatic retries"],
            "packages": [
                {
                    "id": "package-1",
                    "owner": "luna-worker",
                    "objective": "Validate a result",
                    "scope": {
                        "write_allowlist": [
                            "skills/writing-plans/scripts/validate_worker_result.py",
                            "skills/writing-plans/scripts/render_worker_packet.py",
                        ],
                        "read_context": ["skills/writing-plans/scripts/task_contract.py"],
                        "non_scope": ["dependencies"],
                    },
                    "contracts": ["exact paths"],
                    "steps": ["validate"],
                    "evidence": ["approved plan"],
                    "validation": [
                        {"id": "CHK-ONE", "command": "python3 check_one.py"},
                        {"id": "CHK-TWO", "command": "python3 check_two.py"},
                    ],
                },
                {
                    "id": "package-2",
                    "owner": "luna-worker",
                    "objective": "Validate another result",
                    "scope": {
                        "write_allowlist": [
                            "skills/writing-plans/scripts/task_contract.py",
                        ],
                        "read_context": ["skills/writing-plans/scripts/render_worker_packet.py"],
                        "non_scope": ["dependencies"],
                    },
                    "contracts": ["the package is selected explicitly"],
                    "steps": ["validate"],
                    "evidence": ["approved plan"],
                    "validation": [
                        {"id": "CHK-OTHER", "command": "python3 check_other.py"},
                    ],
                },
            ],
        }

    def result_payload(self) -> dict[str, object]:
        return {
            "schema": "ofk.worker-result.v1",
            "task_id": "result-contract-test",
            "revision": 3,
            "package_id": "package-1",
            "status": "passed",
            "changed_files": ["skills/writing-plans/scripts/validate_worker_result.py"],
            "delivered_behavior": "The result validator enforces the contract",
            "checks": [
                {"id": "CHK-ONE", "status": "pass", "evidence": "passed"},
                {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
            ],
            "assumptions": [],
            "residual_risks": [],
            "unrelated_failures": [],
        }

    def task_owned_failure(self) -> dict[str, object]:
        return {
            "kind": "task_owned",
            "check_id": "CHK-ONE",
            "failure_class": "assertion",
            "stable_location": "validator.py:100",
            "normalized_message": "expected pass",
            "hypothesis": "The result was built from stale output",
            "consecutive_count": 1,
            "reset_reason": None,
            "diff_reference": ".tasks/current.diff",
        }

    def environment_failure(self) -> dict[str, object]:
        return {
            "kind": "environment",
            "check_id": None,
            "failure_class": "service_unavailable",
            "stable_location": "pre-check",
            "normalized_message": "Validation service unavailable",
            "hypothesis": "The environment could not start the check",
            "consecutive_count": 0,
            "reset_reason": "environment failure is not counted",
            "diff_reference": None,
        }

    def write_json(self, path: Path, value: object) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def validate(self, value: object | None = None) -> dict[str, object]:
        self.write_json(self.result_path, self.result_payload() if value is None else value)
        return validator.validate_result(self.contract_path, self.result_path, "package-1")

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(CLI), *args],
            text=True,
            capture_output=True,
        )

    def test_passed_result_requires_exact_identity_paths_and_checks(self) -> None:
        normalized = self.validate()
        self.assertEqual(normalized["status"], "passed")
        self.assertNotIn("failure", normalized)

        for field, value in (
            ("task_id", "other-task"),
            ("revision", 4),
            ("package_id", "other-package"),
        ):
            result = self.result_payload()
            result[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(
                validator.ResultError, "match|package not found"
            ):
                self.validate(result)

        for path in (
            "./skills/writing-plans/scripts/validate_worker_result.py",
            "skills/writing-plans/scripts/unknown.py",
            "/absolute/path.py",
            "skills\\writing-plans\\scripts\\validate_worker_result.py",
        ):
            result = self.result_payload()
            result["changed_files"] = [path]
            with self.subTest(path=path), self.assertRaises(validator.ResultError):
                self.validate(result)

    def test_failed_result_accepts_task_owned_and_environment_failure_state(self) -> None:
        task_owned = self.result_payload()
        task_owned["status"] = "failed"
        task_owned["checks"] = [
            {"id": "CHK-ONE", "status": "fail", "evidence": "failed"},
            {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
        ]
        task_owned["failure"] = self.task_owned_failure()
        self.assertEqual(self.validate(task_owned)["status"], "failed")

        environment = self.result_payload()
        environment["status"] = "failed"
        environment["checks"] = [
            {"id": "CHK-ONE", "status": "not_run", "evidence": "not run"},
            {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
        ]
        environment["failure"] = self.environment_failure()
        self.assertEqual(self.validate(environment)["failure"]["kind"], "environment")  # type: ignore[index]

    def test_task_owned_failure_cannot_reference_not_run_check(self) -> None:
        result = self.result_payload()
        result["status"] = "failed"
        result["checks"] = [
            {"id": "CHK-ONE", "status": "not_run", "evidence": "not run"},
            {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
        ]
        result["failure"] = self.task_owned_failure()
        with self.assertRaisesRegex(validator.ResultError, "failed check"):
            self.validate(result)

    def test_validation_uses_expected_package_id_in_two_package_contract(self) -> None:
        result = self.result_payload()
        result["package_id"] = "package-2"
        result["changed_files"] = ["skills/writing-plans/scripts/task_contract.py"]
        result["checks"] = [
            {"id": "CHK-OTHER", "status": "pass", "evidence": "passed"},
        ]
        self.write_json(self.result_path, result)

        with self.assertRaisesRegex(validator.ResultError, "does not match contract package"):
            validator.validate_result(self.contract_path, self.result_path, "package-1")
        self.assertEqual(
            validator.validate_result(self.contract_path, self.result_path, "package-2")["package_id"],
            "package-2",
        )

    def test_status_check_and_failure_mismatches_fail_closed(self) -> None:
        passed_with_failure = self.result_payload()
        passed_with_failure["failure"] = self.task_owned_failure()
        with self.assertRaisesRegex(validator.ResultError, "must not contain failure"):
            self.validate(passed_with_failure)

        failed_without_failed_check = self.result_payload()
        failed_without_failed_check["status"] = "failed"
        failed_without_failed_check["failure"] = self.task_owned_failure()
        with self.assertRaisesRegex(validator.ResultError, "requires a fail"):
            self.validate(failed_without_failed_check)

        failed_with_wrong_check = self.result_payload()
        failed_with_wrong_check["status"] = "failed"
        failed_with_wrong_check["checks"] = [
            {"id": "CHK-ONE", "status": "fail", "evidence": "failed"},
            {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
        ]
        wrong_failure = self.task_owned_failure()
        wrong_failure["check_id"] = "CHK-TWO"
        failed_with_wrong_check["failure"] = wrong_failure
        with self.assertRaisesRegex(validator.ResultError, "failed check"):
            self.validate(failed_with_wrong_check)

        invalid_environment = self.result_payload()
        invalid_environment["status"] = "failed"
        invalid_environment["checks"] = [
            {"id": "CHK-ONE", "status": "not_run", "evidence": "not run"},
            {"id": "CHK-TWO", "status": "pass", "evidence": "passed"},
        ]
        bad_environment = self.environment_failure()
        bad_environment["consecutive_count"] = 1
        invalid_environment["failure"] = bad_environment
        with self.assertRaisesRegex(validator.ResultError, "requires consecutive_count 0"):
            self.validate(invalid_environment)

    def test_schema_unknown_duplicate_and_nonfinite_values_are_rejected(self) -> None:
        unknown = self.result_payload()
        unknown["extra"] = True
        with self.assertRaisesRegex(validator.ResultError, "unknown result key"):
            self.validate(unknown)

        duplicate = '{"schema":"ofk.worker-result.v1","schema":"other"}'
        self.result_path.write_text(duplicate, encoding="utf-8")
        with self.assertRaisesRegex(validator.ResultError, "duplicate JSON key"):
            validator.validate_result(self.contract_path, self.result_path, "package-1")

        self.result_path.write_text("{\"package_id\":\"package-1\",\"revision\":NaN}", encoding="utf-8")
        with self.assertRaisesRegex(validator.ResultError, "invalid JSON constant"):
            validator.validate_result(self.contract_path, self.result_path, "package-1")

    def test_checks_are_exact_and_arrays_are_unique(self) -> None:
        missing = self.result_payload()
        missing["checks"] = [{"id": "CHK-ONE", "status": "pass", "evidence": "passed"}]
        with self.assertRaisesRegex(validator.ResultError, "checks IDs"):
            self.validate(missing)

        duplicate = self.result_payload()
        duplicate["assumptions"] = ["same", "same"]
        with self.assertRaisesRegex(validator.ResultError, "duplicate values"):
            self.validate(duplicate)

        duplicate_file = self.result_payload()
        duplicate_file["changed_files"] = [
            "skills/writing-plans/scripts/validate_worker_result.py",
            "skills/writing-plans/scripts/validate_worker_result.py",
        ]
        with self.assertRaisesRegex(validator.ResultError, "changed_files"):
            self.validate(duplicate_file)

    def test_cli_requires_expected_package_and_returns_nonzero_on_failure(self) -> None:
        self.write_json(self.result_path, self.result_payload())
        missing_package = self.run_cli(
            "--contract",
            str(self.contract_path),
            "--result",
            str(self.result_path),
        )
        self.assertNotEqual(missing_package.returncode, 0)
        self.assertIn("--package-id", missing_package.stderr)

        valid = self.run_cli(
            "--contract",
            str(self.contract_path),
            "--result",
            str(self.result_path),
            "--package-id",
            "package-1",
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)

        spoofed = self.run_cli(
            "--contract",
            str(self.contract_path),
            "--result",
            str(self.result_path),
            "--package-id",
            "package-2",
        )
        self.assertNotEqual(spoofed.returncode, 0)

        failed = self.result_payload()
        failed["changed_files"] = ["skills/writing-plans/scripts/not-allowlisted.py"]
        self.write_json(self.result_path, failed)
        invalid = self.run_cli(
            "--contract",
            str(self.contract_path),
            "--result",
            str(self.result_path),
            "--package-id",
            "package-1",
        )
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("error:", invalid.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
