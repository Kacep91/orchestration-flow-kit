#!/usr/bin/env python3
"""Parse the single plan-derived task JSON used by the flow."""

from __future__ import annotations

import json
import hashlib
import math
import os
from pathlib import Path
import re
from typing import Any, Mapping


class ContractError(ValueError):
    """Raised when a task contract is missing or violates its schema."""


TASK_KEYS = frozenset(
    (
        "schema",
        "task_id",
        "revision",
        "flow_mode",
        "review_mode",  # legacy alias accepted while old task files are retired
        "goal",
        "assumptions",
        "acceptance_criteria",
        "non_scope",
        "packages",
        "approval",
        "package",
        "checks",
        "review",
        "hard_boundaries",
    )
)
ACCEPTANCE_KEYS = frozenset(("id", "text"))
PACKAGE_KEYS = frozenset(
    ("id", "owner", "objective", "scope", "contracts", "steps", "evidence", "validation")
)
SCOPE_KEYS = frozenset(("write_allowlist", "read_context", "non_scope"))
VALIDATION_KEYS = frozenset(("id", "command"))
PACKAGE_OWNERS = frozenset(("luna-worker", "luna-fast-worker"))
FLOW_MODES = frozenset(("fast", "guarded", "strict"))
REVIEW_MODES = frozenset(("mechanical", "simple", "ordinary", "strong", "premortem"))
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
GLOB_CHARACTERS = frozenset("*?[]{}")


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ContractError(f"invalid JSON constant: {value}")


