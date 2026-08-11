#!/usr/bin/env python3
"""Validate one ``ofk.worker-result.v2`` result against its task contract."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Mapping

try:
    from task_contract import ContractError, find_package, load_contract
except ImportError:  # pragma: no cover - supports package-style imports in callers
    from .task_contract import ContractError, find_package, load_contract


class ResultError(ValueError):
    """Raised when a worker result violates the V2 result contract."""


RESULT_KEYS = frozenset(
    (
        "schema",
        "task_id",
        "revision",
        "package_id",
        "status",
        "actual_changed_files",
        "changed_files",  # input compatibility alias; canonical output uses actual_changed_files
        "delivered_behavior",
        "checks",
        "assumptions",
        "residual_risks",
        "unrelated_failures",
        "warnings",
        "failure",
    )
)
REQUIRED_RESULT_KEYS = RESULT_KEYS - {"failure", "actual_changed_files", "changed_files", "warnings"}
CHECK_KEYS = frozenset(("id", "status", "evidence"))
FAILURE_KEYS = frozenset(
    (
        "kind",
        "check_id",
        "failure_class",
        "stable_location",
        "normalized_message",
        "hypothesis",
        "reset_reason",
        "diff_reference",
    )
)
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
GLOB_CHARACTERS = frozenset("*?[]{}")


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ResultError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ResultError(f"invalid JSON constant: {value}")


def _validate_json_values(value: Any, field: str = "JSON") -> None:
    if isinstance(value, str):
        if "\x00" in value:
            raise ResultError(f"{field} must not contain NUL")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ResultError(f"{field} must contain valid UTF-8") from exc
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ResultError(f"{field} must not contain non-finite numbers")
    if isinstance(value, dict):
        for key, child in value.items():
            _validate_json_values(key, f"{field} key")
            _validate_json_values(child, f"{field}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_json_values(child, f"{field}[{index}]")


def _validate_keys(
    value: Mapping[str, Any],
    allowed: frozenset[str],
    required: frozenset[str],
    field: str,
    *,
    soft_unknown: bool = False,
) -> list[str]:
    unknown = sorted(set(value) - allowed)
    if unknown and not soft_unknown:
        raise ResultError(f"unknown {field} key(s): {', '.join(unknown)}")
    missing = sorted(required - set(value))
    if missing:
        raise ResultError(f"missing {field} key(s): {', '.join(missing)}")
    return unknown


def _object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ResultError(f"{field} must be an object")
    return value


def _nonempty_string(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ResultError(f"{field} must be a string")
    if not value.strip():
        raise ResultError(f"{field} must not be empty or whitespace-only")
    if "\x00" in value:
        raise ResultError(f"{field} must not contain NUL")
    return value


def _identifier(value: Any, field: str) -> str:
    value = _nonempty_string(value, field)
    if not ID_PATTERN.fullmatch(value):
        raise ResultError(f"{field} must match [A-Za-z0-9][A-Za-z0-9._-]*")
    return value


def _positive_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResultError(f"{field} must be an integer")
    if value < 1:
        raise ResultError(f"{field} must be >= 1")
    return value


def _nonnegative_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResultError(f"{field} must be a non-negative integer")
    if value < 0:
        raise ResultError(f"{field} must be a non-negative integer")
    return value


def _string_list(value: Any, field: str, *, allow_empty: bool) -> list[str]:
    if not isinstance(value, list):
        raise ResultError(f"{field} must be a list")
    if not allow_empty and not value:
        raise ResultError(f"{field} must not be empty")
    result = [_nonempty_string(item, f"{field}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ResultError(f"{field} must not contain duplicate values")
    return result


def _warnings(value: Any) -> list[str]:
    if value is None:
        return []
    return _string_list(value, "warnings", allow_empty=True)


def _relative_path(value: Any, field: str) -> str:
    path = _nonempty_string(value, field)
    if path != path.strip():
        raise ResultError(f"{field} must be a normalized repository-relative path")
    if path.startswith("/"):
        raise ResultError(f"{field} must be repository-relative")
    if "\\" in path:
        raise ResultError(f"{field} must use POSIX separators")
    if any(character in GLOB_CHARACTERS for character in path):
        raise ResultError(f"{field} must not contain glob syntax")
    parts = path.split("/")
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ResultError(f"{field} must be a normalized repository-relative path")
    return path


def _nullable_string(value: Any, field: str) -> str | None:
    if value is None:
        return None
    return _nonempty_string(value, field)


def _load_result(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as stream:
            value = json.load(
                stream,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_json_constant,
            )
    except FileNotFoundError as exc:
        raise ResultError(f"result JSON not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ResultError(f"invalid result JSON: {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        raise ResultError(f"result JSON is not UTF-8: {path}") from exc
    except ResultError:
        raise
    except OSError as exc:
        raise ResultError(f"cannot read result JSON: {path}") from exc

    if not isinstance(value, dict):
        raise ResultError("result JSON must be an object")
    _validate_json_values(value)
    return value


def _normalize_checks(
    value: Any, expected_ids: set[str]
) -> tuple[list[dict[str, Any]], set[str]]:
    if not isinstance(value, list):
        raise ResultError("checks must be a list")
    if not value:
        raise ResultError("checks must not be empty")

    checks: list[dict[str, Any]] = []
    check_ids: set[str] = set()
    for index, item in enumerate(value):
        field = f"checks[{index}]"
        check = _object(item, field)
        _validate_keys(check, CHECK_KEYS, CHECK_KEYS, field)
        check_id = _identifier(check["id"], f"{field}.id")
        if check_id in check_ids:
            raise ResultError(f"checks must not contain duplicate IDs: {check_id}")
        check_ids.add(check_id)
        status = _nonempty_string(check["status"], f"{field}.status")
        if status not in {"pass", "fail", "not_run"}:
            raise ResultError(f"{field}.status must be pass, fail, or not_run")
        evidence = _nonempty_string(check["evidence"], f"{field}.evidence")
        checks.append({"id": check_id, "status": status, "evidence": evidence})

    if check_ids != expected_ids:
        missing = sorted(expected_ids - check_ids)
        extra = sorted(check_ids - expected_ids)
        details = []
        if missing:
            details.append(f"missing {', '.join(missing)}")
        if extra:
            details.append(f"unexpected {', '.join(extra)}")
        raise ResultError("checks IDs must exactly match contract validation IDs (" + "; ".join(details) + ")")
    return checks, check_ids


def _normalize_failure(
    value: Any,
    checks: Mapping[str, Mapping[str, Any]],
    expected_ids: set[str],
) -> dict[str, Any]:
    failure = _object(value, "failure")
    _validate_keys(failure, FAILURE_KEYS, FAILURE_KEYS, "failure")

    kind = _nonempty_string(failure["kind"], "failure.kind")
    if kind not in {"task_owned", "environment"}:
        raise ResultError("failure.kind must be task_owned or environment")
    check_id_value = failure["check_id"]
    check_id = None if check_id_value is None else _identifier(check_id_value, "failure.check_id")
    if check_id is not None and check_id not in expected_ids:
        raise ResultError("failure.check_id must be a declared validation ID")

    failure_class = _nonempty_string(failure["failure_class"], "failure.failure_class")
    stable_location = _nonempty_string(failure["stable_location"], "failure.stable_location")
    normalized_message = _nonempty_string(
        failure["normalized_message"], "failure.normalized_message"
    )
    hypothesis = _nonempty_string(failure["hypothesis"], "failure.hypothesis")
    reset_reason = _nullable_string(failure["reset_reason"], "failure.reset_reason")
    diff_reference = _nullable_string(failure["diff_reference"], "failure.diff_reference")

    if kind == "task_owned":
        if check_id is None:
            raise ResultError("task_owned failure requires check_id")
        if checks[check_id]["status"] != "fail":
            raise ResultError("task_owned failure.check_id must identify a failed check")
        if diff_reference is None:
            raise ResultError("task_owned failure requires diff_reference")
    else:
        if reset_reason is None:
            raise ResultError("environment failure requires reset_reason")

    return {
        "kind": kind,
        "check_id": check_id,
        "failure_class": failure_class,
        "stable_location": stable_location,
        "normalized_message": normalized_message,
        "hypothesis": hypothesis,
        "reset_reason": reset_reason,
        "diff_reference": diff_reference,
    }


def _normalize_result(
    result: Mapping[str, Any], contract: Mapping[str, Any], package: Mapping[str, Any]
) -> dict[str, Any]:
    unknown = _validate_keys(
        result, RESULT_KEYS, REQUIRED_RESULT_KEYS, "result", soft_unknown=True
    )

    if result["schema"] != "ofk.worker-result.v2":
        if result["schema"] == "ofk.worker-result.v1":
            raise ResultError("ofk.worker-result.v1 is retired; explicit reapproval is required")
        raise ResultError("result.schema must be ofk.worker-result.v2")
    task_id = _identifier(result["task_id"], "result.task_id")
    revision = _positive_integer(result["revision"], "result.revision")
    package_id = _identifier(result["package_id"], "result.package_id")
    if task_id != contract["task_id"]:
        raise ResultError("result.task_id does not match contract")
    if revision != contract["revision"]:
        raise ResultError("result.revision does not match contract")
    if package_id != package["id"]:
        raise ResultError("result.package_id does not match contract package")

    status = _nonempty_string(result["status"], "result.status")
    if status not in {"passed", "failed"}:
        raise ResultError("result.status must be passed or failed")

    claim_key = "actual_changed_files" if "actual_changed_files" in result else "changed_files"
    claimed_value = result.get(claim_key)
    claimed_files = [
        _relative_path(item, f"{claim_key}[{index}]")
        for index, item in enumerate(claimed_value)
    ] if isinstance(claimed_value, list) else None
    if claimed_files is None:
        raise ResultError("result must contain actual_changed_files")
    if len(claimed_files) != len(set(claimed_files)):
        raise ResultError(f"{claim_key} must not contain duplicate values")
    claimed_files.sort()
    allowlist = set(package["scope"]["write_allowlist"])
    warnings = _warnings(result.get("warnings"))
    if unknown:
        warnings.append(f"ignored unknown result key(s): {', '.join(unknown)}")
    outside_claim = sorted(set(claimed_files) - allowlist)
    if outside_claim:
        warnings.append("claimed files outside allowlist ignored in favor of actual inventory: " + ", ".join(outside_claim))

    delivered_behavior = _nonempty_string(
        result["delivered_behavior"], "delivered_behavior"
    )
    expected_ids = {entry["id"] for entry in package["validation"]}
    checks, _ = _normalize_checks(result["checks"], expected_ids)
    checks_by_id = {check["id"]: check for check in checks}
    checks = [checks_by_id[entry["id"]] for entry in package["validation"]]
    checks_by_id = {check["id"]: check for check in checks}
    assumptions = _string_list(result["assumptions"], "assumptions", allow_empty=True)
    residual_risks = _string_list(result["residual_risks"], "residual_risks", allow_empty=True)
    unrelated_failures = _string_list(
        result["unrelated_failures"], "unrelated_failures", allow_empty=True
    )

    failed_ids = {
        check_id
        for check_id, check in checks_by_id.items()
        if check["status"] in {"fail", "not_run"}
    }
    if status == "passed":
        if failed_ids:
            raise ResultError("passed result requires every check to pass")
        if "failure" in result:
            raise ResultError("passed result must not contain failure")
        failure = None
    else:
        if not failed_ids:
            raise ResultError("failed result requires a fail or not_run check")
        if "failure" not in result:
            raise ResultError("failed result requires structured failure details")
        failure = _normalize_failure(result["failure"], checks_by_id, expected_ids)

    normalized: dict[str, Any] = {
        "schema": "ofk.worker-result.v2",
        "task_id": task_id,
        "revision": revision,
        "package_id": package_id,
        "status": status,
        "actual_changed_files": [],
        "delivered_behavior": delivered_behavior,
        "checks": checks,
        "assumptions": assumptions,
        "residual_risks": residual_risks,
        "unrelated_failures": unrelated_failures,
        "warnings": sorted(set(warnings)),
    }
    if failure is not None:
        normalized["failure"] = failure
    return normalized


def validate_result(
    contract_path: Path,
    result_path: Path,
    expected_package_id: str,
    actual_changed_files0: Path | None = None,
    *,
    authoritative_checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Load and validate one result against the orchestrator-selected package."""

    try:
        contract = load_contract(contract_path)
    except ContractError as exc:
        raise ResultError(str(exc)) from exc
    try:
        package = find_package(contract, expected_package_id)
    except ContractError as exc:
        raise ResultError(str(exc)) from exc
    result = _load_result(result_path)
    if authoritative_checks is not None:
        result = dict(result)
        result["checks"] = authoritative_checks
    normalized = _normalize_result(result, contract, package)
    if actual_changed_files0 is None:
        raise ResultError("--actual-changed-files0 is required")
    actual = _read_changed_files0(actual_changed_files0)
    allowlist = set(package["scope"]["write_allowlist"])
    outside_actual = sorted(set(actual) - allowlist)
    if outside_actual:
        raise ResultError("actual inventory contains writes outside allowlist: " + ", ".join(outside_actual))
    claimed = tuple(sorted(_claimed_files(result)))
    if claimed != actual:
        normalized["warnings"] = sorted(
            set(normalized["warnings"]) | {"claimed files differ from canonical actual inventory; actual inventory used"}
        )
    normalized["actual_changed_files"] = list(actual)
    return normalized


