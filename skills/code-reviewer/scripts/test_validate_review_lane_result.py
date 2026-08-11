#!/usr/bin/env python3
"""Focused tests for the strict review-lane contract and group acceptance."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import validate_review_lane_result as validator  # noqa: E402


TASK_ID = "flow-simplification-v1-repo"


def _pre_finding(
    finding_id: str = "PM-001", *, severity: str = "HIGH", evidence: list[str] | None = None
) -> dict[str, object]:
    return {
        "id": finding_id,
        "severity": severity,
        "symptom": "The operation can fail.",
        "causal_mechanism": "The changed boundary lacks a guard.",
        "proof_operation": "Run the focused check.",
        "smallest_mitigation": "Add the missing guard.",
        "blast_radius": "The affected task stops.",
        "rollback_implication": "Restore the previous behavior.",
        "evidence": evidence or ["skills/example.py:10"],
    }


def _code_finding(
    finding_id: str = "CR-001", *, severity: str = "HIGH", evidence: list[str] | None = None
) -> dict[str, object]:
    return {
        "id": finding_id,
        "severity": severity,
        "location": "skills/example.py:10",
        "risk": "The invalid value is accepted.",
        "causality": "The new parser does not reject it.",
        "evidence": evidence or ["skills/example.py:10"],
        "first_fix": "Reject the invalid value before use.",
    }


def _report(
    *,
    kind: str = "pre_mortem",
    mode: str = "premortem",
    lane: str = "sol",
    findings: list[dict[str, object]] | None = None,
    verdict: str | None = None,
    **overrides: object,
) -> dict[str, object]:
    if findings is None:
        findings = []
    if verdict is None:
        if kind == "pre_mortem":
            verdict = "PASS" if not findings else "REVISE"
        else:
            verdict = "APPROVED" if not findings else "NEEDS_CHANGES"
    result: dict[str, object] = {
        "schema": validator.SCHEMA,
        "kind": kind,
        "task_id": TASK_ID,
        "revision": 1,
        "round": 1,
        "mode": mode,
        "lane": lane,
        "findings": findings,
        "verdict": verdict,
    }
    result.update(overrides)
    return result


def _metadata(lane: str, route: str = "opencode", *, model: str | None = None) -> dict[str, object]:
    if model is None:
        model = {
            "sol": "gpt-5.6-sol",
            "deepseek": "opencode-go/deepseek-v4-pro",
            "glm": "opencode-go/glm-5.2",
        }[lane]
        if route == "direct" and lane == "deepseek":
            model = "deepseek/deepseek-v4-pro"
    return {
        "status": "success",
        "exit_code": 0,
        "output_published": True,
        "model": model,
        "response": {
            "api": "pi-messages",
            "provider": model.split("/", 1)[0],
            "model": model.split("/", 1)[-1],
            "stopReason": "stop",
        },
    }


class ReviewLaneValidationTests(unittest.TestCase):
    def assertInvalid(self, value: object, message: str = "") -> None:
        with self.assertRaises(validator.ReviewValidationError, msg=message):
            validator.validate_report(value)  # type: ignore[arg-type]

    def test_valid_premortem_and_code_review_reports(self) -> None:
        pre = validator.validate_report(
            _report(findings=[_pre_finding()], verdict="REVISE"),
            task_id=TASK_ID,
            revision=1,
            expected_round=1,
            mode="premortem",
            lane="sol",
        )
        code = validator.validate_report(
            _report(
                kind="code_review",
                mode="simple",
                lane="sol",
                findings=[_code_finding()],
                verdict="NEEDS_CHANGES",
            ),
            task_id=TASK_ID,
            revision=1,
            expected_round=1,
            mode="simple",
            lane="sol",
        )
        self.assertEqual(pre["verdict"], "REVISE")
        self.assertEqual(code["verdict"], "NEEDS_CHANGES")

    def test_three_malformed_deepseek_reports_are_rejected(self) -> None:
        malformed = (
            "# Technical Pre-Mortem Findings\n\nVerdict: REVISE\n",
            "Here is the report:\n```json\n{}\n```\n",
            "**Finding 1**: the report is prose, not JSON",
        )
        for text in malformed:
            with self.assertRaises(validator.ReviewValidationError):
                validator.validate_report(text)

    def test_duplicate_keys_and_non_finite_numbers_are_rejected(self) -> None:
        duplicate = '{"schema":"ofk.review-lane-result.v1","schema":"wrong"}'
        with self.assertRaises(validator.ReviewValidationError):
            validator.load_strict_json(duplicate)
        with self.assertRaises(validator.ReviewValidationError):
            validator.load_strict_json("NaN")
        with self.assertRaises(validator.ReviewValidationError):
            validator.load_strict_json('{"value":1e999}')

    def test_wrong_identity_is_rejected_and_unknown_fields_warn(self) -> None:
        wrong_task = _report(task_id="wrong-task")
        with self.assertRaises(validator.ReviewValidationError):
            validator.validate_report(wrong_task, task_id=TASK_ID)
        unknown = _report(extra="not allowed")
        result = validator.validate_report(unknown)
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["warnings"], ["ignored unknown report key(s): extra"])

    def test_duplicate_ids_are_rejected_and_severity_order_is_canonicalized(self) -> None:
        duplicate = _report(
            findings=[_pre_finding("PM-001", severity="HIGH"), _pre_finding("PM-001", severity="LOW")],
            verdict="REVISE",
        )
        self.assertInvalid(duplicate)
        out_of_order = _report(
            findings=[_pre_finding("PM-001", severity="LOW"), _pre_finding("PM-002", severity="HIGH")],
            verdict="REVISE",
        )
        result = validator.validate_report(out_of_order)
        self.assertEqual([finding["severity"] for finding in result["findings"]], ["HIGH", "LOW"])
        self.assertIn("findings reordered from highest to lowest severity", result["warnings"])

    def test_verdict_is_canonicalized_from_findings(self) -> None:
        cases = (
            (_report(findings=[_pre_finding()], verdict="PASS"), "REVISE"),
            (_report(kind="code_review", mode="simple", findings=[], verdict="NEEDS_CHANGES"), "APPROVED"),
            (
                _report(
                    kind="code_review",
                    mode="simple",
                    findings=[_code_finding(severity="BLOCKER")],
                    verdict="NEEDS_CHANGES",
                ),
                "BLOCKED",
            ),
        )
        for report, expected in cases:
            with self.subTest(expected=expected):
                result = validator.validate_report(report)
                self.assertEqual(result["verdict"], expected)
                self.assertTrue(any("canonical verdict" in warning for warning in result["warnings"]))

    def test_mode_kind_and_lane_combinations_are_strict(self) -> None:
        self.assertInvalid(_report(mode="simple", lane="deepseek", kind="code_review"))
        self.assertInvalid(_report(mode="ordinary", lane="glm"))
        self.assertInvalid(_report(kind="code_review", mode="premortem", lane="sol"))

    def test_evidence_must_be_a_unique_nonempty_list(self) -> None:
        invalid = _report(findings=[_pre_finding(evidence="skills/example.py:10")], verdict="REVISE")
        self.assertInvalid(invalid)
        invalid = _report(
            findings=[_pre_finding(evidence=["skills/example.py:10", "skills/example.py:10"])],
            verdict="REVISE",
        )
        self.assertInvalid(invalid)

    def test_transport_metadata_requires_success_published_pinned_model(self) -> None:
        metadata = _metadata("deepseek")
        self.assertEqual(
            validator.validate_transport_metadata(metadata, lane="deepseek", route="opencode")["status"],
            "success",
        )
        for field, value in (
            ("status", "timeout"),
            ("exit_code", 1),
            ("output_published", False),
        ):
            invalid = _metadata("deepseek")
            invalid[field] = value
            with self.assertRaises(validator.ReviewValidationError):
                validator.validate_transport_metadata(invalid, lane="deepseek", route="opencode")
        with self.assertRaises(validator.ReviewValidationError):
            validator.validate_transport_metadata(
                _metadata("deepseek", model="wrong/model"), lane="deepseek", route="opencode"
            )
        for field, value in (("provider", "deepseek"), ("model", "wrong-model")):
            invalid = _metadata("deepseek")
            invalid["response"][field] = value  # type: ignore[index]
            with self.subTest(field=field), self.assertRaises(validator.ReviewValidationError):
                validator.validate_report(
                    _report(kind="code_review", mode="ordinary", lane="deepseek"),
                    metadata=invalid,
                    route="opencode",
                )

    def test_stop_reason_must_be_stop(self) -> None:
        metadata = _metadata("deepseek")
        metadata["response"]["stopReason"] = "length"  # type: ignore[index]
        with self.assertRaises(validator.ReviewValidationError):
            validator.validate_transport_metadata(metadata, lane="deepseek", route="opencode")

    def test_external_transport_failure_makes_group_incomplete(self) -> None:
        for field, value in (
            ("exit_code", 1),
            ("stopReason", "length"),
            ("provider", "deepseek"),
            ("model", "wrong-model"),
        ):
            metadata = _metadata("deepseek")
            if field == "exit_code":
                metadata[field] = value
            else:
                metadata["response"][field] = value  # type: ignore[index]
            group = {
                "task_id": TASK_ID,
                "revision": 1,
                "round": 1,
                "mode": "ordinary",
                "route": "opencode",
                "lanes": {
                    "sol": {
                        "report": _report(kind="code_review", mode="ordinary"),
                    },
                    "deepseek": {
                        "report": _report(
                            kind="code_review", mode="ordinary", lane="deepseek"
                        ),
                        "metadata": metadata,
                    },
                },
            }
            with self.subTest(field=field):
                result = validator.validate_group(group)
                self.assertFalse(result["complete"])
                self.assertEqual(result["accepted_lanes"], ["sol"])
                self.assertEqual(result["verdict"], "INCOMPLETE")
        metadata = _metadata("deepseek")
        metadata["response"]["stopReason"] = "undocumented"  # type: ignore[index]
        with self.assertRaises(validator.ReviewValidationError):
            validator.validate_transport_metadata(metadata, lane="deepseek", route="opencode")

    def test_simple_group_is_complete_with_one_native_sol_lane(self) -> None:
        result = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "round": 1,
                "mode": "simple",
                "route": "native",
                "lanes": {
                    "sol": {
                        "report": _report(kind="code_review", mode="simple"),
                    }
                },
            }
        )
        self.assertEqual(result["schema"], validator.ACCEPTANCE_SCHEMA)
        self.assertEqual(result["kind"], "code_review")
        self.assertEqual(result["required_lanes"], ["sol"])
        self.assertEqual(result["accepted_lanes"], ["sol"])
        self.assertTrue(result["complete"])
        self.assertFalse(result["degraded"])
        self.assertEqual(result["verdict"], "APPROVED")

    def test_fast_guarded_and_strict_flow_statuses(self) -> None:
        fast = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "mode": "fast",
                "lanes": {"sol": {"report": _report(kind="code_review", mode="simple")}},
            }
        )
        self.assertEqual(fast["status"], "accepted")

        guarded = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "mode": "guarded",
                "route": "opencode",
                "lanes": {
                    "sol": {"report": _report(kind="code_review", mode="ordinary")},
                    "deepseek": {
                        "report": _report(
                            kind="code_review", mode="ordinary", lane="deepseek"
                        ),
                        "metadata": _metadata("deepseek"),
                    },
                },
            }
        )
        self.assertEqual(guarded["status"], "accepted")
        strict = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "mode": "premortem",
                "route": "direct",
                "lanes": {
                    "sol": {"report": _report(kind="pre_mortem", mode="premortem")},
                    "deepseek": {
                        "report": _report(kind="pre_mortem", mode="premortem", lane="deepseek"),
                        "metadata": _metadata("deepseek", "direct"),
                    },
                },
            }
        )
        self.assertEqual(strict["status"], "PASS")
        self.assertEqual(strict["kind"], "pre_mortem")

        strict_review = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "mode": "strict",
                "route": "opencode",
                "lanes": {
                    "sol": {"report": _report(kind="code_review", mode="strong")},
                    "deepseek": {
                        "report": _report(
                            kind="code_review", mode="strong", lane="deepseek"
                        ),
                        "metadata": _metadata("deepseek"),
                    },
                    "glm": {
                        "report": _report(kind="code_review", mode="strong", lane="glm"),
                        "metadata": _metadata("glm"),
                    },
                },
            }
        )
        self.assertEqual(strict_review["status"], "accepted")
        self.assertEqual(strict_review["kind"], "code_review")

    def test_strict_group_requires_strong_wire_mode(self) -> None:
        result = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "mode": "strict",
                "route": "direct",
                "lanes": {
                    "sol": {"report": _report(kind="code_review", mode="ordinary")},
                    "deepseek": {
                        "report": _report(mode="premortem", lane="deepseek"),
                        "metadata": _metadata("deepseek", "direct"),
                    },
                },
            }
        )
        self.assertEqual(result["status"], "incomplete")
        self.assertTrue(any("report.mode does not match expected mode" in warning for warning in result["warnings"]))

    def test_simple_group_requires_the_native_route(self) -> None:
        result = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "round": 1,
                "mode": "simple",
                "route": "none",
                "lanes": {
                    "sol": {
                        "report": _report(kind="code_review", mode="simple"),
                    }
                },
            }
        )
        self.assertFalse(result["complete"])
        self.assertFalse(result["degraded"])
        self.assertEqual(result["verdict"], "INCOMPLETE")

    def test_ordinary_group_requires_both_lanes_and_fails_closed(self) -> None:
        group = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "ordinary",
            "route": "opencode",
            "lanes": {
                "sol": {"report": _report(kind="code_review", mode="ordinary")}
            },
        }
        result = validator.validate_group(group)
        self.assertEqual(result["required_lanes"], ["sol", "deepseek"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["accepted_lanes"], ["sol"])
        self.assertEqual(result["verdict"], "INCOMPLETE")

    def test_strong_opencode_group_precedence_and_finding_refs(self) -> None:
        group = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "strong",
            "route": "opencode",
            "lanes": {
                "sol": {
                    "report": _report(
                        kind="code_review", mode="strong", lane="sol", findings=[], verdict="APPROVED"
                    ),
                },
                "deepseek": {
                    "report": _report(
                        kind="code_review", mode="strong", lane="deepseek", findings=[], verdict="APPROVED"
                    ),
                    "metadata": _metadata("deepseek"),
                },
                "glm": {
                    "report": _report(
                        kind="code_review",
                        mode="strong",
                        lane="glm",
                        findings=[_code_finding("CR-001", severity="HIGH")],
                        verdict="NEEDS_CHANGES",
                    ),
                    "metadata": _metadata("glm"),
                },
            },
        }
        result = validator.validate_group(group)
        self.assertTrue(result["complete"])
        self.assertFalse(result["degraded"])
        self.assertEqual(result["verdict"], "NEEDS_CHANGES")
        self.assertEqual(result["accepted_lanes"], ["sol", "deepseek", "glm"])
        self.assertEqual(result["finding_refs"], [{"lane": "glm", "id": "CR-001"}])
        self.assertEqual(
            set(result),
            {
                "schema",
                "kind",
                "task_id",
                "revision",
                "round",
                "mode",
                "route",
                "required_lanes",
                "accepted_lanes",
                "degraded",
                "complete",
                "verdict",
                "status",
                "warnings",
                "finding_refs",
            },
        )

    def test_direct_strong_group_is_incomplete_without_glm(self) -> None:
        group = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "strong",
            "route": "direct",
            "lanes": {
                "sol": {
                    "report": _report(kind="code_review", mode="strong"),
                },
                "deepseek": {
                    "report": _report(kind="code_review", mode="strong", lane="deepseek"),
                    "metadata": _metadata("deepseek", "direct"),
                },
            },
        }
        result = validator.validate_group(group)
        self.assertFalse(result["complete"])
        self.assertTrue(result["degraded"])
        self.assertEqual(result["required_lanes"], ["sol", "deepseek", "glm"])
        self.assertEqual(result["accepted_lanes"], ["sol", "deepseek"])
        self.assertIn("glm: missing required lane", result["warnings"])
        self.assertIn("group: route direct is invalid for mode strong", result["warnings"])

    def test_direct_strong_is_incomplete_even_with_all_lanes(self) -> None:
        group = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "strong",
            "route": "direct",
            "lanes": {
                "sol": {"report": _report(kind="code_review", mode="strong")},
                "deepseek": {
                    "report": _report(kind="code_review", mode="strong", lane="deepseek"),
                    "metadata": _metadata("deepseek", "direct"),
                },
                "glm": {
                    "report": _report(kind="code_review", mode="strong", lane="glm"),
                    "metadata": _metadata("glm", "direct"),
                },
            },
        }
        result = validator.validate_group(group)
        self.assertFalse(result["complete"])
        self.assertEqual(result["accepted_lanes"], ["sol", "deepseek", "glm"])
        self.assertEqual(
            validator.LAST_GROUP_DIAGNOSTICS,
            ("group: route direct is invalid for mode strong",),
        )

    def test_group_uses_authoritative_preflight_models(self) -> None:
        group = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "ordinary",
            "route": "opencode",
            "lanes": {
                "sol": {"report": _report(kind="code_review", mode="ordinary")},
                "deepseek": {
                    "report": _report(kind="code_review", mode="ordinary", lane="deepseek"),
                    "metadata": _metadata("deepseek"),
                },
            },
        }
        preflight = {
            "route": "opencode-go",
            "models": {
                "deepseek": "opencode-go/deepseek-v4-pro",
                "glm": "opencode-go/glm-5.2",
            },
        }
        result = validator.validate_group(group, preflight=preflight)
        self.assertTrue(result["complete"])
        wrong = dict(group)
        wrong["lanes"] = dict(group["lanes"])
        wrong["lanes"]["deepseek"] = {
            "report": group["lanes"]["deepseek"]["report"],
            "metadata": _metadata("deepseek", model="wrong/model"),
        }
        rejected = validator.validate_group(wrong, preflight=preflight)
        self.assertFalse(rejected["complete"])
        self.assertIn("deepseek: metadata.model is not the pinned model", validator.LAST_GROUP_DIAGNOSTICS)

    def test_none_strong_group_is_degraded_and_blocked(self) -> None:
        result = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "round": 1,
                "mode": "strong",
                "route": "none",
                "lanes": {},
            }
        )
        self.assertFalse(result["complete"])
        self.assertTrue(result["degraded"])
        self.assertEqual(result["verdict"], "INCOMPLETE")

    def test_group_rejects_invalid_report_and_missing_metadata(self) -> None:
        result = validator.validate_group(
            {
                "task_id": TASK_ID,
                "revision": 1,
                "round": 1,
                "mode": "ordinary",
                "route": "direct",
                "lanes": {
                    "sol": {"report": _report(kind="code_review", mode="ordinary")},
                    "deepseek": {
                        "report": _report(
                            kind="code_review", mode="ordinary", lane="deepseek"
                        ),
                    },
                },
            }
        )
        self.assertFalse(result["complete"])
        self.assertEqual(result["accepted_lanes"], ["sol"])
        self.assertEqual(result["verdict"], "INCOMPLETE")

    def test_group_identity_cannot_be_overridden_by_cli_expectations(self) -> None:
        group = {
            "task_id": "other-task",
            "revision": 1,
            "round": 1,
            "mode": "simple",
            "route": "native",
            "lanes": {},
        }
        with self.assertRaises(validator.ReviewValidationError):
            validator.validate_group(group, task_id=TASK_ID)

    def test_report_schema_matches_validator_contract(self) -> None:
        schema_path = next(
            path
            for directory in ("references", "chains")
            if (path := SCRIPT_DIR.parent / directory / "review-lane-result.v1.schema.json").is_file()
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        self.assertEqual(schema["$id"], validator.SCHEMA)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]), validator.REPORT_KEYS)
        self.assertEqual(schema["properties"]["schema"]["const"], validator.SCHEMA)
        self.assertEqual(tuple(schema["properties"]["kind"]["enum"]), validator.KINDS)
        self.assertEqual(tuple(schema["properties"]["mode"]["enum"]), validator.MODES)
        self.assertEqual(tuple(schema["properties"]["lane"]["enum"]), validator.LANES)
        self.assertEqual(tuple(schema["$defs"]["severity"]["enum"]), validator.SEVERITIES)
        self.assertEqual(
            set(schema["$defs"]["pre_mortem_finding"]["required"]),
            validator.PRE_MORTEM_FINDING_KEYS,
        )
        self.assertEqual(
            set(schema["$defs"]["code_review_finding"]["required"]),
            validator.CODE_REVIEW_FINDING_KEYS,
        )
        self.assertEqual(
            set(schema["properties"]["verdict"]["enum"]),
            set(validator.PRE_MORTEM_VERDICTS + validator.CODE_REVIEW_VERDICTS),
        )

        verdict_by_kind = {
            clause["if"]["properties"]["kind"]["const"]: clause["then"]["properties"]["verdict"]["enum"]
            for clause in schema["allOf"]
            if clause.get("if", {}).get("properties", {}).get("kind", {}).get("const")
        }
        self.assertEqual(tuple(verdict_by_kind["pre_mortem"]), validator.PRE_MORTEM_VERDICTS)
        self.assertEqual(tuple(verdict_by_kind["code_review"]), validator.CODE_REVIEW_VERDICTS)

    def test_gate_exit_semantics_and_compatibility_paths(self) -> None:
        accepted = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "simple",
            "route": "native",
            "lanes": {"sol": {"report": _report(kind="code_review", mode="simple")}},
        }
        needs_changes = {
            **accepted,
            "lanes": {
                "sol": {
                    "report": _report(
                        kind="code_review",
                        mode="simple",
                        findings=[_code_finding()],
                        verdict="NEEDS_CHANGES",
                    )
                }
            },
        }
        incomplete = {
            "task_id": TASK_ID,
            "revision": 1,
            "round": 1,
            "mode": "ordinary",
            "route": "opencode",
            "lanes": {
                "sol": {"report": _report(kind="code_review", mode="ordinary")},
            },
        }

        def run_cli(*args: str) -> tuple[int, dict[str, object] | None, str]:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                exit_code = validator.main(list(args))
            output = stdout.getvalue().strip()
            return exit_code, json.loads(output) if output else None, stderr.getvalue()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = {}
            for name, group in (
                ("accepted", accepted),
                ("needs-changes", needs_changes),
                ("incomplete", incomplete),
            ):
                path = root / f"{name}.json"
                path.write_text(json.dumps(group), encoding="utf-8")
                paths[name] = path

            for name, expected_code, group in (
                ("accepted", 0, accepted),
                ("needs-changes", validator.EXIT_GATE_REJECTION, needs_changes),
                ("incomplete", validator.EXIT_GATE_REJECTION, incomplete),
            ):
                with self.subTest(name=name):
                    exit_code, output, error = run_cli("group", str(paths[name]), "--gate")
                    self.assertEqual(exit_code, expected_code)
                    self.assertEqual(output, validator.validate_group(group))
                    if name == "incomplete":
                        self.assertEqual(error, "deepseek: missing required lane\n")
                    else:
                        self.assertEqual(error, "")

            exit_code, output, error = run_cli("group", str(paths["needs-changes"]))
            self.assertEqual(exit_code, 0)
            self.assertEqual(output, validator.validate_group(needs_changes))
            self.assertEqual(error, "")

            exit_code, output, error = run_cli(
                "--input", str(paths["accepted"]), "--mode", "group", "--gate"
            )
            self.assertEqual(exit_code, 0)
            self.assertEqual(output, validator.validate_report_group(accepted))
            self.assertEqual(error, "")

            invalid = root / "invalid.json"
            invalid.write_text("{}", encoding="utf-8")
            exit_code, output, error = run_cli("group", str(invalid), "--gate")
            self.assertEqual(exit_code, validator.EXIT_VALIDATION_ERROR)
            self.assertIsNone(output)
            self.assertIn("review-validator:", error)

    def test_cli_report_and_group_commands(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_path = root / "report.json"
            report_path.write_text(json.dumps(_report()), encoding="utf-8")
            self.assertEqual(validator.main(["report", str(report_path)]), 0)
            self.assertEqual(validator.main(["--input", str(report_path), "--mode", "report"]), 0)


if __name__ == "__main__":
    unittest.main()