def _validate_json_values(value: Any, field: str = "JSON") -> None:
    if isinstance(value, str):
        if "\x00" in value:
            raise ContractError(f"{field} must not contain NUL")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ContractError(f"{field} must contain valid UTF-8") from exc
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ContractError(f"{field} must not contain non-finite numbers")
    if isinstance(value, dict):
        for key, child in value.items():
            _validate_json_values(key, f"{field} key")
            _validate_json_values(child, f"{field}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_json_values(child, f"{field}[{index}]")


def _require_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractError(f"{field} must be an object")
    return value


def _validate_keys(
    value: Mapping[str, Any],
    allowed: frozenset[str],
    required: frozenset[str],
    field: str,
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ContractError(f"unknown {field} key(s): {', '.join(unknown)}")
    missing = sorted(required - set(value))
    if missing:
        raise ContractError(f"missing {field} key(s): {', '.join(missing)}")


def _required_string(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ContractError(f"{field} must be a string")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        raise ContractError(f"{field} must not be empty or whitespace-only")
    if "\x00" in normalized:
        raise ContractError(f"{field} must not contain NUL")
    try:
        normalized.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ContractError(f"{field} must contain valid UTF-8") from exc
    return normalized


def _required_id(value: Any, field: str) -> str:
    normalized = _required_string(value, field)
    if not ID_PATTERN.fullmatch(normalized):
        raise ContractError(
            f"{field} must match [A-Za-z0-9][A-Za-z0-9._-]*"
        )
    return normalized


def _required_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{field} must be an integer")
    if value < 1:
        raise ContractError(f"{field} must be >= 1")
    return value


def _required_strings(value: Any, field: str, *, allow_empty: bool) -> list[str]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be a list")
    if not allow_empty and not value:
        raise ContractError(f"{field} must not be empty")
    result = [_required_string(item, f"{field}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ContractError(f"{field} must not contain duplicate values")
    return result


def _validate_posix_path(value: Any, field: str, *, absolute: bool | None) -> str:
    path = _required_string(value, field)
    if path != path.strip():
        raise ContractError(f"{field} must be a normalized path")
    if "\\" in path:
        raise ContractError(f"{field} must use POSIX separators")
    if any(character in GLOB_CHARACTERS for character in path):
        raise ContractError(f"{field} must not contain glob syntax")

    is_absolute = path.startswith("/")
    if absolute is True and is_absolute:
        raise ContractError(f"{field} must be repository-relative")
    if absolute is False and not is_absolute:
        raise ContractError(f"{field} must be absolute")

    parts = path.split("/")
    if is_absolute:
        parts = parts[1:]
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ContractError(f"{field} must be a normalized path")
    return path


def _repository_root(contract_path: Path) -> Path:
    """Use the contract's worktree when discoverable, otherwise the cwd."""

    starts = [contract_path.parent, Path.cwd()]
    for start in starts:
        current = start.resolve()
        for candidate in (current, *current.parents):
            if (candidate / ".git").exists():
                return candidate
    return Path.cwd().resolve()


def _write_allowlist(value: Any, field: str, repository_root: Path) -> list[str]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be a list")
    if not value:
        raise ContractError(f"{field} must not be empty")

    result: list[str] = []
    for index, item in enumerate(value):
        path = _validate_posix_path(item, f"{field}[{index}]", absolute=True)
        candidate = repository_root / Path(*path.split("/"))
        try:
            resolved_parent = candidate.parent.resolve()
            resolved_parent.relative_to(repository_root)
            resolved_target = candidate.resolve()
            resolved_target.relative_to(repository_root)
        except (OSError, ValueError) as exc:
            raise ContractError(
                f"{field}[{index}] parent must remain under the repository root"
            ) from exc
        result.append(path)
    if len(result) != len(set(result)):
        raise ContractError(f"{field} must not contain duplicate values")
    return result


def _read_context(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be a list")
    if not value:
        raise ContractError(f"{field} must not be empty")
    result = [
        _validate_posix_path(item, f"{field}[{index}]", absolute=None)
        for index, item in enumerate(value)
    ]
    if len(result) != len(set(result)):
        raise ContractError(f"{field} must not contain duplicate values")
    return result


def _normalize_validation(value: Any, field: str) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be a list")
    if not value:
        raise ContractError(f"{field} must not be empty")

    result: list[dict[str, str]] = []
    ids: set[str] = set()
    for index, item in enumerate(value):
        entry = _require_object(item, f"{field}[{index}]")
        _validate_keys(entry, VALIDATION_KEYS, VALIDATION_KEYS, f"{field}[{index}]")
        entry_id = _required_id(entry["id"], f"{field}[{index}].id")
        if entry_id in ids:
            raise ContractError(f"{field} must not contain duplicate IDs: {entry_id}")
        ids.add(entry_id)
        result.append(
            {
                "id": entry_id,
                "command": _required_string(entry["command"], f"{field}[{index}].command"),
            }
        )
    return result


def _normalize_scope(value: Any, field: str, repository_root: Path) -> dict[str, Any]:
    scope = _require_object(value, field)
    _validate_keys(scope, SCOPE_KEYS, SCOPE_KEYS, field)
    return {
        "write_allowlist": _write_allowlist(
            scope["write_allowlist"], f"{field}.write_allowlist", repository_root
        ),
        "read_context": _read_context(scope["read_context"], f"{field}.read_context"),
        "non_scope": _required_strings(scope["non_scope"], f"{field}.non_scope", allow_empty=False),
    }


def _normalize_package(value: Any, field: str, repository_root: Path) -> dict[str, Any]:
    package = _require_object(value, field)
    _validate_keys(package, PACKAGE_KEYS, PACKAGE_KEYS, field)
    owner = _required_string(package["owner"], f"{field}.owner")
    if owner not in PACKAGE_OWNERS:
        raise ContractError(f"{field}.owner must be luna-worker or luna-fast-worker")
    return {
        "id": _required_id(package["id"], f"{field}.id"),
        "owner": owner,
        "objective": _required_string(package["objective"], f"{field}.objective"),
        "scope": _normalize_scope(package["scope"], f"{field}.scope", repository_root),
        "contracts": _required_strings(package["contracts"], f"{field}.contracts", allow_empty=False),
        "steps": _required_strings(package["steps"], f"{field}.steps", allow_empty=False),
        "evidence": _required_strings(package["evidence"], f"{field}.evidence", allow_empty=False),
        "validation": _normalize_validation(package["validation"], f"{field}.validation"),
    }


def _normalize_contract(value: Any, repository_root: Path) -> dict[str, Any]:
    contract = _require_object(value, "contract")
    schema = contract.get("schema")
    if schema == "ofk.task.v2":
        return _normalize_task(value, repository_root)
    if schema != "ofk.task-contract.v2":
        if schema == "ofk.task-contract.v1":
            raise ContractError("ofk.task-contract.v1 is retired; use one ofk.task.v2 JSON")
        raise ContractError("contract.schema must be ofk.task.v2")

    required = TASK_KEYS - {"flow_mode", "review_mode", "approval", "package", "checks", "review", "hard_boundaries"}
    _validate_keys(contract, TASK_KEYS, required, "contract")
    if "flow_mode" in contract and contract["flow_mode"] is None:
        raise ContractError("contract.flow_mode must be fast, guarded, or strict")
    flow_mode = _flow_mode(contract.get("flow_mode"), contract.get("review_mode"))

    assumptions = _required_strings(contract["assumptions"], "contract.assumptions", allow_empty=True)
    non_scope = _required_strings(contract["non_scope"], "contract.non_scope", allow_empty=True)

    criteria_value = contract["acceptance_criteria"]
    if not isinstance(criteria_value, list):
        raise ContractError("contract.acceptance_criteria must be a list")
    if not criteria_value:
        raise ContractError("contract.acceptance_criteria must not be empty")
    criteria: list[dict[str, str]] = []
    criteria_ids: set[str] = set()
    for index, item in enumerate(criteria_value):
        criterion = _require_object(item, f"contract.acceptance_criteria[{index}]")
        field = f"contract.acceptance_criteria[{index}]"
        _validate_keys(criterion, ACCEPTANCE_KEYS, ACCEPTANCE_KEYS, field)
        criterion_id = _required_id(criterion["id"], f"{field}.id")
        if criterion_id in criteria_ids:
            raise ContractError(f"contract.acceptance_criteria must not contain duplicate IDs: {criterion_id}")
        criteria_ids.add(criterion_id)
        criteria.append(
            {"id": criterion_id, "text": _required_string(criterion["text"], f"{field}.text")}
        )

    packages_value = contract["packages"]
    if not isinstance(packages_value, list):
        raise ContractError("contract.packages must be a list")
    if not packages_value:
        raise ContractError("contract.packages must not be empty")
    packages: list[dict[str, Any]] = []
    package_ids: set[str] = set()
    for index, item in enumerate(packages_value):
        package = _normalize_package(item, f"contract.packages[{index}]", repository_root)
        if package["id"] in package_ids:
            raise ContractError(f"contract.packages must not contain duplicate IDs: {package['id']}")
        package_ids.add(package["id"])
        packages.append(package)

    return {
        "schema": "ofk.task.v2",
        "task_id": _required_id(contract["task_id"], "contract.task_id"),
        "revision": _required_integer(contract["revision"], "contract.revision"),
        "flow_mode": flow_mode,
        "goal": _required_string(contract["goal"], "contract.goal"),
        "assumptions": assumptions,
        "acceptance_criteria": criteria,
        "non_scope": non_scope,
        "packages": packages,
    }


def _flow_mode(value: Any, legacy_review_mode: Any = None) -> str:
    if value is None:
        if legacy_review_mode is None:
            return "fast"
        review_mode = _required_string(legacy_review_mode, "contract.review_mode")
        if review_mode not in REVIEW_MODES:
            raise ContractError("contract.review_mode is not supported")
        return "fast" if review_mode in {"mechanical", "simple"} else "strict"
    flow_mode = _required_string(value, "contract.flow_mode")
    if flow_mode not in FLOW_MODES:
        raise ContractError("contract.flow_mode must be fast, guarded, or strict")
    return flow_mode


def _normalize_task(value: Mapping[str, Any], repository_root: Path) -> dict[str, Any]:
    """Normalize the compact task.json shape without creating an approval copy."""

    allowed = frozenset(
        (
            "schema", "task_id", "revision", "flow_mode", "goal", "approval",
            "package", "checks", "review", "hard_boundaries", "assumptions",
            "acceptance_criteria", "non_scope", "packages",
        )
    )
    _validate_keys(value, allowed, frozenset(("schema", "task_id", "revision", "goal", "package")), "task")
    package_value = _require_object(value["package"], "task.package")
    package_allowed = frozenset(("id", "owner", "write_allowlist", "objective", "scope", "contracts", "steps", "evidence", "validation", "checks"))
    _validate_keys(package_value, package_allowed, frozenset(("id", "owner", "write_allowlist")), "task.package")
    checks_value = value.get("checks", package_value.get("checks"))
    if not isinstance(checks_value, list) or not checks_value:
        raise ContractError("task.checks must be a non-empty list")
    if "flow_mode" in value and value["flow_mode"] is None:
        raise ContractError("task.flow_mode must be fast, guarded, or strict")
    flow_mode = _flow_mode(value.get("flow_mode"))
    default_read_context = ["AGENTS.md"] if flow_mode == "fast" else [".tasks/plan.md"]
    default_evidence = ["task.json"] if flow_mode == "fast" else ["task.json and plan.md"]
    package = {
        "id": package_value["id"],
        "owner": package_value["owner"],
        "objective": package_value.get("objective", value["goal"]),
        "scope": package_value.get(
            "scope",
            {
                "write_allowlist": package_value["write_allowlist"],
                "read_context": default_read_context,
                "non_scope": ["new infrastructure"],
            },
        ),
        "contracts": package_value.get("contracts", [value["goal"]]),
        "steps": package_value.get("steps", ["Implement the task", "Run the declared checks"]),
        "evidence": package_value.get("evidence", default_evidence),
        "validation": package_value.get("validation", checks_value),
    }
    approval = value.get("approval")
    if flow_mode != "fast":
        approval = _required_string(approval, "task.approval")
        if approval not in {"APPROVED", "OWNER_OVERRIDE"}:
            raise ContractError("task.approval must be APPROVED or OWNER_OVERRIDE")
    assumptions = value.get("assumptions", [])
    criteria = value.get("acceptance_criteria", [{"id": "AC-1", "text": value["goal"]}])
    non_scope = value.get("non_scope", value.get("hard_boundaries", []))
    normalized = {
        "schema": "ofk.task.v2",
        "task_id": _required_id(value["task_id"], "task.task_id"),
        "revision": _required_integer(value["revision"], "task.revision"),
        "flow_mode": flow_mode,
        "goal": _required_string(value["goal"], "task.goal"),
        "assumptions": _required_strings(assumptions, "task.assumptions", allow_empty=True),
        "acceptance_criteria": _normalize_criteria(criteria),
        "non_scope": _required_strings(non_scope, "task.non_scope", allow_empty=True),
        "packages": [_normalize_package(package, "task.package", repository_root)],
    }
    if approval is not None:
        normalized["approval"] = approval
    return normalized


def _normalize_criteria(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not value:
        raise ContractError("acceptance_criteria must be a non-empty list")
    result: list[dict[str, str]] = []
    ids: set[str] = set()
    for index, item in enumerate(value):
        criterion = _require_object(item, f"acceptance_criteria[{index}]")
        _validate_keys(criterion, ACCEPTANCE_KEYS, ACCEPTANCE_KEYS, f"acceptance_criteria[{index}]")
        identifier = _required_id(criterion["id"], f"acceptance_criteria[{index}].id")
        if identifier in ids:
            raise ContractError("acceptance_criteria must not contain duplicate IDs")
        ids.add(identifier)
        result.append({"id": identifier, "text": _required_string(criterion["text"], f"acceptance_criteria[{index}].text")})
    return result


def load_contract(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Load, validate, and normalize a task contract JSON file."""

    contract_path = Path(path).expanduser().resolve()
    try:
        with contract_path.open("r", encoding="utf-8") as stream:
            value = json.load(
                stream,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_json_constant,
            )
    except FileNotFoundError as exc:
        raise ContractError(f"contract JSON not found: {contract_path}") from exc
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid contract JSON: {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        raise ContractError(f"contract JSON is not UTF-8: {contract_path}") from exc
    except ContractError:
        raise
    except OSError as exc:
        raise ContractError(f"cannot read contract JSON: {contract_path}") from exc

    _validate_json_values(value)
    return _normalize_contract(value, _repository_root(contract_path))


def contract_digest(contract: Mapping[str, Any]) -> str:
    """Return the stable digest of one normalized task contract."""

    canonical = json.dumps(
        contract,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def find_package(contract: Mapping[str, Any], package_id: str) -> dict[str, Any]:
    """Return the uniquely identified normalized package from a contract."""

    requested_id = _required_id(package_id, "package_id")
    packages = contract.get("packages")
    if not isinstance(packages, list):
        raise ContractError("contract.packages must be a list")
    matches = [package for package in packages if isinstance(package, dict) and package.get("id") == requested_id]
    if len(matches) != 1:
        raise ContractError(f"package not found: {requested_id}")
    return matches[0]


__all__ = [
    "ContractError",
    "contract_digest",
    "find_package",
    "load_contract",
    "FLOW_MODES",
    "REVIEW_MODES",
]