def _claimed_files(result: Mapping[str, Any]) -> list[str]:
    key = "actual_changed_files" if "actual_changed_files" in result else "changed_files"
    value = result.get(key)
    if not isinstance(value, list):
        raise ResultError("result must contain actual_changed_files")
    return [_relative_path(item, f"{key}[{index}]") for index, item in enumerate(value)]


def _read_changed_files0(path: Path) -> tuple[str, ...]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise ResultError(f"actual changed-files inventory not found: {path}") from exc
    except OSError as exc:
        raise ResultError(f"cannot read actual changed-files inventory: {path}") from exc
    if not raw:
        return ()
    if not raw.endswith(b"\0"):
        raise ResultError("actual changed-files inventory must be NUL terminated")
    fields = raw[:-1].split(b"\0")
    paths: list[str] = []
    for index, field in enumerate(fields):
        try:
            value = field.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ResultError(f"actual changed-files inventory entry {index} is not UTF-8") from exc
        paths.append(_relative_path(value, f"actual_changed_files0[{index}]"))
    if len(paths) != len(set(paths)):
        raise ResultError("actual changed-files inventory must not contain duplicates")
    return tuple(sorted(paths))


def _atomic_emit(path: Path, value: Mapping[str, Any]) -> None:
    if path.exists() and path.is_dir():
        raise ResultError(f"emit path is a directory: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise ResultError(f"cannot publish accepted result: {path}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", required=True, metavar="JSON")
    parser.add_argument("--result", required=True, metavar="JSON")
    parser.add_argument("--package-id", required=True, metavar="ID")
    parser.add_argument("--actual-changed-files0", required=True, metavar="PATH")
    parser.add_argument("--emit", metavar="PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        normalized = validate_result(
            Path(args.contract),
            Path(args.result),
            args.package_id,
            Path(args.actual_changed_files0),
        )
        if args.emit:
            _atomic_emit(Path(args.emit), normalized)
    except (OSError, ResultError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["ResultError", "build_parser", "main", "validate_result"]
